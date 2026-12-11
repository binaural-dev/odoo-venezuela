## Why

Al pagar desde el wizard de pagos de una factura el mismo día de su fecha, y en otra moneda, los Bs. del pago no coincidían con los Bs. de la factura. Es un hecho aritmético: con la factura y el pago en la misma fecha y tasa, los Bs. del pago son los de la factura y no debe nacer diferencial cambiario.

Se detectó en la matriz de casos de diferencial cambiario (hoja `V3-Matriz_Casos_Diferencial_Cambiario_3x3`, 85 casos). Caso COM/VEN-E01: línea sin IVA de USD 862,07 más IVA 16 % = USD 1.000,00; el pago de USD 1.000,00 el mismo día dejaba un residual de Bs. 1,03 (NC de cliente en ventas, asiento de diferencial en compras), porque las líneas redondeadas suman Bs. 1,03 más que USD 1.000,00 × tasa.

Causas, todas en `l10n_ve_igtf`:

1. `account_payment.py` → `_prepare_move_line_default_vals`: el ajuste del pago exacto el mismo día solo se aplicaba si los Bs. del pago estaban a 0,10 Bs. del residual; con redondeo por línea la diferencia es Bs. 1,03 y el ajuste no corría.
2. `account_payment.py` → `_fix_writeoff_balance` (pago con write-off): mismo criterio estricto en Bs.
3. `account_payment.py` → rama IGTF con write-off: la contrapartida usaba `total_base_residual` (suma de TODAS las facturas, en Bs.) en lugar de `base_residual`, y en pagos salientes el monto en divisa de la línea de IGTF se restaba cuando la línea se suma al balance. Mezclaba unidades: en COM/VEN-C04x y C05x el write-off se llevaba Bs. 856.005,86 y la factura de venta quedaba parcial.
4. `account_move.py` → `compute_bi_igtf` decidía con `payment_state`, que es otro campo almacenado cuyo orden de recálculo cambia entre procesos (semilla de hash de Python). Con el saldo en 0 y `payment_state` aún `not_paid`, `bi_igtf` y `igtf_top_aply` quedaban en 0 y no se recalculaban. Es la causa de que `test12_payment_from_invoice_with_igtf_journal_desconciliation` fallara según la corrida. La copia de `l10n_ve_igtf_note_debit` tenía la misma compuerta.

Causas adicionales detectadas con la matriz de pagos parciales (VEN/COM-C08 y los casos de anticipos), también en `l10n_ve_igtf`:

5. El asistente calculaba el IGTF como el 3 % del monto digitado, que ya incluye el propio IGTF: un pago parcial de 412 daba IGTF 12,36 y principal 399,64, y con varios pagos el IGTF total pasaba del tope de la factura (30,37 contra 30,00). La verificación del tope (`calculate_igtf_for_payment`) comparaba el IGTF en la moneda de la factura contra un residual en Bs.
6. El cruce de anticipos con IGTF calculaba el IGTF sobre el monto bruto del anticipo, de modo que al desconciliar y volver a aplicar el mismo pago salía otro IGTF (60,00 contra 58,25).
7. `compute_bi_igtf` atribuía a la factura el IGTF completo del pago aunque solo se hubiera aplicado una parte, y con fechas distintas reconvertía los Bs. a la tasa de otro día (base de 996,22 en vez de 1.000).
8. El cruce de un anticipo sin IGTF que cubre el saldo forzaba los Bs. de las cuentas por cobrar a los de la factura aun con una diferencia real de tasa: el diferencial caía contra la cuenta de anticipo y no salía la nota de diferencial en ventas (VEN-D05).
9. Un sobrante sin diario de anticipos configurado fallaba con un error técnico de base de datos.

## What Changes

