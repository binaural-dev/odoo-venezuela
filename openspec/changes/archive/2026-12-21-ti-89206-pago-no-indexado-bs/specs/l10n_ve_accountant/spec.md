## MODIFIED Requirements

### Requirement: Indexación de pagos configurable

La compañía DEBE (MUST) poder configurar el criterio de tasa aplicado al registrar pagos (`indexaxion_payment_mode`: `indexed`, `not_indexed`, `to_agreed`; y `indexed_default`). `indexed_default` es solo la elección (de la compañía o, en «A convenir», del usuario): el pago no indexado aplica únicamente al pago en Bs de documentos en moneda extranjera. Cualquier otro pago, incluidos todos los pagos en divisa y su IGTF, DEBE (MUST) ser indexado: `_get_conversion_date` devuelve siempre la fecha de pago. En «A convenir» la casilla solo se muestra en ese caso.

Cuando el pago es en la moneda de la compañía (Bs), todos los documentos a pagar están en moneda extranjera y `indexed_default` está desactivado (`_l10n_ve_fixed_invoice_rate`), el wizard DEBE (MUST) proponer el residual en Bs de los documentos (los Bs de emisión), sin importar la fecha de pago, y conciliar con la tasa de emisión de la factura (`invoice_currency_rate`, solo de facturas en moneda extranjera; la de las facturas en Bs siempre es 1 y no se fuerza), que es la misma en todas las que se pagan juntas, de modo que no quede diferencial cambiario en Bs. El pago NO DEBE (MUST NOT) ajustar su tasa alterna: conserva la de su fecha, y el diferencial en moneda alterna DEBE (MUST) registrarse como en cualquier pago. Si Odoo ya fuerza una tasa de conciliación (ajuste de la diferencia a la cuenta de diferencial cambiario), DEBE (MUST) respetarse. La casilla `indexed_default` del wizard DEBE (MUST) poder editarse solo en ese caso. Al cambiar la moneda del pago, la casilla DEBE (MUST) mostrarse indexada mientras el pago sea en divisa y, al volver a Bs, DEBE (MUST) mostrar lo que eligió el usuario (o, si no eligió, el valor de la compañía).

#### Scenario: Pago en divisa con la compañía no indexada

- **WHEN** el wizard se abre con `indexed_default` falso y el pago es en divisa
- **THEN** el pago es indexado: las conversiones y el IGTF usan la tasa de la fecha de pago
- **AND** en «A convenir» la casilla no se muestra

#### Scenario: Pago indexado

- **WHEN** `indexed_default` está activo
- **THEN** las conversiones usan la tasa de la fecha de pago

#### Scenario: Pago en Bs no indexado de una factura en USD

- **GIVEN** una factura de USD 100 a tasa 40 (4.000 Bs) y tasa 45 el día del pago
- **WHEN** se paga en Bs con la casilla «Pago indexado» desmarcada
- **THEN** el wizard propone 4.000 Bs, la factura queda pagada y no se crea diferencial en Bs
- **AND** el pago conserva la tasa alterna 45 (USD 88,89) y se registra el diferencial en moneda alterna por USD 11,11

#### Scenario: La casilla conserva la elección al cambiar de moneda

- **GIVEN** la compañía en «A convenir» e indexada, y una factura en USD
- **WHEN** el usuario desmarca la casilla pagando en Bs, cambia a USD y vuelve a Bs
- **THEN** en USD la casilla está marcada y de solo lectura
- **AND** de vuelta en Bs está desmarcada, como la dejó el usuario, y el monto propuesto son los Bs de emisión

#### Scenario: Cambio de fecha

- **WHEN** en un pago en Bs no indexado se cambia la fecha de pago
- **THEN** el monto propuesto sigue en los Bs de emisión

#### Scenario: Pago de menos marcado como pagado

- **WHEN** en un pago en Bs no indexado se paga menos de lo propuesto y se marca como pagado
- **THEN** con otra cuenta, la línea de ajuste toma los Bs que faltan y no hay diferencial en Bs
- **AND** con la cuenta de diferencial, la factura queda pagada y los Bs que faltan van a diferencial

#### Scenario: Pago de más

- **WHEN** en un pago en Bs no indexado se paga más de lo propuesto y se deja abierta la diferencia
- **THEN** la factura queda pagada sin diferencial en Bs y el excedente queda como saldo a favor

#### Scenario: Varias facturas

- **WHEN** se pagan en Bs, sin indexar, varias facturas en divisa con la misma tasa
- **THEN** agrupadas, el pago es por los Bs de emisión de todas; separadas, cada pago es por los Bs de emisión de su factura; en ambos casos sin diferencial en Bs ni excedente

### Requirement: Registro de pago para una sola tasa a la vez

El registro de pagos de `account.move` DEBE (MUST) rechazar la operación cuando los documentos seleccionados tienen más de una `foreign_rate` distinta. La validación vive en `action_force_register_payment`, por donde pasan el botón del formulario de la factura (`action_register_payment`) y el botón «Pagar» de la lista. `action_register_payment` DEBE (MUST) además propagar `default_foreign_rate` y `default_foreign_inverse_rate` al contexto del wizard.

#### Scenario: Facturas con tasas distintas

- **WHEN** se registran pagos sobre facturas con dos tasas alternas diferentes
- **THEN** se lanza un error "You can only register payments for one foreign rate at a time."

#### Scenario: Facturas de distinta tasa desde la lista

- **WHEN** se seleccionan en la lista facturas con distinta tasa y se pulsa «Pagar»
- **THEN** no se abre el wizard y se muestra «Solo puedes registrar pagos para una tasa alterna a la vez»
