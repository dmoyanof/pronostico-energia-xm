"""
FASE 1 - INGESTA: descargar datos reales del mercado eléctrico colombiano (XM).

¿Qué hace?
  1. Se conecta a la API pública de XM (no necesita usuario ni token).
  2. Revisa que cada métrica que pedimos exista en el catálogo de XM.
  3. Descarga ~2 años de datos y guarda cada serie "tal cual llega" en data/raw/.
     No limpiamos nada aquí: la limpieza es la Fase 2. Guardar el dato crudo
     nos permite repetir la limpieza sin volver a descargar.

Cómo correrlo (desde la carpeta del proyecto, con el entorno virtual activo):
    python fase1_descargar_xm.py
"""

import asyncio
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from pydataxm.pydataxm import ReadDB

# ---------------------------------------------------------------------------
# 1) CONFIGURACIÓN
# ---------------------------------------------------------------------------
# Rango de fechas: terminamos 5 días antes de hoy, porque XM publica algunos
# datos con unos días de retraso. Empezamos 2 años antes, el día 1 del mes.
FECHA_FIN = date.today() - timedelta(days=5)
FECHA_INICIO = (FECHA_FIN - timedelta(days=730)).replace(day=1)

# Las series que vamos a pedir. Cada una es:
#   nombre_archivo: (MetricId en XM, Entidad, para qué la queremos)
SERIES = {
    "demanda_comercial": ("DemaCome", "Sistema",
                          "Demanda horaria del país (kWh). Es lo que vamos a pronosticar."),
    "precio_bolsa": ("PrecBolsNaci", "Sistema",
                     "Precio de bolsa horario (COP/kWh). Lo usamos para el costo en pesos."),
    "volumen_util_embalses": ("VoluUtilDiarEner", "Sistema",
                              "Energía guardada en los embalses (kWh, diario). Explica el precio."),
    "embalses_porcentaje": ("PorcVoluUtilDiar", "Sistema",
                            "Nivel de los embalses en % de su capacidad útil (diario)."),
    "precio_escasez": ("PrecEscaAct", "Sistema",
                       "Precio de escasez de activación (COP/kWh, diario): la 'línea roja' "
                       "regulatoria del precio de bolsa."),
}

CARPETA_RAW = Path("data/raw")


def main():
    CARPETA_RAW.mkdir(parents=True, exist_ok=True)
    print(f"Rango a descargar: {FECHA_INICIO} → {FECHA_FIN}\n")

    # pydataxm usa tareas en paralelo (asyncio). En Python reciente hay que
    # crear el "event loop" a mano antes de usarla; si no, puede fallar.
    asyncio.set_event_loop(asyncio.new_event_loop())

    # ReadDB() descarga al iniciar el catálogo de todas las métricas de XM.
    print("Conectando con la API de XM y leyendo el catálogo de métricas...")
    api = ReadDB()
    catalogo = api.get_collections()
    catalogo.to_csv(CARPETA_RAW / "_catalogo_metricas_xm.csv", index=False)
    print(f"  Catálogo: {len(catalogo)} combinaciones métrica/entidad "
          f"(guardado en data/raw/_catalogo_metricas_xm.csv)\n")

    resumen = []
    for nombre, (metrica, entidad, para_que) in SERIES.items():
        print(f"▶ {nombre}  [{metrica} / {entidad}]")
        print(f"  {para_que}")

        # 2) ¿Existe la métrica? Si XM la renombró, avisamos y seguimos con las demás.
        fila = catalogo[(catalogo["MetricId"] == metrica) & (catalogo["Entity"] == entidad)]
        if fila.empty:
            parecidas = catalogo[catalogo["MetricId"].str.contains(metrica[:4], case=False)]
            print(f"  ⚠ No existe en el catálogo. Métricas parecidas:\n"
                  f"{parecidas[['MetricId', 'Entity', 'MetricName']].to_string(index=False)}\n")
            continue
        info = fila.iloc[0]
        print(f"  Nombre oficial: {info.get('MetricName', '?')} | "
              f"Unidad: {info.get('MetricUnits', '?')} | Tipo: {info.get('Type', '?')}")

        # 3) Descargar. pydataxm parte el rango en meses y los pide en paralelo.
        df = api.request_data(metrica, entidad, FECHA_INICIO, FECHA_FIN)
        if df is None or df.empty:
            print("  ⚠ La API no devolvió datos.\n")
            continue

        # 4) Guardar crudo y mostrar un resumen para revisar a ojo.
        ruta = CARPETA_RAW / f"{nombre}.csv"
        df.to_csv(ruta, index=False)
        print(f"  ✔ {len(df):,} filas × {df.shape[1]} columnas → {ruta}")
        print(f"    Fechas: {df['Date'].min().date()} a {df['Date'].max().date()}")
        print(f"    Columnas: {', '.join(df.columns[:6])}{' ...' if df.shape[1] > 6 else ''}\n")
        resumen.append({"serie": nombre, "filas": len(df), "columnas": df.shape[1],
                        "desde": df["Date"].min().date(), "hasta": df["Date"].max().date()})

    print("=" * 60)
    print("RESUMEN FASE 1")
    print(pd.DataFrame(resumen).to_string(index=False) if resumen else "Sin datos descargados.")


if __name__ == "__main__":
    main()
