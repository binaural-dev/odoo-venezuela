## 1. l10n_ve_pos — creación de sesión sin duplicados

- [x] 1.1 `models/pos_session.py`: `create` con UPDATE no-op de las cajas (excepto `rescue`) antes de super
- [x] 1.2 `tests/test_pos_session_concurrent_open.py`: una sola sesión abierta; un segundo `open_ui` reutiliza la misma; crear la sesión modifica la fila de la caja (falla sin el UPDATE)
- [x] 1.3 Versión 19.0.1.32.1 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Prueba nueva fallando sin el UPDATE y pasando con él; suite de `l10n_ve_pos` (la carrera real se prueba aparte)
