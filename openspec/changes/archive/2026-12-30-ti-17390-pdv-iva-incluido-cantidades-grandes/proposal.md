## Why

En el PdV, con el IVA incluido en el precio y cantidades grandes, el total cobrado no era el que imprime la máquina fiscal (ticket 17390). En Caja 1, 1.000 × 4,25 al 8 % se cobraron en 4.250,00 y el papel dice 4.250,02 (MF 747); 5.000 × 4,26 al 16 % se cobraron en 21.300,00 y el papel dice 21.299,92 (MF 748). La MF le quita el IVA a cada unidad, redondea esa base a 4 decimales y la multiplica por la cantidad; el PdV divide el total una sola vez. Es la misma diferencia que `ti-17390-mf-iva-incluido-cantidades-grandes` corrigió en Contabilidad.

## What Changes

- `l10n_ve_pos_mf`: en las cajas en Bs que imprimen por máquina fiscal, una orden con IVA incluido se valora como el papel. El mismo cálculo corre en la caja (JS) y en el servidor (Python), dentro del motor de impuestos del core y con sus montos fijos (`manual_tax_amounts`), así que pantalla, pago exigido, orden, factura y cierre dan el mismo total.
- `pos.config.mf_unit_base` (calculado, sin almacenar) dice si la caja aplica. Al cobrar, cada línea queda marcada en `extra_tax_data`: el servidor valora la orden por esa marca y no por la configuración, de modo que una orden cobrada antes del cambio conserva sus montos.
- La factura de la orden lleva esos montos fijos en `extra_tax_data`, y `l10n_ve_accountant` no rehace la base de esas líneas mientras no se editen.
- `l10n_ve_pos_mf_self_order`: el autopago con máquina fiscal usa el mismo cálculo, también al recalcular los precios en el servidor.
- Pruebas en Python y Hoot con los montos impresos como valores fijos.
- Versiones: `l10n_ve_pos_mf` 19.0.3.5.1 y `l10n_ve_pos_mf_self_order` 19.0.1.2.1. Sin columnas nuevas ni migración.

## Impact

- **Specs afectadas**: `l10n_ve_pos_mf`.
- **Lo que cambia para el usuario**: con IVA incluido, el total de una orden puede diferir en céntimos de precio × cantidad, porque es el que sale en el papel. Pasa con cantidades grandes, y también con un descuento por línea, porque la máquina recibe el unitario ya descontado a 2 decimales. Ahí la diferencia crece con la cantidad: 1.000 × 4,26 con 10 % pasa de 3.834,00 a 3.829,97 (MF 754).
- **Lo que no cambia**: las órdenes solo con IVA aparte o exentas, los montos alternos (salen del total de la orden o de `foreign_price`) y el total de las órdenes sin descuento de hasta 76 unidades en total, con cantidades enteras y precios de 2 decimales. En esas, la base y el IVA pueden moverse 0,01 entre sí.
- **Fuera del cambio**: las cajas en otra moneda (cobran en la suya y solo convierten a Bs), el autopago sin máquina, las cajas con facturación digital y las órdenes operativas.
- **Límite**: la regla se confirmó con el Flag 21 en 00.
