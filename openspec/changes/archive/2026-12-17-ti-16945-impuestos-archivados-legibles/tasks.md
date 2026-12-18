## 1. l10n_ve_accountant — los impuestos archivados se pueden leer

- [x] 1.1 `tax_support_no_archive_rule` con `perm_read = 0`; escritura y creación sin cambios
- [x] 1.2 Pruebas `tests/test_archived_tax_support_access.py` (tag `l10n_ve_accountant_16945`): abrir con `Form` e imprimir una factura con impuesto archivado, buscar el impuesto archivado, no poder editarlo ni desarchivarlo, sucursal con el impuesto de la compañía madre y compañía independiente
- [x] 1.3 `group_fiscal_config_support` sin `user_ids`: no se asigna solo a OdooBot ni al administrador; pruebas de que nadie lo tiene al instalar y de que implica `group_fiscal_config_user`
- [x] 1.4 `test_multi_currency_rounding.py`: las 5 pruebas que editan `tax_totals` como el usuario de la prueba le asignan el grupo de forma explícita (antes lo tenía por defecto)
- [x] 1.5 Versión 19.0.1.0.65 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 En base limpia, las suites de `l10n_ve_accountant` y `l10n_ve_auditlog` pasan (las 7 de `TestArchivedTaxSupportAccess` incluidas)
- [x] 2.2 Comprobado que la regla no impide archivar un impuesto activo, antes ni después del cambio (las reglas se revisan antes de escribir)
- [ ] 2.3 Reactivar a mano la regla en las bases donde se desactivó, después de actualizar
- [ ] 2.4 Llevar el mismo cambio a la rama 19.0
- [ ] 2.5 Decidir con Producto si el grupo no debe poder archivar impuestos (comportamiento nuevo, fuera de este cambio)
