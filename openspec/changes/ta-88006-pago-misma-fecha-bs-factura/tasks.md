## 1. l10n_ve_igtf — pago del mismo día

- [x] 1.1 `account_payment.py`: `_same_date_payment_covers_residual` y su uso en `_prepare_move_line_default_vals` y `_fix_writeoff_balance` (solo el mismo día de la factura)
- [x] 1.2 `account_payment.py`: rama IGTF con write-off usa `base_residual`; monto en divisa de la línea de IGTF saliente se suma
- [x] 1.3 `account_move.py` (`l10n_ve_igtf` y `l10n_ve_igtf_note_debit`): `_igtf_base_is_computable` reemplaza la compuerta por `payment_state`
- [x] 1.4 Versiones de los manifests

## 2. Pruebas (Form)

- [x] 2.1 `test_igtf_same_date_payment_balance.py`: 21 casos × 2 redondeos × IVA incluido/excluido × ventas/compras (168), fechas distintas (A04/A05) e IGTF+write-off con fechas distintas (C04x/C05x)
- [x] 2.2 `test_igtf_bi_igtf_payment_state_order.py`: `payment_state` desactualizado conserva la base; revertida y borrador siguen en 0

## 3. IGTF sobre el importe y cruce de anticipos

- [x] 3.1 Asistente: «Monto sin IGTF» editable, IGTF = importe × %, total = suma; `igtf_for_principal` y `_igtf_cap_state` (tope exacto)
- [x] 3.2 Cruce de anticipos con IGTF (`_igtf_advance_cross_amounts`) en `l10n_ve_igtf` y `l10n_ve_igtf_note_debit`; `_igtf_cross_force_balance` para anticipos sin IGTF
- [x] 3.3 `compute_bi_igtf` proporcional a lo aplicado (ambos módulos) y libros con el IGTF cobrado
- [x] 3.4 Aviso claro por falta del diario de anticipos (`check_advance_config`)
- [x] 3.5 `test_igtf_principal_matrix.py` y `test_igtf_partial_payments_cap.py`; montos de las pruebas existentes actualizados
- [x] 3.6 `test_igtf_unreconcile_reapply.py` (con `Form`): desconciliar y reaplicar un pago total, parcial y a otra factura, y un anticipo con IGTF a otra fecha; ciclo con nota de débito (pagar, desconciliar, reaplicar) en `l10n_ve_igtf_note_debit`
- [x] 3.7 `l10n_ve_igtf_note_debit`: las notas de IGTF van siempre en bolívares. La NC que reversa la ND toma la moneda de la ND y se concilia con ella (antes nacía en USD con el monto en Bs. y la ND seguía contando como IGTF cobrado, lo que impedía reaplicar el pago). Con «Incluir IGTF en el pago» el total digitado se separa en importe e IGTF (el cruce de IGTF aplica el importe a la factura y cobra la ND con el mismo pago); solo facturas de una cuota

## 3b. Cuenta para la diferencia de redondeo del IGTF (opcional)

- [x] 3b.1 `res.company`: booleano `igtf_rounding_diff_enabled` y cuentas de clientes y de proveedores (obligatorias si está activo); ajustes y traducción es_VE
- [x] 3b.2 `account_payment.py`: con la opción activa y diferencia solo de redondeo (factura en Bs, o divisa con misma fecha/tasa), el IGTF vale exactamente divisa × tasa y la diferencia va a una línea propia del mismo pago (importe en divisa 0, solo débito/crédito); asiento siempre cuadrado
- [x] 3b.2b Las cuentas deben ser de resultados (ingreso, otros ingresos, gasto o costo directo): dominio en el selector y validación en el servidor; no se concilian
- [x] 3b.2c Cruce de anticipo con IGTF: con la opción activa y el cruce cerrando la factura con una diferencia que es solo redondeo, el abono queda en los Bs. exactos de la factura, el IGTF vale divisa x tasa y los centavos van a una línea de redondeo del cruce (`_igtf_cross_rounding_line`); con otra fecha y otra tasa sigue el diferencial o la nota. La regla de qué es redondeo es única (`account.move._igtf_rounding_absorbable`)
- [x] 3b.3 Sin la opción, el comportamiento es el de antes
- [x] 3b.4 `test_igtf_rounding_account.py` (9 pruebas con `Form`): ventas/compras, cinco montos, mismo día, factura de varias líneas (IVA incluido/excluido, ambos redondeos, USD/EUR), diferencial real sin línea de redondeo, cuentas obligatorias y solo de resultados, desconciliar y reaplicar, cruce de anticipo (una línea, varias líneas, otra fecha)

## 3c. Fecha de la nota de diferencial con anticipos

- [x] 3c.1 `l10n_ve_exchange_difference`: con un anticipo (o su cruce) aplicado a una factura posterior, la nota lleva la fecha más reciente de los dos apuntes que se concilian (igual que el asiento de diferencial nativo, que usa el `max` de las fechas), nunca anterior a la factura. Un pago ordinario conserva su fecha
- [x] 3c.2 Prueba con `Form` en `test_igtf_principal_matrix.py`: anticipo del día 0 aplicado a factura del día 3, la nota lleva la fecha de la factura

## 3d. Anticipo en divisa aplicado a una factura en Bs. (D02 y D03 de la matriz)

- [x] 3d.1 `l10n_ve_igtf`: el widget de anticipos propone el valor del asiento del anticipo (sus Bs. y su divisa) y el cruce lo toma; la factura queda en sus Bs. exactos, sin ND/NC por centavos y sin pasar la divisa a la tasa de la factura
- [x] 3d.2 Con «Cuentas de diferencia por redondeo del IGTF» activa, los centavos van a la cuenta de redondeo y el anticipo se consume completo. Sin la opción, los centavos siguen como diferencial nativo sobre el anticipo (pendiente de decidir)
- [x] 3d.3 `test_igtf_advance_bs_invoice.py`: ventas/compras, USD/EUR, factura exacta, sin notas y anticipo conciliado

## 3e. Fecha del asiento de diferencia en compras

- [x] 3e.1 `l10n_ve_exchange_difference` y `l10n_ve_accountant`: el asiento de diferencia lleva la fecha de la factura, no la de hoy; la regla del diario solo aplica si la fecha cae en un período bloqueado
- [x] 3e.2 (actualización) Se retira `_l10n_ve_keep_exchange_entry_date`: el asiento de diferencial lleva SIEMPRE la fecha que calcula el nativo

## 4. Verificación

- [x] 4.1 Las pruebas nuevas fallan en el código anterior y pasan con el cambio
- [x] 4.2 Suite `l10n_ve_igtf`: 194 pruebas, 0 fallas (semilla por defecto)
- [x] 4.3 `l10n_ve_igtf_note_debit`: 57 pruebas, 0 fallas
- [x] 4.4 Matriz de 204 resultados contra el código anterior: cambian 8 (IVA3 ×4 objetivo; COM/VEN-C04x y C05x por la corrección del write-off)
- [x] 4.6 Las tres suites juntas (`l10n_ve_igtf`, `l10n_ve_igtf_note_debit`, `l10n_ve_exchange_difference`): 367 pruebas, 0 fallas
- [x] 4.7 Cuatro suites (`l10n_ve_igtf`, `l10n_ve_igtf_note_debit`, `l10n_ve_exchange_difference`, `l10n_ve_accountant`): 884 pruebas, 0 fallas; matriz de 222 casos contra el código anterior: solo cambian D02/D03 y sus variantes por diario
- [ ] 4.5 Revisar en el wizard real (staging): COM/VEN-E01 con pago en USD el mismo día
