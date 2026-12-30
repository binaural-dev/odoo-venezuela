## 1. l10n_ve_stock_account — cintillo configurable

- [x] 1.1 `models/res_company.py`: campo `show_unbilled_dispatch_guide_banner` (Boolean, por defecto falso)
- [x] 1.2 `models/res_config_settings.py` y `views/res_config_setting_views.xml`: opción en Ajustes, en la sección de guías de despacho
- [x] 1.3 `models/stock_picking.py`: `alert_views` filtra por compañías activas con la opción encendida, devuelve vacío si no hay ninguna, acepta `,` y `-` en `cids` y toma el `taxpayer_type` de la compañía activa o, si no está habilitada, de la primera habilitada
- [x] 1.4 `views/alert_views.xml`: el `t-if` pasa al contenedor exterior para no renderizar nada con la opción apagada
- [x] 1.5 `tests/test_stock_picking.py`: `test_alert_views` (opción activada), `test_alert_views_disabled_by_default`, `test_alert_views_toggle_and_empty_cids` y `test_alert_views_multi_company_isolation` (aislamiento, `,` y `-`, fecha del contribuyente especial)
- [x] 1.6 Traducciones `i18n/es_VE.po` y versión 19.0.2.1.7
- [x] 1.7 Spec de cambios archivada y spec del módulo actualizada
