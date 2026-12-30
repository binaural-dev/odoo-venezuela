## 1. Implementación

- [x] 1.1 Lista `revalorize_alter_mode` en Binaural Settings (reemplaza el check) ; el check anterior se copia en `res.company._auto_init` (marcado → Activo, desmarcado → Desactivado), sin script de migración (caso 5).
- [x] 1.2 Reutilizar `keep_alter_value_vef` (solo cambia la etiqueta): nace según el modo solo en anticipos en Bs; pagos que no son anticipo siempre desmarcados; `create` decide el valor de pagos creados por código (casos 7-15).
- [x] 1.3 Wizard «Aplicar anticipo» solo en Mixto; Activo/Desactivado aplican directo con lo configurado en el pago (casos 16-30).
- [x] 1.4 Anticipos estáticos en Bs y diferencia alterna registrada por el diferencial existente (casos 31, 34-37). Casos 32 y 33: pendientes de definir.
- [x] 1.5 PDF de la factura con la fecha y la tasa de la «Fecha de tasa» (casos 38-40): la coletilla del Art. 25 usaba `company_currency_rate` (tasa del día, 2 decimales); ahora `foreign_rate` con 4 decimales (`l10n_ve_invoice` 19.0.1.0.34).
- [x] 1.6 Diferencial alterno de `l10n_ve_accountant`: un solo método (neto de ambas líneas), sin exclusión de facturas en moneda alterna; asiento nativo o independiente según el core cree o no el suyo.
- [x] 1.7 Traducciones es_VE y bump de versión de cada manifest tocado.
- [x] 1.8 Widget de pendientes (`_compute_payments_widget_to_reconcile_info`): pago en divisa de fecha igual o posterior sobre una factura en Bs ofrece y aplica el saldo en Bs del apunte con la tasa contable del pago (la divisa no se devalúa); anterior a la factura no cambia. Coincide con lo que fija el asistente de pago de la factura.

## 2. Pruebas

- [x] 2.1 Automatizar los casos de `casos-de-prueba.md` con `Form` (`test_revalorize_alter_config`, `test_revalorize_alter_advance_wizard`).
- [x] 2.2 `l10n_ve_igtf_note_debit`: el mismo criterio manda en su `_create_advance_payment_move`.
- [x] 2.3 `l10n_ve_accountant`: `test_alt_currency_exclusion_only_applies_to_the_native_slice`; `l10n_ve_exchange_difference` (ND/NC) sin cambios y pasando.
- [x] 2.4b `test_outstanding_widget_amount`: pago en USD posterior y del mismo día no se devalúa (4.000,00 y no 3.999,96); anterior conserva la tasa de la factura.
- [x] 2.4 Todas las suites se ejecutan en bases nuevas y limpias (las bases con datos previos alteran la fecha del diario EXCH y los códigos de diario).

## 3. Review (Roque, 16/12)

- [x] 3.1 Etiquetas y traducciones según lo que hace el código («Conservar monto alterno histórico»).
- [x] 3.2 El modo se inicializa en `_auto_init` y se quita el check viejo; pruebas `test_05_auto_init_maps_old_check` y `test_05b_auto_init_runs_only_once`.
- [x] 3.3 Al aplicar el anticipo manda el check del pago.
- [x] 3.4 Versiones a base + 1: `l10n_ve_igtf` .43, `l10n_ve_igtf_note_debit` .12, `l10n_ve_invoice` .35, `l10n_ve_accountant` .65.
- [x] 3.5 OpenSpec en la raíz y archivado; el change `ta-88006` y los changes de los módulos quedan como en la base.
