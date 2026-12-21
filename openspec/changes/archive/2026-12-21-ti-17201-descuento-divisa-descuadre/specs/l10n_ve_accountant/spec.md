## MODIFIED Requirements

### Requirement: El reparto de la porción real corre con el asiento completo

El reparto de la porción real (`_distribute_final_real_portion` y `_apply_product_real_portion`) NO DEBE (MUST NOT) correr sobre una factura mientras su propio `_sync_dynamic_lines` está en curso. La factura queda marcada en `_dynamic_lines_in_progress` desde el inicio de ese sync. Un sync anidado, abierto por un `write` sobre la misma factura en medio del sync (por ejemplo, el núcleo asignando `tax_country_id` al crear la línea de CxP), no reparte nada. El reparto lo hace el sync externo al terminar, con el asiento completo.

Tampoco DEBE (MUST NOT) repartir sobre una factura que aún no tiene línea de condición de pago, ni marcarla como repartida (`_real_portion_distributed`): esa factura está a medio armar. Pasa al crearla: el núcleo crea las líneas de descuento de la cuenta de asignación de descuentos (`account_discount_expense_allocation_id` en ventas, `account_discount_income_allocation_id` en compras) después del IVA y antes de la condición de pago, y cada `create` abre un sync anidado. Repartir ahí tomaría como residuo el monto completo de la condición de pago que falta. El reparto lo hace el sync en el que la condición de pago ya existe.

#### Scenario: Factura de proveedor en USD armada en un solo guardado (ticket 17016)

- **GIVEN** una factura de proveedor guardada como borrador en VEF y sin proveedor
- **WHEN** desde el formulario se cargan proveedor, moneda USD y líneas con IVA 16 % en un mismo guardado y luego se confirma
- **THEN** la factura se confirma, cada línea tiene saldo e importe en USD del mismo signo, y el saldo de cada línea de producto es su importe en USD por la tasa

#### Scenario: Volver a confirmar una factura con IVA incluido conserva la base en Bs.

- **GIVEN** una factura en divisa con IVA incluido, confirmada y pasada a borrador tras editar la tasa de su fecha
- **WHEN** se vuelve a confirmar
- **THEN** ningún saldo cambia: el reparto por línea no rehace la base como importe en USD por tasa mientras corre el sync de la factura

#### Scenario: Factura en divisa con descuento y cuenta de asignación de descuentos (ticket 17201)

- **GIVEN** una compañía en VEF con moneda alterna USD y cuenta de asignación de descuentos configurada
- **WHEN** se crea una factura de venta o de compra en USD con descuento % en una línea, directamente o desde el asistente «Crear factura» del pedido de venta
- **THEN** la factura se crea y se confirma con el asiento cuadrado, con sus líneas de descuento, y el saldo de cada línea de producto y de descuento es su importe en USD por la tasa
