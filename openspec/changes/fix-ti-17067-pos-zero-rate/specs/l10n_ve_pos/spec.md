## ADDED Requirements

### Requirement: La tasa Bs/USD de la orden POS nunca es 0

La tasa `foreign_currency_rate` de una orden POS (Bs/USD) DEBE conservarse al recargar el
navegador con la orden abierta, y el servidor NO DEBE guardar una orden, un pago ni una factura
con esa tasa en 0 cuando la tasa inversa de la orden es valida.

#### Scenario: Orden recargada en el navegador

- **WHEN** se crea una orden con un producto en base Bs con tasa 936,35, y se recarga el
  navegador con la orden abierta
- **THEN** `get_conversion_rate()` sigue en 936,35 y no en 0

#### Scenario: Borrador guardado con el formato antiguo

- **WHEN** se restaura un borrador cuya linea trae `foreign_currency_rate` menor que 1 (la
  tasa inversa)
- **THEN** esa tasa pasa a `foreign_inverse_rate` y la linea recupera la tasa Bs/USD como
  `1 / foreign_inverse_rate`, sin caer a la tasa del dia

#### Scenario: El POS envia la tasa en 0

- **WHEN** el POS envia una orden con `foreign_currency_rate` en 0 y una `foreign_inverse_rate`
  valida
- **THEN** el servidor guarda la tasa como `1 / foreign_inverse_rate`, los pagos heredan esa
  tasa y la factura se crea con ella

#### Scenario: Orden ya guardada con tasa 0

- **WHEN** se factura una orden guardada con tasa 0 y tasa inversa valida
- **THEN** la factura se prepara con la tasa reconstruida

#### Scenario: Reembolso de una orden guardada con tasa 0

- **WHEN** el POS carga para reembolso una linea de una orden guardada con tasa 0 y tasa inversa
  valida
- **THEN** la linea exporta la tasa reconstruida y no la tasa del dia

#### Scenario: Sin ninguna tasa valida

- **WHEN** la orden no trae ni tasa ni tasa inversa
- **THEN** la factura no fija la tasa a mano
