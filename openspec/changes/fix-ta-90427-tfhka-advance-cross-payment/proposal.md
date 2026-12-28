## Why

Con «Mostrar cuadro de pago» activo y un anticipo aplicado con «Agregar», la factura no se digitalizaba: quedaba en Error de datos con «The payment method code is not configured in the journal.» y, como la cola de su diario se detiene ante un documento en error para no saltarse la numeración, dos facturas posteriores esperaron unos 14 minutos sin emitirse (tarea 90427, hallazgo HT-07 de la validación V20; factura 00-00003049, caso DOC-14).

Al aplicar un anticipo, `l10n_ve_igtf` concilia la factura contra un asiento «CRUCE DE ANTICIPO» del diario de anticipos (`advance_payment_igtf_journal_id`), sin `account.payment`. `_prepare_payments` lo trataba como un asiento manual y tomaba la forma de pago del diario de ese asiento, que no tiene código. El cruce solo reclasifica saldo: el dinero entró antes, con el pago de anticipo (Banesco, forma 02).

## What Changes

- Para un asiento conciliado sin `account.payment` que viene de un anticipo (`origin_payment_advanced_payment_id`), la forma de pago se toma del diario del pago de anticipo original. El monto sigue siendo lo aplicado a la factura (el del widget), no el anticipo completo; la fecha y la moneda no cambian.
- Un asiento manual que no viene de un anticipo sigue usando su propio diario, como antes.
- No se asigna un código al diario de anticipos: mandaría una forma de pago que puede no ser la del banco por donde entró el dinero.
- La cola no cambia: se sigue deteniendo ante un documento en error. Con la causa corregida, la factura ya no queda en error.

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (nuevo requisito: forma de pago de un anticipo aplicado).
- Código: `l10n_ve_invoice_digital/services/tfhka_document_service.py` (`_get_payment_move_journal`).
