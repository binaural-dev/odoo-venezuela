## 1. l10n_ve_invoice_digital — forma de pago del anticipo aplicado

- [x] 1.1 `_get_payment_move_journal`: diario del pago de anticipo original para un asiento con `origin_payment_advanced_payment_id`; si no, el del asiento
- [x] 1.2 `_build_payment_info_from_move` usa ese diario
- [x] 1.3 Pruebas: widget con el cruce (forma 02 y monto aplicado), conciliación real de la factura con un cruce, y asiento manual sin anticipo (sigue con su diario)

## 2. Verificación

- [ ] 2.1 Correr las pruebas de `l10n_ve_invoice_digital` tras el upgrade del módulo
- [ ] 2.2 Staging TFHKA V20: factura con «Mostrar cuadro de pago» y un anticipo aplicado con «Agregar» se digitaliza con la forma de pago del banco del anticipo
