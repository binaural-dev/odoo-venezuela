# Resultados en la máquina fiscal física (ticket 15739)

Pruebas del 30-nov, el 1-dic y el 14-dic de 2026 en una MF TFHKA (Flag 21 = 00), desde
Contabilidad, en una base local de pruebas (poscon2) con el cliente «TEST MF».
Tasa USD: 919,8227 el 1-dic. Los escenarios (líneas, alícuotas, descuentos y pagos)
están en `crear_facturas.py` y en `../test_mf_physical_scenarios.py`; los totales
validados, en `EXPECTED_TOTALS` de ese test.

«Odoo» es el total en Bs de la factura al imprimir. Solo se anota lo que se comparó
contra el ticket; vacío = sin anotación.

## Lo que se aprendió

1. **Cálculo de la MF.** Redondea el unitario a 2 decimales y lo multiplica por la
   cantidad sin redondear el ítem; suma cada alícuota exacta. En IVA excluido redondea
   el IVA de la alícuota; en incluido, la base (total ÷ (1 + tasa)) y el IVA sale por
   diferencia. El total es la suma exacta redondeada una vez (MF 631).
2. **Modo de la MF.** El comando `PT` y el estado S3 usan códigos opuestos (manual
   TFHKA: en `PT` 1 = excluida y 2 = incluida, Tabla 19, p. 63; en el S3 1 = incluido
   y 2 = excluido, §19.3, p. 64). Con el S3 en 2 la MF suma el IVA a lo recibido: una
   factura con IVA incluido sale con el IVA doble (MF 639 y 640). El impuesto de Odoo
   tiene que estar en el mismo modo que la MF.
3. **Saldo sin pagar.** La MF no tiene medio «crédito»: el saldo sale por el medio
   01 (MF 625). De ahí el ajuste `mf_unpaid_balance` («Imprimir» / «No imprimir hasta
   que esté pagada»).
4. **Facturas en Bs.** Con descuento la MF da 0,01 menos que el cálculo anterior de
   Odoo (MF 636 y 649); con IVA incluido, la base y el IVA de la alícuota salían
   cruzados 0,01 (MF 650 y 654). Desde 960a25253 las facturas en Bs se valoran como la
   MF: MF 657–659 cuadran.

## Documentos impresos

### 30-nov, antes del cálculo como la MF

| MF | Factura | Escenario | IVA | Odoo | Resultado |
|---|---|---|---|---|---|
| 624 | INV/2026/0017 | MF-01 USD contado | excl | 71.066,60 | |
| 625 | INV/2026/0065 | MF-19 USD pago parcial Bs 1.000 | excl | 45.453,96 | El saldo salió como pagado por el medio 01 (lección 3) |
| 626 | INV/2026/0064 | MF-18 USD pago parcial USD 5 | excl | 45.453,96 | La MF, en modo incluido, imprimió la base como total |
| 627 | INV/2026/0063 | MF-17 Bs, pagada en USD | excl | 4.941,60 | OK: 4.260,00 + 681,60 = 4.941,60 (la MF ya en excluido) |
| 628 | INV/2026/0048 | MF-01 USD contado | excl | 71.066,60 | |
| 629 | INV/2026/0049 | MF-02 USD impuestos mezclados | excl | 389.635,97 | |
| 630 | INV/2026/0050 | MF-03 USD descuentos de línea | excl | 83.044,17 | |

### 1-dic, unitario en Bs y cálculo de la MF (IVA excluido)

| MF | Factura | Escenario | IVA | Odoo | Resultado |
|---|---|---|---|---|---|
| 631 | INV/2026/0066 | MF-01 USD contado | excl | 71.058,61 | MF 71.058,60 (IVA G 7.424,81, R 826,74): origen de la lección 1 |
| 632 | INV/2026/0084 | MF-01 USD contado | excl | 71.058,60 | OK |
| 633 | INV/2026/0085 | MF-02 USD impuestos mezclados | excl | 389.635,91 | |
| 634 | INV/2026/0086 | MF-03 USD descuentos de línea | excl | 83.046,29 | |
| 635 | INV/2026/0087 | MF-04 USD descuento global | excl | 91.825,92 | El driver salta las líneas negativas: el descuento global no llega a la MF |
| 636 | INV/2026/0094 | MF-11 Bs descuentos de línea | excl | 9.028,51 | MF 9.028,50 (SUBTTL 7.783,19, IVA 1.245,31): 2 × 1.752,32 = 3.504,64 |
| 637 | INV/2026/0088 | MF-05 USD precios chicos | excl | 13.615,18 | |
| 638 | INV/2026/0089 | MF-06 USD montos grandes | excl | 13.304.469,69 | |
| 639 | INV/2026/0090 | MF-07 USD contado | incl | 62.807,05 | MF 71.058,60: la MF estaba en excluido y sumó el IVA (lección 2) |
| 640 | INV/2026/0102 | MF-01 USD contado | incl | 62.807,05 | La MF sumó el IVA otra vez; luego se pasó el S3 a `1 1600 · 1 0800 · 1 3100` |

### 1-dic, MF en IVA incluido

