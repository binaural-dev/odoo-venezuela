## 1. Campo en l10n_ve_mf_base

- [x] 1.1 `models/account_tax.py`, `views/account_tax.xml`, dependencia de `account` y traducción en `i18n/es_VE.po`
- [x] 1.2 `tests/test_account_tax.py`: el campo sale una sola vez en el formulario y solo lo define `l10n_ve_mf_base`

## 2. Quitar las otras definiciones

- [x] 2.1 `l10n_ve_pos_mf`: sin campo ni vista; se queda `_load_pos_data_fields`
- [x] 2.2 `l10n_ve_account_mf`: sin campo; se queda `_fix_price_included_summary_from_base_lines`
- [x] 2.3 `l10n_ve_iot_mf`: sin campo ni vista; depende de `l10n_ve_mf_base`
- [x] 2.4 Pre-migración `pre-10-keep_fiscal_code_field.py` en los tres módulos

## 3. Verificación

Los escenarios 3.2 a 3.4 se corrieron en copias de la base de un cliente con 9 impuestos, a los que se les puso código para la prueba, dejando instalado solo el módulo que se actualiza.

- [x] 3.1 Instalación limpia de `l10n_ve_account_mf` sin PdV: 55 pruebas de `l10n_ve_mf_base` y `l10n_ve_account_mf`, 0 fallos
- [x] 3.2 `-u l10n_ve_pos_mf` y después `-u l10n_ve_mf_base`: los códigos no cambian. Sin la pre-migración, el primer paso borra la columna
- [x] 3.3 Lo mismo con `l10n_ve_account_mf`, con el mismo resultado
- [x] 3.4 `-u l10n_ve_iot_mf` sin `l10n_ve_mf_base` instalado: lo instala y los códigos no cambian
- [x] 3.5 Los cuatro módulos instalados juntos: el campo sale una sola vez en el formulario
- [ ] 3.6 Factura con el código en 1 impresa en la máquina física con IVA general, sin PdV instalado
