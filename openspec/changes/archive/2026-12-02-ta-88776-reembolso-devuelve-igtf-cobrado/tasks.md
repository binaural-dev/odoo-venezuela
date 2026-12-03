## 1. Backend (`l10n_ve_pos_igtf/models/pos_order.py`)

- [x] 1.1 `get_refund_igtf(order_ids)` (`@api.model`): por original, `id`, `amount_total`, `igtf_amount`,
      `bi_igtf`, `refunded_amount_total`, `refunded_igtf_amount`, `refunded_bi_igtf`. Positivos, en la moneda de
      la orden. Los `refunded_*` suman reembolsos validados (no draft ni cancel)
- [x] 1.2 `get_refund_igtf(..., exclude_order_ids)` para que el control no cuente la propia orden; el reparto del IGTF de
      un reembolso entre originales usa como denominador todas sus líneas reembolsadas
- [x] 1.3 `action_pos_order_paid`: `ValidationError` (en inglés, traducido en `es_VE.po`) si |igtf_amount| supera el
      pendiente más la tolerancia, solo en reembolsos con total neto negativo. Sin exigir igualdad
- [x] 1.4 `pos_payment.py` (`_create_payment_moves`): convertir el IGTF a la moneda de la compañía (caja USD,
      88204) y usar la cuenta de IGTF de la compañía de la orden. Verificada la línea negativa `include_igtf` en
      método sin `apply_igtf`
- [x] 1.5 Versión `l10n_ve_pos_igtf` 19.0.1.5.3 en `__manifest__.py`

## 2. Frontend (`l10n_ve_pos_igtf/static/src/app/`)

- [x] 2.1 `order_model.js`: `refund_igtf_data = null` (plana, no reactiva, no serializada) y `setRefundIgtfData`
- [x] 2.2 `_getRefundIgtfTarget()` con prorrateo por monto y resto exacto al agotar la orden
- [x] 2.3 `update_igtf()`: rama de reembolso con IGTF fijo, asignado a una sola línea de pago (ver 2.8)
- [x] 2.4 Revisar consumidores de `_igtfBaseState` (`hasIgtfContext`, autocompletado en `payment_model.js`,
      `remainingDue`, `change`)
- [x] 2.5 `payment_screen.js` y `services/pos_store.js`: asegurar la orden original, pedir `get_refund_igtf` al montar
      y llamar `setRefundIgtfData`. Si falla, log y fallback
- [x] 2.6 `payment_status.js` (sin cambios en el XML): desglose IGTF en reembolso con IGTF fijo distinto de cero

- [x] 2.7 `order_payment_validation.js`: sin datos, reintentar y bloquear la validación con aviso
- [x] 2.8 Todo el IGTF a una línea de pago y alterna con la conversión de los pagos del reembolso
- [x] 2.10 `refund_igtf_data` se inicializa solo si no existe (sobrevive a `setup()` al sincronizar)
- [x] 2.11 `l10n_ve_igtf`: gancho `_igtf_compute_applies` (19.0.1.2.26); `l10n_ve_pos_igtf/models/account_move.py` lo
      amplía para la NC del PdV en `reversed`
- [x] 2.12 Orden validada no se recalcula (`setup` con `??=`, guarda en `update_igtf` con `finalized`) y prueba Hoot
- [x] 2.9 Traducciones en `i18n/es_VE.po` (mensaje del tope y aviso del PdV)

## 3. Pruebas (escritas, no ejecutadas por indicación del usuario)

- [x] 3.1 Hoot `static/tests/unit/refund_igtf.test.js`: 88206, 88207, 2-B, mixta, parcial 27,61 (0,60 a 0,20),
      último parcial toma el resto, fallback sin datos
- [x] 3.2 Python `tests/test_pos_igtf_refund.py` (más import en `tests/__init__.py`): `get_refund_igtf`, tope,
      asiento en caja Bs. y en caja USD (venta y reembolso)
- [x] 3.5 Gancho `_igtf_compute_applies` de la NC del PdV en `reversed` (l10n_ve_igtf y l10n_ve_pos_igtf): prueba del
      gancho escrita; los datos del reembolso sobreviven a `setup()` (Hoot)
- [ ] 3.4 Prueba de que `compute_bi_igtf` llena la NC (out_refund) conciliada con el asiento del reembolso: NO escrita.
      Exige armar una factura de cliente publicada, una NC con líneas e impuestos y la conciliación con el asiento
      de pago, y su `amount_residual`/`payment_state` dependen del flujo completo; sin poder ejecutarla aquí no
      se arriesga una prueba que no se pueda validar. Queda para la prueba funcional 4.1
- [ ] 3.3 Pruebas existentes de IGTF sin cambios de comportamiento fuera de reembolsos

## 4. Prueba funcional en poscon2

- [x] 4.1 (Caja Bs. hecha en poscon2_igtf) 88206: venta Efectivo $ con IGTF, reembolso con Efectivo Bs.: precarga -12,31, desglose, NC con IGTF
      0,36 y cuenta de IGTF revertida
- [ ] 4.2 88207: replicar pagos, IGTF devuelto 2,12 y sin cambio foráneo espurio
- [ ] 4.3 Escenario 2-B y mixta ($40 con IGTF + $60 Bs.)
- [ ] 4.4 Parcial por producto y reembolso final con el resto
- [ ] 4.5 Revisar asientos con `binaural_pos_multicurrency` activo
