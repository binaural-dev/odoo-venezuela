## ADDED Requirements

### Requirement: El precio unitario alterno de la línea del PdV se guarda sin redondear

`setUnitPrice` guarda `foreign_price` completo; «Foreign Product Price» solo se usa para mostrarlo.

#### Scenario: Venta de muchas unidades

- **THEN** la factura suma lo que cobró el PdV
