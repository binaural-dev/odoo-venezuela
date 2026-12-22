## Why

La regla `tax_support_no_archive_rule` limita al grupo `group_fiscal_config_support` a los impuestos con `active = True`, y hasta ahora lo hacía también en lectura. Un usuario del grupo no puede abrir, imprimir ni reportar una factura u otro documento que use un impuesto archivado: al leer sus líneas, Odoo da error de acceso. Archivar un impuesto es lo normal cuando cambia su tasa y se reemplaza por otro, así que los documentos de períodos anteriores quedan fuera del alcance de esos usuarios, incluido el administrador, que trae el grupo por defecto. (Ticket #16945.)

## What Changes

- `l10n_ve_accountant`: la regla `tax_support_no_archive_rule` deja de aplicar a la lectura (`perm_read = 0`). Mantiene escritura y creación con el mismo dominio y sin eliminación.
- Lo que la regla protegía sigue igual: el grupo no puede editar ni desarchivar un impuesto archivado, ni crear uno archivado.
- Decisión de Producto: `group_fiscal_config_support` ya no se asigna solo a OdooBot ni al administrador (se quita `user_ids`). El grupo venía de la homologación, que pedía que estos usuarios se autolimitaran, y hoy ese permiso no se necesita: quien lo requiera lo recibe a mano. No cambia el comportamiento del grupo ni de la regla, y las bases instaladas conservan las asignaciones que tienen.
- Versión de `l10n_ve_accountant`: 19.0.1.0.65. Sin textos nuevos ni migración.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (requisito «Los usuarios de soporte fiscal no pueden archivar impuestos», que pasa a describir lo que la regla hace; requisito nuevo «El grupo de soporte fiscal no se asigna solo»).
- **Código**: `l10n_ve_accountant/security/ir_rule.xml`, `l10n_ve_accountant/security/res_groups.xml`.
- **No cambia** el acceso multicompañía: leer impuestos archivados no abre los de otra compañía; una sucursal sigue leyendo los de su compañía madre.
- **Aclaración sobre el alcance de la regla**: Odoo revisa las reglas de registro antes de escribir, no después. Un impuesto activo cumple el dominio, así que la regla nunca impidió archivarlo, ni antes ni después de este cambio. La tarea de origen de la regla (46565) pedía «no permitir archivar o suprimir»: suprimir lo impide `ir.model.access.csv`; archivar no lo impide nada. Bloquearlo sería un comportamiento nuevo, que se decide aparte con Producto y no entra en este cambio.
- **Al actualizar**: el XML no trae `active`, así que una base donde la regla se desactivó a mano la conserva desactivada. Hay que reactivarla a mano después de actualizar.

## References

- Ticket: https://binaural.odoo.com/odoo/helpdesk/92/tickets/16945
- Tarea de origen de la regla: https://binaural.odoo.com/odoo/project.task/46565
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1788