| MF | Factura | Escenario | IVA | Odoo | Resultado |
|---|---|---|---|---|---|
| 641 | INV/2026/0120 | MF-01 USD contado | incl | 62.807,05 | OK |
| 642 | INV/2026/0121 | MF-02 USD impuestos mezclados | incl | 331.504,04 | |
| 643 | INV/2026/0122 | MF-03 USD descuentos de línea | incl | 71.591,63 | |
| 644 | INV/2026/0124 | MF-05 USD precios chicos | incl | 11.737,22 | |
| 645 | INV/2026/0125 | MF-06 USD montos grandes | incl | 11.469.370,42 | |
| 646 | INV/2026/0126 | MF-07 USD contado | incl | 62.807,05 | |
| 647 | INV/2026/0127 | MF-08 USD impuestos mezclados | incl | 331.504,04 | |
| 648 | INV/2026/0128 | MF-09 USD descuentos de línea | incl | 71.591,63 | |
| 649 | INV/2026/0130 | MF-11 Bs descuentos de línea | incl | 7.783,20 | MF 7.783,19 (lección 4) |
| 650 | INV/2026/0131 | MF-12 Bs impuestos mezclados | incl | 36.040,00 | Total OK; G16 Odoo 3.597,42 / 575,58, MF 3.597,41 / 575,59 |
| 651 | INV/2026/0132 | MF-14 USD crédito 30 días | incl | 331.504,04 | |
| 652 | INV/2026/0133 | MF-15 USD pagada en USD | incl | 39.184,44 | |
| 653 | INV/2026/0134 | MF-16 USD pago USD 10 y resto Bs | incl | 39.184,44 | |
| 654 | INV/2026/0135 | MF-17 Bs, pagada en USD | incl | 4.260,00 | Total OK; Odoo 3.672,42 / 587,58, MF 3.672,41 / 587,59 |
| 655 | INV/2026/0136 | MF-18 USD pago parcial USD 5 | incl | 39.184,44 | |
| 656 | INV/2026/0137 | MF-19 USD pago parcial Bs 1.000 | incl | 39.184,44 | |

### 1-dic, facturas en Bs valoradas como la MF (960a25253, IVA incluido)

Creadas con `MF_SOLO=MF-11,MF-12,MF-17`.

| MF | Factura | Escenario | Odoo | Resultado |
|---|---|---|---|---|
| 657 | INV/2026/0138 | MF-11 Bs descuentos de línea | 7.783,19 | OK: unitarios 925,00 · 1.752,32 · 374,50 · 5,55; G16 6.709,65 / 1.073,54 |
| 658 | INV/2026/0139 | MF-12 Bs impuestos mezclados | 36.040,00 | OK: E 3.126,00; G16 3.597,41 / 575,59; R8 13.113,89 / 1.049,11; A31 11.128,24 / 3.449,76 |
| 659 | INV/2026/0140 | MF-17 Bs, pagada en USD | 4.260,00 | OK: G16 3.672,41 / 587,59 |

### 14-dic, factura en USD pagada en Bs con $0,01 abierto (IVA incluido)

Tasa USD: 919,8227. La factura vale USD 77,84, que a la tasa son Bs 71.599,00, pero su
asiento en Bs da 71.591,63: cada línea en USD se redondea a céntimos (la suma exacta da
77,832), y los Bs salen de unitario × tasa. Se pagó en Bs el total que propone el
asistente (71.591,63). Odoo pasa ese pago a USD con la tasa del día (77,83) y deja la
factura en Parcial con USD 0,01 (Bs 9,20) abierto, más una diferencia en cambio de
9,20. **No lo causa este cambio**: con la valoración de la MF apagada, el asiento da
71.591,61 y queda el mismo saldo con la misma diferencia en cambio. El payload manda dos
pagos «01»: 71.582,43 (el pago conciliado) y 9,20 (el saldo). Suman el total y la MF
cierra el documento.

| MF | Factura | Escenario | Odoo | Resultado |
|---|---|---|---|---|
| 687 | INV/2026/0147 | MF-09 USD descuentos de línea pagada Bs | 71.591,63 | OK: ítems 22.004,38 · 27.790,12 · 11.878,41 · 44,01; G16 61.716,92 / 9.874,71; EFECTIVO 01 71.591,63 |

### 14-dic, factura en USD y su nota de crédito (IVA incluido)

MF-01 de contado y su NC total, creada con el asistente de reverso: la NC copia los
montos de la factura y queda conciliada con ella. La NC afecta a la factura 688 (serial
Z7C7046254, 14/12/2026).

| MF | Documento | Escenario | Odoo | Resultado |
|---|---|---|---|---|
| 688 | INV/2026/0146 | MF-01 USD contado | 62.807,05 | OK: ítems 9.198,23 · 30.806,12 · 9.568,71 · 6.067,80; E 6.067,80; G16 40.004,35 / 6.400,70; R8 9.568,71 / 765,50 (Odoo 765,49: los IVA del ticket suman 7.166,20 y su IVA total es 7.166,19, como en el 631) |
| NC 71 | RINV/2026/0002 | NC total de la 688 | 62.807,05 | OK: igual que la factura, ítem por ítem; EFECTIVO 01 62.807,05 |

## Pendiente

- El $0,01 que queda abierto cuando se paga en Bs una factura en USD: viene de antes de este cambio. Si se trata, lo decide Producto.
