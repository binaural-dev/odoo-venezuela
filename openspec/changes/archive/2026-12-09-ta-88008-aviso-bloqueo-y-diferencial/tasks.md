## 1. Aviso de bloqueo

- [x] 1.1 `_l10n_ve_locked_posting` y `_l10n_ve_lock_message` (mixin)
- [x] 1.2 Pago en borrador: aviso, diálogo `l10n_ve.payment.lock.confirm` y nota en el chatter
- [x] 1.3 Wizard de pago: fecha de publicación y aviso junto a la fecha

## 2. Diferencial antes de guardar

- [x] 2.1 `_l10n_ve_exchange_attempt` (savepoint, restaurar precommit/postcommit y colas)
- [x] 2.2 Wizard de pago de la factura y pago múltiple
- [x] 2.3 Cruce de anticipos (`revalorize_advance_wizard`, solo en Mixto; Activo y Desactivado por «Agregar»)
- [x] 2.4 «Agregar» en la factura (`l10n_ve_assign_outstanding_reviewed` + JS)
- [x] 2.5 Conciliación bancaria enterprise (`l10n_ve_set_line_reviewed` + JS)
- [x] 2.7 Marca de ensayo (`_l10n_ve_skip_external`), ejecución real cuando un módulo omitió un envío y bloqueo de los documentos antes del savepoint
- [ ] 2.6 Detalle por factura en la revisión del pago múltiple (fuera de alcance: hoy solo totales)

## 3. Pruebas (Form)

- [x] 3.1 `l10n_ve_accountant/tests/test_payment_lock_warning_88008.py` (7)
- [x] 3.2 `l10n_ve_igtf/tests/test_payment_register_review_88008.py` (26): pago de más y de menos, abierto o a cuenta de diferencia, con y sin IGTF, conciliar → desconciliar → reconciliar; bloqueos; lote; «Agregar»; conciliación bancaria
- [x] 3.3 Traducciones es_VE y versiones de manifest
- [x] 3.4 Change archivado y delta aplicado a `openspec/specs/`
- [x] 3.5 Aviso de fechas movidas (bloqueo y secuencia) en todas las revisiones, con pruebas
- [x] 3.6 Revisión del wizard de pago debajo de los campos nativos y casilla alineada con su texto (pago, «Agregar», anticipos), verificado en el navegador
- [x] 3.7 Traducciones es_VE de todos los textos nuevos frente a la base del #1733 (60 en accountant, 30 en igtf), cargadas con `--i18n-overwrite`
- [x] 3.8 Módulo que envía afuera simulado (`l10n_ve_accountant/tests/common_external.py`): pago con y sin revisión, «Agregar», conciliación bancaria, vista previa de Mixto y sin módulos que envían (6 pruebas)
