## Why

En los asientos que no son facturas (pagos, cobros, asientos manuales) cada apunte convierte su balance en Bs a la moneda alterna y lo redondea por su cuenta. Con 3 o más líneas valoradas a la tasa, la suma de las líneas redondeadas puede diferir en uno o más céntimos del redondeo de la suma: el asiento cuadra en Bs y no en la moneda alterna. Con 2 líneas el redondeo se cancela. Pasa en pagos en Bs con diferencia cancelada (write-off), asientos manuales de varias líneas y pagos en EUR con IGTF y USD como alterna. En la base de Maxcam (copia de producción al 08/12/2026), 2.707 de 44.130 pagos en Bs no cuadran en USD. (Ticket #16986; antes #16410, grupo D.)

## What Changes

- `l10n_ve_accountant`: `_get_non_invoice_foreign_value` registra el valor alterno **sin redondear** de cada apunte que valora a la tasa, y `_compute_foreign_debit_credit` llama al final a `_balance_foreign_rounding`, que reparte la diferencia entre la suma redondeada y el redondeo del total exacto, de a una unidad de la moneda, empezando por las líneas a las que el redondeo les quitó más (mayor resto).
- `_can_absorb_foreign_rounding` decide qué líneas pueden recibir el resto por el papel de la cuenta, no por la marca `reconcile` (el plan `l10n_ve` marca como conciliables 264 de 266 cuentas, incluidas las de diferencial cambiario 9113006 y 9212003). Nunca lo absorben banco o caja, CxC, CxP, las cuentas de anticipo, las del diario (principal, transitoria, pagos o cobros pendientes) ni las de origen y destino del pago: su monto alterno se concilia contra la factura o el extracto, y un céntimo movido ahí volvería como un asiento de diferencia en cambio.
- Las dependencias de `_compute_foreign_debit_credit` suman `move_id.line_ids.*` (debe, haber, cuenta, ajustes manuales, `not_foreign_recalculate`) para que el reparto se recalcule con todo el asiento.
- Versión de `l10n_ve_accountant`: 19.0.1.0.64. Sin textos nuevos ni migración.

Reemplaza el método de #1746 (`ti-16410-redondeo-moneda-alterna-asientos`: diferencia al apunte de mayor importe y cuadre contra las líneas fijas con tolerancia). Este solo mira las líneas que él mismo valora a la tasa y no adivina si una diferencia contra una línea fija es redondeo o tasa real.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (requisito nuevo «Los asientos que no son facturas cuadran en moneda alterna»).
- **Código**: `l10n_ve_accountant/models/account_move_line.py`.
- **No cambia** ningún importe en la moneda de la compañía, ni las líneas en la moneda alterna, con ajuste manual o con `not_foreign_recalculate`. Una compañía sin moneda alterna usa el `_convert` de antes.
- **No cubre**: líneas de valor fijo que vienen de otra tasa (la diferencia es real y queda a la vista); asientos donde todas las líneas valoradas a la tasa son de cuentas que se concilian (quedan como antes); asientos ya publicados, que no se corrigen solos (haría falta un script, a decidir por Producto).

## References

- Ticket: https://binaural.odoo.com/odoo/helpdesk/action-389/16986
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1762
