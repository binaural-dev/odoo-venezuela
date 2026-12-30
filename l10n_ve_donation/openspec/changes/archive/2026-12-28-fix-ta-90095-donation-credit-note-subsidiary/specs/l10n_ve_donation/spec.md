## ADDED Requirements

### Requirement: REQ-DON-054 · La nota de crédito de una donación conserva la sucursal de la factura

La nota de crédito automática de una factura de donación DEBE (MUST) conservar la sucursal y el diario de la factura (`account_analytic_id`), aunque la sucursal predeterminada del usuario que confirma sea otra, y sus apuntes DEBEN (MUST) llevar la analítica de esa misma sucursal. Aplica cuando `binaural_subsidiary` está instalado: el módulo no depende de él y solo copia la sucursal si el campo existe en `account.move`. Sin la sucursal, `binaural_subsidiary` pone la predeterminada del usuario y rechaza el diario de otra sucursal («La sucursal debe ser igual para el diario y el registro»), y la factura quedaba en borrador sin poder confirmarse.

#### Scenario: Usuario de Caracas confirma una donación de Valencia

- **WHEN** un usuario con sucursal predeterminada Caracas confirma una factura de donación de la sucursal Valencia, con el diario de Valencia
- **THEN** la factura se confirma y la nota de crédito automática queda publicada con la sucursal y el diario de Valencia, y la factura queda revertida

#### Scenario: Analítica de las líneas de la nota

- **WHEN** se revisan los apuntes de la nota de crédito creada
- **THEN** llevan la analítica de la sucursal de la factura y ninguna de otra sucursal

#### Scenario: Misma sucursal del usuario y de la factura

- **WHEN** se confirma una factura de donación de la sucursal predeterminada del usuario
- **THEN** funciona como antes: la nota queda con esa sucursal

#### Scenario: Sin sucursales instaladas

- **WHEN** se confirma una factura de donación en una base sin `binaural_subsidiary`
- **THEN** se confirma sin error por el campo que no existe
