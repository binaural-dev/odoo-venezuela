## Decisiones

**En el módulo base, no en un puente.** El fallo es de `l10n_ve_account_mf` (decide por
la moneda de la compañía) y no depende del PdV ni de multimoneda.

**La MF manda: el asiento sale de lo que ella imprime.** La MF arma el ítem como
unitario (2 decimales) × cantidad. El unitario en Bs es el precio neto de descuento ×
la tasa de la factura, redondeado con «Product Price» (`_mf_company_unit_price`), y de ahí
salen la MF y el asiento (5 × $ 2,32 a 803,34 = 5 × 1.863,75 = 9.318,75). Se descartó el
enfoque de unitario redondeado hacia arriba más un descuento por monto `q-`
(`_mf_company_item`) con la última línea absorbiendo el redondeo: el usuario no acepta
líneas DESC ni ítems partidos.

**Tasa de la línea.** `_mf_company_unit_rate`: el `foreign_rate` del documento si la
factura está en la moneda alterna (USD); la tasa cargada de la moneda si es otra (EUR).
Siempre se multiplica, nunca se divide.

**Cálculo de la MF** (handoff verificado con máquinas reales y tickets físicos). El
ítem es unitario × cantidad sin redondear y la MF suma cada alícuota exacta.
- Excluido: se redondea el IVA de cada alícuota y la base no.
- Incluido: se redondea la base (total ÷ (1 + tasa)) y el IVA sale por diferencia.
- El total es la suma exacta redondeada una vez. Ticket 631 a 919,8227: IVA G 7.424,81 y
  R 826,74, total 71.058,60 (Odoo daba 71.058,61); la base R8 queda en 10.334,20.

Lo que la MF no redondea se lleva a céntimos con el mayor residuo (`_mf_round_to_total`)
para que el asiento sume el total de la MF (`_mf_company_unit_groups`). Si el documento
tiene algo que la MF no imprime (varios impuestos en una línea, impuesto no porcentual,
redondeo de efectivo, descuento por pronto pago) el asiento queda como lo calculó Odoo.

**Cómo se calcula por detrás.** Solo en borradores de facturas y notas de crédito de
cliente de una compañía en Bs con impresión fiscal, en otra moneda o en Bs
(`_mf_company_unit_valued`, `_mf_company_unit_applies`):

1. **Unitario** (`_mf_company_unit_price`): round(precio × (1 − desc %) × tasa, «Product
   Price»); la tasa es 1 en una factura en Bs. Es el mismo que va en el payload
   (`_mf_build_company_invoice_lines`).
2. **Cálculo de la MF** (`_mf_company_unit_groups`): ítem = unitario × cantidad sin
   redondear; suma exacta por alícuota; en excluido IVA = round(base × tasa); en incluido
   base = round(total ÷ (1 + tasa)) e IVA = total − base; total del documento = suma
   exacta redondeada una vez.
3. **Reparto** (`_mf_round_to_total`): lo que la MF no redondea se lleva a céntimos para
   sumar su total, y cada alícuota se reparte entre sus líneas; el céntimo que falta va a
   la línea que más perdió al redondear.
4. **Motor de impuestos de Odoo** (`_prepare_product_base_line_for_taxes_computation`):
   por cada línea de producto, `_mf_company_line_amounts` da su base y su IVA de la MF, y
   se pasan como montos fijos del core: `manual_total_excluded` (la base) y
   `manual_tax_amounts` (`base_amount` y `tax_amount` del impuesto de la línea); en una
   factura en Bs, también las claves `_currency`. Odoo los usa en lugar de precio ×
   cantidad, y de ahí salen la línea de IVA, el bloque de totales y, en Bs,
   `price_subtotal` / `price_total`. En una factura publicada la base que se pasa es su
   saldo, sin IVA fijo, así que nada cambia; si la MF no sabe imprimir el documento, no se
   pasa nada y Odoo calcula como siempre.
