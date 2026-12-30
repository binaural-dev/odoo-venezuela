## 1. l10n_ve_invoice_digital

- [x] 1.1 `models/account_move.py`: la nota hereda la multimoneda de su factura
- [x] 1.2 `tests/test_note_multi_currency.py`: nota de crédito, nota de débito, reversión con factura nueva y factura en una sola moneda, con el cobro real
- [x] 1.3 Abrir una factura con nota, una nota o un documento digitalizado no cambia su multimoneda; la moneda de línea al marcar la casilla es la del cobro
- [x] 1.4 Versión `19.0.1.4.23`

## 2. Verificación

- [x] 2.1 Suite del módulo antes y después
- [x] 2.2 Pre-commit con la configuración de GitHub
