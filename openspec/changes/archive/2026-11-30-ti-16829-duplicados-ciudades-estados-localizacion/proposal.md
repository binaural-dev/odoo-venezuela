## Why

(Ticket #16829.) La restricción `name_uniq` de `res.country.city` es un índice UNIQUE de PostgreSQL que Odoo solo crea al instalar o actualizar el módulo. En producción ya había ciudades repetidas (creadas a mano desde el contacto), así que el índice nunca se pudo crear: la actualización fallaba en cada build de staging con `could not create unique index "res_country_city_name_uniq"` y, sin índice, nada impedía crear más repetidas. Además el índice compara el texto exacto («Barquisimeto» y «BARQUISIMETO», «CARACAS.» y «Caracas» pasan), y `res.country.state` solo es único por código, así que se crearon estados «Lara» repetidos con otro código y ciudades repetidas colgando de ellos.

## What Changes

- `l10n_ve_location`: nueva `_check_name_normalized_unique` en `res.country.city` (`@api.constrains` sobre nombre, país y estado) que compara el nombre sin mayúsculas, acentos, puntuación ni espacios repetidos. El índice exacto se mantiene.
- `l10n_ve_location`: `res.country.state` hereda una restricción equivalente por nombre normalizado y país, que no corre durante la carga de datos (`install_mode`).
- `l10n_ve_location`: `utils.normalize_name`, regla única de normalización compartida por los modelos y la migración.
- `l10n_ve_location`: pre-migración 19.0.1.3.0 que une estados y ciudades repetidos antes de que Odoo cree el índice: conserva el registro con id externo de la localización o, si no hay, el más referenciado (menor id en empate), mueve todas las claves foráneas al conservado, alinea `res.partner.city` y borra los repetidos que quedaron sin referencias.
- Formulario de contacto: `no_quick_create` en estado y ciudad; «Crear y editar…» sigue disponible y pasa por la validación.

## Non-goals

- No se cambian los permisos de `res.country.city` (hoy `base.group_user` crea). Limitar la creación a un grupo queda como decisión de Producto.
- La migración no toca referencias sin clave foránea (por ejemplo campos `company_dependent` guardados como jsonb).
- No se unen nombres con errores de escritura («Cuidad Guayana»).
- La sincronización de `binaural_integration_o` (`sync_order.py`) crea estados y ciudades por clave exacta; puede toparse con la validación nueva y no se modifica aquí.

## Impact

- Specs afectadas: `l10n_ve_location` (requisito de ciudades modificado; requisitos nuevos de estados, migración y creación rápida).
- Código: `l10n_ve_location/models/res_country_city.py`, `models/res_country_state.py`, `utils.py`, `migrations/19.0.1.3.0/pre-migration.py`, `views/res_partner_views.xml`, `i18n/es_VE.po`. Versión del manifest 19.0.1.3.0.
