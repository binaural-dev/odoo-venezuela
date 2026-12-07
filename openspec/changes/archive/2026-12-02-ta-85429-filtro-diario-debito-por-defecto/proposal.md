
## Why

La tarea #85429 pide que el ajuste «Filtrar por Diario de Débito» (`auto_select_debit_note_journal`, Ajustes de facturación) venga activo por defecto en los proyectos nuevos, sin afectar a los que ya están en producción. Hoy viene apagado y cada proyecto nuevo debe encenderlo a mano.

## What Changes

- `l10n_ve_invoice`: `res.company.auto_select_debit_note_journal` pasa de `default=False` a `default=True`.
- `l10n_ve_invoice`: test que crea una compañía y comprueba que el ajuste queda encendido.
- Sin migración de datos, sin campos nuevos y sin override de `create`, `write` ni `unlink`.
- Fuera de alcance: encender el ajuste en las compañías que ya existen. Opciones consideradas si se retoma: (1) no hacer nada (elegida); (2) migración selectiva que lo active solo en compañías sin notas de débito emitidas; (3) migración que lo active en todas (descartada: cambia el comportamiento sin avisar).

## Impact

- Specs afectadas: `l10n_ve_invoice` (configuración de la nota de débito).
- Versión de manifest: `l10n_ve_invoice` 19.0.1.0.33.
- El valor por defecto solo aplica a compañías nuevas y a una instalación nueva del módulo, que inicializa la columna. Las compañías existentes conservan su valor, así que una base ya instalada no muestra el ajuste encendido.
- El efecto se limita al filtro de diarios del asistente de nota de débito (`_compute_filter_enabled`, que solo lee este valor).
