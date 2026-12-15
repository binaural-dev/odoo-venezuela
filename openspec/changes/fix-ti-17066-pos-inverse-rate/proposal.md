## Why

En el POS con moneda base Bs, al recargar un borrador de orden (compartido entre cajas o
restaurado desde el navegador) y editar el precio o la cantidad de una linea, `foreign_price`
quedaba multiplicado por la tasa Bs/USD en vez de por la tasa inversa (ticket 17066; la
investigacion nacio en el ticket 15121). Ejemplo: 35,34 pasaba a 28.305.057,49 y ese valor se
copiaba a la factura.

La causa es que `Orderline.get_rate()` comparaba `foreign_currency_rate` (Bs/USD) contra
`order.init_conversion_rate` (tasa inversa en base Bs), las tomaba por distintas y devolvia la
tasa Bs/USD como multiplicador. Ademas `export_as_JSON` no guardaba la tasa inversa de la linea,
por lo que al recargar el navegador se perdia.

## What Changes

- `pos.order.line._export_for_ui` envia tambien `foreign_inverse_rate` (la de la orden), sin
  cambiar el significado de `foreign_currency_rate` (`l10n_ve_pos/models/pos_order.py`).
- La linea del POS guarda `foreign_inverse_rate` en `init_from_JSON` y `export_as_JSON`, y
  `get_rate()` la usa en lugar de `foreign_currency_rate` (`orderline_model.js`); tambien en
  reembolsos (`order_model.js`, `ticket_screen.js`).
- Tests de regresion sobre la exportacion de la linea (`tests/test_pos_line_export_inverse_rate.py`).

## Impact

- Modulo: `l10n_ve_pos`. Sin cambios de esquema ni de vistas.
- No repara las lineas ya infladas (requieren una correccion de datos aparte) ni la tasa 0 al
  recargar (ticket 17067).
- Los borradores guardados en el navegador antes del despliegue no traen `foreign_inverse_rate`
  y usan la tasa del dia hasta que se sincronicen: conviene cerrarlos o sincronizarlos antes de
  actualizar.