5. **Escritura final** (`_sync_dynamic_lines` → `_mf_sync_company_unit_amounts`, con los
   montos de `_mf_company_unit_amounts`): al terminar cada sincronización, una sola
   escritura con `skip_invoice_sync` y `skip_invoice_line_sync` fija el saldo de cada
   línea de producto (su base), el de la línea de IVA de cada alícuota (su IVA) y el de la
   cuenta por cobrar (lo que suman los demás, con el signo contrario; si hay varias
   cuotas, la diferencia va a la más grande). En una factura en Bs también
   `amount_currency` = saldo, y se recalculan `price_subtotal` / `price_total`. Hace falta
   porque `l10n_ve_accountant` rehace la base del IVA incluido línea por línea en cada
   sincronización. No escribe nada si un impuesto tiene más de una línea de IVA, no
   reparte el 100 % a una cuenta o hay un impuesto que no sale de las líneas de producto.
   Un reverso (NC desde la factura) conserva los saldos copiados
   (`skip_real_portion_distribution`).
6. **`l10n_ve_accountant`**: `account.move.line._price_included_split` devuelve la base y
   el total de la MF, para que no la rehaga; `_apply_product_real_portion` se salta estas
   facturas; en el formulario, `account.tax._fix_price_included_summary_from_base_lines`
   no rehace el resumen línea por línea.

**Una vez por estado de la factura.** Los pasos 4 y 6 se piden por cada línea, varias
veces en cada sincronización, y cada pedido recorría todas las líneas: guardar una factura
costaba el cuadrado de sus líneas (200 líneas en Bs: 19,7 s contra 1,8 s sin la
valoración; unas 7.000 consultas de más con 100). Los grupos se calculan una vez y quedan
en la caché del cursor, que Odoo vacía junto con la del ORM, también al volver a un
savepoint (`_mf_company_unit_cached`), con un `{línea: (base, IVA)}` para los ganchos por
línea. Se vuelven a calcular si cambia su firma (`_mf_company_unit_signature`: monedas,
tasa, «Product Price», impuestos y, por línea, precio, cantidad, descuento efectivo e
impuestos). Como la firma también recorre las líneas, solo se vuelve a sacar cuando algo
modificó la factura o una línea (`modified` → `_mf_unit_groups_touch`), salvo los saldos
y montos que las sincronizaciones escriben línea por línea. Con 200 líneas en Bs: 2,7 s,
y las mismas consultas que sin la valoración (`test_15`, `test_16`).

Se fijan los productos y también el IVA: si solo se fijaran los productos, Odoo calcularía
el IVA con sus propios decimales (precio × cantidad sin redondear) y, con IVA incluido, la
base y el IVA quedarían cruzados (MF-17: base 3.672,42 e IVA 587,58 contra 3.672,41 y
587,59 de la MF).

Ejemplo, factura en Bs con IVA 16 % incluido (calculada en poscon2): harina 2 × 1.250,00
−5 %, queso 1,35 × 3.890,00, aceite 3 × 2.199,90 −12 % y arroz exento 2 × 980,00. Unitario
del aceite: round(2.199,90 × 0,88 = 1.935,912) = 1.935,91; ítem 3 × 1.935,91 = 5.807,73
(Odoo antes: round(5.807,736) = 5.807,74). Alícuota 16 %: 2.375,00 + 5.251,50 + 5.807,73 =
13.434,23; base round(13.434,23 ÷ 1,16) = 11.581,23; IVA 1.853,00. Con el arroz, total
15.394,23 (antes 15.394,24). En el asiento cambian el crédito del aceite (5.006,66, antes
5.006,67) y el débito de la cuenta por cobrar (15.394,23, antes 15.394,24).

No cambian: el precio, el descuento y la cantidad de la línea; los montos en USD de una
factura en otra moneda; los montos en moneda alterna (`foreign_*`, que salen de
`foreign_price`); las facturas publicadas.

**Impuesto incluido o excluido.** El unitario en Bs lleva o no el IVA según el impuesto,
que se configura alineado con el tipo de tasa de la MF. El comando `PT` y el estado S3 usan
códigos opuestos (manual TFHKA: en `PT` el tipo 1 es excluida y el 2 incluida, Tabla 19,
p. 63; en el S3, 1 = incluido y 2 = excluido, §19.3, p. 64). El impuesto de Odoo tiene que
estar en el mismo modo que la MF; si no, sale el IVA doble.

