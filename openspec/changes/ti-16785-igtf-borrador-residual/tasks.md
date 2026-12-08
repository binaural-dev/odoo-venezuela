## 1. l10n_ve_igtf — borrador en divisa no queda pagado

- [x] 1.1 `models/account_tax.py`: en borrador, totales desde `line_ids` y `bi_igtf`/`payment_state` fijos; sin leer campos almacenados
- [x] 1.2 `tests/test_draft_residual_igtf.py`: hereda `TestDraftResidualAfterLineWrite` con IGTF instalado
- [x] 1.3 Versión 19.0.1.2.26 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Suite de `l10n_ve_igtf` y `l10n_ve_igtf_note_debit` sobre la rama del #1682, base limpia: 263 pruebas, 0 fallos y 1 error (`TestIgtfAdvanceBsInvoice.test_02`, falta tasa de USD al 2026-10-31; ocurre igual en la rama del #1682 sin estos cambios)
