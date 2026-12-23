## Why

Las devoluciones restan de su columna de origen en el Libro de Inventario, y para eso cada devolución debe llevar un motivo propio y visible: hoy heredan el de la operación original (o quedan vacías en las entradas) y la guía no dice que se trata de una devolución (tarea 87711, parte del albarán y la guía).

## What Changes

- El asistente de devolución (`stock.return.picking._prepare_picking_default_values`) crea el traslado con `is_return`, motivo «Otras causas» y texto «Devolución» (texto fijo, sin traducir). El cambio (exchange) no lo recibe.
- Con `is_return`, `other_causes` queda siempre entre `allowed_reason_ids`; el usuario puede cambiar el motivo y se conserva.
- La vista muestra el motivo y el texto también en las devoluciones de entrada.
- La guía impresa muestra «Otras causas: Devolución» (aplica a cualquier guía con ese motivo y texto).
- Decisión (validada por José Gregorio): ninguna devolución, a proveedor o de cliente, es guía de despacho ni consume número `GUIDE`; se validan sin guía. El aviso del número de guía solo se ve en las guías (banner) y la guía de una devolución a proveedor rotula «Proveedor:».
- `l10n_ve_donation`: la devolución de la entrega de una donación y la de una entrega normal toman «Otras causas».
- Sin migración: el libro clasificará por `is_return` + `origin_returned_move_id`; las devoluciones viejas ya tienen `is_return`.

## Impact

- Módulos: `l10n_ve_stock_account` (`wizard/stock_return_picking.py`, `models/stock_picking.py`, `views/stock_picking_views.xml`, `report/dispatch_guide_template.xml`, versión 19.0.2.1.15) y `l10n_ve_donation` (solo pruebas).
- Usuarios: quien devuelve mercancía e imprime la guía.
