## Why

Hallazgo HT-06 de la validación V20 (tarea 90605): facturas con pagos que no viajaron en `formasPago`, y TFHKA las aceptó igual.

- En Odoo 20, un pago cuyo método de pago no tiene cuenta (`payment_account_id`) no genera asiento. Queda ligado a la factura solo por `matched_payment_ids`, no baja su saldo y no aparece en el widget de pagos, del que se arma `formasPago`. Se omitía sin aviso (00-00003139: se enviaron 76 de 116).
- `_prepare_payments` capturaba cualquier excepción, la registraba en el log y devolvía `False`: la factura salía sin `formasPago` ni IGTF.

## What Changes

- `_check_payments_without_entry`: si la factura tiene pagos sin asiento cuyo dinero no llega a `formasPago`, queda en error de datos con un mensaje que nombra cada pago, su diario y su método de pago, y pide configurar la cuenta de pago.
  - Un pago sin asiento que Odoo pasó a `reconciled` porque una conciliación de la factura (por ejemplo, con un extracto) cubre su monto exacto no bloquea: ese dinero ya viaja por el asiento conciliado. Uno que quedó `reconciled` con «Validar», sin conciliar nada, sí bloquea (revisión del 2026-12-21).
- `_prepare_payments` deja de tragarse los errores: un error al armar `formasPago` deja la factura en error de datos con el motivo.
- `_get_payment_amount_for_invoice` (revisión del 2026-12-21): cada pago se informa por lo aplicado a la factura, en la moneda del pago, más su parte proporcional del IGTF, y no por su monto completo. Un pago que cubre varias facturas, o que cobra de más, cuadra; uno de una sola factura queda igual que antes.
- `_check_payment_forms_total` (decisión del 2026-12-18: con chequeo de suma): con «Mostrar cuadro de pago», la suma de `formasPago` en bolívares debe ser igual a lo pagado de la factura más el IGTF.
  - Lo pagado sale de la contabilidad en la moneda de la compañía: total menos saldo, sin los cruces con otras facturas o notas de crédito.
  - El IGTF se suma porque viaja dentro del monto del pago en divisa (`l10n_ve_igtf` lo separa a otra cuenta y no lo concilia con la factura).
  - Margen: redondeo de cada forma (monto a 2 decimales, tipo de cambio a 4) más la diferencia de cambio que registra la propia factura.
  - Bloquea, a propósito, un pago en divisa registrado a una tasa que no cuadra con lo conciliado.
- Traducción es_VE; versión 20.0.1.0.1.

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (requisito nuevo: formas de pago completas).
- Código: `l10n_ve_invoice_digital/services/tfhka_document_service.py`, `i18n/es_VE.po`, `__manifest__.py`.
- Riesgo: una factura en error de datos detiene la cola de su diario (orden estricto, #1808). Por eso los pagos legítimos (varias facturas, cobro de más, extracto) no deben bloquear; quedan en error solo los pagos sin asiento sin conciliar y las sumas que no cuadran.
- Propuesta aparte, no incluida: que `l10n_ve_accountant` exija cuenta de pago también en los métodos de los diarios de efectivo, como ya hace con los de banco (tarea 81735).
- La configuración de la cuenta de pago en el staging se hace en la tarea 90461.
