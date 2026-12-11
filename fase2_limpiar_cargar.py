"""
FASE 2 - LIMPIEZA Y CARGA: de los CSV crudos de XM a una serie horaria limpia en InfluxDB.

¿Qué hace?
  1. "Despivota" los datos: XM entrega 1 fila por día con 24 columnas (Hour01..Hour24).
     Nosotros queremos 1 fila por hora, que es como piensa una serie de tiempo.
  2. Pone la hora correcta de Colombia (UTC-5, sin horario de verano).
     Ojo: Values_Hour01 es la energía entre las 00:00 y la 01:00, así que la marcamos
     con la hora de INICIO (00:00). Así la hora 24 es 23:00 del mismo día.
  3. Une demanda + precio + embalses, marca festivos y tipo de día.
  4. Revisa la calidad: huecos, duplicados y valores atípicos. Los atípicos se MARCAN,
     no se borran: un pico de precio es un hecho real del mercado, no un error.
  5. Guarda Parquet limpio (para el modelo y Streamlit) y escribe en InfluxDB (para Grafana).

Cómo correrlo:
    python fase2_limpiar_cargar.py              # limpia y carga
    python fase2_limpiar_cargar.py --sin-influx # solo limpia (para revisar sin tocar InfluxDB)
"""

import os
import sys
from pathlib import Path

import holidays
import pandas as pd

CARPETA_RAW = Path("data/raw")
CARPETA_CLEAN = Path("data/clean")
ZONA = "America/Bogota"
BUCKET = "xm_mercado"


# ---------------------------------------------------------------------------
# 1) Leer y "despivotar" una serie horaria de XM
# ---------------------------------------------------------------------------
def leer_horaria(nombre_archivo, nombre_columna):
    df = pd.read_csv(CARPETA_RAW / nombre_archivo, parse_dates=["Date"])
    columnas_hora = [c for c in df.columns if c.startswith("Values_Hour")]

    # melt: convierte las 24 columnas en filas (fecha, columna_hora, valor)
    largo = df.melt(id_vars="Date", value_vars=columnas_hora,
                    var_name="columna_hora", value_name=nombre_columna)

    # "Values_Hour01" -> 1 -> le restamos 1 para que la hora 1 sea las 00:00
    hora = largo["columna_hora"].str[-2:].astype(int) - 1
    largo["tiempo"] = largo["Date"] + pd.to_timedelta(hora, unit="h")
    largo["tiempo"] = largo["tiempo"].dt.tz_localize(ZONA)  # hora local de Colombia

    return largo[["tiempo", nombre_columna]].set_index("tiempo").sort_index()


def leer_diaria(nombre_archivo, nombre_columna):
    df = pd.read_csv(CARPETA_RAW / nombre_archivo, parse_dates=["Date"])
    df = df.rename(columns={"Date": "fecha", "Value": nombre_columna})
    df["fecha"] = df["fecha"].dt.tz_localize(ZONA)
    return df[["fecha", nombre_columna]].set_index("fecha").sort_index()


# ---------------------------------------------------------------------------
# 2) Revisar calidad: imprime un pequeño reporte
# ---------------------------------------------------------------------------
def revisar_calidad(df, nombre):
    print(f"\n🔎 Calidad de '{nombre}'")
    esperado = pd.date_range(df.index.min(), df.index.max(), freq=pd.infer_freq(df.index[:50]))
    faltantes = esperado.difference(df.index)
    print(f"  Registros: {len(df):,} | desde {df.index.min()} hasta {df.index.max()}")
    print(f"  Huecos de tiempo: {len(faltantes)} | Duplicados: {df.index.duplicated().sum()} "
          f"| Nulos: {int(df.isna().sum().sum())}")


def marcar_atipicos(df, columna, ventana=9, umbral=5.0):
    """Marca como atípico un valor muy lejos de lo normal PARA ESA HORA y ESE TIPO DE DÍA
    (un domingo a las 3 a. m. se compara con otros domingos a las 3 a. m., no con un lunes).
    Usamos mediana y MAD (desviación absoluta mediana) en vez de promedio y desviación
    estándar, porque no se dejan arrastrar por los mismos picos que queremos detectar.
    ventana = cuántos días "del mismo tipo" alrededor se usan como referencia."""
    grupos = [df.index.hour, df["tipo_dia"]]
    serie = df[columna]
    mediana = serie.groupby(grupos).transform(
        lambda s: s.rolling(ventana, min_periods=5, center=True).median())
    desvio = (serie - mediana).abs()
    mad = desvio.groupby(grupos).transform(
        lambda s: s.rolling(ventana, min_periods=5, center=True).median())
    z = 0.6745 * desvio / mad.where(mad > 0)
    return (z > umbral).fillna(False).astype(int)


