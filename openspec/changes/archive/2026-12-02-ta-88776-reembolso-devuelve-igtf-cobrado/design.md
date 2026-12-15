# Diseño: el reembolso devuelve el IGTF cobrado en la orden original

## Context

El problema está en proposal.md (Why). Causa raíz: `update_igtf()` y `_igtfBaseState()`
(`static/src/app/overrides/models/order_model.js`) recalculan el IGTF del reembolso con sus propios pagos. El
backend copia lo que manda el frontend (`serializeForORM`). El asiento de IGTF sale de los pagos con
`include_igtf` en `pos.payment._create_payment_moves`. La NC guarda `bi_igtf = abs(self.bi_igtf)` en
`_create_invoice`, y `compute_bi_igtf` (`l10n_ve_igtf`, stored) sale de los pagos conciliados.

## Goals / Non-Goals

**Goals:**

- Que el IGTF devuelto sea el cobrado en la original, con cualquier método de reembolso.
- Reembolsos parciales y múltiples sin devolver de más ni dejar restos por redondeo.

**Non-Goals:**

- Script para datos históricos.
- Exigir igualdad exacta en el backend.

## Decisiones

**D1. Prorrateo por monto, no por unidades.** Ratio = total devuelto de esa orden / total de la original.
Decidido con el usuario. Con precios iguales coincide con «por productos»: orden de 27,61, 3 productos,
IGTF 0,60; devolver uno da 0,20. Por monto también funciona con precios distintos, descuentos y cantidades
fraccionarias.

**D2. IGTF fijo leído por RPC, sin campos reactivos.** `get_refund_igtf` devuelve los datos de la original y lo
ya reembolsado. El PdV los guarda en `order.refund_igtf_data`, propiedad plana, no reactiva y no serializada. No
va en `_load_pos_data_fields`, igual que los demás campos IGTF de la orden: evita un bucle de render. Sin datos
(`null`) se usa el comportamiento actual.

**D3. Objetivo por orden original.** `_getRefundIgtfTarget()` suma, por original:
`pendingIgtf = max(igtf - refunded_igtf, 0)`, `pendingBase = max(bi_igtf - refunded_bi_igtf, 0)`,
`pendingTotal = amount_total - refunded_amount_total`. Si lo devuelto ahora cubre el pendiente (con
tolerancia), toma el pendiente exacto, sin deriva. Si no, `round(igtf × ratio)` acotado por el pendiente.

**D3b. Reparto entre originales.** Cuando un reembolso toca varias originales, el IGTF y la base que se le
atribuyen a cada una son los del reembolso por monto de las líneas reembolsadas de esa original, con denominador
el total de TODAS las líneas reembolsadas del reembolso (no solo las de las originales consultadas). Un cambio con
total neto positivo no usa esta lógica (cálculo de siempre, sin tope).

**D3c. Cambio con neto positivo.** Una orden `is_refund` con total neto positivo no usa el IGTF fijo (el objetivo del
frontend es null y el tope del backend no aplica). En `get_refund_igtf` aporta a lo «ya devuelto» la parte
prorrateada del IGTF y la base de la ORIGINAL por monto devuelto, no su propio `igtf_amount`. El monto devuelto
es el valor absoluto de la SUMA de `price_subtotal_incl` (una línea de descuento resta), igual que el frontend.

**D4. Reparto del IGTF entre líneas de pago.** El asiento sale de las líneas con `include_igtf`. El IGTF fijo
se reparte: primero las líneas `apply_igtf`, luego el resto en su orden. Cada línea (no vuelto, no cero) toma
`min(pendiente, su monto)`. Así un Efectivo Bs. puede llevar IGTF aunque su método no tenga `apply_igtf`, y el
resultado no depende del orden de las líneas (88207).

**D5. Tope en backend, no igualdad.** `action_pos_order_paid` rechaza un IGTF mayor que el pendiente más la
tolerancia de la moneda. No exige igualdad: el cajero puede reembolsar con menos IGTF (p. ej. sin datos o por
decisión del negocio) sin bloquear el cierre, y el tope evita devolver más de lo cobrado.

