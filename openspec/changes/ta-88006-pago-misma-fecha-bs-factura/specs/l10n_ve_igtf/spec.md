## MODIFIED Requirements

### Requirement: Ajuste de balances en pagos del wizard sin IGTF

Para un pago creado desde el wizard (`payment_from_wizard`) cuyo `igtf_amount` es cero o negativo, `_prepare_move_line_default_vals` DEBE (MUST) forzar la cuadratura contra el residual real de las facturas origen. Cuando el pago trae líneas de write-off y el asiento tiene al menos tres líneas, `_fix_writeoff_balance` fija el balance de la contrapartida (`vals[1]`) en el negativo del residual firmado de las facturas origen (`-amount_residual_signed`), recalcula su `amount_currency` desde ese balance y absorbe la diferencia en la línea de write-off (`vals[2]`), solo si el pago cubre la deuda (ver abajo); cuando no hay write-off, todas las facturas origen tienen la misma fecha de documento y esa fecha coincide con la del pago, fija los balances de las dos primeras líneas en ±`amount_residual_signed` según el `payment_type` (liquidez positiva y contrapartida negativa en pagos `inbound`; al revés en `outbound`), de modo que el balance conserve el signo de `amount_currency` también al pagar notas de crédito.

Un pago del mismo día de la factura «cubre la deuda» (`_same_date_payment_covers_residual`) cuando sus Bs. igualan el residual dentro de 0,10 Bs. (en el caso con write-off, dentro del redondeo de la moneda de la compañía), o cuando el monto del pago iguala el residual en la moneda del pago dentro de una unidad de redondeo de esa moneda. Con fechas distintas entre la factura y el pago, o con un pago parcial o excedente, NO se fuerza: se conserva el diferencial cambiario real.

#### Scenario: Pago con write-off sin IGTF

- **WHEN** se crea desde el wizard un pago sin IGTF con línea de write-off cuyo balance de contrapartida difiere del residual de la factura, y el pago cubre la deuda
- **THEN** la contrapartida queda por el residual en moneda de la compañía y el write-off absorbe la diferencia

#### Scenario: Pago exacto en la fecha de la factura

- **WHEN** un pago sin IGTF ni write-off cancela una única factura cuya fecha de documento es la del pago y cubre la deuda
- **THEN** los balances de liquidez y contrapartida se fijan en el residual de la factura con los signos correspondientes al tipo de pago

#### Scenario: Pago en otra moneda con IVA redondeado por línea

- **GIVEN** una factura de USD 1.000,00 cuyas líneas redondeadas (862,07 más IVA 16 %) suman Bs. 1,03 más que USD 1.000,00 por la tasa
- **WHEN** se paga el mismo día en USD o en Bs. desde el wizard
- **THEN** los Bs. del pago son los de la factura, la factura queda pagada y no nace NC, ND ni asiento de diferencial

#### Scenario: Fechas distintas

- **WHEN** la factura es del 25/09 y el pago del 28/09 en otra moneda
- **THEN** los Bs. del pago no se igualan a los de la factura y el diferencial cambiario real se genera

### Requirement: Línea contable de IGTF en el asiento del pago

Al generar las líneas del pago (`_prepare_move_line_default_vals`), un pago creado desde el wizard (`payment_from_wizard`) con `igtf_percentage` distinto de cero e `igtf_amount` mayor que cero DEBE (MUST) agregar una línea "IGTF" contra la cuenta IGTF de la compañía (`customer_account_igtf_id` o `supplier_account_igtf_id` según `partner_type`, con error si no está configurada), ajustando la contrapartida por cobrar/pagar para separar la porción del impuesto y recalculando la línea de write-off cuando existe; la línea no se genera cuando alguna factura origen pertenece al diario de compra internacional, ni en flujos con contexto `from_pos`, ni cuando las líneas ya incluyen una sobre la cuenta de anticipo del partner.

Cuando el pago cubre la deuda el mismo día de la factura, el balance de la contrapartida DEBE (MUST) ser el residual de las facturas del pago (`base_residual`), no la suma de todas las facturas origen (`total_base_residual`), y el write-off DEBE (MUST) quedar en las mismas unidades del balance: en un pago saliente, el monto en divisa de la línea de IGTF se SUMA al total sin write-off (igual que su balance), no se resta.

#### Scenario: Pago de cliente con IGTF

- **WHEN** se crea desde el wizard un pago entrante con IGTF calculado
- **THEN** el asiento del pago incluye una línea "IGTF" al crédito por la porción del impuesto contra la cuenta IGTF de clientes

#### Scenario: Cuenta IGTF sin configurar

- **WHEN** se genera la línea de IGTF sin cuenta IGTF configurada en la compañía
- **THEN** se lanza un error pidiendo asignarla en los ajustes

