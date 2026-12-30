## Why

Una factura de proveedor en USD armada desde el formulario sin guardar entre medias no se podía confirmar. El borrador se guarda primero en VEF y sin proveedor; después, proveedor, moneda USD y líneas con IVA llegan en un mismo guardado. Ese guardado fallaba con «El importe expresado en la moneda secundaria debe ser positivo cuando se carga a la cuenta…» (ticket 17016).

Al crear la línea de CxP, el núcleo calcula su cuenta y asigna `tax_country_id` sobre la factura. La posición fiscal cambió con el proveedor, así que ese campo estaba pendiente de recalcular. La asignación es un `write` sobre la factura y abre un `_sync_dynamic_lines` anidado con el asiento todavía sin CxP. `_distribute_final_real_portion` tomaba todo el asiento como un residuo de redondeo y lo cargaba en la línea de producto: su saldo quedaba en menos el IVA en Bs. con el importe en USD positivo, y saltaba la restricción `_check_amount_currency_balance_sign`.

## What Changes

- `account.move._sync_dynamic_lines`: las facturas del sync quedan marcadas en `_dynamic_lines_in_progress` desde el inicio, no recién al terminar el sync del núcleo. Un sync anidado sobre una factura marcada no reparte; lo hace el sync externo con el asiento completo. Las facturas creadas dentro del sync (sin id al empezar) se reparten al final, como antes.
- `account.move.line._apply_product_real_portion`: no actúa sobre una factura cuyo sync está en curso. Hasta ahora lo frenaba la marca `_real_portion_distributed` que dejaba el reparto anidado; sin él, al volver a confirmar una factura con IVA incluido rehacía la base como `USD × tasa` en lugar de la base en Bs. del IVA incluido.
- Versión 19.0.1.0.63.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (corrección de redondeo multi-moneda).
- **Código**: `l10n_ve_accountant/models/account_move.py`, `l10n_ve_accountant/models/account_move_line.py`.
- **Qué ve el usuario**: la factura de proveedor en USD se confirma aunque proveedor, moneda y líneas se carguen en un solo guardado.
- **Lo que no cambia**: los montos de las facturas que ya se confirmaban. La diferencia de unos 5,64 Bs. entre el total en Bs. y «total USD × tasa» que señala el ticket es por diseño: el IVA se calcula sobre la base en Bs.

## References

- Ticket: https://binaural.odoo.com/odoo/helpdesk/action-389/17016
