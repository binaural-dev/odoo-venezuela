## ADDED Requirements

### Requirement: Forma de pago de un anticipo aplicado

Al armar `formasPago`, un asiento conciliado contra la factura sin `account.payment` que viene de un anticipo (asiento de cruce con `origin_payment_advanced_payment_id`) DEBE (MUST) reportarse con la forma de pago (`payment_method_code`) del diario del pago de anticipo original, no con la del diario de anticipos. El monto DEBE (MUST) ser lo aplicado a la factura según el widget de pagos, no el monto completo del anticipo. Un asiento manual que no viene de un anticipo DEBE (MUST) seguir tomando la forma de pago de su propio diario. El diario de anticipos NO DEBE (MUST NOT) necesitar un código de forma de pago.

#### Scenario: Anticipo aplicado con «Agregar»

- **GIVEN** un anticipo de 100 cobrado en un banco con forma de pago 02
- **WHEN** se aplican 60 a una factura con «Mostrar cuadro de pago» y se digitaliza
- **THEN** `formasPago` lleva la forma 02 por 60
- **AND** la factura no queda en Error de datos por falta de código en el diario de anticipos

#### Scenario: Asiento manual sin anticipo

- **WHEN** la factura se concilia con un asiento manual que no viene de un anticipo
- **THEN** la forma de pago es la del diario de ese asiento, y si no tiene código la digitalización se detiene con «The payment method code is not configured in the journal.», como antes
