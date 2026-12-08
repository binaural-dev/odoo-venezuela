## 1. l10n_ve_igtf — borrador en divisa no queda pagado

- [x] 1.1 `models/account_tax.py`: en borrador, totales desde `line_ids` y `bi_igtf`/`payment_state` fijos; sin leer campos almacenados
- [x] 1.2 `tests/test_draft_residual_igtf.py`: hereda `TestDraftResidualAfterLineWrite` con IGTF instalado
- [x] 1.3 Versión 19.0.1.2.26 en `__manifest__.py`

## 2. Verificación
- [x] 2.1 Suite de `l10n_ve_igtf`, `l10n_ve_igtf_note_debit` y `l10n_ve_accountant` sobre `maintenance-19.0` con instalación limpia: 742 pruebas; con el cambio falla 1 prueba menos que en la base (`test_line_written_by_a_button_keeps_draft_unpaid` pasa). Quedan 4 fallos de `test12_payment_from_invoice_with_igtf_journal_desconciliation` y 4 errores de `test_36g`–`test_36j` de `test_coverage_gaps`, idénticos en la base sin el cambio
