## Why

La nota de crédito de una factura con términos de pago de varias cuotas (p. ej. «30% ahora, el resto en 60 días») fallaba con «El asiento no está balanceado». El asiento original estaba balanceado; el que fallaba era el de la nota de crédito.

Causa: la reversión de `account` solo copia saldos (`balance`, `amount_currency`) que ya cuadraban. Pero mientras la nota de crédito se crea, `_sync_dynamic_lines` ejecuta dos veces la distribución de la porción real (`_distribute_final_real_portion`) sobre un asiento a medio armar (líneas de producto sin balance, cuotas sin sincronizar). La segunda ejecución parte del estado dañado, reparte un monto enorme sobre las cuotas y deja una inflada. Solo se manifiesta con 2 o más cuotas.

## What Changes

- `_reverse_moves` de `account.move` crea la reversión con el contexto `skip_real_portion_distribution`; `_distribute_final_real_portion` no reparte mientras ese contexto esté activo. Los registros devueltos vuelven al entorno original (el contexto no se filtra).
- Sin umbral por monto: no se toca el reparto de redondeo de ningún otro flujo, para ninguna moneda ni tasa.
- Pruebas: `test_reversal_payment_term_balance.py` (venta y compra; USD, EUR y moneda de la compañía; 1, 2 y 3 cuotas y términos con monto fijo + porcentajes; fecha de reversión distinta; asistente de reversión; el reparto de redondeo en USD se sigue absorbiendo fuera de la reversión).
- Versión de `l10n_ve_accountant`: 19.0.1.0.50.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (reversión de facturas).
- **Código**: `l10n_ve_accountant/models/account_move.py`. Sin migración, vistas ni textos nuevos.
- **Qué ve el usuario**: la nota de crédito se crea balanceada para cualquier factura, moneda y combinación de términos de pago.
- **Lo que no cambia**: el reparto de la porción real en facturas normales y la reversión de asientos de diferencial alterno.
