## Why

Tarea 86801: no todos los clientes quieren los cruces automáticos del PdV. Hoy
cruza todo método en moneda alterna o en tercera moneda, y guardarlo exige los
diarios de cruce y transitorias distintas aunque el cliente no los use.

## What Changes

- Opción de la compañía "Usar los cruces del PdV" (`pos_use_cross_moves`,
  marcada por defecto) en Ajustes, Configuración del PdV. "Publicar los cruces
  del PdV" se muestra solo si está marcada.
- `pos.session._is_cross_move_eligible` responde que no si la compañía de la
  sesión no usa los cruces. Es la pregunta que hacen las ventas, las
  entradas/salidas de `binaural_pos_close` y el chequeo de apertura;
  `binaural_pos_multicurrency`, que decide aparte en una caja en otra moneda, la
  respeta también.
- Las validaciones del método que existen por el cruce (diarios obligatorios,
  diario real en la moneda de cobro, transitorias distintas) solo aplican con la
  opción marcada. Las reglas de moneda del método no cambian.
- Al marcar la opción se revisan los métodos activos de la compañía.

## Impact

- `l10n_ve_pos`, `binaural_pos_multicurrency`. `binaural_pos_close` y
  `binaural_pos_close_multicurrency` no cambian: preguntan a la sesión.
- Sin cambios para quien no toque la opción.
