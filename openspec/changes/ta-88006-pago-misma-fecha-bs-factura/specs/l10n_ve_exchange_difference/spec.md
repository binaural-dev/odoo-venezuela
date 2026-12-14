## ADDED Requirements

### Requirement: Fecha del asiento de diferencia en compras

El asiento interno de diferencial cambiario DEBE (MUST) llevar SIEMPRE la fecha que calcula el asiento nativo (`journal.accounting_date` del core). `l10n_ve_exchange_difference` no sustituye esa fecha por otra (ni por la de la factura ni por la del pago).

> Actualizado: antes el módulo forzaba la fecha de la factura (`_l10n_ve_keep_exchange_entry_date`, retirado). Se retiró porque el asiento de diferencial debe respetar la fecha que calcula el nativo.

#### Scenario: Pago de compra posterior a la factura

- **GIVEN** una factura de proveedor del día 0 pagada el día 3 con diferencial real
- **WHEN** se genera el asiento de diferencial
- **THEN** el asiento queda fechado con la fecha que calcula el nativo para ese cruce

#### Scenario: Re-conciliación en otra fecha

- **WHEN** se vuelve a conciliar en una fecha posterior a la del pago
- **THEN** el asiento sigue la fecha del nativo, igual que con el módulo desinstalado
