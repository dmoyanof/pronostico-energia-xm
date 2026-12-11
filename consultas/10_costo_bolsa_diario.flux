import "timezone"
option location = timezone.location(name: "America/Bogota")

from(bucket: "xm_mercado")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "mercado_horario" and r._field == "costo_bolsa_mcop")
  |> group()
  |> sort(columns: ["_time"])
  |> aggregateWindow(every: 1d, fn: sum, createEmpty: false)
  |> map(fn: (r) => ({_time: r._time, _value: r._value / 1000.0}))
  |> rename(columns: {_value: "Costo en bolsa"})
