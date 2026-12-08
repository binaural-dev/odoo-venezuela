## MODIFIED Requirements

### Requirement: No se puede confirmar un pago con importe cero

`account.payment.action_post` DEBE (MUST) lanzar `UserError` cuando algún pago a confirmar tiene importe cero (según la precisión de su moneda), antes de generar o publicar el asiento, salvo que el asiento del pago tenga una línea de diferencia (write-off) distinta de cero. `account.payment.register.action_create_payments` DEBE (MUST) lanzar `UserError` con importe cero salvo que el wizard salde el residual completo como diferencia: «Marcar como pagado en su totalidad» (`payment_difference_handling = 'reconcile'`), con diferencia de pago distinta de cero y sin apuntes en borrador. (Antes: ambas guardas bloqueaban todo importe cero.)

#### Scenario: Saldar con importe 0.0 el céntimo del redondeo de una retención

- **GIVEN** una factura con retención cuyo residual es 0,01 por el redondeo de la retención
- **WHEN** se registra el pago con `account.payment.register` con importe 0.0, «Marcar como pagado en su totalidad» y una cuenta de diferencia
- **THEN** se crea y confirma un pago cuyo asiento lleva la diferencia de 0,01 en la cuenta indicada, y la factura queda pagada

#### Scenario: Importe 0.0 dejando el residual abierto

- **WHEN** se registra el pago con `account.payment.register` con importe 0.0 y «Mantener abierto»
- **THEN** se lanza `UserError` («El importe a pagar no puede ser 0.0.») y la factura conserva su saldo
