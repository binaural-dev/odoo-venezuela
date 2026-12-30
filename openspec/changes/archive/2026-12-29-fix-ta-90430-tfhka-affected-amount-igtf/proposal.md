## Why

El JSON de la nota de crédito y de la nota de débito llevaba `montoFacturaAfectada` 11.374,50 cuando la factura afectada sumaba 11.043,20: exactamente un 3 % más (11.043,20 × 1,03). Las facturas no tenían IGTF (`totalIGTF` 0) y una de ellas ni siquiera tenía pagos. The Factory aceptó los dos documentos, así que el error quedaba en el documento fiscal (tarea 90430, hallazgo HT-04 de la validación V20).

En 19.0 el mismo error apareció al validar el ticket 17363: la nota de crédito de una factura en bolívares de 58.000,00, sin pago en divisa, llevaba `montoFacturaAfectada` 59.740,00. Por eso se trae a la rama de ese ticket, en un commit aparte.

`_get_affected_document_amount` leía siempre `amount_total_igtf` / `foreign_amount_total_igtf` de `tax_totals`. `l10n_ve_igtf` publica esas claves también cuando no hay pagos en divisa: si `bi_igtf` es 0 toma todo el total como base de un IGTF *sugerido* (el que se muestra en la factura por cobrar), y el total con IGTF queda 3 % mayor.

## What Changes

- `tfhka.document.service._get_affected_document_amount` toma el total con IGTF solo cuando la factura afectada tiene IGTF cobrado (`tax_totals["igtf"]["apply_igtf"]`, el mismo criterio de `_get_igtf_block`). Si no, toma su total: `amount_total_signed` cuando el documento va en la moneda de la compañía y `amount_total` en otro caso, convertido si hace falta.
- Con IGTF cobrado no cambia nada: se sigue enviando el total con IGTF, que es lo que pagó el cliente.
- No se toca `l10n_ve_igtf`: el IGTF sugerido es intencional para la factura por cobrar.

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (nuevo requisito: monto de la factura afectada en NC y ND).
- Código: `l10n_ve_invoice_digital/services/tfhka_document_service.py`.
- Las NC/ND ya emitidas no se corrigen: el cambio aplica a los documentos que se digitalicen desde ahora.
