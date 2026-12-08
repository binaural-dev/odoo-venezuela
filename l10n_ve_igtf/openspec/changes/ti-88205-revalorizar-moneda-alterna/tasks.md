## 1. Implementación

- [x] 1.1 Campo selection «Ajuste de Conversión de moneda alterna» en Binaural Settings (reemplaza el check) + migración/regla del valor inicial (caso 5).
- [x] 1.2 Renombrar `keep_alter_value_vef` y su visibilidad/solo lectura según la configuración (casos 7-15).
- [x] 1.3 Wizard al aplicar anticipo en Bs desde el widget (casos 16-30).
- [x] 1.4 Anticipos estáticos en Bs y registro de la diferencia en $ (casos 31, 34-37). Casos 32 y 33: reglas «pendientes de definir» en la tarea; la diferencia hoy la registra el diferencial alterno existente.
- [x] 1.5 PDF de la factura con la fecha y la tasa de la «Fecha de tasa» (casos 38-40): la coletilla del Art. 25 usaba `company_currency_rate` (tasa del día, 2 decimales); ahora usa `foreign_rate` con 4 decimales (`l10n_ve_invoice` 19.0.1.0.34; pruebas test_38..40).
- [x] 1.6 Traducciones es_VE y bump de versión del manifest.

## 2. Pruebas

- [x] 2.1 Automatizar los casos (todos salvo 32 y 33, pendientes de definición) de `casos-de-prueba.md` (usar `Form`; ver `specs/revalorizar-moneda-alterna/spec.md`).
- [x] 2.2 Modo `debit_note` de `l10n_ve_igtf_note_debit`: la opción del wizard también manda en su `_create_advance_payment_move` (pruebas test_igtf_note_debit_revalorize_alter).
- [x] 2.3 Pagos que no son anticipo conservan su valor por defecto previo (revalorizado salvo Desactivado), también en Mixto (test_13a).
