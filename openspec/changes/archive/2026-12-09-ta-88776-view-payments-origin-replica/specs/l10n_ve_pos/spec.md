## MODIFIED Requirements

### Requirement: Consulta de pagos de la orden original en reembolsos

En un reembolso, la pantalla de pago DEBE (MUST) ofrecer el botón "View Payments Origin", que consulta por RPC `pos.order.get_payments_order_refund` con las órdenes origen de las líneas reembolsadas y muestra en un popup los pagos originales con método y monto alterno. El monto alterno DEBE (MUST) ser el `foreign_amount` guardado del pago o, si el pago no tiene uno, el que resulta de la tasa de la orden (`_amount_to_foreign`); nunca el monto local con el símbolo de la divisa. Al elegir un pago, el reembolso DEBE (MUST) recibir una línea con el mismo método y el monto de ese pago en la moneda en que se teclea el método (la de cobro, la alterna o la de la caja), sin devolver más de lo que falta.

#### Scenario: Reembolso con orden origen

- **WHEN** el cajero abre la pantalla de pago de un reembolso y pulsa el botón
- **THEN** se listan los pagos de la orden original (método, etiqueta y monto alterno)

#### Scenario: Pago de unos Bs. que vale 0,00 en divisas

- **WHEN** el cajero abre "View Payments Origin" en el reembolso de una venta pagada con una línea de 3,51 Bs. (o con un vuelto de 3,51 Bs.) a 924,3534 Bs./$
- **THEN** esa línea muestra $ 0,00, no $ 3,51

#### Scenario: Pago guardado sin monto alterno

- **WHEN** el cajero abre "View Payments Origin" y un pago de la orden original no tiene `foreign_amount` (bundle anterior o pago del backend)
- **THEN** la línea muestra el monto local convertido con la tasa de su orden
- **AND** si esa orden tampoco tiene tasa, muestra 0,00

#### Scenario: Elegir un pago lo replica en el reembolso

- **WHEN** en la caja Bs. el cajero elige el pago Efectivo $ de $ 11,95 de una venta con el IGTF saldado en Efectivo Bs.
- **THEN** el reembolso recibe una línea Efectivo $ de -$ 11,95 y queda por devolver el IGTF en Bs.
- **AND** al elegir después el pago Efectivo Bs. de 331,33 Bs., el reembolso queda saldado y «Validar» se habilita

#### Scenario: El orden de los pagos no cambia el resultado

- **WHEN** el cajero elige primero el pago Efectivo Bs. y después el Efectivo $
- **THEN** las líneas son -331,33 Bs. y -$ 11,95 y el IGTF devuelto es el cobrado

#### Scenario: Caja USD con el IGTF pagado en Bs.

- **WHEN** en la caja USD el cajero elige el pago Efectivo $ (USD) de $ 11,95 y el Efectivo Bs. (USD) de 332,77 Bs.
- **THEN** las líneas son -$ 11,95 y -332,77 Bs. ($ -0,36) y el reembolso queda saldado

#### Scenario: Pago en una moneda de cobro

- **WHEN** el pago elegido se cobró en EUR
- **THEN** la línea toma los euros cobrados (`tender_amount`), no el alterno en $

#### Scenario: Reembolso parcial

- **WHEN** el reembolso devuelve menos de lo que vale el pago elegido
- **THEN** la línea toma lo que falta por devolver, no el pago completo

#### Scenario: Diferencia de un céntimo

- **WHEN** lo que falta por devolver en la moneda del método difiere del pago original en un céntimo por redondeo
- **THEN** la línea toma lo que falta y el reembolso queda saldado

#### Scenario: Método que no está en la caja

- **WHEN** el pago elegido es de un método que la caja del reembolso no tiene
- **THEN** se avisa y no se agrega ninguna línea

#### Scenario: Vuelto de la venta

- **WHEN** el pago elegido es el vuelto de la venta
- **THEN** se avisa que el vuelto no se devuelve y no se agrega ninguna línea

#### Scenario: Cerrar el popup sin elegir

- **WHEN** el cajero cierra el popup sin elegir un pago
- **THEN** el reembolso queda igual

### Requirement: Botón de reembolso total en la pantalla de órdenes

La pantalla de tickets DEBE (MUST) incluir el botón "Reembolso total", que fija como cantidad a reembolsar de cada línea la cantidad aún reembolsable (`qty - refundedQty`), omitiendo las líneas ya vinculadas a una orden de reembolso destino y las que no tienen cantidad reembolsable. Si la orden cobrada no tiene línea seleccionada, el botón DEBE (MUST) seleccionar la primera, para que el core cree el reembolso de una orden de un solo producto.

#### Scenario: Orden parcialmente reembolsada

- **WHEN** el cajero pulsa "Reembolso total" sobre una orden con una línea ya parcialmente reembolsada
- **THEN** esa línea queda marcada con la cantidad restante por reembolsar y las demás con su cantidad completa

#### Scenario: Orden de un solo producto recién cobrada

- **WHEN** el cajero cobra una orden de un solo producto, abre «Orders» con esa orden ya seleccionada y pulsa "Reembolso total" y luego "Refund"
- **THEN** se crea el reembolso y se abre su pantalla de pago
