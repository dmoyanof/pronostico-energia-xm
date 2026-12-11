"""
FASE 4b - VALIDACIÓN EN LA VIDA REAL: comparar pronósticos congelados contra lo que pasó.

El backtest de la Fase 4 simula el futuro con datos viejos. Esta es la prueba de verdad:
tomamos un pronóstico hecho ANTES de que existieran los datos (modelo/pronosticos/*.parquet)
y lo comparamos con la demanda real que XM publicó después.

Cuándo correrlo: cuando XM ya tenga publicada la semana pronosticada. XM publica con
unos días de retraso y la Fase 1 descarga hasta "hoy - 5 días", así que para la semana
del 6 al 12 de diciembre conviene correrlo desde el 17 de diciembre.

Cómo correrlo (actualiza primero los datos reales, SIN re-entrenar antes):
    python fase1_descargar_xm.py
    python fase2_limpiar_cargar.py
    python fase4b_validar.py
"""

import os
import sys
from pathlib import Path

import pandas as pd

BUCKET = "xm_mercado"


def main():
    real = pd.read_parquet("data/clean/mercado_horario.parquet")
    archivos = sorted(Path("modelo/pronosticos").glob("pronostico_*.parquet"))
    if not archivos:
        sys.exit("No hay pronósticos congelados. Corre primero fase4_pronostico.py")

    filas_influx = []
    for archivo in archivos:
        version = archivo.stem.replace("pronostico_", "")
        pron = pd.read_parquet(archivo)["demanda_mwh"]
        comun = pron.index.intersection(real.index)       # horas que ya tienen dato real
        print(f"\n📅 Pronóstico desde {version}: {len(comun)} de {len(pron)} horas ya tienen dato real")
        if comun.empty:
            print("   Aún no hay datos reales para comparar. Vuelve a intentarlo en unos días.")
            continue

        df = pd.DataFrame({"real": real.loc[comun, "demanda_mwh"], "pronostico": pron[comun],
                           "precio": real.loc[comun, "precio_cop_kwh"]})
        df["error"] = df["pronostico"] - df["real"]
        df["error_pct"] = df["error"] / df["real"] * 100

        # Resumen por día: ¿dónde acertamos y dónde no?
        por_dia = df.groupby(df.index.date).agg(real=("real", "mean"), pronostico=("pronostico", "mean"),
                                                error_pct=("error_pct", "mean"))
        print(por_dia.round(1).to_string())

        mape = df["error_pct"].abs().mean()
        sesgo = df["error"].mean()
        costo = (df["error"].abs() * df["precio"] * 1000).sum() / 1e6
        print(f"\n   MAPE real: {mape:.2f} %  (en el backtest fue 2,60 %)")
        print(f"   Sesgo: {sesgo:+.0f} MWh/h  ({'sobreestimó' if sesgo > 0 else 'subestimó'})")
        print(f"   Costo del error a precio de bolsa: {costo:,.0f} millones COP (todo el país)")
        if mape > 2.6 * 1.5:
            print("   ⚠ El error real es mucho mayor que el del backtest: revisa qué pasó esos días "
                  "(clima, festivos, eventos) antes de confiar en el modelo.")

        df["version"] = version
        filas_influx.append(df[["real", "pronostico", "error_pct", "version"]])

    if filas_influx and "--sin-influx" not in sys.argv:
        cargar_influx(pd.concat(filas_influx))


def cargar_influx(df):
    from dotenv import load_dotenv
    from influxdb_client import InfluxDBClient
    from influxdb_client.client.write_api import SYNCHRONOUS

    load_dotenv()
    with InfluxDBClient(url=f"http://localhost:{os.getenv('INFLUXDB_PORT', '8086')}",
                        token=os.getenv("INFLUXDB_ADMIN_TOKEN"), org=os.getenv("INFLUXDB_ORG")) as c:
        c.write_api(write_options=SYNCHRONOUS).write(
            bucket=BUCKET, record=df.tz_convert("UTC"),
            data_frame_measurement_name="validacion_pronostico", data_frame_tag_columns=["version"])
    print(f"\n✔ {len(df):,} horas de validación escritas en InfluxDB (validacion_pronostico).")


if __name__ == "__main__":
    main()
