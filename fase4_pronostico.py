"""
FASE 4 - PREDICCIONES: pronosticar la demanda eléctrica horaria de Colombia 7 días adelante.

La pregunta de negocio: "¿cuánta energía va a consumir el país cada hora de la próxima
semana?". Un comercializador compra energía con anticipación; si se equivoca, el faltante
o el sobrante se liquida a precio de bolsa. Por eso medimos el error también en COP.

¿Qué hace?
  1. Arma las "pistas" (features) que el modelo usa para predecir: hora, día de la semana,
     festivo, temporada de fin de año y lo que pasó la(s) semana(s) anterior(es).
  2. BACKTEST honesto: entrena con el pasado y predice las últimas 8 semanas
     SIN haberlas visto. Así sabemos qué tan bueno sería en la vida real.
  3. Compara contra una línea base tonta: "igual que la misma hora de la semana pasada".
     Un modelo solo vale la pena si le gana a la línea base.
  4. Reentrena con TODOS los datos y pronostica los 7 días siguientes al último dato real.
  5. Guarda todo en Parquet y en InfluxDB (measurement pronostico_horario) para Grafana.

Cómo correrlo:
    python fase4_pronostico.py              # entrena, evalúa y carga a InfluxDB
    python fase4_pronostico.py --sin-influx # solo entrena y evalúa
"""

import json
import os
import sys
from pathlib import Path

import holidays
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

ZONA = "America/Bogota"
BUCKET = "xm_mercado"
HORIZONTE = 168            # 7 días × 24 horas
SEMANAS_PRUEBA = 8         # periodo que el modelo NO ve al entrenar
CARPETA_CLEAN = Path("data/clean")
CARPETA_MODELO = Path("modelo")


# ---------------------------------------------------------------------------
# 1) Pistas (features). Regla de oro: para predecir 7 días adelante solo podemos
#    usar datos de hace 7 días (168 h) o más. Usar "la hora anterior" sería hacer
#    trampa, porque en la vida real ese dato todavía no existe.
# ---------------------------------------------------------------------------
def crear_features(serie):
    df = pd.DataFrame(index=serie.index)
    df["demanda_mwh"] = serie
    festivos = holidays.Colombia(years=sorted(set(df.index.year)))
    fecha = pd.Series(df.index.date, index=df.index)

    df["hora"] = df.index.hour
    df["dia_semana"] = df.index.dayofweek
    df["es_festivo"] = fecha.map(lambda f: int(f in festivos))
    # Día antes y después de festivo: los puentes cambian el consumo
    df["vispera_festivo"] = fecha.map(lambda f: int((f + pd.Timedelta(days=1)) in festivos))
    df["post_festivo"] = fecha.map(lambda f: int((f - pd.Timedelta(days=1)) in festivos))
    # Del 20 de diciembre al 10 de enero el país "se va de vacaciones"
    df["temporada_fin_anio"] = (((df.index.month == 12) & (df.index.day >= 20)) |
                                ((df.index.month == 1) & (df.index.day <= 10))).astype(int)
    # Estacionalidad anual como círculo (seno/coseno): así el 31-dic queda "cerca" del 1-ene
    dia_anio = df.index.dayofyear
    df["anio_sen"] = np.sin(2 * np.pi * dia_anio / 365.25)
    df["anio_cos"] = np.cos(2 * np.pi * dia_anio / 365.25)
    # Memoria: misma hora hace 1 y 2 semanas, y el promedio de la semana anterior
    df["lag_168"] = df["demanda_mwh"].shift(168)
    df["lag_336"] = df["demanda_mwh"].shift(336)
    df["prom_semana_previa"] = df["demanda_mwh"].shift(168).rolling(168).mean()
    # TRUCO CLAVE: la demanda del país crece año a año, y un modelo de árboles no sabe
    # predecir valores más altos que los que vio al entrenar (subestima). Por eso NO le
    # pedimos los MWh directamente, sino la demanda RELATIVA al promedio de la semana
    # anterior (1,05 = 5 % por encima). El modelo aprende la FORMA (hora, día, festivo)
    # y el NIVEL lo pone la semana anterior. En la primera prueba esto bajó el error de
    # 2,9 % a 2,6 % y el sesgo de -202 a -79 MWh.
    df["rel_168"] = df["lag_168"] / df["prom_semana_previa"]
    df["rel_336"] = df["lag_336"] / df["prom_semana_previa"]
    df["objetivo"] = df["demanda_mwh"] / df["prom_semana_previa"]
    return df


