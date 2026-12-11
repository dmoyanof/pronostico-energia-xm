"""
FASE 3 - PUESTO DE MANDO EN GRAFANA (todo por API, sin clics).

¿Qué hace? (puedes correrlo varias veces: actualiza, no duplica)
  1. InfluxDB: crea un token de SOLO LECTURA para el bucket `xm_mercado`.
     Grafana nunca usa el token de administrador (principio de mínimo privilegio).
  2. Prueba cada consulta Flux del tablero directamente contra InfluxDB y te dice
     cuántas filas devuelve. Si una falla, lo ves aquí y no con un panel vacío.
  3. Guarda cada consulta en consultas/*.flux (para estudiarlas o copiarlas a mano).
  4. Grafana: crea el datasource "InfluxDB-XM", la carpeta "Pronóstico XM" y el
     tablero "Puesto de mando · Mercado eléctrico XM". También guarda una copia
     del tablero en grafana/puesto-mando-xm.json.

Cómo correrlo (Docker encendido, entorno .venv activo):
    python fase3_grafana.py
"""

from __future__ import annotations  # permite "dict | None" en Python 3.9

import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from influxdb_client import Authorization, InfluxDBClient, Permission, PermissionResource

CARPETA = Path(__file__).resolve().parent
load_dotenv(CARPETA / ".env")

INFLUX_URL = f"http://localhost:{os.getenv('INFLUXDB_PORT', '8086')}"
ORG = os.getenv("INFLUXDB_ORG", "neosiq")
BUCKET = "xm_mercado"
DESCRIPCION_TOKEN = "grafana-xm-mercado (solo lectura)"

GRAFANA_URL = f"http://localhost:{os.getenv('GRAFANA_PORT', '3000')}"
DS_UID = "influxdb-xm"
CARPETA_UID = "pronostico-xm"
TABLERO_UID = "puesto-mando-xm"

# Cabecera común: hora de Colombia para ventanas diarias y para "hora del día".
TZ = '''import "timezone"
option location = timezone.location(name: "America/Bogota")
'''
BASE = f'from(bucket: "{BUCKET}")\n  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)\n'


def campo(medicion: str, campo_: str) -> str:
    """Filtro estándar + juntar en una sola serie (group) ordenada por tiempo.
    group() hace falta porque la etiqueta tipo_dia parte la serie en 3 pedazos."""
    return (BASE + f'  |> filter(fn: (r) => r._measurement == "{medicion}" and r._field == "{campo_}")\n'
            '  |> group()\n  |> sort(columns: ["_time"])\n')


