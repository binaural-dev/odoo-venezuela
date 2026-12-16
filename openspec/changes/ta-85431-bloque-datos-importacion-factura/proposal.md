## Why

En la factura de proveedor de compras internacionales, la Declaración Única de Aduana y el Nro. de Expediente de Importación quedaban sueltos en la columna derecha, entre la fecha de vencimiento y el diario, y el Nro. de Guía de Despacho aparecía en la columna izquierda aunque estuviera vacío. Andreina Tortolero pidió (tarea 85431, hito Importaciones - Fase 2) unificar los datos de importación en un bloque y mover la guía debajo del Nro. de Pedido, con un mockup de antes y después.

## What Changes

- `l10n_ve_invoice`: bloque «Datos de importación» (separador `import_data_separator`) en la columna izquierda del formulario de la factura, justo antes de *Base imponible IVA*, con la Declaración Única de Aduana y el Nro. de Expediente de Importación. El bloque y sus campos se ven solo con `is_purchase_international`, y los campos conservan sus reglas: obligatorios en compras internacionales y no editables con la factura publicada. Ya no aparecen en la columna derecha. Título traducido a es_VE.
- `l10n_ve_stock_account`: el Nro. de Guía de Despacho (`guide_number`) pasa de la columna izquierda a la derecha, justo debajo del Nro. de Pedido (`invoice_origin`), y se oculta siempre que esté vacío. Es un campo calculado desde los traslados y el usuario no lo escribe, así que no hace falta mostrarlo vacío en borrador (Andreina lo confirmó en la tarea).
- El bloque se puede extender: otros módulos agregan sus campos dentro, después de los dos de la localización (`binaural_stock_advance` agrega Embarque / BL y Contenedor, binaural-dev/integra-addons#3503).

## Impact

- **Specs afectadas**: `l10n_ve_invoice` (requisito nuevo del bloque) y `l10n_ve_stock_account` (el requisito «Número de guía en la factura» suma dónde se ve y cuándo se oculta).
- **Código**: solo vistas. `l10n_ve_invoice/views/account_move.xml` y `l10n_ve_stock_account/views/account_move_views.xml`; traducción en `l10n_ve_invoice/i18n/es_VE.po`. Versiones: `l10n_ve_invoice` 19.0.1.0.34, `l10n_ve_stock_account` 19.0.2.1.12.
- **Qué ve el usuario**: en una factura de proveedor de un diario de compras internacionales, los datos de aduana juntos en un bloque a la izquierda y la guía de despacho debajo del Nro. de Pedido, solo cuando tiene número.
- **Datos**: sin cambios de modelo ni migración.
- **Otros módulos**: ninguna vista de los repos de producto se anclaba a la posición anterior de estos campos; `binaural_clinics_emergency` cambia atributos de `invoice_origin` y no se ve afectado.
