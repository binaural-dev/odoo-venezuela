## 1. Imprenta del diario

- [x] 1.1 Campo `digital_invoice_provider` extensible con valor por defecto (`l10n_ve_invoice/models/account_journal.py`, versión 20.0.1.0.2)
- [x] 1.2 Opción `tfhka`, `_is_tfhka_journal()` y restricción (`l10n_ve_invoice_digital/models/account_journal.py`) y campo en la vista del diario

## 2. TFHKA solo procesa sus diarios

- [x] 2.1 Elegibilidad, «no aplica», fecha, botones, generación manual y lotes usan el helper y la compañía de la factura (`account_move.py`, `tfhka_batch_service.py`)
- [x] 2.2 El asistente de alerta usa la compañía de la factura (`wizard/move_action_post_alert_views.py`)
- [x] 2.3 El cron y la migración retiran de la cola las facturas de otra imprenta que ya estaban en ella (`account_move.py`, `migrations/20.0.1.0.5`)
- [x] 2.4 Un pago en divisa no marca como multimoneda la factura de otra imprenta (`account_move.py`); antes Unidigital rechazaba ese pago

## 3. Etiquetas, migración y pruebas

- [x] 3.1 Etiquetas «TFHKA» y traducciones es_VE (ambos módulos)
- [x] 3.2 Migración `migrations/20.0.1.0.5/post-migrate.py`
- [x] 3.3 Pruebas `tests/test_journal_provider.py`

## 4. Verificación

- [ ] 4.1 Staging de anderson-v20: no quedan facturas de Unidigital en la cola de TFHKA ni diarios digitales sin imprenta, y cada factura nueva sale por la imprenta de su diario
