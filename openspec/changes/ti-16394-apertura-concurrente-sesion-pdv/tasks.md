## 1. l10n_ve_pos — apertura sin sesiones duplicadas

- [x] 1.1 `models/pos_config.py`: UPDATE no-op de la caja antes de super en `_action_to_open_ui` cuando no hay sesión actual
- [x] 1.2 `tests/test_pos_session_concurrent_open.py`: una sola sesión abierta; un segundo `open_ui` reutiliza la misma
- [x] 1.3 Versión 19.0.1.32.1 en `__manifest__.py`
- [x] 1.4 `scripts/race_open_ui.py`: script manual de carrera con varios hilos para comparar con y sin el arreglo

## 2. Verificación

- [x] 2.1 Prueba nueva y suite de `l10n_ve_pos` (la carrera real se prueba aparte)
