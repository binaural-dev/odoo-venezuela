## ADDED Requirements

### Requirement: El diario de la factura se muestra siempre

El campo Diario de la factura DEBE (MUST) mostrarse siempre (`show_journal` verdadero), aunque la compañía tenga un solo diario adecuado para el tipo de documento, porque define la serie, el libro fiscal y la numeración.

#### Scenario: Factura nueva con un solo diario

- **GIVEN** una compañía con un solo diario de ventas
- **WHEN** se abre el formulario de una factura de cliente nueva
- **THEN** el diario se muestra y se puede asignar

#### Scenario: Factura guardada con un solo diario

- **GIVEN** una compañía con un solo diario de compras
- **WHEN** se guarda una factura de proveedor
- **THEN** la factura guardada sigue mostrando el diario
