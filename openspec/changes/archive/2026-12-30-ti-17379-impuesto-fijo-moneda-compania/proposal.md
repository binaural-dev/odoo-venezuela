## Why

El núcleo toma el monto de un impuesto fijo en la moneda de la línea y `account.tax` no tiene campo de moneda. Con un impuesto fijo en Bs, la columna alterna mostraba el número en Bs como dólares y una factura en divisa lo cobraba como divisa.

## What Changes

- Para compañías con país fiscal Venezuela, el monto fijo se toma siempre en moneda de la compañía y se convierte con la tasa del documento.
- Cubre facturas de cliente y proveedor, sus notas de crédito, órdenes de venta y la línea de impuesto del asiento.
- Sin campos nuevos, migraciones ni cambios de vistas.

## Impact

- **Specs afectadas**: `l10n_ve_accountant`, `l10n_ve_sale`.
- **Lo que no cambia**: los asientos ya publicados; el Punto de Venta, que calcula los impuestos aparte.

## References

- Ticket: https://binaural.odoo.com/odoo/helpdesk.ticket/17379
