## Why

Una factura en divisa (p. ej. USD con la compañía en VEF) con descuento % en alguna línea no se creaba si la compañía tenía configurada la cuenta de asignación de descuentos: fallaba con «El asiento no está balanceado» o, con otros montos, con el constraint de signo entre `balance` y `amount_currency`. Sin descuento, o sin esa cuenta, la misma factura se creaba bien. Pasa en ventas (también al facturar un pedido de venta) y en compras.

Causa: el núcleo crea las líneas dinámicas en este orden: IVA, luego las líneas de descuento de la cuenta de asignación y al final la condición de pago. `_sync_tax_lines` borra la marca `_real_portion_distributed` al terminar el IVA, y la creación de las líneas de descuento abre un `_sync_dynamic_lines` anidado (en un `create` la factura no queda en `_dynamic_lines_in_progress` porque entra sin id). Ese sync anidado ejecuta `_distribute_final_real_portion` sin condición de pago: `_distribute_invoice_real_portion` toma como residuo el monto completo de la condición de pago que aún no existe, lo reparte sobre las líneas de producto y descuento y marca la factura como repartida. Cuando se crea la condición de pago, la marca impide corregirlo y el asiento queda descuadrado.

## What Changes

- `_distribute_final_real_portion` no reparte ni marca como repartida una factura que todavía no tiene línea de condición de pago. El sync que la completa hace el reparto, que solo ajusta el redondeo sobre la condición de pago.
- Pruebas en `tests/test_real_portion.py`: factura de venta en USD con 10 %, 3,33 % y 25 % de descuento; factura de compra con la cuenta de asignación de ingresos; facturación de un pedido de venta desde el asistente. Fallan sin el cambio y pasan con él.
- Versión de `l10n_ve_accountant`: 19.0.1.0.70.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (el reparto de la porción real corre con el asiento completo).
- **Código**: `l10n_ve_accountant/models/account_move.py`. Sin migración, vistas ni textos nuevos.
- **Qué ve el usuario**: la factura en divisa con descuento se crea y se confirma con la cuenta de asignación de descuentos configurada.
- **Lo que no cambia**: el reparto de redondeo de las facturas completas y de los asientos que no son facturas.
