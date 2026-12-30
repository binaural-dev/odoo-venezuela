## Why

Al validar un pago en el POS con un cliente que no tiene cuenta por cobrar en la compañía de la orden (por ejemplo un contacto creado al vuelo), `l10n_ve_pos_igtf` intentaba crear la línea de crédito del pago sin cuenta. PostgreSQL rechazaba el asiento con la restricción `account_move_line_check_accountable_required_fields` y la transacción quedaba abortada con un error genérico ("current transaction is aborted"). Además, la factura de la orden no se conciliaba con su pago porque Odoo busca las líneas a conciliar con la cuenta del partner.

## What Changes

- `pos.payment._get_pos_receivable_account`: resuelve la cuenta por cobrar en este orden: la del partner en la compañía de la orden, la de la línea por cobrar de la factura de la orden, la cuenta por cobrar de POS por defecto de la compañía. Si no existe ninguna, lanza un `UserError` claro.
- `pos.order._apply_invoice_payments`: usa el mismo método para ubicar las líneas a conciliar, de modo que la factura queda conciliada con su pago.
- `pos.payment._get_igtf_account`: valida la cuenta IGTF de la compañía de la orden (no la activa) y lanza un `UserError` si falta.
- Textos de error nuevos traducidos en `i18n/es_VE.po`.

## Impact

- Módulo: `l10n_ve_pos_igtf` (`pos.payment`, `pos.order`).
- Sin migración ni cambios de datos: el comportamiento cambia solo al validar pagos nuevos.
- Usuarios: el cajero ya no ve un error de transacción abortada; ve un mensaje que indica qué falta configurar.
- La spec completa de `l10n_ve_pos_igtf` queda como deuda en una tarea aparte.