# ===========================================================================
# Consultas Flux: una por panel (A, B, C = varias series en el mismo panel)
# ===========================================================================
Q = {
    "01_demanda_ultima_hora": campo("mercado_horario", "demanda_mwh") + "  |> last()",
    "02_precio_bolsa_ultima_hora": campo("mercado_horario", "precio_cop_kwh") + "  |> last()",
    "03_precio_vs_escasez_pct": BASE + '''  |> filter(fn: (r) => r._measurement == "mercado_horario"
                       and (r._field == "precio_cop_kwh" or r._field == "precio_escasez_cop_kwh"))
  |> group()
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> sort(columns: ["_time"])
  |> last(column: "precio_cop_kwh")
  // ¿Qué tan cerca está el precio de bolsa de la "línea roja" regulatoria?
  |> map(fn: (r) => ({_time: r._time, _value: 100.0 * r.precio_cop_kwh / r.precio_escasez_cop_kwh}))''',
    "04_embalses_pct": campo("sistema_diario", "embalses_pct") + "  |> last()",
    "05_costo_bolsa_periodo": campo("mercado_horario", "costo_bolsa_mcop") + '''  |> sum()
  // millones de COP -> miles de millones de COP
  |> map(fn: (r) => ({_value: r._value / 1000.0}))''',
    "06_horas_sobre_escasez": campo("mercado_horario", "sobre_escasez") + "  |> sum()",
    "07a_demanda_real": campo("mercado_horario", "demanda_mwh") + '''  |> aggregateWindow(every: ${agregacion}, fn: mean, createEmpty: false)
  |> keep(columns: ["_time", "_value"])
  |> rename(columns: {_value: "Demanda real"})''',
    "07b_demanda_pronostico": BASE + '''  |> filter(fn: (r) => r._measurement == "pronostico_horario" and r._field == "demanda_mwh")
  |> group(columns: ["modelo"])
  |> sort(columns: ["_time"])
  |> aggregateWindow(every: ${agregacion}, fn: mean, createEmpty: false)
  // Esta serie aparece cuando la Fase 4 escriba el pronóstico; antes sale vacía.''',
    "08a_precio_bolsa": campo("mercado_horario", "precio_cop_kwh") + '''  |> aggregateWindow(every: ${agregacion}, fn: mean, createEmpty: false)
  |> keep(columns: ["_time", "_value"])
  |> rename(columns: {_value: "Precio de bolsa"})''',
    "08b_precio_escasez": campo("mercado_horario", "precio_escasez_cop_kwh") + '''  |> aggregateWindow(every: ${agregacion}, fn: mean, createEmpty: false)
  |> keep(columns: ["_time", "_value"])
  |> rename(columns: {_value: "Precio de escasez"})''',
    "08c_embalses_pct": campo("sistema_diario", "embalses_pct") + '''  |> keep(columns: ["_time", "_value"])
  |> rename(columns: {_value: "Embalses %"})''',
    "09_demanda_hora_x_dia": 'import "date"\n' + TZ + '''// date.weekDay() devuelve 0 = domingo ... 6 = sábado
dias = ["7 Dom", "1 Lun", "2 Mar", "3 Mié", "4 Jue", "5 Vie", "6 Sáb"]

''' + campo("mercado_horario", "demanda_mwh") + '''  // Calculamos hora y día desde la fecha (en hora de Colombia) y agrupamos por ambos
  |> map(fn: (r) => ({_value: r._value, hora: date.hour(t: r._time), dia: dias[date.weekDay(t: r._time)]}))
  |> group(columns: ["hora", "dia"])
  |> mean()
  |> group()
  |> pivot(rowKey: ["hora"], columnKey: ["dia"], valueColumn: "_value")
  |> sort(columns: ["hora"])''',
    "10_costo_bolsa_diario": TZ + "\n" + campo("mercado_horario", "costo_bolsa_mcop") + '''  |> aggregateWindow(every: 1d, fn: sum, createEmpty: false)
  |> map(fn: (r) => ({_time: r._time, _value: r._value / 1000.0}))
  |> rename(columns: {_value: "Costo en bolsa"})''',
}


