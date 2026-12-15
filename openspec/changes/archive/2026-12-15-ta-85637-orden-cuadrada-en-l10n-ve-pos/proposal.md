# La orden cuadrada pasa a l10n_ve_pos

## Why

La opción «Exigir vuelto en cero para validar» (tarea 85637) se entregó en un módulo aparte de `integra-addons`, `binaural_pos_orden_cuadrada`. Es una característica general del Punto de Venta y no debe depender de instalar un módulo adicional.

## What Changes

- `l10n_ve_pos` trae el campo `pos.config.require_zero_change`, su ajuste en la sección Pagos y el bloqueo del botón **Validar** y de la validación por teclado. El comportamiento no cambia y sigue desactivado por defecto.
- Al actualizar, `l10n_ve_pos` absorbe el módulo anterior en las bases que lo tenían instalado.
- `integra-addons` elimina `binaural_pos_orden_cuadrada` en un PR aparte, que se mezcla después de este.

## Impact

- **Módulos:** `l10n_ve_pos`.
- **Datos:** cada caja conserva el valor que tenía; la columna no cambia de nombre.
- **Usuarios:** la opción aparece en los Ajustes de todas las cajas, también donde no se había instalado el módulo.
