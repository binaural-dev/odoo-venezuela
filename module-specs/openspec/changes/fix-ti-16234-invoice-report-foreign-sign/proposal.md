## Why

En el reporte de análisis de facturas (`account.invoice.report`) los montos en moneda alterna (`foreign_subtotal` y `foreign_price_total`) no seguían el mismo signo que `price_subtotal` y `price_total`: las notas de crédito de cliente, las facturas de proveedor y los recibos de proveedor sumaban en positivo dentro de los totales en moneda alterna, distorsionando el análisis.

## What Changes

- `account.invoice.report` aplica a `foreign_subtotal` y `foreign_price_total` el mismo factor de signo que Odoo usa para los importes en moneda base (-1 para `in_invoice`, `out_refund` e `in_receipt`; +1 para el resto).
- Se agrega una prueba que cubre los cuatro tipos de documento (`out_invoice`, `out_refund`, `in_invoice`, `in_refund`).

## Impact

- Módulo: `l10n_ve_accountant` (reporte `account.invoice.report`).
- Sin cambios de datos ni migración: el reporte es una vista SQL que se recalcula al actualizar el módulo.
- Usuarios: quienes consultan Contabilidad > Reportes > Análisis de facturas verán los totales en moneda alterna coherentes con los de moneda base.
- La spec completa de `l10n_ve_accountant` queda como deuda en una tarea aparte.
