## Why

En la factura, el widget «Anticipos» listaba cualquier línea abierta del contacto en una cuenta con `is_advance_account`, aunque no viniera de un pago. Un asiento manual en una cuenta de anticipo con el contacto de la factura aparecía en el widget, y «Agregar» no cruzaba nada ni mostraba mensaje, porque el cruce de anticipo (`js_assign_outstanding_line`) solo se arma para pagos de anticipo. Ticket 16874.

## What Changes

- `_compute_payments_widget_to_reconcile_info_advance_payment` (`l10n_ve_igtf/models/account_move.py`): una línea se ofrece si lleva `payment_id_advance`, o si está en una cuenta de anticipo **y** nace de un pago.
- Nuevo `account.move.line._l10n_ve_is_payment_origin` (`l10n_ve_igtf/models/account_move_line.py`): la línea tiene `payment_id` o `payment_id_advance`, o su asiento tiene `origin_payment_id`, `origin_payment_advanced_payment_id` o `is_advance_move`.
- Pruebas en `tests/test_advance_widget_payment_origin.py` (venta y compra).
- Versión de `l10n_ve_igtf`: 19.0.1.2.41. Sin textos nuevos ni migración.

## Impact

- **Specs afectadas**: `l10n_ve_igtf` (widget de anticipos pendientes en la factura).
- **Código**: `l10n_ve_igtf/models/account_move.py`, `l10n_ve_igtf/models/account_move_line.py`.
- **Qué ve el usuario**: un asiento manual en una cuenta de anticipo ya no aparece en «Anticipos» de la factura.
- **Lo que no cambia**: los anticipos reales de cliente y de proveedor se siguen ofreciendo y cruzando igual.
- **Fuera de alcance**: no se soportan anticipos registrados por asiento manual; deben registrarse como pago de anticipo.

## References

- Ticket: https://binaural.odoo.com/odoo/helpdesk.ticket/16874
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1756
