## 1. l10n_ve_accountant

- [x] 1.1 Ajuste `l10n_ve_purchase_date_follows_rate` en compañía y Ajustes; grupo `group_edit_purchase_dates`
- [x] 1.2 Onchange de `invoice_date` en compras y `invoice_date_display` de solo lectura (con `force_save`) salvo para el grupo
- [x] 1.3 `_l10n_ve_manual_note_document_date` en el asistente de reversión
- [x] 1.4 Pruebas `tests/test_purchase_date_follows_rate.py` con `Form`, sucursal y compañía independiente

## 2. l10n_ve_invoice y l10n_ve_igtf_note_debit

- [x] 2.1 Asistente de Nota de Débito con `_l10n_ve_manual_note_document_date`
- [x] 2.2 IGTF pasa `l10n_ve_note_keeps_document_date` en su ND y su reverso
- [x] 2.3 Pruebas `tests/test_purchase_note_date_follows_rate.py`

## 3. binaural_purchase

- [x] 3.1 `_check_purchase_rate_date_source` en `res.company`, con pruebas

## 4. Verificación

- [x] 4.1 Suites completas de los cuatro módulos en base limpia, cambio contra base
- [x] 4.2 Traducciones es_VE cargadas