FEATURES = ["hora", "dia_semana", "es_festivo", "vispera_festivo", "post_festivo",
            "temporada_fin_anio", "anio_sen", "anio_cos", "rel_168", "rel_336"]


def predecir(modelo, datos):
    """El modelo predice la demanda relativa; la volvemos a MWh multiplicando por el nivel."""
    return pd.Series(modelo.predict(datos[FEATURES]), index=datos.index) * datos["prom_semana_previa"]


def nuevo_modelo():
    # Gradient boosting: muchos árboles pequeños, cada uno corrige los errores del anterior.
    return HistGradientBoostingRegressor(max_iter=500, learning_rate=0.05, max_leaf_nodes=31,
                                         categorical_features=[0, 1], random_state=42)


def metricas(real, pred, precio):
    error = pred - real
    return {
        "MAE_MWh": round(float(error.abs().mean()), 1),           # error promedio por hora
        "MAPE_pct": round(float((error.abs() / real).mean() * 100), 2),  # error promedio en %
        "sesgo_MWh": round(float(error.mean()), 1),               # >0 sobreestima, <0 subestima
        # Cada MWh mal pronosticado se compra o vende a precio de bolsa (COP/kWh × 1000 = COP/MWh)
        "costo_error_MCOP": round(float((error.abs() * precio * 1000).sum() / 1e6), 0),
    }


