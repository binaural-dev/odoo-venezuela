## Why

El envío a The Factory HKA identificaba el impuesto por el nombre del grupo (`IVA 8%`, `IVA 16%`, `IVA 31%`, `Exento`, `IVA 0%`). Ese nombre se traduce y cada cliente lo puede cambiar: en una base con el plan venezolano en inglés los grupos se llaman «VAT 0%» y «VAT 8%», y la factura quedaba en Error de datos con «The tax group VAT 0% has no TFHKA equivalent configured». Con el grupo renombrado a «IVA 0%» la misma factura se aceptaba (tarea 90429, hallazgo HT-03 de la validación V20).

El mismo nombre decidía qué base es exenta (`montoExentoTotal`) y el monto exento de la factura afectada en la retención; con otro nombre, la base exenta se reportaba como gravada y la retención mandaba `montoExento` en cero.

## What Changes

- `tfhka.service.base` resuelve la alícuota de cada grupo de `tax_totals` con sus impuestos (`involved_tax_ids`): todos porcentuales y de la misma alícuota. El código sale de la alícuota: 0 → `E`, 8 → `R`, 16 → `G`, 31 → `A`, igual que ya se hacía en los ítems.
- El nombre en español queda solo como respaldo para un grupo que no trae sus impuestos o cuyos impuestos tienen alícuotas distintas.
- `impuestosSubtotal`, la separación exento/gravado de los totales y `montoExento` de la retención usan esa resolución. Un grupo que no se resuelve sigue deteniendo la digitalización con el mismo error de datos.
- La alícuota del IGTF no cambia (se sigue buscando por el nombre que le da `l10n_ve_igtf`).

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (se modifica el requisito «Conjunto cerrado de grupos y alícuotas de impuesto admitidos»).
- Código: `l10n_ve_invoice_digital/services/tfhka_service_base.py`, `services/tfhka_document_service.py`, `services/tfhka_retention_service.py`.
- Las bases con los nombres en español no cambian de comportamiento: el payload es el mismo. Ya no hace falta renombrar los grupos como solución temporal.
