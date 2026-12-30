## 1. l10n_ve_pos_mf

- [x] 1.1 `pos.config.mf_unit_base`: caja y compañía en VEF, con máquina fiscal y sin facturación digital
- [x] 1.2 Cálculo en la caja (`static/src/unit_amounts`) y en el servidor (`account.tax`), como montos fijos del motor de impuestos
- [x] 1.3 Marca `mf_unit_base` en `extra_tax_data` al cobrar; las órdenes sin marca conservan sus montos
- [x] 1.4 La factura de la orden lleva los montos fijos y `l10n_ve_accountant` no rehace esas líneas
- [x] 1.5 Versión 19.0.3.5.1

## 2. l10n_ve_pos_mf_self_order

- [x] 2.1 Mismo cálculo en el autopago y al recalcular los precios en el servidor
- [x] 2.2 Versión 19.0.1.2.1

## 3. Pruebas

- [x] 3.1 Python y Hoot con los montos impresos (MF 735, 740, 745, 747 y 748) como valores fijos: orden, factura, cierre, reembolsos, descuento, mínimo fiscal, cantidad fraccionaria, IVA aparte y ventas chicas
- [x] 3.2 Las pruebas nuevas fallan sin el cálculo
- [x] 3.3 La caja y el servidor dan lo mismo en 6.000 órdenes aleatorias
- [x] 3.4 Cobro, factura, reembolso, IGTF, cierre y autopago en una copia de la base de pruebas

## 4. Máquina física

- [x] 4.1 Impresas desde Caja 1 el 30/12/2026: MF 751 a 754 y notas de crédito 77 y 78, iguales a Odoo en base, IVA y total (repetición de MF 747 y 748, mixta con exento, descuento del 10 % y dos reembolsos parciales)
- [x] 4.2 Venta chica con descuento: 3 × 4,26 con 10 %, MF 755, 11,49 en el papel y en Odoo

## 5. Versión 19.0

- [x] 5.1 Llevar el cambio a 19.0