def main():
    sin_influx = "--sin-influx" in sys.argv
    CARPETA_CLEAN.mkdir(parents=True, exist_ok=True)

    # --- Leer ---
    demanda = leer_horaria("demanda_comercial.csv", "demanda_kwh")
    precio = leer_horaria("precio_bolsa.csv", "precio_cop_kwh")
    embalses = leer_diaria("volumen_util_embalses.csv", "embalses_kwh")
    embalses_pct = leer_diaria("embalses_porcentaje.csv", "embalses_pct")
    escasez = leer_diaria("precio_escasez.csv", "precio_escasez_cop_kwh")

    revisar_calidad(demanda, "demanda")
    revisar_calidad(precio, "precio de bolsa")
    revisar_calidad(embalses, "embalses")
    revisar_calidad(embalses_pct, "embalses %")
    revisar_calidad(escasez, "precio de escasez")

    # --- Unir demanda y precio por hora ---
    df = demanda.join(precio, how="inner")

    # Unidades más fáciles de leer:
    df["demanda_mwh"] = df["demanda_kwh"] / 1_000                  # kWh -> MWh
    # Costo teórico si TODA la demanda de esa hora se pagara a precio de bolsa.
    # kWh * COP/kWh = COP; lo pasamos a millones de COP para no ver números gigantes.
    df["costo_bolsa_mcop"] = df["demanda_kwh"] * df["precio_cop_kwh"] / 1e6

    # --- Calendario: festivos de Colombia y tipo de día ---
    festivos = holidays.Colombia(years=sorted(set(df.index.year)))
    fecha_local = df.index.date
    df["es_festivo"] = [int(f in festivos) for f in fecha_local]
    df["dia_semana"] = df.index.dayofweek  # 0 = lunes ... 6 = domingo
    df["tipo_dia"] = "laboral"
    df.loc[df["dia_semana"] == 5, "tipo_dia"] = "sabado"
    df.loc[(df["dia_semana"] == 6) | (df["es_festivo"] == 1), "tipo_dia"] = "domingo_festivo"

    # --- Tabla DIARIA del sistema: embalses (GWh y %) y precio de escasez ---
    diario = embalses.join([embalses_pct, escasez], how="outer")
    diario["embalses_gwh"] = diario["embalses_kwh"] / 1e6        # kWh -> GWh
    # XM a veces entrega el % como fracción (0,65) y a veces como 65: lo normalizamos a 0-100.
    if diario["embalses_pct"].max() <= 1.5:
        diario["embalses_pct"] = diario["embalses_pct"] * 100
    # El precio de escasez se fija por periodos: si falta un día, usamos el último conocido.
    diario["precio_escasez_cop_kwh"] = diario["precio_escasez_cop_kwh"].ffill()
    diario = diario[["embalses_gwh", "embalses_pct", "precio_escasez_cop_kwh"]]

    # Pegamos los valores diarios a cada hora de ese día (para comparar en el mismo panel).
    del_dia = diario.reindex(df.index.normalize())
    for col in diario.columns:
        df[col] = del_dia[col].values
    df["sobre_escasez"] = (df["precio_cop_kwh"] > df["precio_escasez_cop_kwh"]).astype(int)

    # --- Atípicos (solo se marcan) ---
    df["atipico_demanda"] = marcar_atipicos(df, "demanda_mwh")
    df["atipico_precio"] = marcar_atipicos(df, "precio_cop_kwh")

    # --- Resumen para revisar a ojo ---
    print("\n📊 Resumen de la serie limpia")
    print(f"  Filas horarias: {len(df):,}  |  Festivos en el rango: "
          f"{df.loc[df.es_festivo == 1].index.normalize().nunique()} días")
    print(df[["demanda_mwh", "precio_cop_kwh", "costo_bolsa_mcop", "embalses_gwh",
              "embalses_pct", "precio_escasez_cop_kwh"]]
          .describe().round(1).to_string())
    print(f"\n  Horas marcadas atípicas -> demanda: {df.atipico_demanda.sum()} | "
          f"precio: {df.atipico_precio.sum()}")
    print(f"  Horas con precio de bolsa SOBRE el precio de escasez: {df.sobre_escasez.sum()}")
    print("  Días con más horas atípicas de demanda (revisar si son eventos reales):")
    print(df.loc[df.atipico_demanda == 1].groupby(df.loc[df.atipico_demanda == 1].index.date)
          .size().sort_values(ascending=False).head(5).to_string())
    print("  Demanda media por tipo de día (MWh):")
    print(df.groupby("tipo_dia")["demanda_mwh"].mean().round(0).to_string())

    # --- Guardar Parquet limpio ---
    columnas = ["demanda_mwh", "precio_cop_kwh", "costo_bolsa_mcop", "embalses_gwh",
                "embalses_pct", "precio_escasez_cop_kwh", "sobre_escasez", "es_festivo", "dia_semana", "tipo_dia", "atipico_demanda", "atipico_precio"]
    df[columnas].to_parquet(CARPETA_CLEAN / "mercado_horario.parquet")
    diario.to_parquet(CARPETA_CLEAN / "sistema_diario.parquet")
    print(f"\n💾 Guardado: {CARPETA_CLEAN}/mercado_horario.parquet y sistema_diario.parquet")

    if sin_influx:
        print("\n(--sin-influx) No se escribió en InfluxDB.")
        return
    cargar_influx(df[columnas], diario)


