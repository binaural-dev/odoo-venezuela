## Why

Tarea 89206 (https://binaural.odoo.com/odoo/action-341/89206). Según la NIC 21 y el art. 128 de la Ley del BCV, el pago no indexado es el cobro en bolívares de una factura en moneda extranjera por los Bs de emisión: salda la deuda sin diferencial cambiario en Bs. Hasta ahora, un pago en Bs no indexado proponía los Bs a la tasa del día y dejaba diferencial, y la casilla «Pago indexado» no se podía desmarcar en un pago en Bs.

## What Changes

- Aplica solo a un pago en Bs (moneda de la compañía) de documentos en moneda extranjera con la casilla «Pago indexado» desmarcada (`_l10n_ve_fixed_invoice_rate`). `indexed_default` es solo la elección: cualquier otro pago, incluidos los pagos en divisa y su IGTF, es siempre indexado (fecha del pago), aunque la compañía esté en «No indexado». En «A convenir» la casilla solo se muestra en ese caso.
- El asistente propone el residual en Bs de los documentos, aunque cambie la fecha, y concilia con la tasa de emisión de la factura (`invoice_currency_rate` como `rate` de `_reconcile_payments`): no hay diferencial en Bs.
- El pago conserva la tasa alterna de su fecha; nada del pago se ajusta. El diferencial en moneda alterna se registra como siempre.
- Pago de más o de menos: el excedente queda abierto o se ajusta como elija el usuario. Si el ajuste va a la cuenta de diferencial («Marcar como pagado»), se respeta la tasa que fuerza Odoo y la diferencia va a diferencial.
- Varias facturas: agrupadas, un pago por los Bs de emisión de todas; separadas, cada pago por los Bs de emisión de su factura (`l10n_ve_igtf` lo arma en `_create_payment_vals_from_batch` con `_l10n_ve_fixed_invoice_rate`).
- El asiento de diferencial alterno lleva `company_id` explícito (sucursales).
- La casilla recuerda lo que eligió el usuario: al cambiar a un diario en divisa se marca (el pago es indexado) y al volver a Bs muestra de nuevo su elección (`l10n_ve_indexed_choice`), en vez del valor de la compañía.
- En `l10n_ve_exchange_difference`, «Registrar diferencial como» solo se muestra si hay diferencial en Bs: el diferencial solo alterno (como el del pago en Bs no indexado) siempre es asiento, y antes se podía marcar «Nota» y salía un asiento.
- Se quita del asistente la conversión a la fecha de la factura para pagos en divisa (`_get_conversion_date` devuelve la fecha del pago, el asistente ya no pasa `l10n_ve_conversion_date` y no reconvierte el write-off). `account.payment` sigue respetando `l10n_ve_conversion_date` para las integraciones que lo envían.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (indexación de pagos) y `l10n_ve_exchange_difference` (elegir nota o asiento).
- **Código**: wizard de `l10n_ve_accountant` (Python y vista), `account_move_line.py`; en `l10n_ve_igtf`, el monto de cada pago no agrupado y el IGTF siempre a la fecha del pago; en `l10n_ve_igtf_note_debit`, la ND de IGTF a la fecha del pago; en `l10n_ve_exchange_difference`, la vista de «Registrar diferencial como» y pruebas. Dos campos ocultos del asistente con su traducción es_VE; sin migración.
- **Cambio de comportamiento**: con la compañía en «No indexado», un pago en divisa y su IGTF pasan a la tasa de la fecha del pago.
- **Otros repos**: `binaural_payment_multi_subsidiary` (integra-addons) tiene una prueba que espera pagos en divisa no indexados.

## Fuera de alcance

- **Facturas con distinta tasa en un mismo pago:** no se permite, ni desde el formulario ni desde el botón «Pagar» de la lista. `account.move.action_force_register_payment`, por donde pasan los dos, no abre el asistente si los documentos tienen más de una `foreign_rate` («Solo puedes registrar pagos para una tasa alterna a la vez»), así que un pago agrupado siempre lleva documentos de una sola tasa y la `rate` de `_reconcile_payments` es la de todos.
- **Registro de pagos desde los apuntes contables:** no entra en este cambio. Se trabaja en tareas aparte, que se están preparando.
