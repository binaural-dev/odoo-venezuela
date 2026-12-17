## MODIFIED Requirements

### Requirement: Reporte de inventario valorizado a una fecha

El wizard extendido `stock.quantity.history` DEBE (MUST) generar (método `generate_report`) el reporte `l10n_ve_stock.inventory_valuation_report` seleccionando los productos con el dominio `[("type", "=", "product")]` —valor que ya no existe en la selección de `product.template.type` de Odoo 19 (`consu`/`service`/`combo`), por lo que el conjunto resultante es vacío y el reporte sale sin líneas— acotado además a la compañía activa y sin compañía solo cuando existe más de una compañía en la base. Las cantidades DEBEN (MUST) calcularse con `_compute_quantities_dict_for_report` en el contexto de la ubicación `warehouse_search_id`, cuya fórmula es la suma actual de los quants de esas ubicaciones MÁS las cantidades de líneas de movimiento hechas entrantes MENOS las salientes con fecha hasta `inventory_datetime` (no es una foto histórica: parte de la existencia actual y vuelve a sumar el histórico). Cuando hay un `warehouse_search_id` elegido, tanto la pantalla (`open_at_date`) como el PDF (`generate_report`) DEBEN (MUST) acotar el dominio de productos a `qty_available != 0` en esa ubicación —incluyendo los negativos, para no ocultar descuadres— con independencia de `except_products_at_zero`; esa ubicación incluye sus ubicaciones hijas internas (`_get_domain_locations_new` del núcleo), de modo que elegir el almacén también trae lo almacenado en sus sub-ubicaciones (ej. PL/Stock trae también PL/Stock/MP, PL/Stock/PT, PL/Stock/ME). Sin almacén elegido, `except_products_at_zero` activo DEBE (MUST) excluir únicamente los productos con `qty_available` exactamente en cero (comparación con `float_is_zero` y la precisión de la unidad de medida de cada producto), dejando visibles los negativos; con almacén elegido, esa casilla no tiene efecto adicional porque el dominio ya excluye los ceros por su cuenta. Cuando el módulo `binaural_last_cost` está instalado el reporte DEBE (MUST) agregar las columnas de último costo a la lista de campos.

El botón «Confirmar» (`open_at_date`) del wizard NO DEBE (MUST NOT) requerir el grupo `base.group_no_one` (modo desarrollador) para ser visible.

#### Scenario: Generación a fecha pasada

- **WHEN** se genera el reporte con una fecha anterior a hoy
- **THEN** no se listan productos, porque ningún producto tiene `type = "product"` en Odoo 19

#### Scenario: Filtro por almacén incluye ubicaciones hijas

- **WHEN** se elige un almacén cuya ubicación de existencias (`lot_stock_id`) tiene ubicaciones internas hijas (ej. MP, PT, ME)
- **THEN** la pantalla y el PDF incluyen los productos almacenados en esas ubicaciones hijas, sumando su cantidad a la del padre cuando el mismo producto está en ambas

#### Scenario: Exclusión de productos en cero con almacén elegido

- **WHEN** se elige un almacén, con o sin marcar `except_products_at_zero`
- **THEN** el reporte solo incluye productos con `qty_available != 0` en esa ubicación (los negativos se mantienen); la casilla no cambia este resultado

#### Scenario: Exclusión de productos en cero sin almacén elegido

- **WHEN** no se elige almacén y se marca `except_products_at_zero`
- **THEN** el reporte excluye solo los productos cuya existencia total es exactamente cero, y mantiene los negativos

#### Scenario: Columnas de último costo acumuladas

- **WHEN** se genera el reporte varias veces en el mismo proceso con `binaural_last_cost` instalado
- **THEN** las columnas de último costo se agregan de nuevo en cada llamada, porque la lista de campos es una constante de módulo mutada en sitio

(Antes: el dominio de productos no filtraba por almacén en absoluto —siempre traía todo el catálogo almacenable de la compañía, con las cantidades en cero porque se le pasaba el recordset de la ubicación en vez de su id— y `except_products_at_zero` comparaba con `== 0`. El botón «Confirmar» además requería `base.group_no_one`.)
