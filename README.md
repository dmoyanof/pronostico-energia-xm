# ⚡ Pronóstico de demanda eléctrica de Colombia (datos reales XM)

Caso de estudio de punta a punta: **datos públicos → limpieza → InfluxDB → Grafana (puesto de mando)
→ modelo de pronóstico → reporte de negocio en Streamlit**.

**Pregunta de negocio:** ¿cuánta energía consumirá el país cada hora de la próxima semana y cuánto
dinero vale pronosticarla bien? Un comercializador que se equivoca liquida la diferencia a precio de bolsa.

## Resultados
- 2 años de datos horarios oficiales de XM (17.640 horas, sin huecos).
- Backtest a ciegas de 8 semanas: **MAPE 2,6 %** del modelo vs **3,4 %** de la línea base
  "misma hora de la semana pasada" (23 % menos error).
- Hallazgo: la correlación demanda–precio es de solo ≈ 0,4. El precio lo mueven la hidrología esperada
  (El Niño 2026), las ofertas de los generadores y la energía solar al mediodía.

## Arquitectura
| Fase | Archivo | Qué hace |
|---|---|---|
| 1 | `fase1_descargar_xm.py` | Descarga demanda, precio de bolsa, embalses y precio de escasez (API XM, `pydataxm`) |
| 2 | `fase2_limpiar_cargar.py` | 24 columnas → 1 fila por hora, hora de Colombia, festivos, atípicos → Parquet + InfluxDB |
| 3 | `fase3_grafana.py` | Token de solo lectura, datasource y tablero "Puesto de mando" por API |
| 4 | `fase4_pronostico.py` | Gradient Boosting sobre demanda relativa, backtest, pronóstico 7 días congelado |
| 4b | `fase4b_validar.py` | Compara pronósticos congelados con la demanda real publicada después |
| 5 | `app/streamlit_app.py` | Reporte de negocio (lee Parquet, no necesita InfluxDB) |

## Correr el reporte
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app/streamlit_app.py
```

Fuente: XM S.A. E.S.P. · Proyecto de portafolio, no constituye asesoría comercial.
