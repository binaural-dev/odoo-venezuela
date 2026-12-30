## 1. Precio alterno sin redondear

- [x] 1.1 `res.currency._l10n_ve_foreign_price` (l10n_ve_accountant)
- [x] 1.2 `foreign_price` con `min_display_digits` en `account.move.line` y `sale.order.line`

## 2. Código centralizado

- [x] 2.1 `account.tax._l10n_ve_foreign_amounts` para el subtotal alterno de factura, venta, compra y `l10n_ve_invoice`
- [x] 2.2 Regla del IVA incluido en `account.tax`, usada por la factura y por las líneas de orden

## 3. Diferencias de una unidad

- [x] 3.1 Factura en la moneda alterna: impuesto y término de pago usan `amount_currency`
- [x] 3.2 Orden de venta y compra con IVA incluido: misma base e impuesto que su factura

## 4. Verificación

- [x] 4.1 864 documentos (factura, venta, compra × «Product Price» 2/6 × «Foreign Product Price» 2/4/8 × USD 2/4 dec): ningún monto depende de la precisión; orden = factura
- [x] 4.2 `tax_totals` contra apuntes, totales y factura en 288 documentos: sin diferencias
- [x] 4.3 Pruebas de l10n_ve_accountant, l10n_ve_sale, binaural_purchase, l10n_ve_pos y l10n_ve_invoice: 1256 sin fallas; las 3 nuevas fallan sin el cambio

## 5. Compañía en USD con máquina fiscal

- [x] 5.1 `l10n_ve_account_mf`: los Bs del asiento salen del precio que imprime la máquina
- [x] 5.2 Pruebas: IVA incluido y aparte, descuento, Flag 21, nota de crédito, pago, forma libre, factura en Bs, sucursal y compañía independiente
