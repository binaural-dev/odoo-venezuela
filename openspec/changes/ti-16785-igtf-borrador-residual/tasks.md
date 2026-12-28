## 1. l10n_ve_igtf — borrador en divisa no queda pagado

- [x] 1.1 `models/account_tax.py`: en borrador, totales desde `line_ids` y `bi_igtf`/`payment_state` fijos; sin leer campos almacenados
- [x] 1.2 `tests/test_draft_residual_igtf.py`: hereda `TestDraftResidualAfterLineWrite` con IGTF instalado
- [x] 1.3 Versión 19.0.1.2.27 en `__manifest__.py`
- [x] 1.4 `l10n_ve_igtf` y `l10n_ve_igtf_note_debit`: `_igtf_base_is_computable` decide la base de `bi_igtf` sin depender del orden de recálculo de `payment_state` (que además entra en el `@api.depends` de `compute_bi_igtf`) (arregla `test12` de desconciliación); `l10n_ve_accountant`: pruebas de analítica `test_36g`–`j` con impuesto

## 2. Verificación
- [x] 2.1 Suite de `l10n_ve_igtf`, `l10n_ve_igtf_note_debit` y `l10n_ve_accountant` sobre `maintenance-19.0`, instalación limpia: 745 pruebas, 0 fallos y 0 errores
