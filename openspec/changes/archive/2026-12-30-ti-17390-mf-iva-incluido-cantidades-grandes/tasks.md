## 1. Confirmar la regla en la máquina

- [x] 1.1 Imprimir las facturas del ticket (MF 735 a 740) y anotar los montos en `tests/mf_fisica/RESULTADOS.md`
- [x] 1.2 Contrastar la regla con los papeles anteriores (657 a 659, 687, 688 y 726)

## 2. l10n_ve_account_mf

- [x] 2.1 `_mf_compute_unit_groups`: base de cada unidad a 4 decimales con IVA incluido
- [x] 2.2 `mf_simulate` y `verificar_facturas.py` con la misma regla
- [x] 2.3 `test_mf_printed_amounts`: montos impresos como valores fijos, varias líneas y alícuotas, nota de crédito, factura en USD, pagos e IVA aparte
- [x] 2.4 Las pruebas nuevas fallan con el cálculo anterior y la suite del módulo pasa con el nuevo (61 pruebas)
- [x] 2.5 Versión 19.0.1.4.3
- [x] 2.6 Spec principal `openspec/specs/l10n_ve_account_mf` sincronizada con el change

## 3. Verificación física y pendientes

- [x] 3.1 Imprimir con el cálculo nuevo: las mismas facturas, una nota de crédito, una con alícuotas mezcladas y una en USD (MF 741 a 746 y NC 76, todas cuadran)
- [x] 3.3 PdV: comprobar en la máquina si ocurre lo mismo (sí: MF 747 y 748)
- [x] 3.4 PdV: se corrige en este ticket, en `ti-17390-pdv-iva-incluido-cantidades-grandes`

## 4. Impresión desde la lista

- [x] 4.1 Acción «Imprimir en máquina fiscal» con pruebas Hoot; usada en la máquina para las MF 741 a 746

## Fuera de este cambio

Compañías en USD: odoo-venezuela#1782 ya está en 19.0, pero falta aplicarle la regla y comprobarla en papel.
