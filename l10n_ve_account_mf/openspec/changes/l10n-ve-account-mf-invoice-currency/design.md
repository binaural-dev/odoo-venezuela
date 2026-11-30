## Decisiones

**En el módulo base, no en un puente.** El fallo es de `l10n_ve_account_mf` (decide por
la moneda de la compañía) y no depende del PdV ni de multimoneda.

**El monto del asiento manda.** La MF arma el ítem como unitario (2 decimales) ×
cantidad; el asiento valora la línea completa sin redondear el unitario (5 × $ 2,32 a
803,34 = 9.318,74; 5 × 1.863,75 = 9.318,75). Se manda el unitario redondeado hacia arriba
y un `q-` por el exceso (`_mf_company_item`, espejo de `mfCompanyItem` del puente del
PdV), para que la MF imprima lo mismo que el asiento.

**Impuesto incluido o excluido.** Las facturas en Bs mandan `price_unit` tal cual y el
impuesto de Odoo se configura alineado con el tipo de tasa de la MF. En otra moneda se
manda lo equivalente: base (`balance`) con impuesto excluido, total con IVA
(`price_total` × tasa de la factura) con impuesto incluido. Con todos los impuestos
incluidos (un exento cuenta como incluido: 0 % es igual de las dos formas) la última
línea con IVA incluido absorbe el redondeo para que los ítems sumen el total de la
factura en la moneda de la compañía; la exenta no, porque moverla pasaría Bs de la base
gravada al exento.

**Solo compañías en Bs.** Una compañía en USD ya manda Bs por `foreign_price` (su
moneda alterna); sus facturas no se convierten a la moneda de la compañía.

**Tasa.** La del propio asiento: `abs(amount_total_signed) / amount_total`.

**Pagos a la tasa de la factura.** El documento fiscal es uno solo y va a la tasa de la
factura; un pago a otra tasa genera diferencia en cambio en contabilidad, que no es un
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
