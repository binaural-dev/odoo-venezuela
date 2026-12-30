## ADDED Requirements

### Requirement: Notas de diferencial en la vista previa

En modo de vista previa la nota de diferencial DEBE (MUST) contarse en el resumen sin quedar creada.

#### Scenario: Vista previa con notas de diferencial activas

- **WHEN** la compañía genera notas de diferencial y se pide la vista previa de un cruce
- **THEN** el resumen muestra la nota como documento y no queda ninguna nota creada
