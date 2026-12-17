## MODIFIED Requirements

### Requirement: Los usuarios de soporte fiscal no pueden archivar impuestos

Una regla de registro (`tax_support_no_archive_rule`) DEBE (MUST) limitar al grupo `group_fiscal_config_support` a los impuestos activos (`active = True`) en escritura y creación, sin permiso de eliminación. La regla NO DEBE (MUST NOT) aplicar a la lectura: un impuesto archivado DEBE (MUST) poder leerse, para que los documentos que ya lo usan (facturas, libros, declaraciones, reportes) se puedan abrir e imprimir.

Con esa regla, el grupo no puede editar ni desarchivar un impuesto archivado, ni crear uno archivado. Como Odoo revisa las reglas de registro antes de escribir, la regla no impide archivar un impuesto activo. Eliminar impuestos lo impide `ir.model.access.csv`, no esta regla.

Leer impuestos archivados NO DEBE (MUST NOT) abrir los impuestos de otra compañía: la regla multicompañía del núcleo se mantiene.

#### Scenario: Abrir e imprimir una factura con un impuesto archivado

- **GIVEN** una factura publicada con un impuesto que después se archiva
- **WHEN** un usuario del grupo de soporte fiscal abre la factura y la imprime
- **THEN** ve la factura y sus líneas con el impuesto archivado, y el reporte se genera sin error de acceso

#### Scenario: Buscar un impuesto archivado

- **WHEN** un usuario del grupo de soporte fiscal busca impuestos incluyendo los archivados
- **THEN** encuentra el impuesto archivado y puede leer sus datos

#### Scenario: Editar o desarchivar un impuesto archivado

- **GIVEN** un impuesto archivado
- **WHEN** un usuario del grupo de soporte fiscal intenta editarlo o desarchivarlo
- **THEN** la regla de registro rechaza la operación con un error de acceso y el impuesto no cambia

#### Scenario: Sucursal con el impuesto de la compañía madre

- **GIVEN** una sucursal nativa que factura con un impuesto de su compañía madre, y ese impuesto se archiva
- **WHEN** un usuario del grupo de soporte fiscal de la sucursal abre la factura
- **THEN** la ve sin error de acceso

#### Scenario: Compañía independiente

- **GIVEN** un impuesto archivado de otra compañía que no es la madre del usuario
- **WHEN** un usuario del grupo de soporte fiscal de una compañía independiente intenta leerlo
- **THEN** sigue sin acceso a él
