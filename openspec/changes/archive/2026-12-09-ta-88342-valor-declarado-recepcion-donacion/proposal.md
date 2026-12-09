## Why

Una recepción de donación entraba al inventario al costo del producto. Un producto nuevo, nunca comprado, tiene costo 0: la mercancía entraba sin valor, sin asiento útil y con el costo promedio en cero. El donante sí documenta un valor (acta, factura, cotización, lista de precios o avalúo) y Contabilidad lo necesita en el asiento, el costo promedio y el Certificado (tarea [88342](https://binaural.odoo.com/odoo/action-341/88342), Donaciones IV Fase 2).

## What Changes

- `models/stock_move.py`: campos `donation_price_unit`, `donation_no_reliable_value` y `donation_no_value_reason`. `_get_value_from_quotation` devuelve el valor declarado (o 0 si la línea es «Sin valor fiable»), en el lugar de la cadena de valoración del core donde va el precio de un documento, de modo que el valor del movimiento, el asiento, el costo promedio y las capas de los lotes lo siguen sin código por método de costeo. `_should_create_account_move` omite las líneas sin valor fiable. `_prepare_merge_moves_distinct_fields` no fusiona líneas con distinto valor. Onchange del producto que propone el costo.
- `models/stock_picking.py`: `donation_support_type` y `donation_support_attachment_ids`; `_get_donation_declared_value_errors()` y su llamada en `button_validate` (valor, soporte, justificación, producto que se compra, compañía sin cuentas de donaciones recibidas).
- `views/stock_picking_views.xml`: soporte en la cabecera y tres columnas en las líneas.
- Reportes (`donation_product_table`, certificado y recibo): columnas y total con el valor declarado.
- Traducción a es_VE.
- Pruebas `tests/test_donation_declared_value.py` (20) y ajuste de las existentes: las recepciones de las pruebas ahora se documentan (soporte y valor) para poder validarse.
- Versión del manifest de `l10n_ve_donation` a `19.0.3.0.8`.

## Out of scope

Decisiones que se dejan abiertas para el revisor del PR (el desarrollador pidió no resolverlas antes):

- **Costo estándar.** Hoy el valor del movimiento es el declarado también con costo estándar, como en una compra del core. El revisor contable recomienda que el movimiento valga el estándar y que el declarado quede en su campo, con una línea de diferencia (Libro de Inventario y cierre de valoración); el revisor de inventario recomienda lo implementado.
- **Reverso, paso a borrador y «Ajustar valoración»** de las recepciones valoradas, incluso para el Gestor de Donaciones: no se bloquean, la tarea no lo pide.
- **Ampliar los bloqueos de «Sin valor fiable»** más allá de `purchase_ok` (costo estándar, costo promedio con existencia costeada, entrada valorada sobre existencia sin valor).
- **Si el soporte se exige cuando todas las líneas son «Sin valor fiable»:** hoy sí.

Otros límites:

- Valor alterno en USD: `binaural_foreign_cost` tiene su propio `_get_foreign_value_from_quotation`; un módulo puente que lo alimente con el valor declarado queda fuera de este cambio (integra-addons).
- «Avalúo» es solo un tipo de soporte: no crea el activo fijo.
- Los asientos de recepciones ya validadas no se reescriben: sin migración.
- La copia de la spec dentro del módulo conserva su texto anterior.

## Impact

- **Specs afectadas**: `l10n_ve_donation` (requisitos nuevos REQ-DON-041 a REQ-DON-044).
- **Código**: `stock.move`, `stock.picking`, vista del traslado y tres plantillas de reporte. Sin migración.
- **Qué ve el usuario**: al recibir una donación hay que indicar el valor por línea (propuesto con el costo del producto), el tipo de soporte y el documento; la mercancía entra con ese valor y el Certificado lo muestra. Si no hay valor fiable, la línea entra solo en unidades con su justificación.
- **Validación**: pendiente de revisión de Producto y Contabilidad.
