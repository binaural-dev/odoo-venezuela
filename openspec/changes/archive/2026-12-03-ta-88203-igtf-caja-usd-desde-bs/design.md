# Diseño: IGTF de la caja en otra moneda calculado desde los Bs.

## Context

Ver proposal.md. El diseño completo (recorrido en dos tramos en Bs., servidor y máquina fiscal) vive en
`binaural_pos_multicurrency` (integra-addons). Aquí solo está el gancho y lo que guarda `l10n_ve_pos_igtf`.

## Decisiones

**D1. El IGTF de cada pago se calcula en Bs. y la moneda de la caja se deriva.** G = round(Bs. cubiertos de base ×
pct / 100) es lo que calcula la MF; g = redondeo en la caja de G convertido. El IGTF de la orden es Σg (caja) y
ΣG (Bs.). Hacerlo al revés (caja primero) es lo que producía la diferencia de 1,02 Bs.

**D2. Gancho por consulta, no por dependencia.** `binaural_pos_multicurrency` no depende de `l10n_ve_pos_igtf`, y
el orden de carga de los parches no está garantizado. El cálculo por línea (`_igtfLineAmounts`, que usan
`_igtfBaseState` y, vía `_igtfLineAmount`, el total con IGTF tecleado de la 88776) consulta
`typeof this._getCompanyIgtfForPayment === "function"` con `(payment, excludeLine, base)`. Devuelve `{local, company}` o null; null o ausente = cálculo
de siempre, así la caja en Bs. y las instalaciones sin ese módulo no cambian.

**D3. `company_igtf_amount` con 0 = «no calculado».** Float firmado en la moneda de la compañía, en orden y pago.
No va en `_load_pos_data_fields` (mismo motivo que los demás campos IGTF: evitar el bucle de render); se inyecta en
`serializeForORM`. 0 hace que el servidor convierta como siempre, sin migración.

**D4. Asiento.** La línea del IGTF usa `company_igtf_amount` y la CxC el resto (`amounts - igtf_amounts`), por lo
que el asiento cuadra por construcción. Solo si la moneda del pago no es la de la compañía.

**D5. Reembolso.** `get_refund_igtf` devuelve el IGTF en Bs. cobrado y el reembolsado (prorrateado igual que
`igtf_amount`). `_getRefundIgtfTarget` lo prorratea igual y devuelve `company_igtf: null` si alguna original tiene
IGTF pero no su monto en Bs. (órdenes viejas): entonces `company_igtf_amount` queda en 0 y se convierte. El reparto
entre líneas es proporcional a la parte local; la última toma el resto.

## Riesgos

- Depende de que integra-addons defina el gancho; sin él, nada cambia (es el comportamiento anterior).
- El redondeo en Bs. se hace con la moneda de la compañía (`order.company.currency_id`); sin ella, con la local.
