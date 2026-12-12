## 1. l10n_ve_accountant — cuadre del alterno por asiento

- [x] 1.1 `_get_non_invoice_foreign_value` registra el valor alterno sin redondear en el contexto `foreign_converted_lines`
- [x] 1.2 `_compute_foreign_debit_credit` abre ese contexto y llama a `_balance_foreign_rounding` al final
- [x] 1.3 `_balance_foreign_rounding`: diferencia de redondeo al apunte convertido de mayor importe absoluto, cuadrando contra las líneas de valor fijo solo si son coherentes con la tasa
- [x] 1.4 Bump de manifest 19.0.1.1.4 → 19.0.1.1.6
- [x] 1.5 Tests `tests/test_entry_foreign_rounding.py` (tag `l10n_ve_accountant_entry_foreign_rounding`): cuadre, apunte que recibe la diferencia, asiento ya cuadrado sin cambios, recálculo al editar, cuadre contra líneas con USD fijo, diferencia real de tasa respetada, ajuste manual respetado

## 2. Verificación

- [x] 2.1 Los 3 tests de cuadre básicos fallan sin el arreglo; los 7 pasan con él
- [x] 2.1b Recálculo con rollback de los 2.707 pagos descuadrados de Maxcam: cuadran 2.706 (el restante es OB001/2026/3472, otra falla)
- [x] 2.2 Suite completa de `l10n_ve_accountant` sin regresiones
- [ ] 2.3 Decisión de Producto: merge a 19.0 y versión en que se libera
- [ ] 2.4 Decidir si se recalculan los asientos históricos descuadrados (script aparte, fuera de este cambio)
