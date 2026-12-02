## 1. Implementación

- [x] 1.1 Validar en `account.journal` (`l10n_ve_iot_mf`): con IGTF activo, `payment_method` dentro de `IGTF_FISCAL_CODES` (rechaza vacío, no numérico, dígitos Unicode no ASCII y fuera de rango)
- [x] 1.2 Validar en `pos.payment.method` (`l10n_ve_pos_mf`): con IGTF activo, `code_fiscal_printer` dentro de `IGTF_FISCAL_CODES` (rechaza vacío, no numérico, dígitos Unicode no ASCII y fuera de rango)
- [x] 1.2b Definir `IGTF_FISCAL_CODES = frozenset({"20", "21", "22", "23", "24"})` una vez en `l10n_ve_iot_mf/constants.py` y reutilizarlo desde `l10n_ve_pos_mf` (depende de `l10n_ve_iot_mf`)
- [x] 1.3 Mensajes de error en inglés con los nombres de pantalla y traducción en `i18n/es_VE.po` de cada módulo
- [x] 1.4 Bump de versión: `l10n_ve_iot_mf` 17.0.0.2.6 y `l10n_ve_pos_mf` 17.0.2.0.2
- [x] 1.5 Ajustar los tests de `l10n_ve_igtf` y `l10n_ve_invoice_digital` que crean diarios IGTF con el código por defecto "01"

## 2. Pruebas

- [x] 2.1 Tests por escenario en `l10n_ve_iot_mf/tests/test_igtf_payment_method.py` y `l10n_ve_pos_mf/tests/test_igtf_fiscal_code.py` (incluye código vacío, código borrado, escritura de varios registros y dígitos Unicode no ASCII "٢٠")
- [x] 2.1b Test sin el módulo IGTF instalado (`test_12_without_igtf_module_no_validation`, clase aparte sin `skipTest` general): se ejecuta solo si el campo IGTF no existe y comprueba que se guarda código "01" o vacío
- [ ] 2.2 Ejecutar en una instancia Odoo 17 con `l10n_ve_igtf` y `l10n_ve_pos_igtf` instalados: `-u l10n_ve_iot_mf,l10n_ve_pos_mf --test-tags l10n_ve_iot_mf,l10n_ve_pos_mf`
- [ ] 2.2b Ejecutar `test_12_without_igtf_module_no_validation` en una instancia con `l10n_ve_iot_mf` y `l10n_ve_pos_mf` pero SIN `l10n_ve_igtf` ni `l10n_ve_pos_igtf` (en una BD con IGTF ese test se omite)
- [ ] 2.3 Ejecutar en esa instancia los tests ajustados de `l10n_ve_igtf` (`--test-tags igtf_run,igtf_bypass,igtf_missing_account,igtf_payment_fields`) y `l10n_ve_invoice_digital` (`--test-tags invoice_digital`)
- [ ] 2.4 Prueba manual: diario y método de pago con IGTF activo y código "01" o vacío no se pueden guardar; con "20" a "24" sí

## 3. Cierre

- [ ] 3.1 Decisión del líder técnico sobre la dependencia opcional y los datos existentes con "01" (post-migrate informativo)
- [ ] 3.2 Al mergear, archivar el change (`openspec/changes/fix-ti-14332-igtf-fiscal-code-range` a `openspec/changes/archive/`) y fusionar los deltas en `openspec/specs/`
