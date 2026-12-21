## ADDED Requirements

### Requirement: Creación concurrente de sesiones

`create` de `pos.session` DEBE (MUST), para las cajas de los vals que no sean `rescue`, modificar la fila de la caja (UPDATE no-op) antes de crear la sesión, de modo que dos creaciones concurrentes se serialicen. Aplica a todos los caminos (`open_ui`, el asistente de `pos_self_order`, otros). NO DEBE (MUST NOT) usar un bloqueo sin escritura (`FOR UPDATE`).

#### Scenario: Caja sin sesión

- **WHEN** un cajero abre una caja sin sesión actual
- **THEN** se crea exactamente una sesión abierta

#### Scenario: Caja con sesión

- **WHEN** se abre otra vez una caja que ya tiene sesión abierta
- **THEN** no se crea otra sesión y se entra a la existente

#### Scenario: Apertura simultánea

- **WHEN** dos cajeros abren la misma caja a la vez desde la interfaz
- **THEN** la segunda transacción se reintenta sola, ve la sesión de la primera y no queda un duplicado; la interfaz no muestra ningún error

## Limitaciones y notas

- Fuera de una petición RPC/HTTP con reintento (cron, shell) la segunda creación falla por serialización en vez de duplicar. «No se muestra ningún error» vale para la interfaz.
- La ruta `/pos/ui` del núcleo ya bloquea con `FOR UPDATE NOWAIT`, pero el botón «Abrir caja registradora» no pasa por ahí.
