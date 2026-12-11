from(bucket: "xm_mercado")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "mercado_horario" and r._field == "costo_bolsa_mcop")
  |> group()
  |> sort(columns: ["_time"])
  |> sum()
  // millones de COP -> miles de millones de COP
  |> map(fn: (r) => ({_value: r._value / 1000.0}))