# ===========================================================================
# Utilidades: hablar con Grafana (usuario admin del .env)
# ===========================================================================
def grafana(metodo: str, ruta: str, cuerpo: dict | None = None) -> tuple[int, dict]:
    usuario = os.getenv("GRAFANA_ADMIN_USER", "admin")
    clave = os.getenv("GRAFANA_ADMIN_PASSWORD", "")
    credencial = base64.b64encode(f"{usuario}:{clave}".encode()).decode()
    peticion = urllib.request.Request(
        GRAFANA_URL + ruta, method=metodo,
        data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
        headers={"Authorization": f"Basic {credencial}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=20) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        texto = e.read().decode() or "{}"
        try:
            return e.code, json.loads(texto)
        except json.JSONDecodeError:
            return e.code, {"message": texto}


# ===========================================================================
# Paso 1 · Token de solo lectura
# ===========================================================================
def crear_token_lectura(cliente: InfluxDBClient) -> str:
    bucket = cliente.buckets_api().find_bucket_by_name(BUCKET)
    if bucket is None:
        raise SystemExit(f"✗ No existe el bucket '{BUCKET}'. Corre primero la Fase 2.")
    api = cliente.authorizations_api()
    existentes = [a for a in api.find_authorizations() if a.description == DESCRIPCION_TOKEN]
    if existentes and existentes[0].token:
        print(f"✓ Reutilizo el token de solo lectura de '{BUCKET}'.")
        return existentes[0].token
    permiso = Permission(action="read",
                         resource=PermissionResource(type="buckets", id=bucket.id, org_id=bucket.org_id))
    nuevo = api.create_authorization(authorization=Authorization(
        org_id=bucket.org_id, permissions=[permiso], description=DESCRIPCION_TOKEN))
    print(f"✓ Token de solo lectura para '{BUCKET}' creado.")
    return nuevo.token


# ===========================================================================
# Paso 2 · Probar cada consulta (reemplazamos las variables de Grafana por valores fijos)
# ===========================================================================
def probar_consultas(cliente: InfluxDBClient) -> None:
    print("\n— Prueba de consultas (últimos 90 días) —")
    (CARPETA / "consultas").mkdir(exist_ok=True)
    for nombre, flux in Q.items():
        (CARPETA / "consultas" / f"{nombre}.flux").write_text(flux + "\n")
        prueba = (flux.replace("v.timeRangeStart", "-90d").replace("v.timeRangeStop", "now()")
                  .replace("${agregacion}", "1d"))
        try:
            tablas = cliente.query_api().query(prueba)
            filas = [f for t in tablas for f in t.records]
            ejemplo = {k: v for k, v in filas[0].values.items()
                       if not k.startswith("_st") and k not in ("result", "table")} if filas else {}
            marca = "✓" if filas or nombre.startswith("07b") else "⚠"
            print(f"  {marca} {nombre}: {len(filas)} filas  {str(ejemplo)[:110]}")
        except Exception as e:  # mostramos el error de Flux tal cual, sin detener el resto
            print(f"  ✗ {nombre}: {str(e)[:300]}")


# ===========================================================================
# Paso 3 · El tablero (JSON de Grafana armado con funciones pequeñas)
# ===========================================================================
def destino(ref: str, consulta: str) -> dict:
    return {"refId": ref, "datasource": {"type": "influxdb", "uid": DS_UID}, "query": consulta}


def stat(id_: int, titulo: str, x: int, consultas: list, unidad: str, decimales: int,
         umbrales: list, descripcion: str) -> dict:
    """Tarjeta KPI. umbrales = [(color, desde_valor), ...]; el primero es la base."""
    pasos = [{"color": c, "value": v} for c, v in umbrales]
    return {
        "id": id_, "type": "stat", "title": titulo, "description": descripcion,
        "gridPos": {"x": x, "y": 0, "w": 4, "h": 4},
        "datasource": {"type": "influxdb", "uid": DS_UID},
        "targets": [destino(chr(65 + i), q) for i, q in enumerate(consultas)],
        "fieldConfig": {"defaults": {"unit": unidad, "decimals": decimales,
                                     "thresholds": {"mode": "absolute", "steps": pasos},
                                     "color": {"mode": "thresholds"}}, "overrides": []},
        "options": {"colorMode": "background", "graphMode": "none", "textMode": "value",
                    "justifyMode": "center",
                    "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}},
    }


def serie(id_: int, titulo: str, pos: dict, consultas: list, unidad: str, descripcion: str,
          overrides: list | None = None, estilo: str = "line") -> dict:
    return {
        "id": id_, "type": "timeseries", "title": titulo, "description": descripcion,
        "gridPos": pos, "datasource": {"type": "influxdb", "uid": DS_UID},
        "targets": [destino(chr(65 + i), q) for i, q in enumerate(consultas)],
        "fieldConfig": {"defaults": {
            "unit": unidad, "color": {"mode": "palette-classic"},
            "custom": {"drawStyle": estilo, "lineWidth": 2, "fillOpacity": 12 if estilo == "line" else 80,
                       "gradientMode": "opacity", "showPoints": "never", "spanNulls": False}},
            "overrides": overrides or []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"},
                    "tooltip": {"mode": "multi", "sort": "none"}},
    }


def color_fijo(nombre: str, color: str, extra: list | None = None) -> dict:
    props = [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}] + (extra or [])
    return {"matcher": {"id": "byFrameRefID" if len(nombre) == 1 else "byName", "options": nombre},
            "properties": props}


def tablero() -> dict:
    verde, amarillo, naranja, rojo, azul = "#3fb950", "#d29922", "#f0883e", "#f85149", "#58a6ff"
    paneles = [
        stat(1, "Demanda · última hora", 0, [Q["01_demanda_ultima_hora"]], "suffix: MWh", 0,
             [(azul, None)], "Energía consumida por todo el país en la última hora disponible."),
        stat(2, "Precio de bolsa · última hora", 4, [Q["02_precio_bolsa_ultima_hora"]], "suffix: COP/kWh", 0,
             [(verde, None), (amarillo, 300), (naranja, 600), (rojo, 900)],
             "Precio al que se transa la energía en la bolsa mayorista esa hora."),
        stat(3, "Precio vs. escasez", 8, [Q["03_precio_vs_escasez_pct"]], "percent", 0,
             [(verde, None), (amarillo, 50), (naranja, 80), (rojo, 100)],
             "Precio de bolsa como % del precio de escasez de activación. Sobre 100 % "
             "se activan las obligaciones de energía firme: alerta roja del mercado."),
        stat(4, "Embalses", 12, [Q["04_embalses_pct"]], "percent", 1,
             [(rojo, None), (naranja, 40), (amarillo, 55), (verde, 70)],
             "Nivel del agua útil almacenada en los embalses del país (% de su capacidad)."),
        stat(5, "Costo en bolsa · período", 16, [Q["05_costo_bolsa_periodo"]], "suffix: mil M COP", 0,
             [(azul, None)], "Si toda la demanda del período se pagara a precio de bolsa. "
             "Cambia con el rango de tiempo de arriba."),
        stat(6, "Horas sobre escasez", 20, [Q["06_horas_sobre_escasez"]], "none", 0,
             [(verde, None), (naranja, 1), (rojo, 24)],
             "Horas del período con precio de bolsa por encima del precio de escasez."),
        serie(7, "Demanda: real vs. pronóstico", {"x": 0, "y": 4, "w": 14, "h": 9},
              [Q["07a_demanda_real"], Q["07b_demanda_pronostico"]], "suffix: MWh",
              "Promedio horario de demanda por ventana (${agregacion}). El pronóstico "
              "llega en la Fase 4.",
              [color_fijo("A", azul),
               color_fijo("B", "#d2a8ff", [{"id": "custom.lineStyle",
                                             "value": {"fill": "dash", "dash": [8, 6]}}])]),
        serie(8, "Precio de bolsa, escasez y embalses", {"x": 14, "y": 4, "w": 10, "h": 9},
              [Q["08a_precio_bolsa"], Q["08b_precio_escasez"], Q["08c_embalses_pct"]], "suffix: COP/kWh",
              "Cuando bajan los embalses sube el precio: la hidrología manda en Colombia.",
              [color_fijo("A", naranja),
               color_fijo("B", rojo, [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [4, 4]}},
                                      {"id": "custom.fillOpacity", "value": 0}]),
               color_fijo("C", azul, [{"id": "unit", "value": "percent"},
                                      {"id": "custom.axisPlacement", "value": "right"},
                                      {"id": "custom.fillOpacity", "value": 0},
                                      {"id": "min", "value": 0}, {"id": "max", "value": 100}])]),
        {
            "id": 9, "type": "table", "title": "Demanda promedio por hora y día (MWh)",
            "description": "Mapa de calor: dónde se concentra el consumo en la semana. "
                           "Domingos y madrugadas en verde; picos de 7 p. m. en rojo.",
            "gridPos": {"x": 0, "y": 13, "w": 12, "h": 14},
            "datasource": {"type": "influxdb", "uid": DS_UID},
            "targets": [destino("A", Q["09_demanda_hora_x_dia"])],
            "fieldConfig": {
                "defaults": {"decimals": 0, "color": {"mode": "continuous-GrYlRd"},
                             "custom": {"align": "center",
                                        "cellOptions": {"type": "color-background", "mode": "gradient"}}},
                "overrides": [{"matcher": {"id": "byName", "options": "hora"},
                               "properties": [{"id": "custom.cellOptions", "value": {"type": "auto"}},
                                              {"id": "custom.width", "value": 60}]}]},
            "options": {"showHeader": True, "cellHeight": "sm"},
        },
        serie(10, "Costo diario en bolsa (miles de millones COP)", {"x": 12, "y": 13, "w": 12, "h": 14},
              [Q["10_costo_bolsa_diario"]], "suffix: mil M COP",
              "Demanda × precio de bolsa, sumado por día. Los picos son días de precio alto, no de más consumo.",
              [color_fijo("A", naranja)], estilo="bars"),
    ]
    return {
        "uid": TABLERO_UID, "title": "Puesto de mando · Mercado eléctrico XM",
        "tags": ["xm", "pronostico", "energia"], "timezone": "America/Bogota",
        "time": {"from": "now-60d", "to": "now+7d"}, "refresh": "", "schemaVersion": 41,
        "graphTooltip": 1,  # cursor compartido entre paneles
        "templating": {"list": [{
            "name": "agregacion", "label": "Agregación", "type": "custom",
            "query": "1h,1d,1w", "current": {"text": "1d", "value": "1d"},
            "options": [{"text": v, "value": v, "selected": v == "1d"} for v in ("1h", "1d", "1w")],
        }]},
        "panels": paneles,
    }


