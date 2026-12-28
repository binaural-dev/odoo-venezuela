## 1. l10n_ve_accountant — cuadre en la moneda alterna de los asientos que no son factura

- [x] 1.1 `_get_non_invoice_foreign_value` registra el valor exacto en el contexto `foreign_rate_converted_lines`; sin moneda alterna, el `_convert` de antes
- [x] 1.2 `_compute_foreign_debit_credit` abre ese contexto y llama a `_balance_foreign_rounding`; dependencias `move_id.line_ids.*`
- [x] 1.3 `_balance_foreign_rounding`: reparto del resto de a una unidad por mayor resto
- [x] 1.4 `_can_absorb_foreign_rounding`: excluye banco, caja, CxC, CxP, anticipos y las cuentas del diario y del pago, no la marca `reconcile`
- [x] 1.5 Pruebas `tests/test_entry_foreign_balance.py` (tag `l10n_ve_accountant_entry_foreign_balance`)
- [x] 1.6 Versión 19.0.1.0.64 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Las pruebas del arreglo fallan en `maintenance-19.0` y pasan con el cambio; las 3 de cuentas conciliables fallan con la regla por `reconcile`
- [x] 2.2 Barrido de 216 pagos con cuentas conciliables: antes 22 descuadrados en la moneda alterna, ahora 0
- [x] 2.3 Validación en staging (Andreina Tortolero, 15/12/2026): pago con diferencia y asiento manual
- [ ] 2.4 Decidir si se corrigen los asientos históricos descuadrados (script aparte, fuera de este cambio)
