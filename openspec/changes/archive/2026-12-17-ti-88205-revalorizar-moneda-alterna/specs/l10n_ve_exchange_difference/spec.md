# Spec delta: l10n_ve_exchange_difference (tarea 88205)

## ADDED Requirements

### Requirement: El asiento de diferencial lleva la fecha que calcula el nativo

El asiento interno de diferencial cambiario SHALL llevar siempre la fecha que calcula el asiento nativo (`journal.accounting_date` del core). `l10n_ve_exchange_difference` SHALL NOT sustituirla por la de la factura ni por la del pago: se retira `_l10n_ve_keep_exchange_entry_date`, que forzaba la fecha de la factura en compras (regla del change `ta-88006-pago-misma-fecha-bs-factura`, que se deja sin editar). El diferencial alterno de los anticipos en Bs pasa por este mismo asiento.

#### Scenario: Pago de compra posterior a la factura

- **GIVEN** una factura de proveedor del día 0 pagada el día 3 con diferencial real
- **WHEN** se genera el asiento de diferencial
- **THEN** el asiento queda con la fecha que calcula el nativo para ese cruce, igual que con el módulo desinstalado
