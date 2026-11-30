## ADDED Requirements

### Requirement: Apertura concurrente de la caja

`_action_to_open_ui` de `pos.config` DEBE (MUST), cuando la caja no tiene sesión actual, modificar la fila de la caja (UPDATE no-op) antes de crear la sesión, de modo que dos aperturas concurrentes se serialicen y solo quede una sesión abierta. NO DEBE (MUST NOT) usar un bloqueo sin escritura (`FOR UPDATE`).

#### Scenario: Caja sin sesión

- **WHEN** un cajero abre una caja sin sesión actual
- **THEN** se crea exactamente una sesión abierta

#### Scenario: Caja con sesión

- **WHEN** se abre otra vez una caja que ya tiene sesión abierta
- **THEN** no se crea otra sesión y se entra a la existente

#### Scenario: Apertura simultánea con varios cajeros

- **WHEN** varios cajeros abren a la vez la misma caja sin sesión
- **THEN** se crea una sola sesión, los demás entran a esa y no se muestra ningún error