def main():
    sin_influx = "--sin-influx" in sys.argv
    CARPETA_MODELO.mkdir(exist_ok=True)
    datos = pd.read_parquet(CARPETA_CLEAN / "mercado_horario.parquet")
    precio = datos["precio_cop_kwh"]

    # Extendemos el calendario 7 días hacia el futuro (demanda desconocida = NaN)
    futuro = pd.date_range(datos.index[-1] + pd.Timedelta(hours=1), periods=HORIZONTE, freq="h", tz=ZONA)
    serie = pd.concat([datos["demanda_mwh"], pd.Series(np.nan, index=futuro)])
    df = crear_features(serie)

    # ------------------------------------------------------------------ backtest
    historia = df.loc[datos.index].dropna(subset=FEATURES + ["prom_semana_previa"])
    corte = historia.index[-1] - pd.Timedelta(weeks=SEMANAS_PRUEBA)
    entreno, prueba = historia[historia.index <= corte], historia[historia.index > corte]
    print(f"Entrenamiento: {entreno.index.min():%Y-%m-%d} → {entreno.index.max():%Y-%m-%d} "
          f"({len(entreno):,} h)")
    print(f"Prueba (no vista): {prueba.index.min():%Y-%m-%d} → {prueba.index.max():%Y-%m-%d} "
          f"({len(prueba):,} h)\n")

    modelo = nuevo_modelo().fit(entreno[FEATURES], entreno["objetivo"])
    pred_modelo = predecir(modelo, prueba)
    pred_base = prueba["lag_168"]   # línea base: misma hora de la semana pasada

    res = {"linea_base_semana_pasada": metricas(prueba["demanda_mwh"], pred_base, precio[prueba.index]),
           "modelo_gradient_boosting": metricas(prueba["demanda_mwh"], pred_modelo, precio[prueba.index])}
    tabla = pd.DataFrame(res).T
    print("📏 Resultado del backtest (8 semanas que el modelo no vio)")
    print(tabla.to_string())
    b, m = res["linea_base_semana_pasada"], res["modelo_gradient_boosting"]
    mejora = (1 - m["MAPE_pct"] / b["MAPE_pct"]) * 100
    print(f"\n  ➜ El modelo reduce el error {mejora:.0f} % frente a la línea base.")
    print(f"  ➜ En pesos: el error cuesta {m['costo_error_MCOP']:,.0f} millones COP en 8 semanas "
          f"vs {b['costo_error_MCOP']:,.0f} con la línea base (para TODA la demanda del país).")
    print(f"     Un comercializador con 5 % del mercado ahorraría ~"
          f"{(b['costo_error_MCOP'] - m['costo_error_MCOP']) * 0.05:,.0f} millones COP en 8 semanas.")

    # ¿Dónde se equivoca más? (para cuestionar el modelo, no solo celebrarlo)
    err_dia = (pred_modelo - prueba["demanda_mwh"]).abs().groupby(prueba.index.date).mean()
    print("\n🔍 Días con más error del modelo (MWh promedio por hora):")
    print(err_dia.sort_values(ascending=False).head(5).round(0).to_string())

    # Qué pistas pesan más: desordenamos una columna a la vez y medimos cuánto empeora el error
    from sklearn.inspection import permutation_importance
    imp = permutation_importance(modelo, prueba[FEATURES], prueba["objetivo"],
                                 n_repeats=5, random_state=42, scoring="neg_mean_absolute_error")
    importancia = pd.Series(imp.importances_mean * 1000, index=FEATURES).sort_values(ascending=False)
    print("\n🧠 Pistas más útiles (cuánto empeora el error relativo si se 'desordena' cada una, ×1000):")
    print(importancia.head(6).round(1).to_string())

    # ------------------------------------------------------- pronóstico futuro
    final = nuevo_modelo().fit(historia[FEATURES], historia["objetivo"])
    fut = df.loc[futuro]
    pred_futuro = predecir(final, fut)
    print(f"\n🔮 Pronóstico {futuro[0]:%Y-%m-%d} → {futuro[-1]:%Y-%m-%d}: promedio diario (MWh/h)")
    resumen = pred_futuro.groupby(pred_futuro.index.date).mean().round(0)
    festivos_fut = fut.groupby(fut.index.date)["es_festivo"].max()
    for dia, valor in resumen.items():
        etiqueta = " ← festivo" if festivos_fut[dia] else ""
        print(f"   {dia:%a %d-%b}: {valor:,.0f}{etiqueta}")

    # ------------------------------------------------------------- guardar
    salida = pd.concat([
        pd.DataFrame({"demanda_mwh": pred_modelo, "modelo": "gradient_boosting", "tipo": "backtest"}),
        pd.DataFrame({"demanda_mwh": pred_base, "modelo": "linea_base", "tipo": "backtest"}),
        pd.DataFrame({"demanda_mwh": pred_futuro, "modelo": "gradient_boosting", "tipo": "futuro"}),
    ])
    salida.to_parquet(CARPETA_CLEAN / "pronostico_horario.parquet")
    (CARPETA_MODELO / "metricas.json").write_text(json.dumps(
        {"corte": str(corte), "semanas_prueba": SEMANAS_PRUEBA, "metricas": res,
         "importancia": importancia.round(1).to_dict()}, indent=2, ensure_ascii=False))
    # "Congelamos" el pronóstico futuro con su fecha de inicio como nombre. Si mañana
    # re-entrenas con datos nuevos, este archivo NO se toca: es la apuesta que hicimos hoy
    # y contra la que compararemos la realidad (fase4b_validar.py).
    version = f"{futuro[0]:%Y-%m-%d}"
    carpeta_cong = CARPETA_MODELO / "pronosticos"
    carpeta_cong.mkdir(exist_ok=True)
    archivo_cong = carpeta_cong / f"pronostico_{version}.parquet"
    if archivo_cong.exists():
        print(f"\n🧊 Ya existía el pronóstico congelado {archivo_cong.name}; no se sobrescribe.")
    else:
        pd.DataFrame({"demanda_mwh": pred_futuro}).to_parquet(archivo_cong)
        print(f"\n🧊 Pronóstico congelado: {archivo_cong}")
    print(f"💾 Guardado: data/clean/pronostico_horario.parquet y modelo/metricas.json")

    if not sin_influx:
        cargar_influx(salida)


def cargar_influx(salida):
    from dotenv import load_dotenv
    from influxdb_client import InfluxDBClient
    from influxdb_client.client.write_api import SYNCHRONOUS

    load_dotenv()
    url = f"http://localhost:{os.getenv('INFLUXDB_PORT', '8086')}"
    org = os.getenv("INFLUXDB_ORG")
    with InfluxDBClient(url=url, token=os.getenv("INFLUXDB_ADMIN_TOKEN"), org=org, timeout=60_000) as c:
        # Borramos pronósticos viejos para que al re-entrenar no se mezclen versiones
        c.delete_api().delete("1970-01-01T00:00:00Z", "2100-01-01T00:00:00Z",
                              '_measurement="pronostico_horario"', bucket=BUCKET, org=org)
        c.write_api(write_options=SYNCHRONOUS).write(
            bucket=BUCKET, record=salida.tz_convert("UTC"),
            data_frame_measurement_name="pronostico_horario",
            data_frame_tag_columns=["modelo", "tipo"])
    print(f"✔ {len(salida):,} puntos de pronóstico escritos en InfluxDB (pronostico_horario).")


if __name__ == "__main__":
    main()