#### Scenario: Factura de importación

- **WHEN** las facturas origen del pago pertenecen a un diario de compra internacional
- **THEN** el asiento del pago no incluye línea de IGTF

#### Scenario: Pago con IGTF y write-off (COM/VEN-C04x y C05x)

- **WHEN** se paga desde el wizard, en un diario IGTF de otra moneda, una factura con una diferencia mínima conciliada contra una cuenta de ajuste
- **THEN** el write-off es la diferencia mínima y la factura queda pagada (ventas C04x: Bs. 1.343,36 y no Bs. 856.005,86; C05x: Bs. 5.595,59 y no Bs. 1.831.906,77; compras C04x: Bs. 4.252,23 y no Bs. 975.900,91)

### Requirement: Base imponible del IGTF acumulada en la factura

`compute_bi_igtf` de `account.move` DEBE (MUST) mantener por factura: `igtf_top_aply` (tope = `amount_total_signed` por el porcentaje, menos el porcentaje de IGTF de los importes conciliados por pagos sin línea de IGTF), `bi_igtf` (base imponible acumulada de los pagos con IGTF conciliados, limitada a `amount_total_signed`), `alter_bi_igtf` (IGTF acumulado aplicado) y `foreign_bi_igtf` (base convertida a la moneda del documento, limitada a `amount_total`), recorriendo los asientos de pago conciliados y sus conciliaciones parciales, derivados directamente de `matched_debit_ids`/`matched_credit_ids` sobre las líneas conciliables y resueltos con `.sudo()` (ver el requisito vigente sobre el acceso a pagos de otra compañía).

El cálculo DEBE (MUST) ejecutarse cuando `_igtf_base_is_computable` es verdadero: la factura tiene saldo abierto (`amount_residual` distinto de cero), o su `payment_state` ya es `paid` o `in_payment` (lo que la compuerta anterior ya aceptaba), o está publicada (`state == 'posted'`), no está revertida (`payment_state != 'reversed'`) y tiene conciliaciones en sus líneas conciliables. En cualquier otro caso los cuatro campos quedan en cero. El cálculo NO DEBE (MUST NOT) exigir `payment_state` actualizado para ejecutarse: es otro campo almacenado cuyo orden de recálculo respecto de `bi_igtf` varía entre procesos; con el saldo en cero y `payment_state` aún en `not_paid`, la base y el tope quedaban en cero y, como `bi_igtf` depende solo de `amount_residual`, no se recalculaban (`test12_payment_from_invoice_with_igtf_journal_desconciliation` fallaba según la corrida).

#### Scenario: Factura pagada con IGTF

- **WHEN** una factura tiene un pago conciliado cuyo asiento contiene línea de IGTF
- **THEN** `bi_igtf` acumula la base del pago, `alter_bi_igtf` acumula el IGTF y ninguno supera los topes de la factura

#### Scenario: Pago sin IGTF

- **WHEN** el pago conciliado no tiene línea de IGTF
- **THEN** el tope `igtf_top_aply` se reduce en el porcentaje de IGTF del importe conciliado por ese pago

#### Scenario: Documento sin residual y sin pagos

- **WHEN** el documento tiene residual cero, no tiene conciliaciones o está en borrador
- **THEN** `igtf_top_aply`, `bi_igtf`, `alter_bi_igtf` y `foreign_bi_igtf` quedan en cero

#### Scenario: Factura pagada con `payment_state` desactualizado

- **WHEN** se recalcula la base de una factura publicada, con saldo cero y conciliada, cuyo `payment_state` aún figura `not_paid`
- **THEN** la base y el tope se calculan igual que con `payment_state` `paid`, en cualquier orden de recálculo

#### Scenario: Factura revertida

- **WHEN** la factura tiene `payment_state` `reversed`
- **THEN** los cuatro campos quedan en cero

#### Scenario: Pago conciliado en una compañía sin acceso de lectura para el usuario actual

- **GIVEN** una factura conciliada contra un pago cuyo asiento vive en una compañía a la que el usuario actual no tiene acceso de lectura
- **WHEN** se recomputa `compute_bi_igtf` para esa factura
- **THEN** el cálculo se completa sin `AccessError`, incluyendo ese pago en la base imponible

**Nota sobre la decisión de no recalcular facturas cerradas:** se mantiene la decisión vigente (sin migración): los campos se recalculan cuando la factura vuelve a tocarse. La nota anterior que describía `payment_state` como una simplificación sin escenario conocido queda sustituida por esta compuerta: sí había un escenario (el orden de recálculo entre procesos) y se corrige quitando `payment_state` de la compuerta.

### Requirement: El monto del wizard incluye el IGTF

