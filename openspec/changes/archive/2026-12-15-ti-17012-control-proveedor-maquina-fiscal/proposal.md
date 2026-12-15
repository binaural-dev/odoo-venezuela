## Why

Ticket 17012: el sistema deja confirmar dos facturas del mismo proveedor con el mismo Número de Control (00-78956, BILL/2026/0290 y BILL/2026/0291).

La regla venía del ticket 16607 (PR #1636): solo era duplicado si coincidían proveedor + número de factura + Número de Control. Se hizo para los clientes que escribían el serial de la máquina fiscal del proveedor como Número de Control (Donarca, ticket 16404; Solsica, ticket 16480), que se repite en todas sus facturas. Con esa excepción, una factura de forma libre repetida solo se bloquea si también repite el número de factura.

Según el área fiscal (Providencia SNAT/2011/00071), las facturas de máquina o impresora fiscal no tienen Número de Control: el campo va vacío y en el libro la columna queda en blanco. Los clientes escribían el serial porque el Libro de Compras descartaba las facturas sin Número de Control.

## What Changes

- `l10n_ve_invoice`, facturas y notas de crédito de proveedor (`_get_vendor_duplicate_key`, `_get_repeated_vendor_bill`, `_check_vendor_correlative_before_post`):
  - con Número de Control: duplicado = mismo proveedor + mismo control, sin importar el número de factura, en todo el árbol de la matriz;
  - sin Número de Control (máquina fiscal): duplicado = mismo proveedor + mismo número de factura (`name`) entre las que tampoco tienen control.
- Nuevo mensaje para el duplicado sin control. Ayuda del campo «Número de control»: se deja vacío en facturas de máquina fiscal.
- Libro de Compras: deja de exigir Número de Control; la columna sale en blanco. El Libro de Ventas no cambia.
- `l10n_ve_payment_extension`: el XML de ISLR no falla con facturas sin Número de Control.
- Versiones: `l10n_ve_invoice` 19.0.1.0.34, `l10n_ve_payment_extension` 19.0.2.2.15.

## Impact

- Specs: `l10n_ve_invoice` (unicidad del número de control y dominio de los libros).
- Las facturas ya confirmadas con el serial repetido no se tocan, pero una nueva factura de ese proveedor con el mismo serial se bloquea: hay que avisar a los clientes que dejen el control vacío en las facturas de máquina fiscal.
- Pendiente con el área fiscal: qué va en el TXT de retenciones de IVA cuando la factura no tiene Número de Control (hoy sale vacío).
