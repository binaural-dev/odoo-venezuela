## Why

Seguimiento del ticket 16185 (retención de IVA en facturas en USD que descontaba 0,01 menos y dejaba la factura abierta por un céntimo).

El 16185 corrigió la causa hacia adelante (odoo-venezuela #1571, integra-addons #3187): llegó a producción de MAXCAM con el despliegue a `release` del 30/11/2026 (odoo-venezuela `19.0.4.6.0-alpha.13`, maxcam-ext #725). En la BD de MAXCAM la última retención que se quedó corta es del 30/11 a las 19:21 UTC, antes de ese deploy, y desde entonces no aparecen casos nuevos. El ticket dejó explícito que **no corrige los residuos de 0,01 que ya existen**: eso iba con un ajuste aparte.

El ajuste aparte es una acción de servidor en la BD del cliente («Cerrar céntimo de la retención por diferencia en pago»). Es estricta a propósito: solo cierra lo que puede probar que viene de la retención. Medido en la BD de MAXCAM (08/12/2026, transacción revertida) sobre las 165 facturas de cliente en USD «Pagado parcialmente» con residual de hasta 0,02 USD:

| Grupo | Facturas |
|---|---|
| La acción las cierra | 63 |
| Rechazadas: «residual inconsistente» (0,00 Bs / 0,01 USD) | 46 |
| Rechazadas: «no tiene retención emitida» | 37 |
| Rechazadas: «le falta pagar base imponible» (tasa dividida) | 10 |
| Rechazadas: «el residual no es el céntimo de la retención» | 8 |
| Rechazadas: «tiene retenciones por emitir/aplicar» | 1 |

Para las 102 rechazadas, Cobranza intenta el camino nativo de Odoo: pago de 0,00 con «Marcar como pagado en su totalidad» contra una cuenta de diferencia (ticket del portal de MAXCAM #668). Ese camino lo bloqueaban dos guardas de esta localización: «El importe a pagar no puede ser 0.0.» y «You cannot confirm a payment with an amount of 0.0…» (ticket 15703).

## What Changes

- Wizard: el importe cero se admite solo si `payment_difference_handling = 'reconcile'`, la diferencia de pago no es cero y no hay apuntes en borrador. Con «Mantener abierto» sigue el error.
- `account.payment`: nuevo `_l10n_ve_has_writeoff_lines()`; `action_post` no bloquea el importe cero cuando el asiento tiene una línea de diferencia distinta de cero. Un pago cero sin diferencia (vista de pagos) sigue bloqueado.
- Pruebas: `TestPaymentRegisterZeroAmountWriteoff` en `test_payment_zero_amount.py`.
- Versión de `l10n_ve_accountant`: 19.0.1.1.5.

Con el cambio, en la misma medición el pago manual cierra 98 de las 102 rechazadas. Las 4 restantes son notas de entrega operativas: hay que usar el diario operativo «O- DIFERENCIAS EN PAGO COBRANZA», como ya exige el sistema.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (pago con importe cero).
- **Código**: `l10n_ve_accountant/wizard/account_payment_register.py`, `l10n_ve_accountant/models/account_payment.py`. Sin migración, vistas ni textos nuevos.
- **Qué ve el usuario**: el pago de 0,00 con «Marcar como pagado en su totalidad» se crea, la diferencia va a la cuenta indicada y la factura queda pagada. Si la factura debía 0,00 Bs, Odoo genera además el asiento de diferencia en cambio y el efecto neto en Bs es 0.
- **Lo que no cambia**: pago cero sin diferencia, importe convertido que redondea a cero (IGTF), excepción de POS.
- **Decisión de Producto**: el pago manual no aplica las validaciones de la acción de servidor. Permite cerrar también residuos que no vienen de la retención (37), casos de tasa dividida con base imponible pendiente (10) o con retenciones en borrador (1). Ver la sección de decisiones del PR.