Cuando `is_igtf` está activo, `_compute_amount` del wizard DEBE (MUST) fijar `amount` como el importe por defecto a pagar más el IGTF calculado sobre ese importe, exponiendo el IGTF en `igtf_amount`/`igtf_to_show`. El campo editable es el importe («Importe», `amount_without_difference`) y `amount` queda de solo lectura; el IGTF se recalcula sobre el importe editado y `payment_difference` se calcula contra el importe efectivo (monto menos IGTF).

#### Scenario: Apertura del wizard con IGTF

- **WHEN** el wizard se abre con IGTF aplicable
- **THEN** el importe es el residual por defecto, el IGTF es el porcentaje de ese importe y `amount` es la suma

#### Scenario: Edición manual del importe

- **WHEN** el usuario cambia el importe del pago
- **THEN** el IGTF se recalcula sobre el nuevo importe y `payment_difference` compara el importe efectivo contra lo adeudado

### Requirement: Cruce de anticipo al aplicarlo a una factura

Al aplicar un anticipo desde el widget (`js_assign_outstanding_line` sobre una línea de anticipo: `is_advance_move`, con `origin_payment_advanced_payment_id`, o cuyo pago origen tiene `is_advance_payment`), el sistema DEBE (MUST) crear un asiento de cruce ("CRUCE DE ANTICIPO") en el diario `advance_payment_igtf_journal_id`, con una línea en la cuenta de anticipo y su contrapartida en la cuenta por cobrar/pagar de la factura por el mínimo entre el residual de la factura y el anticipo disponible según el widget, fechado en la fecha de conversión del widget (o en la del pago con `keep_alter_value_vef`), publicarlo y conciliarlo: las líneas de anticipo contra el pago original y las por cobrar/pagar contra la factura (`_reconcile_move_with_payment_difference`). La línea "IGTF" solo se agrega cuando el diario del pago es IGTF, el partner aplica IGTF, el diario de la factura no es de compra internacional, el pago no está marcado «no aplicar IGTF» y el IGTF del importe cruzado (`_igtf_advance_cross_amounts`) es mayor que cero.

En una factura en Bs. con anticipo en divisa el widget propone el valor del propio asiento del anticipo y el cruce lo toma (sus Bs. y su divisa); los centavos de redondeo no son diferencial y, con la opción de redondeo activa, van a la cuenta de redondeo del IGTF.

`_reconcile_move_with_payment_difference` DEBE (MUST), tras conciliar las líneas por cobrar/pagar, forzar el recálculo (`env.add_to_compute`) de `payment_state` en la factura.

#### Scenario: Aplicación de anticipo simple

- **WHEN** se aplica un anticipo sin IGTF a una factura con saldo
- **THEN** se crea y publica un asiento de cruce por el monto aplicado y la factura queda conciliada por esa porción

#### Scenario: Cruce de anticipo que salda la factura actualiza payment_state

- **GIVEN** una factura con residual pendiente
- **WHEN** se aplica un anticipo que salda la factura por completo
- **THEN** `payment_state` de la factura queda en `paid`

#### Scenario: Anticipo con IGTF

- **WHEN** el anticipo proviene de un diario IGTF, el partner aplica IGTF y la factura no es de compra internacional
- **THEN** el cruce incluye una línea "IGTF" calculada sobre el importe cruzado

#### Scenario: Anticipo aplicado a una importación

- **WHEN** la factura pertenece a un diario con `is_purchase_international`
- **THEN** el cruce se crea sin línea de IGTF

#### Scenario: Anticipo agotado

- **WHEN** el monto disponible del anticipo para la factura es cero
- **THEN** se lanza un error indicando que no se encontró el monto de anticipo a aplicar

#### Scenario: Anticipo en divisa a factura en Bs.

- **GIVEN** un anticipo de USD 116,87 y una factura en Bs. del mismo valor
- **WHEN** se aplica el anticipo
- **THEN** el widget propone los Bs. del asiento del anticipo, la factura cierra con sus Bs. exactos y no queda diferencial en la cuenta de anticipo

### Requirement: Columna IGTF en los libros fiscales

El módulo DEBE (MUST) extender los libros de ventas y compras de `l10n_ve_invoice` con un grupo/columna "IGTF" que muestra el IGTF realmente cobrado (`alter_bi_igtf`) de cada documento cuando es mayor que cero (0 en caso contrario), con signo negativo únicamente en las notas de crédito (`out_refund` en ventas, `in_refund` en compras); los flags `not_show_igtf_sale_order` / `not_show_igtf_purchase_order` de la compañía del wizard suprimen el grupo de columnas IGTF del Excel.

#### Scenario: Factura con IGTF en el libro de ventas