# ---------------------------------------------------------------------------
# 3) Cargar a InfluxDB
# ---------------------------------------------------------------------------
def cargar_influx(horario, diario):
    from dotenv import load_dotenv
    from influxdb_client import BucketRetentionRules, InfluxDBClient
    from influxdb_client.client.write_api import SYNCHRONOUS

    load_dotenv()  # lee el archivo .env de esta carpeta
    url = f"http://localhost:{os.getenv('INFLUXDB_PORT', '8086')}"
    token, org = os.getenv("INFLUXDB_ADMIN_TOKEN"), os.getenv("INFLUXDB_ORG")
    if not token or not org:
        sys.exit("❌ Falta INFLUXDB_ADMIN_TOKEN o INFLUXDB_ORG en el archivo .env")

    with InfluxDBClient(url=url, token=token, org=org, timeout=60_000) as cliente:
        # Crear el bucket si no existe. Retención 0 = "nunca borrar".
        # IMPORTANTE: con retención de 365 días InfluxDB borraría el primer año de datos,
        # porque son fechas del pasado.
        buckets = cliente.buckets_api()
        if buckets.find_bucket_by_name(BUCKET) is None:
            buckets.create_bucket(bucket_name=BUCKET, org=org,
                                  retention_rules=BucketRetentionRules(type="expire", every_seconds=0))
            print(f"\n🪣 Bucket '{BUCKET}' creado (sin vencimiento).")
        else:
            print(f"\n🪣 Bucket '{BUCKET}' ya existía; se sobrescriben los mismos puntos.")

        escritor = cliente.write_api(write_options=SYNCHRONOUS)
        # InfluxDB guarda en UTC; pandas convierte la hora de Colombia automáticamente.
        horario = horario.tz_convert("UTC").assign(fuente="xm")
        escritor.write(bucket=BUCKET, record=horario,
                       data_frame_measurement_name="mercado_horario",
                       data_frame_tag_columns=["fuente", "tipo_dia"])
        diario = diario.dropna(how="all").tz_convert("UTC").assign(fuente="xm")
        escritor.write(bucket=BUCKET, record=diario,
                       data_frame_measurement_name="sistema_diario",
                       data_frame_tag_columns=["fuente"])

        # Limpieza: en la primera versión la tabla diaria se llamaba "embalses_diario".
        # La borramos para que no quede duplicada (si no existe, no pasa nada).
        cliente.delete_api().delete("1970-01-01T00:00:00Z", "2100-01-01T00:00:00Z",
                                    '_measurement="embalses_diario"', bucket=BUCKET, org=org)

        # Verificación: contamos cuántos puntos quedaron realmente en InfluxDB.
        consulta = f'''
from(bucket: "{BUCKET}")
  |> range(start: 2020-01-01T00:00:00Z)
  |> filter(fn: (r) => (r._measurement == "mercado_horario" and r._field == "demanda_mwh")
                    or (r._measurement == "sistema_diario" and r._field == "embalses_gwh"))
  |> group(columns: ["_measurement"])
  |> count()'''
        for tabla in cliente.query_api().query(consulta):
            for fila in tabla.records:
                print(f"  ✔ {fila.values['_measurement']}: {fila.get_value():,} puntos en InfluxDB")


if __name__ == "__main__":
    main()
