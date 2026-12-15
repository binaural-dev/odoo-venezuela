## Why

Ticket https://binaural.odoo.com/odoo/helpdesk/action-389/16747 (#16785): al pulsar «Agregar Comisión»
(módulo `binaural_third_party_invoice`) el borrador en USD quedaba con la marca «Pagado». No es del módulo
de terceros: pasa con `l10n_ve_accountant` solo, al escribir cualquier línea con `write` sobre un borrador
en moneda foránea con la compañía en VEF, en una petición nueva (sin caché).

Causa (dependencia circular):

1. En un borrador, `_compute_amount` del núcleo calcula `amount_residual` como
   `tax_totals.total_amount_currency + conciliado`.
2. En el flush tras el `write`, `foreign_total_billed` lee `tax_totals`; calcularlo entra a
   `account.tax._get_tax_totals_summary`, que leía `record.amount_total_signed`
   (`account_tax.py`, total en VES).
3. `amount_total_signed` seguía pendiente de recalcular: leerlo dispara `_compute_amount` en reentrada.
4. Ese `_compute_amount` lee `tax_totals`, que está protegido (en pleno cálculo) y llega vacío: el total
   es `None`, `amount_residual` queda en 0,00 y `payment_state` pasa a `paid`.

Por qué no pasa al crear la factura en el formulario, ni cuando viene de una OV/OC, ni al agregar una línea
desde el formulario: en `create` (formulario y `_create_invoices` de ventas y compras) y en el guardado del
formulario, los montos ya se calcularon antes de que `tax_totals` empiece (`amount_total_signed` no está
pendiente) y la lectura es limpia. Solo un `write` suelto, sin lecturas previas de montos, llega al flush
con `amount_total_signed` pendiente. Se verificó trazando `_compute_amount`: solo el `write` tiene una
llamada con `tax_totals` protegido.

## What Changes

- `account.tax._get_tax_totals_summary` (`l10n_ve_accountant/models/account_tax.py`): el total en VES de una
  factura se obtiene sumando el `balance` de las líneas de producto, impuesto y redondeo (las mismas que
  suma `_compute_amount`), sin leer `amount_total_signed`. El valor es el mismo; desaparece la reentrada.
- Pruebas `Form` en `tests/test_draft_residual_after_line_write.py`, que corren sin el módulo de terceros:
  el `write` de un botón falla sin el cambio (`paid` en vez de `not_paid`); la línea agregada desde el
  formulario, la factura creada en el formulario y la creada con líneas juntas como las de una OV/OC pasan
  antes y después (dejan constancia de que ahí no ocurre).
- Versión del módulo `19.0.1.0.51` → `19.0.1.0.52`.

## Capabilities

### Modified Capabilities

- `l10n_ve_accountant`: el residual y el estado de pago de un borrador en moneda foránea no cambian al
  escribir líneas.
