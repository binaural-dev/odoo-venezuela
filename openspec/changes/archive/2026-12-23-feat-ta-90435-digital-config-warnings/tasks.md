## 1. Avisos de configuración y token

- [x] 1.1 Campo `digital_invoice_warning` y sus tres avisos (`l10n_ve_invoice/models/account_journal.py`)
- [x] 1.2 Recuadro en el formulario del diario (`l10n_ve_invoice/views/account_journal_views.xml`)
- [x] 1.3 Diarios de TFHKA (`l10n_ve_invoice_digital/models/account_journal.py`)
- [x] 1.4 Respuesta del token que no es JSON (`l10n_ve_invoice_digital/models/res_company.py`)
- [x] 1.5 Traducciones es_VE y pruebas (`l10n_ve_invoice/tests/test_journal_digital_warning.py`, `l10n_ve_invoice_digital/tests/test_journal_provider.py`, `test_tfhka_api_log.py`)

## 2. Mensajes que dicen el dato que falta

- [x] 2.1 Rechazo sin detalle (`l10n_ve_invoice_digital/services/tfhka_client.py`)
- [x] 2.2 Número esperado en el rechazo por duplicado (`l10n_ve_invoice_digital/services/tfhka_document_service.py`)
- [x] 2.3 Número que seguía en el salto de numeración (`l10n_ve_invoice_digital/models/account_move.py`)
- [x] 2.4 Nombre repetido (`l10n_ve_accountant/models/account_move.py`)
- [x] 2.5 Traducciones es_VE y pruebas (`l10n_ve_accountant/tests/test_account_move_core.py`, `l10n_ve_invoice_digital/tests/test_account_move.py`, `test_tfhka_api_log.py`)

## 3. Estado visible en la lista

- [x] 3.1 Celda vacía en diarios que no son de TFHKA y filtro «TFHKA: Digitalizado» (`l10n_ve_invoice_digital/views/account_move_view.xml`)
- [x] 3.2 Traducciones es_VE y prueba (`l10n_ve_invoice_digital/tests/test_journal_provider.py`)