- **WHEN** una factura del libro tiene IGTF aplicado
- **THEN** su línea muestra el IGTF cobrado en la columna IGTF

#### Scenario: Columna oculta

- **WHEN** la compañía del wizard tiene `not_show_igtf_sale_order`
- **THEN** el libro de ventas se genera sin el grupo de columnas IGTF

## ADDED Requirements

### Requirement: El IGTF se calcula sobre el importe y el total es la suma

El IGTF de un pago o cruce con diario de IGTF DEBE (MUST) ser el porcentaje del IMPORTE que se abona a la deuda, nunca del monto con el IGTF incluido. El asistente expone «Monto sin IGTF» como el campo editable; el total a pagar (`amount`) es importe más IGTF. Un total digitado se separa dividiendo entre 1 + porcentaje. El IGTF de todos los pagos de una factura NO DEBE (MUST NOT) pasar de porcentaje × (total de la factura − lo pagado sin IGTF); el pago que cierra la factura cobra lo que falta del tope.

#### Scenario: Pago parcial

- **GIVEN** una factura de USD 1.000 y un diario con IGTF al 3 %
- **WHEN** el usuario escribe un importe de 400
- **THEN** el IGTF es 12,00, el total a pagar 412,00 y la factura queda debiendo 600,00; el segundo pago propone importe 600,00, IGTF 18,00 y total 618,00

#### Scenario: Pago con ajuste de menos o de más

- **WHEN** el importe es 995 con «Marcar como pagado», o 1.070 con «Marcar como pagado»
- **THEN** el IGTF es 29,85 (el % de lo pagado) o 30,00 (el tope), y la diferencia va a la cuenta de ajuste sin incluir IGTF

### Requirement: Cruce de anticipos con IGTF sobre el importe

El cruce de un anticipo con IGTF DEBE (MUST) consumir importe más IGTF: si el anticipo alcanza, el importe es el saldo de la factura y el IGTF lo que falta del tope; si no alcanza, el importe es el bruto entre 1 + porcentaje y el IGTF la resta. Al desconciliar y volver a aplicar el mismo pago el IGTF y la base del libro DEBEN (MUST) ser los del pago original. Si el pago está marcado «no aplicar IGTF» (`_igtf_is_skipped()`, que extienden módulos como `binaural_operative_igtf`) el cruce NO DEBE (MUST NOT) crear IGTF: consume solo el importe. Sin diario de anticipos configurado DEBE (MUST) avisar con un mensaje claro antes de crear el asiento.

El cruce de un anticipo sin IGTF solo DEBE (MUST) forzar los Bs. al saldo de la factura cuando la diferencia es de redondeo; con una diferencia real de tasa el diferencial queda en las cuentas por cobrar de la factura.

#### Scenario: Anticipo aplicado en otra fecha

- **GIVEN** un anticipo de USD 1.000 del día 0 (855,6625) y una factura de USD 1.000 del día 3 (857,0058)
- **WHEN** se aplica el anticipo a la factura
- **THEN** el diferencial de Bs. 1.343,30 queda en las cuentas por cobrar (nota de diferencial en ventas con la opción activa; asiento interno en compras) y la cuenta de anticipo cierra en cero

#### Scenario: Anticipo marcado «no aplicar IGTF»

- **GIVEN** un pago con diario IGTF marcado para no aplicar IGTF, que queda como anticipo
- **WHEN** se aplica el anticipo a una factura
- **THEN** el cruce no crea línea ni nota de IGTF y consume solo el importe

### Requirement: Cuentas de diferencia por redondeo del IGTF

La compañía DEBE (MUST) poder activar `igtf_rounding_diff_enabled` y configurar una cuenta de clientes y una de proveedores (de resultados: Ingresos, Otros ingresos, Gastos o Costos directos, pertenecientes a la compañía). Con la opción activa, la diferencia de centavos en Bs. entre el pago (o cruce de anticipo) y la factura, causada solo por redondear la divisa a centavos, DEBE (MUST) ir a una línea propia dentro del mismo asiento y el IGTF conserva su valor exacto. Con la opción apagada nada cambia. Una diferencia real de tasa NO DEBE (MUST NOT) absorberse. Activar la opción sin ambas cuentas, o con cuentas de otra compañía, DEBE (MUST) fallar al guardar.

#### Scenario: Pago con redondeo y opción activa

- **WHEN** un pago con IGTF deja Bs. 1,03 de diferencia por redondeo de la divisa
- **THEN** esos Bs. quedan en la cuenta de redondeo y la línea de IGTF queda con su valor exacto

#### Scenario: Opción sin cuentas

- **WHEN** se activa la opción sin indicar la cuenta de clientes o la de proveedores
- **THEN** se muestra un error y no se guarda
