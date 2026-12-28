## ADDED Requirements

### Requirement: Formato de las cifras del PDF de inventario valorizado

El PDF `l10n_ve_stock.report_inventory_valuation_template` DEBE (MUST) mostrar las cantidades, los costos y los totales con el separador de miles y el separador decimal del idioma del usuario, mediante los widgets `float` y `monetary` de QWeb. Las cantidades llevan los decimales de la precisión «Product Unit»; el costo, el último costo y el costo total, los decimales y el símbolo de la moneda de la compañía en su posición; y el costo total en moneda alterna, los decimales de esa moneda, sin símbolo. La cantidad total DEBE (MUST) calcularla `generate_report` (`total_qty`) y redondearse con la precisión «Product Unit», que es general porque la suma mezcla productos con unidades de medida distintas.

Las columnas de cifras (Inventario, Costo, Último costo, Costo total y Costo total USD) DEBEN (MUST) ir alineadas a la derecha, encabezado incluido. La fila de totales DEBE (MUST) tener las mismas columnas que el encabezado, con o sin «Último costo» y «Costo total USD»: «Total:» bajo Descripción, y la cantidad, el total en la moneda de la compañía y el total en moneda alterna, cada uno bajo su columna.

#### Scenario: Cifras con separador de miles

- **WHEN** un usuario con idioma español de Venezuela genera el PDF con un producto cuyo costo total es 593961.43
- **THEN** la fila muestra 593.961,43 con el símbolo de la moneda de la compañía, alineado a la derecha

#### Scenario: Totales alineados con las columnas opcionales

- **WHEN** se genera el PDF con cualquier combinación de «Último costo» y «Costo total USD»
- **THEN** la fila de totales tiene tantas celdas como el encabezado y cada total queda bajo su columna

#### Scenario: Cantidad total con decimales

- **WHEN** la suma de las cantidades da 121859.85999999999
- **THEN** el PDF muestra 121.859,86

#### Scenario: Excluir productos en cero no cambia los totales

- **WHEN** se genera el PDF sin almacén, con y sin `except_products_at_zero`
- **THEN** la cantidad total y los costos totales son los mismos
