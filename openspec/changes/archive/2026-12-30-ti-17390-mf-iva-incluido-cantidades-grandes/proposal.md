## Why

Con el IVA incluido en el precio y cantidades grandes, el total que imprime la máquina fiscal (MF) no era el del asiento (ticket 17390): 1.000 × 4,26 al 16 % son 4.259,98 en el papel y 4.260,00 en Odoo. Las facturas MF 726 y 735 a 740 confirman la regla: la MF le quita el IVA a cada unidad, redondea esa base a 4 decimales y la multiplica por la cantidad. El módulo dividía el total de la alícuota una sola vez.

## What Changes

- `l10n_ve_account_mf`: `_mf_compute_unit_groups` calcula la base de cada ítem con IVA incluido como round(unitario ÷ (1 + tasa), 4) × cantidad. El resto del cálculo es el mismo: la base de la alícuota se redondea una vez y el IVA sale por diferencia con el total del documento.
- Pruebas: `mf_simulate` aplica la misma regla y reemplaza las copias que tenían dos archivos; `test_mf_printed_amounts` compara contra los montos impresos, escritos como valores fijos.
- «Imprimir en máquina fiscal» en el menú Acciones de la lista de facturas: imprime una por una las seleccionadas que estén publicadas y sin número fiscal.
- Versión 19.0.1.4.3. Sin migración: las facturas publicadas no se recalculan.

## Impact

- **Specs afectadas**: `l10n_ve_account_mf`.
- **Lo que cambia para el usuario**: en una factura en Bs con IVA incluido, el total puede diferir en céntimos de precio × cantidad, porque es el que sale en el papel.
- **Lo que no cambia**: el IVA aparte, los exentos, los montos en la moneda de la factura y el total con cantidades enteras chicas. La base y el IVA de una alícuota pueden moverse 0,01 entre sí cuando la suma exacta cae en medio céntimo.
- **Fuera del cambio**: el PdV, que se corrige en `ti-17390-pdv-iva-incluido-cantidades-grandes`, y las compañías en USD (`_mf_foreign_unit_valued`, odoo-venezuela#1782): su asiento en Bs todavía divide el total una sola vez.
