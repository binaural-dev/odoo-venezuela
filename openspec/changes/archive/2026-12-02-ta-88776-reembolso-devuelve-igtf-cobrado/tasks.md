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
- [x] 2.11 `l10n_ve_pos_igtf/models/account_move.py` amplía para la NC del PdV en `reversed` el gancho de
      `compute_bi_igtf`. Era `_igtf_compute_applies` (`l10n_ve_igtf` 19.0.1.2.26, de este PR); al fusionar 19.0 se
      tomó el del ticket 16785, `_igtf_base_is_computable` (`l10n_ve_igtf` 19.0.1.2.27, ya en 19.0), y el PR ya no
      cambia el código de `l10n_ve_igtf`
- [x] 2.12 Orden validada no se recalcula (`setup` con `??=`, guarda en `update_igtf` con `finalized`) y prueba Hoot
- [x] 2.9 Traducciones en `i18n/es_VE.po` (mensaje del tope y aviso del PdV)

## 3. Pruebas

- [x] 3.1 Hoot `static/tests/unit/refund_igtf.test.js`: 88206, 88207, 2-B, mixta, parcial 27,61 (0,60 a 0,20),
      último parcial toma el resto, fallback sin datos
- [x] 3.2 Python `tests/test_pos_igtf_refund.py` (más import en `tests/__init__.py`): `get_refund_igtf`, tope,
      asiento en caja Bs. y en caja USD (venta y reembolso)
- [x] 3.5 Gancho de la NC del PdV en `reversed` (hoy `_igtf_base_is_computable`, ver 2.11): pruebas
      `test_igtf_base_computable_for_pos_credit_note_reversed` y `..._not_computable_for_non_pos_...`; los datos del
      reembolso sobreviven a `setup()` (Hoot)
- [x] 3.4 `compute_bi_igtf` llena la NC (out_refund) conciliada con el asiento del reembolso:
      `TestPosIgtfRefundCreditNoteBase.test_credit_note_of_pos_refund_computes_igtf_base` factura la venta y el
      reembolso por la ruta del PdV (`_generate_pos_order_invoice`); la NC queda en 'reversed', conciliada con el
      asiento que lleva la línea de IGTF, con `bi_igtf` 12,00 e `igtf_top_aply` 0,36. Pasa con PYTHONHASHSEED 0 a 3
      y falla si se quita la sobrescritura de `_igtf_base_is_computable`
- [x] 3.3 Pruebas existentes de IGTF sin cambios de comportamiento fuera de reembolsos. Base nueva,
      PYTHONHASHSEED=0 (2026-12-08): Python de `l10n_ve_igtf`, `l10n_ve_pos` y `l10n_ve_pos_igtf` en la rama, 468
      pruebas con 5 fallos y 1 error, los mismos que en 19.0 (447 pruebas); Hoot `@l10n_ve_pos_igtf` 34/34 y
      `@l10n_ve_pos` con los mismos 18 fallos que en 19.0

## 4. Prueba funcional en el PdV (base local con caja Bs. y caja USD, con integra-addons#3427)

- [x] 4.1 (Caja Bs. hecha en poscon2_igtf) 88206: venta Efectivo $ con IGTF, reembolso con Efectivo Bs.: precarga -12,31, desglose, NC con IGTF
      0,36 y cuenta de IGTF revertida
- [x] 4.2 88207 (S2, caja Bs.): Bs. primero y luego $; IGTF devuelto -1.271,39 Bs. (= el cobrado) y sin cambio
      foráneo; el recibo de la venta sin «Change» negativo
- [x] 4.3 2-B (S3): venta en Bs. reembolsada en $, IGTF 0. Mixta (S4/S5): reembolso en Bs. o en $, IGTF -145,31
      (solo el de la parte en $), no -363,27
- [x] 4.4 Parcial (S6): 1 de 3 unidades devuelve -170,08 y las otras 2 -340,16; suman exacto 510,24 y las bases de
      las NC suman la base de la factura
- [x] 4.5 Revisar asientos con `binaural_pos_multicurrency` activo. U1 y U2 de la caja USD (arriba, 2026-12-02,
      con integra-addons#3427). El 2026-12-08, sonda sobre el mundo E2E de `binaural_pos_multicurrency` con
      #3427 y esta rama instalados (caja USD a 803,34, base $ 25,90, IGTF $ 0,78, venta y reembolso facturados,
      reembolso solo con el método en Bs.): la línea de IGTF del asiento de pago vale 626,61 Bs. en la venta y en
      el reembolso, los asientos cuadran y la NC queda 'reversed', conciliada con el asiento del reembolso, con
      `bi_igtf` 20.806,51 (un céntimo sobre el pago, ver «Céntimos en la caja USD» en el PR)
