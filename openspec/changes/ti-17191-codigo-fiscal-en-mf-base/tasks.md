## 1. Campo en l10n_ve_mf_base

- [x] 1.1 `models/account_tax.py`, `views/account_tax.xml`, dependencia de `account` y traducción en `i18n/es_VE.po`
- [x] 1.2 `tests/test_account_tax.py`: el campo sale una sola vez en el formulario y solo lo define `l10n_ve_mf_base`

## 2. Quitar las otras definiciones

- [x] 2.1 `l10n_ve_pos_mf`: sin campo ni vista; se queda `_load_pos_data_fields`
- [x] 2.2 `l10n_ve_account_mf`: sin campo; se queda `_fix_price_included_summary_from_base_lines`
- [x] 2.3 Pre-migración `pre-10-keep_fiscal_code_field.py` en los dos módulos
- [x] 2.4 En 20.0, la misma pre-migración en `l10n_ve_pos_mf` (20.0.1.0.9) y `l10n_ve_account_mf` (20.0.1.0.2), para las bases que ya están en 20.0, con `tests/test_migration_fiscal_code_field.py`

## 3. Verificación

Los escenarios 3.2 y 3.3 se corrieron en copias de la base de un cliente con 9 impuestos, a los que se les puso código para la prueba, dejando instalado solo el módulo que se actualiza.

- [x] 3.1 Instalación limpia de `l10n_ve_account_mf` sin PdV: 55 pruebas de `l10n_ve_mf_base` y `l10n_ve_account_mf`, 0 fallos
- [x] 3.2 `-u l10n_ve_pos_mf` y después `-u l10n_ve_mf_base`: los códigos no cambian. Sin la pre-migración, el primer paso borra la columna
- [x] 3.3 Lo mismo con `l10n_ve_account_mf`, con el mismo resultado
- [x] 3.4 `l10n_ve_mf_base`, `l10n_ve_pos_mf` y `l10n_ve_account_mf` instalados juntos: 105 pruebas, 0 fallos, y el campo una sola vez en el formulario
- [x] 3.5 Factura en la máquina física sin PdV: la 713 (serial Z7C7046254, 23-12-2026) imprimió la línea con código 1 como (G), base 1.000,00 e IVA 160,00, y la de código 0 como exenta
