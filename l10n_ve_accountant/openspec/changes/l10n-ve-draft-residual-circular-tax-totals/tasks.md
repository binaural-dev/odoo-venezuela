## 1. Modelo

- [x] 1.1 `_get_tax_totals_summary` suma el `balance` de las líneas en vez de leer `amount_total_signed`

## 2. Pruebas (con `Form`, sin `binaural_third_party_invoice`)

- [x] 2.1 `write` de un botón en una petición nueva: borrador `not_paid`, residual = total (falla sin el cambio)
- [x] 2.2 Línea agregada desde el formulario: borrador `not_paid` (pasa antes y después)
- [x] 2.3 Factura creada en el formulario: `not_paid` (pasa antes y después)
- [x] 2.4 Factura creada con líneas juntas como una OV/OC: `not_paid` (pasa antes y después)
- [x] 2.5 Suite `l10n_ve_accountant`: 513/513

## 3. Versión

- [x] 3.1 `__manifest__.py` `19.0.1.0.51` → `19.0.1.0.52`