# ===========================================================================
# Paso 4 · Datasource, carpeta y tablero en Grafana
# ===========================================================================
def configurar_grafana(token: str) -> None:
    print("\n— Grafana —")
    ds = {"name": "InfluxDB-XM", "uid": DS_UID, "type": "influxdb", "access": "proxy",
          "url": "http://neosiq-db:8086",   # nombre del contenedor de InfluxDB en la red Docker
          "jsonData": {"version": "Flux", "organization": ORG, "defaultBucket": BUCKET, "timeInterval": "1h"},
          "secureJsonData": {"token": token}}
    existe, _ = grafana("GET", f"/api/datasources/uid/{DS_UID}")
    codigo, resp = (grafana("PUT", f"/api/datasources/uid/{DS_UID}", ds) if existe == 200
                    else grafana("POST", "/api/datasources", ds))
    if codigo >= 300:
        raise SystemExit(f"✗ Datasource rechazado (HTTP {codigo}): {resp.get('message', resp)}")
    time.sleep(2)
    codigo, resp = grafana("GET", f"/api/datasources/uid/{DS_UID}/health")
    print(f"{'✓' if codigo == 200 else '✗'} Datasource InfluxDB-XM: {resp.get('message', resp)}")

    if grafana("GET", f"/api/folders/{CARPETA_UID}")[0] != 200:
        grafana("POST", "/api/folders", {"uid": CARPETA_UID, "title": "Pronóstico XM"})
    print("✓ Carpeta 'Pronóstico XM' lista.")

    dash = tablero()
    (CARPETA / "grafana").mkdir(exist_ok=True)
    (CARPETA / "grafana" / "puesto-mando-xm.json").write_text(json.dumps(dash, indent=2, ensure_ascii=False))
    codigo, resp = grafana("POST", "/api/dashboards/db",
                           {"dashboard": dash, "folderUid": CARPETA_UID, "overwrite": True,
                            "message": "Actualizado por fase3_grafana.py"})
    if codigo >= 300:
        raise SystemExit(f"✗ Tablero rechazado (HTTP {codigo}): {resp.get('message', resp)}")
    print(f"✓ Tablero publicado: {GRAFANA_URL}{resp.get('url', '/d/' + TABLERO_UID)}")


def main() -> None:
    with InfluxDBClient(url=INFLUX_URL, token=os.getenv("INFLUXDB_ADMIN_TOKEN"), org=ORG, timeout=60_000) as c:
        print("— InfluxDB —")
        token = crear_token_lectura(c)
        probar_consultas(c)
    configurar_grafana(token)


if __name__ == "__main__":
    main()