- Nuevo `_same_date_payment_covers_residual`: el pago del mismo día cubre la deuda si sus Bs. igualan el residual dentro de 0,10 Bs. (criterio histórico) o si el monto del pago iguala el residual convertido a la moneda del pago dentro de una unidad de redondeo de esa moneda. Un pago parcial o excedente no se fuerza. Con fechas distintas se conserva el criterio estricto y el diferencial real.
- `_prepare_move_line_default_vals` y `_fix_writeoff_balance` usan ese criterio solo el mismo día de la factura.
- IGTF con write-off: la contrapartida usa `base_residual` (la factura del pago) y el monto en divisa de la línea de IGTF saliente se suma.
- Nuevo `_igtf_base_is_computable` en `account.move`: se calcula la base con saldo abierto, o con la factura publicada, no revertida y con conciliaciones; ya no se decide por `payment_state`. Se aplica en `l10n_ve_igtf` y en `l10n_ve_igtf_note_debit`.
- El IGTF se calcula sobre el IMPORTE (el monto que se abona a la deuda), no sobre el monto con IGTF incluido. El campo «Monto sin IGTF» del asistente es el editable; el IGTF es importe × % y el total a pagar (`amount`) es la suma. Un total digitado se separa dividiendo entre 1 + %. Nuevos `igtf_for_principal` (en `l10n_ve_igtf.utils`) y `_igtf_cap_state` (en `account.move`): el tope sale de lo aplicado y el pago que cierra la factura cobra lo que falta del tope, así que el IGTF total suma exactamente el % de la factura.
- `_igtf_advance_cross_amounts`: el cruce de un anticipo consume importe + IGTF; el IGTF sale del importe y el último consumo toma la diferencia, de modo que al desconciliar y reaplicar sale lo mismo que el pago original. Misma lógica en `l10n_ve_igtf_note_debit` (reaplicación y `compute_bi_igtf`) y en la verificación del tope con las notas de débito.
- `compute_bi_igtf`: para pagos con el IGTF calculado sobre el importe, la base y el IGTF se atribuyen a la factura en proporción a lo aplicado (en la moneda del pago) y `foreign_bi_igtf` sale de los importes aplicados. Los libros de ventas y compras muestran el IGTF realmente cobrado (`alter_bi_igtf`).
- `_igtf_cross_force_balance`: el cruce de un anticipo solo fuerza los Bs. al saldo de la factura cuando la diferencia es de redondeo (0,10 Bs.); con una diferencia real de tasa queda en las cuentas por cobrar, donde la ve la lógica de notas o el asiento de diferencial.
- `check_advance_config`: mensaje claro, antes de crear el asiento, cuando falta el diario de anticipos o la cuenta de anticipo del tercero.
- Pruebas con `Form`: `test_igtf_principal_matrix.py` (parciales, tope, pago de más y de menos con ajuste, mezcla con pagos sin IGTF, fechas distintas con y sin notas, anticipos en otra fecha, estado de la factura y `bi_igtf`) y `test_igtf_partial_payments_cap.py`. Se actualizaron los montos de las pruebas existentes que fijaban el IGTF sobre el monto digitado.
- Pruebas con `Form`: `test_igtf_same_date_payment_balance.py` (matriz de 21 casos × redondeo por línea/global × IVA incluido/excluido × ventas/compras, más fechas distintas y los casos C04x/C05x) y `test_igtf_bi_igtf_payment_state_order.py`.

- **Opción de compañía para el redondeo del IGTF**: si se activa y se configuran una cuenta para clientes y otra para proveedores, la diferencia de centavos entre el banco y la factura (solo en Bs, nunca en el importe en divisa) va a una línea separada del mismo pago; el IGTF conserva su valor exacto. Apagada, nada cambia. Lo mismo en el cruce de un anticipo con IGTF: la factura queda exacta, el IGTF exacto y los centavos en la línea de redondeo del cruce. Una diferencia real de tasa (otra fecha y otra tasa) no se absorbe.

- **Fecha de la nota con anticipos**: la nota de diferencial de un anticipo aplicado a una factura posterior lleva la fecha de la factura (la más reciente de los dos apuntes, como el asiento nativo), no la del anticipo.

## Impact

- **Specs afectadas**: `l10n_ve_igtf` (ajuste de balances, línea de IGTF, base acumulada, monto del asistente, cruce de anticipos, libros, cuentas de redondeo), `l10n_ve_igtf_note_debit` (base e IGTF sobre el importe), `l10n_ve_exchange_difference` y `l10n_ve_accountant` (fecha del asiento de compras). Las que ya existen van como `MODIFIED` y las nuevas como `ADDED`.
- **Código**: `l10n_ve_igtf/models/account_payment.py`, `l10n_ve_igtf/models/account_move.py`, `l10n_ve_igtf_note_debit/models/account_move.py`. Versiones: `l10n_ve_igtf` 19.0.1.2.28, `l10n_ve_igtf_note_debit` 19.0.1.0.6, `l10n_ve_exchange_difference` 19.0.0.0.8 (solo una prueba). Sin migración; textos nuevos con traducción es_VE.
- **Qué ve el usuario**: el pago de una factura el mismo día, en otra moneda, la deja pagada con los mismos Bs. de la factura, sin NC/ND ni asiento de diferencial de Bs. 1,03. Con fechas distintas el diferencial real se sigue generando.
- **Lo que no cambia**: el diferencial real con fechas distintas, los pagos sin IGTF y los pagos anteriores (la base del libro de un pago creado con la regla anterior se calcula como antes).
- **Datos existentes**: no se recalculan facturas ya cerradas; las que vuelvan a tocarse calculan `bi_igtf` con la compuerta nueva.
- **Fuera de alcance**: fechas distintas con monedas distintas, «mantener valor en alterna», el cálculo del IGTF de `l10n_ve_pos_igtf` y las integraciones de `integra-addons` que sobrescriben `calculate_igtf_for_payment` (p. ej. `binaural_operative_igtf`); la marca «mantener valor alterno» (ajuste 5), y COM-B01 (USD 0,78): quedan fuera. D04/D07 con el ajuste 5 siguen fuera; el cruce de un anticipo en divisa a una factura en Bs. (D02/D03) sí está resuelto y está en este cambio.
