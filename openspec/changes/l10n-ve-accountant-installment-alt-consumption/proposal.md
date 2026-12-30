# El pago consume en moneda alterna lo que corresponde a cada cuota

## Por qué
Cada cuota lleva su monto alterno redondeado (200 VEF a 949,2226 = 0,21 → 0,11 y 0,10), mientras
el pago se consumía a prorrata (0,10 y 0,11). Cada conciliación parcial generaba un asiento de
diferencial de ±0,01 que se anulaba con el otro (ticket 17306).

## Qué cambia
- La línea que sigue abierta consume el monto alterno de la cuota que se cierra, a la misma tasa y
  con diferencia de redondeo.
- Cada conciliación parcial guarda lo consumido por cada lado.

No cambia las conciliaciones existentes. El estado «Parcial» descrito en el ticket no se reprodujo.
