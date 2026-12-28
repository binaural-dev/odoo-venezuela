## ADDED Requirements

### Requirement: Devolución limitada a lo entregado

`stock.move` DEBE (MUST) impedir confirmar (`_action_confirm`, con la demanda `product_uom_qty`) y validar (`_action_done`, con la cantidad hecha `quantity`) un movimiento de devolución cuya cantidad supere lo que queda por devolver de su movimiento de origen (`origin_returned_move_id`): lo entregado (`quantity` del origen) menos lo que ya tomaron las otras devoluciones de ese mismo origen. Cuentan las devoluciones hechas, por su cantidad hecha, y las pendientes (confirmadas o reservadas, sin validar), por su demanda; las que están en borrador o anuladas no cuentan. Las cantidades DEBEN (MUST) compararse en la unidad de medida del origen, convirtiendo la de cada devolución. El error DEBE (MUST) indicar el producto, el traslado de origen, la cantidad pedida, cuánto queda por devolver, lo entregado y lo ya devuelto. La regla aplica a toda devolución con movimiento de origen, sea de una entrega a un cliente, de una recepción de un proveedor o de un traslado interno. NO DEBE (MUST NOT) validar los movimientos sin movimiento de origen (los cambios y las devoluciones creadas desde cero), ni las devoluciones cuyo origen todavía no está hecho.

#### Scenario: Devolver más de lo entregado

- **WHEN** se entregaron 2 unidades y se intenta confirmar o validar una devolución de 99
- **THEN** el sistema lo impide con un error que dice que solo quedan 2 unidades por devolver (entregado 2, ya devuelto 0), y la devolución no queda hecha

#### Scenario: Cantidad hecha mayor que lo que queda por devolver

- **WHEN** se entregaron 2 unidades, se confirma una devolución de 2 y al validarla se registra una cantidad hecha de 5
- **THEN** el sistema impide validarla, porque la cantidad hecha también se compara con lo que queda por devolver

#### Scenario: Devolver exactamente lo entregado

- **WHEN** se entregaron 2 unidades y se valida una devolución de 2
- **THEN** la devolución queda hecha

#### Scenario: Devoluciones parciales sucesivas

- **WHEN** se entregaron 5 unidades, ya se validó una devolución de 3 y se intenta confirmar otra de 3
- **THEN** el sistema la bloquea porque solo quedan 2; con 2 se valida, y una tercera devolución de 1 se bloquea porque no queda nada por devolver

#### Scenario: Devolución pendiente cuenta contra lo entregado

- **WHEN** se entregaron 5 unidades, hay una devolución de 4 confirmada y sin validar, y se intenta confirmar otra de 2
- **THEN** el sistema bloquea la segunda, porque la pendiente ya tomó 4 de las 5

#### Scenario: Devolución a proveedor

- **WHEN** se recibieron 4 unidades de un proveedor y se intenta confirmar una devolución de 9
- **THEN** el sistema la bloquea, y una devolución de 4 se valida

#### Scenario: Conversión de unidades de medida

- **WHEN** se entregó 1 docena y la devolución se registra en unidades
- **THEN** una devolución de 13 unidades se bloquea y una de 12 se valida

#### Scenario: Cambios y devoluciones sin movimiento de origen

- **WHEN** se confirma un cambio (traslado de devolución cuyos movimientos no tienen movimiento de origen) por 99 unidades de un producto del que se entregaron 2, o se valida una devolución de cliente de 7 creada desde cero
- **THEN** el sistema no aplica el límite: el cambio queda confirmado y la devolución creada desde cero queda hecha
