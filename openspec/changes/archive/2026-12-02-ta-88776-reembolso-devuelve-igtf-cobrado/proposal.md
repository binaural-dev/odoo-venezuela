## Why

Tarea 88776 «Reembolso con IGTF - Fase 2»
(https://www.binauraldev.com/odoo/action-1963/5782/action-345/88776), que consolida las tareas 88206 y 88207 y el
defecto del asiento en la caja USD (tarea 88204, cerrada sin arreglo).

Un reembolso del PdV no devuelve el IGTF que se cobró en la orden original. Hoy `update_igtf()` lo recalcula
con los pagos del propio reembolso: 3% de la base cubierta por líneas con `apply_igtf`, en el orden de las líneas.

- **Tarea 88206.** Orden pagada en divisas (Efectivo $) con IGTF, reembolsada con Efectivo Bs. El PdV precarga
  solo la base (-$ 11,95 en vez de -$ 12,31), no muestra desglose y la nota de crédito queda con IGTF 0. Se
  espera devolver base + IGTF cobrado ($ 0,36 = 3% × 11,95), que la NC registre ese IGTF y que la cuenta de IGTF
  por pagar se revierta.
- **Tarea 88207.** Reembolso "replicando" pagos. La venta fue Efectivo $ 70,50 con IGTF $ 2,12 saldado con
  Efectivo Bs. En el reembolso la línea de Efectivo Bs. (-2,12) va primero y consume 2,12 de base sin IGTF. Al
  Efectivo $ le queda base 68,38, IGTF 2,05 y sobra un «Cambio foráneo» de 0,07. Esperado: IGTF devuelto 2,12.
  En caja Bs.: 5.058,66 Bs.F, IGTF cobrado 151,76, el reembolso da 147,21.

- **Tarea 88204 (caja USD).** El asiento de pago pone el IGTF en dólares en la columna de Bs. (0,77 $ debía ser
  711,75 Bs.F a 924,3534). Sin arreglarlo, el reembolso en la caja USD revierte mal el IGTF por pagar.

La regla funcional (documento «Documentación IGTF POS V19») es que un reembolso devuelve el IGTF cobrado en la
orden original, sin importar con qué métodos se reembolse.

## What Changes

- `l10n_ve_pos_igtf` (`pos.order`): método `get_refund_igtf(order_ids)` que devuelve, por orden original, su
  total, IGTF, base y lo ya reembolsado (todo positivo, en la moneda de la orden).
- `l10n_ve_pos_igtf` (`pos.order.action_pos_order_paid`): tope. Un reembolso no puede devolver más IGTF que el
  pendiente de sus órdenes originales más la tolerancia de redondeo. No exige igualdad.
- `l10n_ve_pos_igtf` (frontend, `order_model.js`): `update_igtf()` usa el IGTF fijo de la original cuando la
  orden es un reembolso con datos. Lo prorratea por monto en reembolsos parciales y lo reparte entre las líneas de
  pago para el asiento. `remainingDue`, `change` y los consumidores de `_igtfBaseState` usan ese IGTF fijo.
- `l10n_ve_pos_igtf` (`payment_screen.js`, `services/pos_store.js`): al montar, asegura la carga de la orden
  original (`ensureRefundedOrderLoaded`), pide `get_refund_igtf` y guarda el resultado en la orden.
- `l10n_ve_pos_igtf` (`order_payment_validation.js`): sin datos del IGTF cobrado, reintenta la carga y, si sigue
  sin ellos, avisa y no valida (evita sincronizar con un IGTF que pase del tope después de entregar el dinero).
- `l10n_ve_pos_igtf` (`payment_status.js`): muestra el desglose IGTF también en un reembolso con IGTF fijo
  distinto de cero. El XML no cambia.
- `l10n_ve_pos_igtf` (`pos_payment.py`, `_create_payment_moves`): el IGTF del pago se convierte a la moneda de la
  compañía con la tasa del pago, y la cuenta de IGTF sale de la compañía de la orden.
- `l10n_ve_igtf` (`account_move.py`, 19.0.1.2.26): gancho `_igtf_compute_applies()` en `compute_bi_igtf`;
  `l10n_ve_pos_igtf/models/account_move.py` lo amplía para la NC del PdV en `reversed`, que si no quedaba con
  `bi_igtf` en 0. **Al fusionar 19.0 (2026-12-08)** se tomó el gancho del ticket 16785, `_igtf_base_is_computable()`
  (`l10n_ve_igtf` 19.0.1.2.27, ya en 19.0): el PR ya no cambia el código de `l10n_ve_igtf` y solo lo sobrescribe en
  `l10n_ve_pos_igtf`. Las specs principales usan el nombre nuevo; los deltas de este change conservan el de entonces.
- Todo el IGTF de un reembolso va a UNA línea de pago (la primera `apply_igtf` que lo supere, si no la de mayor
  monto que lo supere, y solo si ninguna lo supera, reparto proporcional). La alterna del IGTF usa la conversión
  de los pagos del reembolso.
- Pruebas nuevas (Hoot y Python), incluida la NC del reembolso conciliada (`compute_bi_igtf`). Corridas en base
  nueva sobre la rama y sobre 19.0 (ver `tasks.md`).

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `l10n_ve_igtf`: «Base imponible del IGTF acumulada en la factura» (gancho de aplicabilidad).
- `l10n_ve_pos_igtf`: requirement nuevo «Reembolso devuelve el IGTF cobrado en la orden original». Se modifican
  «IGTF calculado sobre la base cubierta por cada pago», «El restante de la orden incluye la deuda IGTF»,
  «Orden pagada solo cuando cubre el total con IGTF» y «Panel de estado de pago con desglose IGTF». Requirement
  nuevo «Asiento de pago con IGTF convertido a la moneda de la compañía».

## Non-goals y limitaciones

- **Reembolsos sin conexión.** Sin datos del servidor se conserva el cálculo actual (fallback). Es una
  limitación conocida.
- **Datos históricos.** No hay script. Los reembolsos ya registrados no se tocan.
- **Igualdad exacta en el backend.** Solo se controla el tope, no que el IGTF devuelto sea el esperado.

## Impact

- **Código:** `l10n_ve_pos_igtf/models/pos_order.py`, `static/src/app/overrides/models/order_model.js`,
  `models/pos_payment.py` (`_create_payment_moves`), `payment_screen.js`, `payment_status.js`,
  `services/pos_store.js`, `order_payment_validation.js` y `i18n/es_VE.po`.
- **Pruebas:** `l10n_ve_pos_igtf/static/tests/unit/refund_igtf.test.js` y
  `l10n_ve_pos_igtf/tests/test_pos_igtf_refund.py` (con su import en `tests/__init__.py`).
- **Versión:** `l10n_ve_pos_igtf` 19.0.1.5.2 a 19.0.1.5.3. Sin campos nuevos y sin migración.
- **Despliegue:** `-u l10n_ve_pos_igtf`. Rige para los reembolsos que se hagan después de actualizar.
- **Relacionado:** `binaural_pos_multicurrency` (ver riesgos en design.md).
