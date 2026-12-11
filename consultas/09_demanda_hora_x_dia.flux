import "date"
import "timezone"
option location = timezone.location(name: "America/Bogota")
// date.weekDay() devuelve 0 = domingo ... 6 = sábado
dias = ["7 Dom", "1 Lun", "2 Mar", "3 Mié", "4 Jue", "5 Vie", "6 Sáb"]

from(bucket: "xm_mercado")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "mercado_horario" and r._field == "demanda_mwh")
  |> group()
  |> sort(columns: ["_time"])
  // Calculamos hora y día desde la fecha (en hora de Colombia) y agrupamos por ambos
  |> map(fn: (r) => ({_value: r._value, hora: date.hour(t: r._time), dia: dias[date.weekDay(t: r._time)]}))
  |> group(columns: ["hora", "dia"])
  |> mean()
  |> group()
  |> pivot(rowKey: ["hora"], columnKey: ["dia"], valueColumn: "_value")
  |> sort(columns: ["hora"])
