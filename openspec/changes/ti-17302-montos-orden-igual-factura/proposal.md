## Por qué

Una orden y su factura, por los mismos montos, no daban el mismo total en moneda de la compañía ni en moneda alterna (ticket 17302). Además, cambiar la lista de precios en el formulario de venta escribía los precios en la orden guardada.

## Qué cambia

- Venta, compra y factura usan la misma regla en `account.tax`.
- El `onchange` de la lista de precios recalcula sobre el formulario.
- El apunte de impuesto de una factura en moneda alterna lleva su propio monto.
