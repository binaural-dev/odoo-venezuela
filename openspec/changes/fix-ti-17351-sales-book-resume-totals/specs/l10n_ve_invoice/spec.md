## ADDED Requirements

### Requirement: Total de cada sección del resumen

Cuando otro módulo agrega al resumen del libro una sección con total propio, ese total DEBE (MUST) sumar solo las filas de su sección, sin repetir las de la anterior ni «Total Retenciones», sea cual sea el orden en que los módulos agreguen sus filas. El total propio del libro de ventas y el del libro de compras DEBEN (MUST) sumar desde la primera fila del resumen.

#### Scenario: Sección adicional con su total

- **WHEN** el resumen tiene dos filas propias, su total y después una sección con cabecera, dos filas y su total
- **THEN** el total propio suma solo las dos filas propias y el de la sección, solo las dos suyas

#### Scenario: «Total Retenciones» antes de la sección

- **WHEN** la fila «Total Retenciones» queda entre el total propio y la sección adicional
- **THEN** el total de la sección no la suma

#### Scenario: Resumen sin secciones adicionales

- **WHEN** se genera un libro cuyo resumen no tiene secciones adicionales
- **THEN** el total suma desde la primera fila del resumen
