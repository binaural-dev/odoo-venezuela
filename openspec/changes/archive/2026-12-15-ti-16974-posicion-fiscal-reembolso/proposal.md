## Why

Al reembolsar desde el PdV una venta con posición fiscal Fiscal, en una caja con Operativo por defecto, el reembolso y su nota de crédito quedaban con posición Operativo y el cajero tenía que cambiarla a mano. El core de Odoo 19 (`TicketScreen.onDoRefund`) copia la posición de la venta en la orden destino y después le asigna el cliente; si la orden destino no tenía cliente, `setPartner` vuelve a calcular la posición con la del cliente o con la de la caja por defecto. Ticket 16974.

## What Changes

- `PosOrder.updatePricelistAndFiscalPosition` (`l10n_ve_pos`): en un reembolso (`isRefund`) restaura la posición fiscal que la orden ya tenía, que es la de la venta original. Si la venta no tenía posición, el reembolso tampoco.
- La protección va en el modelo y no en la pantalla de órdenes porque otros módulos también asignan el cliente. El «Cambio» de Sitef lo hace durante el pago, con el dinero ya enviado, y cambiaba la posición y el total del reembolso.
- Pruebas Hoot `ticket_screen_refund_fiscal_position.test.js` (6 casos) sobre el PdV real: pantalla montada, `onDoRefund`, `setPartner` y modelos del core. `pos_env_utils.js` adapta los datos de prueba del core para que el PdV arranque con la localización instalada.
- Versión de `l10n_ve_pos`: 19.0.1.32.5. Sin textos nuevos ni migración.

## Impact

- **Specs afectadas**: `l10n_ve_pos` (reembolsos).
- **Código**: `l10n_ve_pos/static/src/overrides/models/pos_order.js`.
- **Qué ve el usuario**: el reembolso y su nota de crédito salen con la posición fiscal de la venta, sin que el cajero la cambie. Aplica a cualquier caja, no solo a las mixtas.
- **Lo que no cambia**: la posición fiscal de las ventas, que se sigue calculando al elegir el cliente; la lista de precios; el diario y `is_operative`, que los define `binaural_operative_pos`.
- **Fuera de alcance**: no se refuerza en el servidor. La nota de crédito calcula sus impuestos con la posición de la orden; cambiarla después de que la caja calculó los montos la descuadraría con lo pagado.
- **Límite**: cambiar el preset de un reembolso ya creado sí recalcula la posición (`setPreset` del core).

## References

- Ticket: https://binaural.odoo.com/odoo/all-tickets/16974
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1770
