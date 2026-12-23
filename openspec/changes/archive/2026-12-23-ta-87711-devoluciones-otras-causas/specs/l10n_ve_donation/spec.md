## MODIFIED Requirements

### Requirement: REQ-DON-007 · Las donaciones sin pedido no se devuelven

La devolución de la entrega de un pedido de donación NO DEBE (MUST NOT) conservar el motivo 'Donación'; toma 'Otras causas' por defecto del asistente de devolución de `l10n_ve_stock_account`. La devolución de una entrega que no es de donación también toma 'Otras causas'.

#### Scenario: Devolución de la entrega de un pedido de donación

- **WHEN** se devuelve la entrega validada de un pedido de donación con el motivo 'Donación'
- **THEN** la devolución se crea con 'Otras causas' (el motivo de la entrega no cambia)
