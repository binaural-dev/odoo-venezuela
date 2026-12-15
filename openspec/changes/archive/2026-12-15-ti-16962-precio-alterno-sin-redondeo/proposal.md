## Why

El precio alterno de las líneas (`foreign_price`) se redondeaba a la precisión «Foreign Product Price» al guardarlo, y el subtotal alterno es ese precio por la cantidad, así que el error del redondeo se multiplicaba por la cantidad. En la factura del ticket (1.000 unidades a 9.520,00 Bs, tasa 849,564, precisión en 2) el precio quedaba en 11,21 en vez de 11,2057… y el total alterno salía 13.003,60 en vez de 12.998,67; con 100.000 unidades la diferencia llegaba a 204,04 USD. La precisión correcta dependía de la cantidad y de los decimales del USD (USD con 2 decimales necesitaba al menos 8), y las tareas 16356 y `account_data.xml` la pisan.

El precio nativo de Odoo 19 (`price_unit`) no tiene este problema: guarda todos los decimales y la precisión solo controla lo que se muestra.

Además, al probar aparecieron dos diferencias de una unidad en el último decimal que tienen corrección: en una factura en la moneda alterna el IVA alterno se recalculaba aparte y no coincidía con su `amount_currency`, y con IVA incluido la orden de venta o compra calculaba la base con la regla del núcleo y no con la de la factura.

## What Changes

- `foreign_price` de `account.move.line` y `sale.order.line` pasa de `digits` a `min_display_digits` y se guarda sin redondear (`res.currency._l10n_ve_foreign_price`, compartido con `purchase.order.line` de integra-addons).
- `pos.order.line.setUnitPrice` (JS) guarda el precio alterno completo; solo `get_foreign_unit_price` lo redondea para mostrarlo.
- El subtotal alterno de factura, venta, compra y `l10n_ve_invoice` (descuento fijo) sale de un solo helper, `account.tax._l10n_ve_foreign_amounts`.
- En una factura en la moneda alterna, las líneas de impuesto y de término de pago toman su `amount_currency` como monto alterno (`_is_in_foreign_currency`).
- La regla del IVA incluido (base = total / (1 + tasa), impuesto = total − base) queda en `account.tax` (`_l10n_ve_is_simple_price_included`, `_l10n_ve_price_included_split`, `_l10n_ve_distribute_price_included_tax`) y la usan la factura y las líneas de orden de venta y compra (`_round_base_lines_tax_details`).
- Sin campos nuevos ni cambios de vistas o datos.

## Impact

- **Specs afectadas**: `l10n_ve_accountant`, `l10n_ve_sale`, `l10n_ve_pos`; `binaural_purchase` en integra-addons.
- **Código**: `l10n_ve_accountant` (`account_move_line.py`, `account_move.py`, `account_tax.py`, `res_currency.py`), `l10n_ve_invoice`, `l10n_ve_sale`, `l10n_ve_pos` (JS).
- **Qué ve el usuario**: el precio alterno se muestra con más decimales cuando los tiene (hasta 6, como el precio nativo) y los montos alternos ya no dependen de la precisión.
- **Lo que no cambia**: las facturas publicadas; el centavo de redondeo inherente (base, IVA y total redondeados por separado), que queda en el IVA alterno.
- **Supera** al change abierto `factura-pdv-precio-foraneo-plena-precision` (ticket 15106), que redondeaba el precio del PdV a la precisión de catálogo.
- **Pendiente** (otros módulos): ver la nota del ticket.

## References

- Ticket: https://www.binauraldev.com/odoo/helpdesk/89/tickets/16962
