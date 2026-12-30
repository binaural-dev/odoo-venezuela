## 1. l10n_ve_invoice_digital

- [x] 1.1 `services/tfhka_document_service.py`: IGTF y formas de pago de la factura en la nota de crédito total
- [x] 1.2 `tests/test_credit_note_igtf.py`: nota total en bolívares y en dos monedas, varios pagos, factura en bolívares, factura cobrada después de enviarla, rechazada o sin enviar, reversión con factura nueva, factura sin historial, retención conciliada, cobro sin código, factura rechazada y reenviada, factura con la respuesta perdida, tasa editada, misma cifra en otra moneda y nota parcial
- [x] 1.3 `montoFacturaAfectada` con el total enviado
- [x] 1.4 `tests/test_credit_note_payment_forms.py`: factura en bolívares con dos cobros, casilla antes y después, las dos vías de reversión y sin casilla; nota parcial y de débito
- [x] 1.5 Versión `19.0.1.4.23`

## 2. Verificación

- [x] 2.1 Suite del módulo antes y después
- [x] 2.2 Pre-commit con la configuración de GitHub
