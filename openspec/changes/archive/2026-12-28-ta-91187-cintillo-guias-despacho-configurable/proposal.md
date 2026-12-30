## Why

Tarea 91187 (https://binaural.odoo.com/odoo/project.task/91187). En la barra superior de Odoo aparecía siempre un cintillo rojo: «Tienes X guías de despacho sin facturar al [fecha]…». El aviso ya no es obligatorio para los clientes: se quita para todos y se deja la opción de activarlo a quien lo quiera. Alcance: solo versión 19.

## What Changes

- Nueva opción por compañía «Mostrar cintillo de guías de despacho sin facturar» (`res.company.show_unbilled_dispatch_guide_banner`), editable en Ajustes. Viene desactivada por defecto, en instalaciones nuevas y en clientes existentes: al actualizar, el cintillo desaparece sin configurar nada.
- Con la opción desactivada, `alert_views` no consulta guías y la plantilla no renderiza el cintillo. Con la opción activada, el cintillo se muestra como antes.
- En multicompañía, `alert_views` cuenta solo las guías de las compañías activas que tienen la opción encendida; la opción de una compañía no afecta a las demás.
- La cookie `cids` se acepta con `,` y con `-` (separador de Odoo 19).
- Si la compañía activa no tiene la opción, la fecha límite del cintillo usa el tipo de contribuyente de la primera compañía habilitada.

## Impact

- **Specs afectadas**: `l10n_ve_stock_account` (alerta de guías de despacho no facturadas).
- **Código**: `models/res_company.py`, `models/res_config_settings.py`, `models/stock_picking.py` (`alert_views`), `views/alert_views.xml`, `views/res_config_setting_views.xml`, traducciones `es_VE` y pruebas en `tests/test_stock_picking.py`. Versión 19.0.2.1.7; sin migración.
- **Cambio de comportamiento**: el cintillo deja de mostrarse en todos los clientes hasta que cada compañía lo active.
- **No cambia** las guías de despacho ni su facturación.
