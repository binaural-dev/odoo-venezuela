## ADDED Requirements

### Requirement: La importación de facturas valida la tasa de cambio

Al importar facturas desde el asistente de importación, la Tasa de cambio (`invoice_currency_rate`) DEBE (MUST) ser una tasa registrada, y si no lo es, la importación DEBE bloquearse. En una factura en la moneda de la compañía la tasa debe ser 1. En otra moneda debe coincidir con la tasa registrada en la fecha de la factura. También DEBE existir una tasa registrada en esa fecha para la moneda de la factura y para la moneda alterna de la compañía. Una celda de tasa vacía se toma como la tasa registrada.

#### Scenario: Factura en la moneda de la compañía con tasa distinta de 1

- **GIVEN** un archivo con una factura en Bs y la Tasa de cambio 349,9272
- **WHEN** se pulsa Probar o Importar en el asistente
- **THEN** aparece el aviso «La Tasa de cambio (349.9272) debe ser 1…» y no se crea ninguna factura

#### Scenario: Factura en otra moneda con una tasa que no es la registrada

- **GIVEN** una factura en USD con una tasa que no corresponde a la registrada en su fecha
- **WHEN** se importa
- **THEN** el aviso muestra la tasa registrada y no se crea ninguna factura

#### Scenario: Compañía en USD y factura en Bs con una tasa cercana a la registrada

- **GIVEN** una compañía en USD con Bs como moneda alterna y la tasa 349,9272 registrada en la fecha de la factura
- **WHEN** se importa una factura en Bs con la Tasa de cambio 349,90
- **THEN** la importación se bloquea: la tasa y su inversa deben coincidir con las registradas con la precisión «Tasa», sea cual sea la moneda de la compañía

#### Scenario: Falta la tasa del día

- **GIVEN** una factura cuya fecha no tiene tasa registrada para su moneda o para la moneda alterna
- **WHEN** se importa
- **THEN** el aviso pide registrar la tasa y no se crea ninguna factura

#### Scenario: Varias facturas y una sola con problema

- **GIVEN** un archivo con dos facturas y solo la primera con la tasa mal
- **WHEN** se pulsa Probar
- **THEN** el aviso señala solo la fila de la primera, y no se importa ninguna

#### Scenario: Celda vacía o sin columna

- **WHEN** la columna de tasa está vacía o no existe
- **THEN** la factura toma la tasa registrada (1 en la moneda de la compañía)

### Requirement: El asistente de importación no ofrece los campos de moneda alterna calculados

En facturas y sus líneas, el asistente de importación NO DEBE (MUST NOT) ofrecer:
- los campos `foreign_*`, salvo `foreign_debit_adjustment` y `foreign_credit_adjustment`;
- `manually_set_rate`, `last_foreign_rate` y `not_foreign_recalculate`;
- los `l10n_ve_exchange_foreign_*`.

Esos campos se calculan a partir de los montos nativos o solo los asigna el código.

#### Scenario: Columna de un campo alterno calculado

- **GIVEN** un archivo con la columna `invoice_line_ids/foreign_price`
- **WHEN** se carga en el asistente
- **THEN** la columna queda sin campo asociado, y la factura importada tiene los montos alternos calculados

#### Scenario: Otros modelos

- **WHEN** se importa un modelo distinto de facturas y apuntes
- **THEN** sus campos `foreign_*` se siguen ofreciendo
