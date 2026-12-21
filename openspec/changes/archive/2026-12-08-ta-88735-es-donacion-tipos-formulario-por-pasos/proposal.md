## Why

Del ticket [13662](https://binaural.odoo.com/odoo/my-tickets/13662) «Errores en flujos de donaciones en V19» quedaban tres puntos en el formulario de donaciones (tarea [88735](https://binaural.odoo.com/odoo/action-341/88735)):

- «Es Donación» salía en cualquier factura, nota de crédito o de débito, aunque no tuviera que ver con donaciones.
- La lista «Tipo de operación» de un traslado normal ofrecía «Entrega de Donaciones» y «Donaciones Recibidas»: un traslado hecho así no queda marcado como donación y se salta el destinatario, el motivo y los documentos.
- El formulario de una donación nueva mostraba todos los campos de golpe, incluidos los que no aplican a una donación («Es consignación», «Es devolución», «Es guía de despacho» y «Fecha de Recepción»).

## What Changes

- `views/account_move_views.xml`: «Es Donación» solo en asientos manuales (editable en borrador) y en documentos ya marcados como donación (solo lectura).
- `models/stock_picking.py`: `_compute_picking_type_domain` llama a `super()` (con `@api.depends("is_donation")`) y deja fuera los tipos marcados como donación cuando el traslado no lo es.
- `views/stock_picking_views.xml`: formulario por pasos para una donación nueva, y sin los campos que no aplican en ningún estado. Todo condicionado a `is_donation` y a `not id`: un traslado normal y una donación ya guardada no cambian.
- Pruebas `tests/test_donation_visibility.py` (13) y `tests/test_donation_form_steps.py` (13).
- Versión del manifest de `l10n_ve_donation` a `19.0.3.0.6`.

## Out of scope

- El formulario por pasos (REQ-DON-039) se aplica solo a un registro nuevo: al guardar un borrador
  incompleto se ve entero al abrirlo de nuevo. Las condiciones leen `is_donation`, `id`,
  `picking_type_id`, `partner_id`, `donation_reason` y las direcciones, y se anclan a campos de
  `stock` y `l10n_ve_stock_account` por xpath: si esos módulos cambian el `invisible` de
  `location_id` o `location_dest_id`, la actualización del módulo falla.
- REQ-DON-038 es un filtro del selector de la pantalla, no una barrera del servidor: un traslado
  creado por RPC, importación o reglas de stock con un tipo de donación y sin `is_donation` entra
  igual y mueve la mercancía a la ubicación de pérdida sin recibo ni motivo. Una barrera en el
  servidor no está en el alcance de la tarea 88735.
- Un traslado de donación abierto desde la tarjeta en el formulario estándar ve la lista completa
  de tipos: puede cambiarlo a un tipo normal y seguiría marcado como donación.
- El «?» de ayuda y el marcador «Entrega o recepción de donación» de «Tipo de operación» que muestra la vista previa de Producto: no se implementan (decisión de Producto).
- Una barrera del lado del servidor para el selector de tipos.

## Impact

- **Specs afectadas**: `l10n_ve_donation` (requisitos nuevos REQ-DON-037, REQ-DON-038 y REQ-DON-039).
- **Código**: una vista de `account.move`, una vista y un método de `stock.picking`, y sus pruebas. Sin migración: al actualizar con `-u l10n_ve_donation` se cargan las vistas.
- **Qué ve el usuario**: «Es Donación» solo donde corresponde; el selector de «Tipo de operación» de un traslado normal sin los tipos de donación; y una donación nueva que se llena por pasos.
- **Validación**: probado y aprobado por José Hernández (Producto) en el staging de donaciones, mensaje del 08/12/2026 en la tarea 88735. Cubre las decisiones fuera del texto de la tarea: el motivo solo basta para ver las pestañas de una entrega, se ocultan «Es guía de despacho» y «Fecha de Recepción» en las donaciones, los pasos aplican solo a un registro nuevo, y no se implementa el «?».
