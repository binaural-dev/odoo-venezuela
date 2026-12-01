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

**Ganchos.**
- Paso final de `_sync_dynamic_lines` (`_mf_sync_company_unit_amounts`): escribe producto,
  IVA y cuenta por cobrar en una sola escritura con `skip_invoice_sync` y
  `skip_invoice_line_sync`, solo en borrador. Un reverso conserva los saldos copiados.
- `account.move.line._price_included_split`: `l10n_ve_accountant` usa la misma base del
  IVA incluido.
- `_apply_product_real_portion` se salta estas facturas.
- `_prepare_product_base_line_for_taxes_computation` manda montos fijos del core
  (`manual_total_excluded` / `manual_tax_amounts`) para que el bloque de totales muestre
  las bases del asiento.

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
que el descuento global no llega a la MF. Si el total en Bs de la MF queda por debajo de
USD × tasa, un pago en Bs por ese total deja $0,01 abierto. Las facturas en Bs que genera
el PdV también se valoran como la MF; falta probar la conciliación de sus pagos.
