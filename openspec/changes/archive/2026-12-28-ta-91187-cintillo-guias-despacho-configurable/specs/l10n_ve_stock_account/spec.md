## ADDED Requirements

### Requirement: Opción por compañía del cintillo de guías no facturadas

La compañía DEBE (MUST) tener la opción `show_unbilled_dispatch_guide_banner` («Mostrar cintillo de guías de despacho sin facturar»), editable en Ajustes. La opción DEBE (MUST) estar desactivada por defecto, tanto en instalaciones nuevas como en compañías existentes al actualizar el módulo. La opción de una compañía NO DEBE (MUST NOT) afectar a las demás.

#### Scenario: Compañía nueva o existente tras actualizar

- **WHEN** se crea una compañía, o se actualiza el módulo en una compañía existente
- **THEN** la opción está desactivada y no se muestra el cintillo

#### Scenario: Activar y desactivar desde Ajustes

- **WHEN** el usuario activa la opción en Ajustes y luego la desactiva
- **THEN** el cintillo vuelve a mostrarse al activarla y se oculta al desactivarla

## MODIFIED Requirements

### Requirement: Alerta de guías de despacho no facturadas

El método `alert_views` de `stock.picking` DEBE (MUST) devolver vacío, sin consultar guías, cuando ninguna de las compañías indicadas tiene activa la opción `show_unbilled_dispatch_guide_banner`; la plantilla DEBE (MUST) no renderizar el cintillo en ese caso. Cuando alguna la tiene activa, DEBE (MUST) contar las guías pendientes (`_get_domain_for_return_picking`: hechas, paso distinto de interno, razón distinta de autoconsumo, `state_guide_dispatch = to_invoice`, documento de venta distinto de factura, sin devolución total) solo de las compañías indicadas que tienen la opción activa, y anunciar la fecha límite según el `taxpayer_type` de la compañía activa o, si esta no tiene la opción activa, de la primera compañía habilitada: contribuyente `special` vence el día 15 si aún no pasó, o el último día del mes; `ordinary` y `formal` vencen el último día del mes. Las compañías DEBEN (MUST) indicarse con la cookie `cids`, que se acepta con `,` y con `-` como separador.

#### Scenario: Opción desactivada

- **WHEN** se consulta la alerta y la compañía tiene la opción desactivada (valor por defecto)
- **THEN** `alert_views` devuelve vacío y el cintillo no se muestra

#### Scenario: Opción activada

- **WHEN** la compañía activa tiene la opción activada
- **THEN** el mensaje indica la cantidad de guías no facturadas y la fecha límite, como antes

#### Scenario: Contribuyente especial antes del 15

- **WHEN** se consulta la alerta antes del día 15 en una compañía con la opción activada y `taxpayer_type = special`
- **THEN** el mensaje indica la cantidad de guías no facturadas con fecha límite el 15 del mes

#### Scenario: Contribuyente ordinario

- **WHEN** la compañía tiene la opción activada y es contribuyente ordinario
- **THEN** la fecha límite anunciada es el último día del mes

#### Scenario: Multicompañía con una sola habilitada

- **WHEN** la cookie `cids` lista dos compañías y solo una tiene la opción activada
- **THEN** el mensaje cuenta únicamente las guías de la compañía habilitada
- **AND** consultar solo la compañía sin la opción devuelve vacío

#### Scenario: Separador de la cookie

- **WHEN** `cids` llega como `1-2` (Odoo 19) o como `1,2`
- **THEN** se interpretan las mismas compañías y el mensaje es el mismo

#### Scenario: Compañía activa sin la opción

- **WHEN** la compañía activa tiene la opción desactivada y otra compañía de `cids` la tiene activada
- **THEN** la fecha límite usa el `taxpayer_type` de la compañía habilitada
