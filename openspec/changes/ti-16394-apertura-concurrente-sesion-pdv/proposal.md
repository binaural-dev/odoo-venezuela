## Why

Varios cajeros pulsaban «Abrir caja registradora» sobre la misma caja casi a la vez y se creaban 2 `pos.session` abiertas. El núcleo (`_action_to_open_ui`) hace `if not self.current_session_id: create(...)` sin bloqueo, y `_check_pos_config` cuenta después, así que dos transacciones concurrentes pasan las dos.

## What Changes

- `_action_to_open_ui` de `pos.config` ejecuta, si la caja no tiene sesión, un `UPDATE pos_config SET write_date = write_date` antes de llamar a super. Con REPEATABLE READ la segunda transacción falla por serialización cuando la primera confirma, la capa RPC la reintenta y en el reintento ya ve la sesión y entra a ella.
- No se usa `FOR UPDATE`: bloquear sin modificar la fila no hace fallar a la segunda transacción y, con su snapshot viejo, igual crearía otra sesión.
- Prueba: `test_pos_session_concurrent_open.py`.
- Verificación manual de la carrera: `l10n_ve_pos/scripts/race_open_ui.py` (varios hilos XML-RPC llaman a `open_ui` a la vez sobre una copia desechable de la base; con la línea base deja más de 1 sesión abierta y con el arreglo siempre 1).
- Versión de `l10n_ve_pos`: 19.0.1.32.1.

## Impact

- **Specs afectadas**: `l10n_ve_pos` (apertura de sesión).
- **Código**: `l10n_ve_pos/models/pos_config.py`. Sin migración, vistas ni textos nuevos.
- **Lo que no cambia**: abrir una caja que ya tiene sesión.
