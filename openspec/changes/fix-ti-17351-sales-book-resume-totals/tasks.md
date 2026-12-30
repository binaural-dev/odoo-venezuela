## 1. Corrección

- [x] 1.1 `l10n_ve_invoice/wizard/accounting_reports.py`: `generate_book_resume` suma cada total desde el
      inicio de su sección
- [x] 1.2 `l10n_ve_invoice/__manifest__.py`: versión 19.0.1.0.41

## 2. Pruebas

- [x] 2.1 `l10n_ve_invoice/tests/test_accounting_reports.py`: total por sección, con «Total Retenciones»
      antes y después de ella, y resumen sin la marca
- [x] 2.2 Mismo archivo: `_check_resume_total_row_has_net_formulas` revisa el total propio aunque otro
      módulo agregue una sección
- [x] 2.3 Libro de compras completo, celda por celda, igual antes y después

## 3. OpenSpec

- [ ] 3.1 Archivar el change y volcarlo en `openspec/specs/l10n_ve_invoice/spec.md`
