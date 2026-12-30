## Why

Varios cajeros pulsaban «Abrir caja registradora» sobre la misma caja casi a la vez y se creaban 2 `pos.session` abiertas. El núcleo (`_action_to_open_ui`) hace `if not self.current_session_id: create(...)` sin bloqueo, y `_check_pos_config` cuenta después, así que dos transacciones concurrentes pasan las dos. `pos_self_order` (`action_open_wizard`) también crea sesiones sin pasar por `_action_to_open_ui`.

## What Changes

- `create` de `pos.session` (l10n_ve_pos) ejecuta, antes de super, `UPDATE pos_config SET write_date = write_date WHERE id IN (...)` sobre las cajas de los vals que no sean `rescue`. Con REPEATABLE READ la segunda transacción falla por serialización cuando la primera confirma, la capa RPC la reintenta y en el reintento `_check_pos_config` ya ve la otra sesión y la frena (o el flujo entra a ella).
- No se usa `FOR UPDATE`: bloquear sin modificar la fila no hace fallar a la segunda transacción y, con su snapshot viejo, igual crearía otra sesión.
- Pruebas: `test_pos_session_concurrent_open.py` (dos de regresión del contrato y una que comprueba que crear la sesión modifica la fila de la caja; falla sin el UPDATE).
- Versión de `l10n_ve_pos`: 19.0.1.32.3.

## Impact

- **Specs afectadas**: `l10n_ve_pos` (creación de sesión).
- **Código**: `l10n_ve_pos/models/pos_session.py`. Sin migración, vistas ni textos nuevos.
- **Lo que no cambia**: abrir una caja que ya tiene sesión; sesiones de rescate.
