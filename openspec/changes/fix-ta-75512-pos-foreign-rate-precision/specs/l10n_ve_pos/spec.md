## ADDED Requirements

### Requirement: Conversion a Bs en el PdV con tasa de precision completa

Cuando la compania opera en USD y la moneda alterna es VES, la conversion a Bs en el PdV DEBE
usar la tasa con precision completa (`foreign_inverse_rate`) y NO la tasa redondeada de
presentacion (`foreign_rate`), de modo que el total en Bs del ticket coincida con el total en Bs
de la factura generada desde el pedido.

#### Scenario: El total en Bs del ticket coincide con el de la factura

- **WHEN** se registra un pedido en el PdV con compania en USD y moneda alterna VES, con una tasa
  del dia que tiene mas decimales que los que muestra la tasa de presentacion, y se factura el
  pedido
- **THEN** el total en Bs mostrado en el ticket es igual al total en Bs de la factura

#### Scenario: La tasa enviada al servidor es la de precision completa

- **WHEN** el PdV exporta el pedido para sincronizarlo
- **THEN** `foreign_inverse_rate` del pedido es la tasa de precision completa de la configuracion
  del PdV, sin redondeo
