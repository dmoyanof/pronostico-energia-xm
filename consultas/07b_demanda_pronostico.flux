from(bucket: "xm_mercado")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "pronostico_horario" and r._field == "demanda_mwh")
  |> group(columns: ["modelo"])
  |> sort(columns: ["_time"])
  |> aggregateWindow(every: ${agregacion}, fn: mean, createEmpty: false)
  // Esta serie aparece cuando la Fase 4 escriba el pronóstico; antes sale vacía.
