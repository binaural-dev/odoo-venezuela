## Why

Hallazgo HT-06 de la validación V20 (tarea 90605): facturas con pagos que no viajaron en `formasPago`, y TFHKA las aceptó igual.

- En Odoo 20, un pago cuyo método de pago no tiene cuenta (`payment_account_id`) no genera asiento. Queda ligado a la factura solo por `matched_payment_ids`, no baja su saldo y no aparece en el widget de pagos, del que se arma `formasPago`. Se omitía sin aviso (00-00003139: se enviaron 76 de 116).
- `_prepare_payments` capturaba cualquier excepción, la registraba en el log y devolvía `False`: la factura salía sin `formasPago` ni IGTF.

## What Changes

- `_check_payments_without_entry`: si la factura tiene pagos sin asiento (no borrador, cancelado ni rechazado), queda en error de datos con un mensaje que nombra cada pago, su diario y su método de pago, y pide configurar la cuenta de pago.
- `_prepare_payments` deja de tragarse los errores: un error al armar `formasPago` deja la factura en error de datos con el motivo.
- `_check_payment_forms_total` (decisión del 2026-12-18: con chequeo de suma): con «Mostrar cuadro de pago», la suma de `formasPago` en bolívares debe ser igual a lo pagado de la factura más el IGTF.
  - Lo pagado sale de la contabilidad en la moneda de la compañía: total menos saldo, sin los cruces con otras facturas o notas de crédito.
  - El IGTF se suma porque viaja dentro del monto del pago en divisa (`l10n_ve_igtf` lo separa a otra cuenta y no lo concilia con la factura).
  - Margen: redondeo de cada forma (monto a 2 decimales, tipo de cambio a 4) más la diferencia de cambio que registra la propia factura.
  - Bloquea, a propósito, un pago aplicado solo en parte (se informa por su monto completo) y un pago en divisa registrado a otra tasa.
- Traducción es_VE; versión 20.0.1.0.1.

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (requisito nuevo: formas de pago completas).
- Código: `l10n_ve_invoice_digital/services/tfhka_document_service.py`, `i18n/es_VE.po`, `__manifest__.py`.
- Riesgo: facturas con un pago aplicado en parte, o en divisa a otra tasa, que hoy salen, quedarán en error de datos hasta revisarlas.
- La configuración de la cuenta de pago en el staging se hace en la tarea 90461.
