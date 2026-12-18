## Why

Tarea 89206 (https://binaural.odoo.com/odoo/action-341/89206). Según la NIC 21 y el art. 128 de la Ley del BCV, el pago no indexado es el cobro en bolívares de una factura en moneda extranjera por los Bs de emisión: salda la deuda sin diferencial cambiario en Bs. Hasta ahora, un pago en Bs no indexado proponía los Bs a la tasa del día y dejaba diferencial, y la casilla «Pago indexado» no se podía desmarcar en un pago en Bs.

## What Changes

- Aplica solo a un pago en Bs (moneda de la compañía) de documentos en moneda extranjera con la casilla «Pago indexado» desmarcada (`_l10n_ve_fixed_invoice_rate`). La casilla ahora también se puede editar en pagos en Bs (modo «A convenir»).
- El asistente propone el residual en Bs de los documentos, aunque cambie la fecha, y concilia con la proporción divisa/Bs de los documentos (`rate` de `_reconcile_payments`): no hay diferencial en Bs.
- El pago conserva la tasa alterna de su fecha; nada del pago se ajusta. El diferencial en moneda alterna se registra como siempre.
- Pago de más o de menos: el excedente queda abierto o se ajusta como elija el usuario. Si el ajuste va a la cuenta de diferencial («Marcar como pagado»), se respeta la tasa que fuerza Odoo y la diferencia va a diferencial.
- Varias facturas: agrupadas, un pago por los Bs de emisión de todas; separadas, cada pago por los Bs de emisión de su factura (`_l10n_ve_residual_in_wizard_currency`, que usa `l10n_ve_igtf` al armar cada pago no agrupado).
- El asiento de diferencial alterno lleva `company_id` explícito (sucursales).

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (indexación de pagos).
- **Código**: wizard de `l10n_ve_accountant` (Python y vista), `account_move_line.py`; en `l10n_ve_igtf`, solo el monto de cada pago no agrupado; en `l10n_ve_exchange_difference`, solo la prueba que exigía la casilla bloqueada. Sin textos nuevos ni migración.
- **Fuera del alcance, sin cambios**: pagos en moneda extranjera, pagos indexados, cálculo del IGTF y nota de débito de IGTF.
