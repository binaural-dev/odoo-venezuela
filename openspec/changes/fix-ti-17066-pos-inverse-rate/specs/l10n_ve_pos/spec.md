## ADDED Requirements

### Requirement: Tasa de la linea POS en la misma unidad que init_conversion_rate

Al recargar una linea de orden POS (desde el servidor o desde el almacenamiento local del
navegador), el POS DEBE calcular `foreign_price` con la tasa inversa de la orden
(`foreign_inverse_rate`) en moneda base Bs, sin alterar el significado de
`foreign_currency_rate` (tasa Bs/USD). El POS NO DEBE usar `foreign_currency_rate` como
multiplicador de `foreign_price`.

#### Scenario: Borrador recargado en base Bs

- **WHEN** se recarga un borrador compartido con `foreign_inverse_rate` 0,0012863 y se edita el
  precio de una linea a 27.476,00
- **THEN** `foreign_price` queda en 35,34 aproximadamente y no en 21.360.000

#### Scenario: Exportacion de la linea desde el servidor

- **WHEN** el servidor exporta una linea de una orden con `foreign_inverse_rate` definido
- **THEN** la linea trae `foreign_inverse_rate` igual al de la orden y `foreign_currency_rate`
  conserva el valor Bs/USD de la orden

#### Scenario: Orden sin tasa inversa

- **WHEN** el servidor exporta una linea de una orden con `foreign_inverse_rate` en 0
- **THEN** la exportacion no falla y el POS usa la tasa del dia

#### Scenario: Reembolso

- **WHEN** se reembolsa una linea de una orden en base Bs
- **THEN** la linea de reembolso usa la tasa inversa de la linea original
