from(bucket: "xm_mercado")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "mercado_horario"
                       and (r._field == "precio_cop_kwh" or r._field == "precio_escasez_cop_kwh"))
  |> group()
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> sort(columns: ["_time"])
  |> last(column: "precio_cop_kwh")
  // ¿Qué tan cerca está el precio de bolsa de la "línea roja" regulatoria?
  |> map(fn: (r) => ({_time: r._time, _value: 100.0 * r.precio_cop_kwh / r.precio_escasez_cop_kwh}))