**D6. `remainingDue` con IGTF fijo.** En reembolso con datos, `remainingDue = total + IGTF - pagado`. La primera
línea se precarga con base + IGTF con cualquier método (-12,31) y no aparece vuelto espurio.

**D7. Panel de estado.** `isIgtf` hoy depende de una línea `apply_igtf`. Con IGTF fijo distinto de cero también
se muestra el desglose.

**D8. Asiento en cajas que no están en la moneda de la compañía (tarea 88204).** `igtf_amount` del pago viene en la
moneda de la caja. `_create_payment_moves` lo convierte con `_update_amounts` (misma tasa del pago) para las dos
columnas: la línea de IGTF lleva el convertido y la del cliente el resto convertido. En la caja Bs. la conversión
es la identidad.

**D9. Todo el IGTF a una línea.** Una línea que quedara entera como IGTF generaría un asiento sin línea del cliente
y `compute_bi_igtf` de la NC no lo vería. Regla: primera línea `apply_igtf` que supere el IGTF; si no hay, la de
mayor monto que lo supere; solo si ninguna lo supera, reparto proporcional. La alterna del IGTF usa
`_convertOrderAmount` (tasa de la venta original).

**D10. Validación sin datos.** `OrderPaymentValidation.isOrderValid` reintenta `loadRefundIgtf` y, sin datos, avisa y no
valida: el cálculo por pagos podría pasar del tope y dejar la orden sin sincronizar con el dinero ya entregado. (El
core de Odoo 19 no tiene `PaymentScreen._isOrderValid`; la validación vive en `OrderPaymentValidation`.)

**D11. NC del PdV en `reversed`.** `compute_bi_igtf` solo calcula con residual distinto de cero o `paid`/`in_payment`,
y el core deja la NC del PdV (`reversed_entry_id`) en `reversed`. Se saca el criterio a `_igtf_compute_applies()` en
`l10n_ve_igtf` (mismo booleano de hoy, versión 19.0.1.2.26) y `l10n_ve_pos_igtf` lo amplía para `out_refund` en
`reversed` con órdenes del PdV (`sudo().pos_order_ids`). Así no cambia el comportamiento contable general.
Al fusionar 19.0 (2026-12-08) el gancho pasó a ser `_igtf_base_is_computable()`, del ticket 16785 (`l10n_ve_igtf`
19.0.1.2.27); `l10n_ve_pos_igtf` lo sobrescribe con el mismo criterio para la NC del PdV.

**D12. `refund_igtf_data` y `setup()`.** En Odoo 19 `setup()` corre también al actualizar el registro desde el
servidor; los datos se inicializan solo si no existen (`_initRefundIgtfData`) para no perderlos al sincronizar.

**D13. Orden validada no se recalcula.** `setup()` corre en cada actualización desde el servidor y reiniciaba los montos
IGTF; los pagos vuelven en otro orden y el cálculo por pagos daba otro IGTF (3% de base - IGTF). Ahora `setup()` usa
`??=` y `update_igtf()` sale sin tocar nada si `finalized` (estado distinto de `draft`) y ya se calculó
(`_igtfComputed`). La bandera evita que una orden cargada por primera vez tras recargar quede en 0.

## Riesgos / Trade-offs

- **`binaural_pos_multicurrency`** excluye los pagos con `include_igtf` de sus ajustes de montos de compañía.
  Una línea de Efectivo Bs. con `include_igtf` en un reembolso podría quedar fuera de esos ajustes. Se revisa
  en la prueba funcional en poscon2.
- **Reembolsos sin conexión:** sin RPC no hay datos y rige el fallback actual. Puede devolver un IGTF distinto
  del cobrado. Limitación conocida.
- **Asiento con línea negativa sin `apply_igtf`:** se verifica que `_create_payment_moves` debite la cuenta IGTF
  y el resto contra la cuenta por cobrar. Se corrige solo si falla.
- **Reembolsos concurrentes de una misma orden:** el tope del backend los limita, pero el segundo puede ser
  rechazado al validar.
