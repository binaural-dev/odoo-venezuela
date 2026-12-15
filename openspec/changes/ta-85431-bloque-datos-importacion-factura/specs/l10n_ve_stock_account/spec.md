## MODIFIED Requirements

### Requirement: Número de guía en la factura

El campo `guide_number` de `account.move` DEBE (MUST) computarse concatenando con `/` los números de guía de los traslados vinculados en `picking_ids`. El formulario de la factura DEBE (MUST) mostrarlo en la columna derecha (`header_right_group`), justo debajo de `invoice_origin` (Nro. de Pedido), y ocultarlo siempre que esté vacío, también en borrador: es un campo calculado y el usuario no lo escribe. NO DEBE (MUST NOT) aparecer en la columna izquierda ni más de una vez en el formulario.

#### Scenario: Factura de varias guías

- **WHEN** una factura se crea desde varios traslados con número de guía
- **THEN** su `guide_number` contiene todos los números separados por `/`

#### Scenario: Guía debajo del Nro. de Pedido

- **WHEN** se abre una factura con número de guía
- **THEN** la guía se ve en la columna derecha, justo debajo del Nro. de Pedido, y no en la izquierda
- Prueba: `test_guide_number_below_order_number`, `test_guide_number_not_in_left_column`

#### Scenario: Factura sin guía

- **WHEN** se abre una factura sin traslados con número de guía, en borrador o publicada
- **THEN** el campo de la guía no se ve
- Prueba: `test_guide_number_hidden_when_empty`

(Antes: solo describía el cálculo; la guía se mostraba en la columna izquierda, después de la referencia, aunque estuviera vacía.)
