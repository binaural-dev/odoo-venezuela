## Why

Tarea 88348 (integra-addons#3401). `binaural_pos_retencion_iva` crea el comprobante de retención de IVA de cliente al facturar desde el Punto de Venta. Ahí la retención se cobra como un método de pago del pedido y su asiento ya paga la factura, así que al publicar el comprobante no hay que crear otro pago. Como `action_post` siempre crea y concilia pagos, y rechaza la retención cuando supera el saldo de la factura, el módulo del PdV tuvo que reimplementar la publicación sin llamar a `super()`. Así se saltan los `action_post` de otros módulos (por ejemplo, `binaural_integration_h` y `_o`, que envían la retención a su API) y se duplican validaciones de la localización.

## What Changes

- `l10n_ve_payment_extension`: nuevo hook `account.retention._skip_retention_payments()`, `False` por defecto. Si devuelve `True`, `action_post` no compara la retención con el saldo de la factura, `_create_payments_from_retention_lines` no crea pagos para esa retención y `_reconcile_all_payments` no la concilia. El resto de la publicación (validaciones, número en la factura, estado) no cambia.
- Pruebas del hook: valor por defecto, rechazo sin el hook, publicación sin pagos, validación del número y lote mixto.

## Impact

- Specs afectadas: `l10n_ve_payment_extension` (requisito nuevo).
- Versión de manifest: `l10n_ve_payment_extension` 19.0.2.2.12.
- Sin cambios de comportamiento para las retenciones existentes: nadie devuelve `True` hasta que `binaural_pos_retencion_iva` lo use (en un cambio posterior de integra-addons#3401).
- Sin migración de datos.
