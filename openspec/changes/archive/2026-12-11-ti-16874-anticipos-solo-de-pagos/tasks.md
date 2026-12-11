## 1. l10n_ve_igtf — el widget de anticipos solo ofrece líneas que nacen de un pago

- [x] 1.1 `models/account_move_line.py`: `_l10n_ve_is_payment_origin`
- [x] 1.2 `models/account_move.py`: el widget exige `payment_id_advance`, o cuenta de anticipo y origen de pago
- [x] 1.3 `tests/test_advance_widget_payment_origin.py`: asiento manual y anticipo real del mismo contacto, en venta y en compra
- [x] 1.4 Versión 19.0.1.2.41 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 `test_advance_widget_payment_origin` falla sin el arreglo y pasa con él, en base limpia
- [x] 2.2 `TestUnreconcileAdvanceCross` pasa en la misma corrida