**Facturas en Bs también.** Odoo redondea el total de cada línea y, con IVA incluido,
`l10n_ve_accountant` también la base de cada línea; la MF redondea el unitario y una vez
por alícuota. Así, con descuento difiere el total (ticket 636: 2 × 1.752,32 = 3.504,64,
no 3.504,65), con IVA incluido y cantidades fraccionarias también, y con IVA incluido la
base y el IVA quedan cruzados 0,01 (MF-17). En 64 facturas en Bs sin descuento, con IVA
incluido 17 tenían otro total y 20 la base cruzada; valoradas como la MF, ninguna. Por eso
toda factura en Bs de una compañía fiscal se valora igual (`_mf_bs_valued`, tasa 1). Como
la moneda de la factura es la de la compañía, los montos fijos van en las dos monedas,
`amount_currency` es el mismo saldo y el subtotal de cada línea se vuelve a calcular; en
el formulario, antes de guardar, las líneas salen de `invoice_line_ids`
(`_mf_product_lines`) y el resumen no se rehace línea por línea
(`account.tax._fix_price_included_summary_from_base_lines`). Validado en la MF física
(INV/2026/0138–0140 de poscon2, IVA incluido).

**No cambia.** Los montos en USD (`amount_currency`) de una factura en otra moneda, las
compañías en USD, las de forma libre, los reversos y las facturas ya publicadas.

**Solo compañías en Bs.** Una compañía en USD ya manda Bs por `foreign_price` (su
moneda alterna); sus facturas no se convierten a la moneda de la compañía.

**Pagos a la tasa de la factura.** El documento fiscal es uno solo y va a la tasa de la
factura (`_mf_company_rate`: `abs(amount_total_signed) / amount_total`); un pago a otra tasa genera diferencia en cambio en contabilidad, que no es un
medio de pago y no se envía (antes se mandaba como un pago "01").

**Pagos e IGTF.** Con pagos en divisas el driver manda todos como `2XX` y cierra con
`199`, que la MF rechaza si no cubren subtotal + IVA + su IGTF (manual TFHKA pp. 82-83: el
IGTF es 3 % de cada pago en divisas, en Bs; si el pago sobra, solo sobre lo que falta). El
driver ya no ajusta con S25, así que Odoo manda el IGTF: los pagos en Bs primero, las
divisas al final y el IGTF de todas en la última, que por ese tope cierra exacto. Cobra IGTF
el diario IGTF en divisas de `l10n_ve_igtf` (sin dependencia: se mira el campo); si un
código de divisa cae en un diario que no lo cobra, la MF cobraría un IGTF que la factura
no tiene y no se imprime (como el PdV, tarea 85447). El saldo de una factura pagada en
parte va como "01", la convención de una factura sin pagos (`101`).

**Monto de cada pago.** El `amount` de la conciliación en Bs: un pago en Bs vale lo
cobrado (pasar por lo conciliado en USD, redondeado al centavo, lo movía hasta Bs 4).

**Sin pagar completo: imprimir o bloquear.** El manual no tiene un medio «crédito» y la MF
solo cierra con los pagos cubiertos, así que el saldo siempre sale por un medio de pago:
el 01, «Efectivo 1» de fábrica, cuyo nombre se puede cambiar en la MF con `PE`. El usuario eligió que sea un ajuste entre dejarlo así o no imprimir hasta que
esté pagada; descartó un código configurable para crédito. Con «no imprimir», una factura a
crédito se imprime ya pagada (se salta la regla de no imprimir una factura a crédito con
pagos). Las NC no se bloquean: su "pago" es la conciliación con la factura.

**Fuera de alcance y efectos conocidos.** El driver salta los ítems con precio <= 0, así
que el descuento global no llega a la MF. Las facturas que genera el
PdV (`pos_order_ids`) no se valoran como la MF: el PdV imprime su propio documento fiscal
y concilia los pagos de la orden contra los montos de Odoo (`_mf_from_pos`).

**El $0,01 abierto al pagar en Bs una factura en USD viene de antes.** En la factura en USD,
cada línea se redondea a céntimos de dólar (MF-09: la suma exacta da 77,832 y el total
queda en 77,84), mientras que los Bs salen de unitario × tasa. Así la tasa implícita de la
factura (71.591,63 ÷ 77,84 = 919,728) queda por debajo de la del día (919,8227). Odoo
concilia en la moneda de la factura: pasa el pago en Bs a USD con la tasa del día
(71.591,63 → 77,83), deja $0,01 abierto (Bs 9,20) y registra la diferencia en Bs como
diferencia en cambio. Sin este cambio pasa lo mismo: el asiento de Odoo da 71.591,61, con
igual saldo y diferencia en cambio (simulado en poscon2 el 14-dic). Para la MF no es
problema: el payload manda el pago conciliado (71.582,43) y el saldo por el medio 01
(9,20), que suman su total.
