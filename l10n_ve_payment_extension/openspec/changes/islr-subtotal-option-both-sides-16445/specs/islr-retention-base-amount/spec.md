## MODIFIED Requirements

### Requirement: Base propuesta con un único servicio con concepto ISLR
El sistema SHALL proponer el subtotal completo de la factura cuando
`islr_prioritize_product_subtotal_base` está desactivada, y el subtotal del
servicio cuando está activada, en facturas de cliente y de proveedor.

#### Scenario: Factura de cliente con la opción activa
- **GIVEN** una factura de cliente con un servicio con concepto ISLR y mercancía
- **AND** la compañía de la factura tiene la opción activa
- **WHEN** se genera la retención ISLR
- **THEN** la base propuesta es el subtotal del servicio

#### Scenario: Edición manual
- **WHEN** el usuario cambia la base al otro criterio
- **THEN** la retención se puede aprobar

## ADDED Requirements

### Requirement: La retención se crea solo al publicar el documento
El sistema SHALL NOT crear retenciones mientras el documento siga en borrador
por el asistente de confirmación.

#### Scenario: Cancelar el asistente
- **GIVEN** un documento de cliente marcado para generar retención
- **WHEN** el usuario pulsa Confirmar y cancela el asistente
- **THEN** el documento sigue en borrador y no existe ninguna retención

### Requirement: El botón de la factura conserva las líneas propuestas
#### Scenario: Retención abierta desde la factura
- **WHEN** el usuario pulsa el botón de retención ISLR de una factura publicada
- **THEN** la retención se abre con las líneas de esa factura
