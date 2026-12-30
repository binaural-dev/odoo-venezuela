## MODIFIED Requirements

### Requirement: Widget de anticipos pendientes en la factura

Las facturas publicadas con estado de pago `not_paid` o `partial` DEBEN (MUST) exponer en `invoice_outstanding_credits_debits_widget_advance_payment` las líneas no conciliadas del partner comercial cuyo saldo tenga el signo contrario al documento, buscadas sobre las cuentas por cobrar/pagar de la propia factura más las cuentas de anticipo del tipo que corresponde al `move_type` (`liability_current` para `out_invoice` e `in_refund`; `asset_current` para el resto), y conservando solo las líneas que llevan `payment_id_advance` o que están en una cuenta de anticipo y nacen de un pago (la línea tiene `payment_id` o `payment_id_advance`, o su asiento tiene `origin_payment_id`, `origin_payment_advanced_payment_id` o `is_advance_move`), con el monto residual convertido a la moneda de la factura. Una línea de un asiento manual en una cuenta de anticipo, sin pago de origen, NO DEBE (MUST NOT) ofrecerse. El widget estándar de créditos pendientes DEBE (MUST) excluir las líneas de anticipo y los asientos de cruce (`is_advance_move`), y `invoice_has_outstanding` considera ambos widgets. La conversión respeta `keep_alter_value_vef` del pago: los pagos en VEF con la marca se convierten desde `amount_residual` a la fecha del pago (revalorización), y sin la marca desde `amount_residual_currency` a la fecha mayor entre factura y pago; cuando la línea ya está en la moneda de la factura se usa `amount_residual_currency` sin conversión.

#### Scenario: Factura con anticipo disponible

- **WHEN** el partner tiene un anticipo publicado sin conciliar y la factura está publicada con saldo
- **THEN** el widget de anticipos lista la línea con su monto convertido a la moneda de la factura

#### Scenario: Pago VEF con revalorización

- **WHEN** un anticipo en VEF tiene `keep_alter_value_vef` activo
- **THEN** su monto en el widget se convierte desde el residual en VEF con la tasa de la fecha del pago

#### Scenario: Asiento manual en una cuenta de anticipo

- **WHEN** el contacto de la factura tiene un asiento manual publicado, sin pago, en una cuenta de anticipo, y además un anticipo real publicado sin conciliar
- **THEN** el widget de anticipos lista la línea del anticipo real y no la del asiento manual
