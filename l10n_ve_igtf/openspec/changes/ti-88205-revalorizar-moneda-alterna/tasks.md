## 1. Implementación

- [ ] 1.1 Campo selection «Ajuste de Conversión de moneda alterna» en Binaural Settings (reemplaza el check) + migración/regla del valor inicial (caso 5).
- [ ] 1.2 Renombrar `keep_alter_value_vef` y su visibilidad/solo lectura según la configuración (casos 7-15).
- [ ] 1.3 Wizard al aplicar anticipo en Bs desde el widget (casos 16-30).
- [ ] 1.4 Anticipos estáticos en Bs y registro de la diferencia en $ (casos 31-37).
- [x] 1.5 PDF de la factura con la fecha y la tasa de la «Fecha de tasa» (casos 38-40): la coletilla del Art. 25 usaba `company_currency_rate` (tasa del día, 2 decimales); ahora usa `foreign_rate` con 4 decimales (`l10n_ve_invoice` 19.0.1.0.34; pruebas test_38..40).
- [ ] 1.6 Traducciones es_VE y bump de versión del manifest.

## 2. Pruebas

- [ ] 2.1 Automatizar los 40 casos de `casos-de-prueba.md` (usar `Form`; ver `specs/revalorizar-moneda-alterna/spec.md`).
