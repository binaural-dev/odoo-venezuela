## Why

Ordenes POS llegaban al servidor con `foreign_currency_rate = 0` y sus facturas quedaban con
tasa 0 (ticket 17067; detectado en un cliente con base Bs, el detalle esta en el ticket). Los
importes USD eran correctos.

Al recargar el navegador con una orden abierta, la linea se restauraba con
`foreign_currency_rate` igual a la tasa inversa (~0,00107), porque `export_as_JSON` de la linea
guardaba ahi `get_rate()`, que en base Bs es la inversa. `Order.get_conversion_rate()` redondea
esa tasa a los decimales de la moneda alterna (2) y devuelve 0. El 0 viajaba al servidor
(`_order_fields`), a los pagos (`foreign_rate`) y a la factura (`_prepare_invoice_vals`).

## What Changes

- `orderline_model.js`: `foreign_currency_rate` se exporta siempre en Bs/USD (la inversa viaja
  aparte en `foreign_inverse_rate`); `init_from_JSON` reubica la inversa de los borradores
  guardados con el formato antiguo.
- `order_model.js`: `get_conversion_rate()` nunca devuelve 0 y cae a la tasa del dia.
- `pos_order.py`: si el POS envia la tasa en 0, `_order_fields` la reconstruye como
  `1 / foreign_inverse_rate`, redondeada a los decimales de la moneda alterna (con aviso en el log), el pago hereda la tasa de la orden y
  `_prepare_invoice_vals` y la exportacion de la linea (reembolsos) hacen lo mismo con ordenes ya
  guardadas con tasa 0; sin ninguna tasa
  valida no fija la tasa de la factura a mano.
- Tests de la reconstruccion en servidor (`tests/test_pos_line_export_inverse_rate.py`).

## Impact

- Modulo: `l10n_ve_pos`. Sin cambios de esquema ni de vistas; `foreign_currency_rate` conserva su
  significado (Bs/USD), a diferencia de 19.0 donde se redefine como multiplicador.
- No repara las ordenes y facturas ya guardadas con tasa 0 (correccion de datos aparte).
- Depende del cambio del ticket 17066 (misma zona de `orderline_model.js` y `order_model.js`).
