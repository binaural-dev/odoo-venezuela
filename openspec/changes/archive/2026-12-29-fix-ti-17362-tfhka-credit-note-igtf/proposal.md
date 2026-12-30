## Why

La nota de crédito total de una factura cobrada en divisas viaja a The Factory HKA con el IGTF en 0, sin formas de pago y con un total menor que el de la factura. El IGTF se cobra con el pago y la nota no tiene uno propio, así que el documento fiscal no devuelve todo lo que la factura informó.

## What Changes

- La nota de crédito total informa el IGTF, el total a pagar y las formas de pago de la factura que revierte, en bolívares y en divisa.
- Los valores salen de lo que se envió a la imprenta para esa factura. Si no se envió o su historial se purgó (a los tres meses), salen del estado actual de la factura en Odoo.
- `montoFacturaAfectada` de cualquier nota de crédito o de débito es el total que se envió con la factura; sin registro, el criterio de la tarea 90430.
- El IGTF y las formas de pago de la nota de crédito parcial no cambian.

## Impact

- **Specs afectadas**: `l10n_ve_invoice_digital`.
- **Código**: `_get_igtf_block`, `_prepare_tax_subtotals`, `_prepare_totals` y `_get_affected_document_amount` en `services/tfhka_document_service.py`.
- **Usuarios**: solo cambia lo que se informa a la imprenta; la nota de crédito en Odoo conserva su total y sus asientos.
- **Sin historial**: si además se rompió la conciliación con el pago, la factura ya no tiene IGTF en Odoo y la nota se emite sin él.
- **Tasa editada a mano en la nota**: el IGTF y los totales siguen siendo los de la factura, pero `tipoCambio` informa la tasa editada, igual que antes.
- **Fuera de alcance**: el IGTF proporcional de una nota parcial y el `tipoTransaccion` del documento.
