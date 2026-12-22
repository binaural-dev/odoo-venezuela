## Why

Ticket 17095 (ref. 17133): en 19.0, cuando el cliente paga de más en el PdV, la
factura de la máquina fiscal no muestra lo entregado ni el cambio, y el Reporte
Z registra el total exacto en el método de pago. Reproducido en posconsultoria,
Caja 1, MF Z7C7046254.

`_appendPaymentCommands`, sin pagos en divisa (códigos 01-19), agrupa por
método y cierra con `1XX` usando el de mayor monto. `1XX` es «pago directo»:
cobra lo que falta del total que calcula la máquina, así que nunca ve el
excedente. La regla viene de v17 (commit 57d4f4a1a, spec de
`module-specs/openspec/specs/l10n_ve_mf_base/spec.md` en 17.0) y se hizo para
evitar «Máximo de reintentos alcanzado» al mandar todo como `2XX` más un `101`
forzado; no buscaba ocultar el vuelto. Con la tarea 85447 los códigos 20-24
exigen IGTF y el efectivo en dólares sin IGTF pasó a un código local (19), que
va por el camino del `1XX`.

Manual de Protocolos y Comandos V8.5.0:
- p. 82, §24: con el flag 50 en 01, el `199` es obligatorio para cerrar todo
  documento fiscal (por eso hoy, tras el `1XX`, todavía entran las líneas `iXX`
  y el `199`).
- p. 83, Tabla 73: pago en divisa de 130 sobre 119,48 → «Cambio: 10.52»; el
  IGTF va sobre el total del documento.
- p. 57, Tabla 46: el quinto campo de S2 es el «Monto a Pagar»; la p. 85
  recomienda leerlo entre pagos parciales para evitar diferencias de redondeo.
- No documenta el sobrepago en moneda nacional: se confirma en máquina real.

## What Changes

- `_parseS2Data` devuelve también `amountDue` (quinto campo de S2).
- `printInvoice`: si la orden trae `has_change` y no hay pagos en divisa, lee
  S2 después del subtotal y pasa el monto a pagar a `_appendPaymentCommands`.
- `_appendPaymentCommands` (camino nacional): si los pagos agrupados superan
  ese monto, los manda todos como `2XX`, de menor a mayor, para que solo el
  último cruce el total, y no manda `1XX`. El `199` final cierra y la máquina
  imprime el cambio. Si S2 no se lee, si los pagos no lo superan (diferencia de
  redondeo que el `1XX` absorbe) o si un pago anterior al último ya lo cubre,
  se mantiene el cierre actual con `1XX`.
- `l10n_ve_pos_mf` (`get_data_invoice` y `_convertOrderForDriver`): marca
  `has_change` en las ventas con `order.change` distinto de 0 o con un pago
  negativo (vuelto de la orden cuadrada o el `is_change` del servidor).

## Impact

- `l10n_ve_mf_base` (driver) y `l10n_ve_pos_mf` (PdV). Solo JS, sin datos.
- Sin vuelto no hay lectura extra de S2: la venta normal va igual de rápida.
- Sin cambios: pagos en divisa (ya van como `2XX` con `199`), notas de crédito
  y de débito, Kiosko y facturas del backend (no marcan `has_change`).
- `binaural_pos_multicurrency_mf` conserva la marca (reescribe sobre super).
- Confirmado en máquina real (facturas 700 a 703, NC 72 y Reporte X): acepta
  el `2XX` nacional de más seguido del `199` e imprime el cambio. En S4 la
  máquina descuenta el cambio del método 01, aunque el pago de más haya
  entrado por otro código: el total por método del Z puede no coincidir con
  el del cierre de caja si el vuelto se registra en un método sin código 01.
