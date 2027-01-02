## ADDED Requirements

### Requirement: Tasa de la caja en la lista de pedidos

`pos.order` DEBE (MUST) exponer `foreign_currency_inverse_rate` («Tasa»), calculado y guardado con 4 decimales, que muestra la tasa con la que la caja cobró el pedido escrita como la tasa del día en Contabilidad: el resultado de `res.currency.rate.compute_inverse_rate` (`l10n_ve_rate`) con la compañía del pedido aplicado a `foreign_currency_rate` (invertida cuando la moneda alterna es USD, tal cual con otra moneda). Un pedido sin tasa DEBE (MUST) mostrar 0 sin lanzar error. El campo DEBE (MUST) depender solo de `foreign_currency_rate`, de modo que cambiar después la moneda alterna de la compañía no reescribe la tasa de los pedidos ya hechos. La lista de pedidos DEBE (MUST) ofrecerlo como columna opcional (oculta por defecto) después de «Monto Alterno», y la búsqueda DEBE (MUST) ofrecer «Agrupar por › Tasa». Al actualizar desde una versión anterior, la migración `19.0.1.36.0/pre-10` DEBE (MUST) crear la columna y llenarla por SQL con la misma regla, sin recalcular pedido por pedido, y NO DEBE (MUST NOT) correr en una instalación nueva.

#### Scenario: Moneda alterna USD

- **WHEN** un pedido tiene `foreign_currency_rate` 0.001087 y la moneda alterna de su compañía es USD
- **THEN** la «Tasa» es 919,9632 (Bs por dólar)

#### Scenario: Otra moneda alterna

- **WHEN** la moneda alterna de la compañía no es USD
- **THEN** la «Tasa» es igual a `foreign_currency_rate`

#### Scenario: Pedido sin tasa

- **WHEN** `foreign_currency_rate` es 0
- **THEN** la «Tasa» es 0

#### Scenario: Cambio posterior de la moneda alterna

- **WHEN** la compañía cambia su moneda alterna después de registrar pedidos
- **THEN** la «Tasa» de esos pedidos no cambia

#### Scenario: Actualización con pedidos existentes

- **WHEN** se actualiza el módulo desde una versión anterior a 19.0.1.36.0
- **THEN** todos los pedidos existentes quedan con su «Tasa» calculada con la misma regla
