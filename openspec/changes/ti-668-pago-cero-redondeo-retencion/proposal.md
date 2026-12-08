## Why

Cobranza no puede saldar las facturas que quedan con un residual de 0,01 por el redondeo del cálculo de la retención (p. ej. IVA 114,93 × 75 % = 86,1975, retenido 86,19). Lo nativo es registrar el pago con importe 0,00 y «Marcar como pagado en su totalidad» contra una cuenta de diferencia, pero el sistema respondía «Operación no válida: El importe a pagar no puede ser 0.0.».

Ticket: https://maxcam.odoo.com/odoo/my-tickets/668

Causa: dos guardas de `l10n_ve_accountant` bloqueaban todo importe cero sin mirar si el pago llevaba una diferencia:

- `account.payment.register.action_create_payments` («The amount to pay cannot be 0.0.»).
- `account.payment.action_post` («You cannot confirm a payment with an amount of 0.0…», ticket 15703).

## What Changes

- Wizard: el importe cero se admite solo si `payment_difference_handling = 'reconcile'`, la diferencia de pago no es cero y no hay apuntes en borrador. Con «Mantener abierto» sigue el error.
- `account.payment`: nuevo `_l10n_ve_has_writeoff_lines()`; `action_post` no bloquea el importe cero cuando el asiento tiene una línea de diferencia distinta de cero. Un pago cero sin diferencia (vista de pagos) sigue bloqueado.
- Pruebas: `TestPaymentRegisterZeroAmountWriteoff` en `test_payment_zero_amount.py`.
- Versión de `l10n_ve_accountant`: 19.0.1.1.4.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (pago con importe cero).
- **Código**: `l10n_ve_accountant/wizard/account_payment_register.py`, `l10n_ve_accountant/models/account_payment.py`. Sin migración, vistas ni textos nuevos.
- **Qué ve el usuario**: el pago de 0,00 con «Marcar como pagado en su totalidad» se crea, la diferencia va a la cuenta indicada y la factura queda pagada.
- **Lo que no cambia**: pago cero sin diferencia, importe convertido que redondea a cero (IGTF), excepción de POS.
