# l10n_ve_pos_igtf

## Purpose

Aplica el IGTF (Impuesto a las Grandes Transacciones Financieras) a los cobros del Punto de Venta: cálculo del recargo en el frontend según los métodos de pago marcados `apply_igtf`, cobro del recargo como parte del pago (nunca como impuesto de línea), validación backend de "orden pagada" contra el total con IGTF, y asientos de pago con la línea separada hacia la cuenta IGTF de la compañía. Extiende `pos.config`, `pos.order`, `pos.payment`, `pos.payment.method` y `pos.session`, y parchea los modelos y pantallas OWL del PdV. Depende de `l10n_ve_pos` (moneda alterna, conversión y contrato de sincronización) y de `l10n_ve_igtf` (campos `igtf_percentage` y `customer_account_igtf_id` en `res.company`, `bi_igtf` en `account.move`).

## Requirements

### Requirement: Método de pago con IGTF y porcentaje por compañía

Cada método de pago (`pos.payment.method`) DEBE (MUST) poder marcarse con `apply_igtf` (visible en su formulario y cargado al frontend vía `_load_pos_data_fields`), y `pos.config` exponer `igtf_percentage` como related editable de `company_id.igtf_percentage` (definido en `l10n_ve_igtf`), que es el porcentaje usado por el cálculo del frontend.

#### Scenario: Configuración del método

- **WHEN** un administrador marca `apply_igtf` en un método de pago de la caja
- **THEN** los pagos del PdV con ese método generan recargo IGTF usando el porcentaje de la compañía

### Requirement: Apertura de sesión exige la cuenta IGTF configurada

`pos.session.action_pos_session_open` DEBE (MUST) lanzar un error de validación cuando la compañía no tiene `customer_account_igtf_id` configurada, impidiendo abrir la sesión.

#### Scenario: Compañía sin cuenta IGTF

- **WHEN** se intenta abrir una sesión y `customer_account_igtf_id` está vacío
- **THEN** se lanza el error pidiendo configurar la cuenta y el porcentaje, y la sesión no se abre

### Requirement: IGTF calculado sobre la base cubierta por cada pago

`update_igtf()` (frontend, `order_model.js`) DEBE (MUST) recalcular el recargo recorriendo las líneas de pago en orden (`_igtfBaseState`, en espacio normalizado por el signo de `get_total_without_igtf()`): cada pago consume primero base de factura pendiente; solo la porción de base cubierta por una línea con `apply_igtf` genera IGTF (`base * config.igtf_percentage / 100`, redondeo monetario local vía `roundLocalMoney`); el excedente de un pago salda deuda IGTF ya acumulada SIN generar más IGTF —incluida la que esa misma línea acaba de generar, porque el excedente se resta después de sumar `newIgtf`—; los pagos sin `apply_igtf` consumen base sin generar recargo; las líneas de vuelto (monto negativo en el espacio normalizado) y las de monto cero no consumen base.

El resultado se acumula en `igtf_amount`/`bi_igtf` de la orden (con signo, negativo en reembolsos) y en `include_igtf`/`igtf_amount`/`foreign_igtf_amount` de cada línea. `include_igtf` se pone en verdadero en TODA línea con `apply_igtf` que no sea vuelto, incluso cuando la base que cubrió es cero y por tanto su `igtf_amount` queda en cero.

Excepción para reembolsos: cuando la orden es un reembolso y el PdV tiene los datos de `get_refund_igtf`, `update_igtf()` NO DEBE (MUST NOT) calcular el IGTF con los pagos. Toma el IGTF y la base fijos de las órdenes originales (ver «Reembolso devuelve el IGTF cobrado en la orden original») aunque todavía no haya líneas de pago, y los reparte entre las líneas (no vuelto, no cero): primero las de `apply_igtf`, luego el resto en su orden, cada una con `min(pendiente, su monto)`. Con IGTF fijo en 0 ninguna línea lleva IGTF. Sin datos, rige el cálculo descrito arriba.

Una orden ya validada (`finalized`, estado distinto de borrador) cuyo IGTF ya se calculó NO DEBE (MUST NOT) recalcularse cuando el servidor la actualiza (`setup()` corre en cada actualización en Odoo 19): `update_igtf()` devuelve su `igtf_amount` sin tocar la orden ni los pagos, y `setup()` solo inicializa los montos IGTF si no existen. Los pagos pueden volver en otro orden y el cálculo por pagos daría otro IGTF y un «Change» negativo. La primera vez que se calcula una orden (p. ej. cargada tras recargar la página) se calcula normal.

#### Scenario: Pago completo con método IGTF

- **WHEN** una línea con `apply_igtf` cubre exactamente toda la base de la factura
- **THEN** la línea queda con `include_igtf` verdadero y su `igtf_amount` es el porcentaje sobre esa base, que pasa a ser nuevo restante de la orden

#### Scenario: Línea IGTF que no cubre base

- **WHEN** una línea con `apply_igtf` llega cuando la base de la factura ya está cubierta y solo paga deuda IGTF
- **THEN** su `igtf_amount` queda en 0 pero `include_igtf` igualmente queda en verdadero

#### Scenario: Línea que salda deuda IGTF

- **WHEN** una segunda línea paga la deuda IGTF generada por la primera
- **THEN** la porción que salda deuda no genera IGTF adicional (no hay bucle del 3% sobre el 3%)

#### Scenario: Pago mixto

- **WHEN** parte de la base se paga con un método sin `apply_igtf` y el resto con uno con `apply_igtf`
- **THEN** solo la porción de base cubierta por el método con `apply_igtf` genera recargo

#### Scenario: Venta validada que se actualiza desde el servidor

- **GIVEN** una venta mixta validada (Efectivo $ para la base y Efectivo Bs. para el IGTF) con su IGTF ya calculado
- **WHEN** el servidor la actualiza y los pagos vuelven con el de Bs. primero
- **THEN** el IGTF de la orden y de los pagos no cambia
- **AND** el banner y el recibo no muestran un «Change» negativo

#### Scenario: Reembolso con IGTF fijo

- **WHEN** la orden es un reembolso con datos de la original y se paga con un método sin `apply_igtf`
- **THEN** `igtf_amount` y `bi_igtf` de la orden son los de la original (con signo negativo) y la línea de pago lleva `include_igtf` con su parte del IGTF

### Requirement: Reseteo previo y guarda de orden a facturar

`update_igtf()` DEBE (MUST) empezar SIEMPRE poniendo en cero los cuatro montos de la orden (`igtf_amount`, `foreign_igtf_amount`, `bi_igtf`, `foreign_bi_igtf`) y llamando `set_include_igtf(false)`, `set_igtf_amount(0)` y `set_foreign_igtf_amount(0)` en TODAS las líneas de pago, antes de cualquier cálculo; y solo después, si la orden no tiene `to_invoice` activo, salir devolviendo `igtf_amount` en 0 sin recorrer las líneas.

Esa guarda es defensiva y no se alcanza en el stack instalado: `l10n_ve_pos` fuerza `to_invoice = true` en `PosOrder.setup()` y en `setToInvoice()` (SENIAT), y este módulo se apila por encima, de modo que toda orden del PdV llega a `update_igtf()` con `to_invoice` verdadero — incluido el `update_igtf()` que este módulo dispara desde su propio `setup()` y el que dispara `toggleIsToInvoice`.

#### Scenario: Recálculo normal

- **WHEN** se llama `update_igtf()` en una orden del PdV (siempre `to_invoice` verdadero por `l10n_ve_pos`)
- **THEN** los montos de la orden y los flags de todas las líneas se reinician y se vuelven a calcular desde `_igtfBaseState()`

#### Scenario: Orden sin facturación (rama defensiva)

- **WHEN** `to_invoice` es falso porque otro módulo o un caso de datos lo desactivó
- **THEN** `igtf_amount`, `bi_igtf` y sus equivalentes foráneos quedan en 0 y ninguna línea lleva `include_igtf`

### Requirement: Lado foráneo del IGTF derivado con una sola conversión

Cada monto foráneo del IGTF (`foreign_igtf_amount`, `foreign_bi_igtf`) DEBE (MUST) derivarse convirtiendo UNA vez el monto local vía `localToForeign` de `l10n_ve_pos` (`_igtfToForeign`), nunca con un cálculo paralelo en divisa; y `get_foreign_total_paid_with_igtf()` sumar los dos valores foráneos ya derivados (total factura foráneo + IGTF foráneo) redondeando con la moneda alterna.

#### Scenario: Recibo con IGTF en divisa

- **WHEN** la orden generó IGTF
- **THEN** el total foráneo cobrado mostrado es exactamente la suma de las dos partes foráneas visibles (sin drift de redondeo)

### Requirement: El restante de la orden incluye la deuda IGTF

El getter `remainingDue` de la orden DEBE (MUST) devolver `(totalDue + igtf_amount) - amountPaid` cuando hay IGTF generado (con clamp a cero por signo y tolerancia de cash rounding vía `orderIsRounded`/`asymmetricRound`), delegando en el core (`PosOrderAccounting.remainingDue`) cuando `igtf_amount` es cero. Este getter es la precarga de toda línea de pago nueva: la línea toma la deuda de factura más la deuda IGTF acumulada, nunca el IGTF que su propia base generará (ese nace después, en `update_igtf()`).

En un reembolso con IGTF fijo, `remainingDue` DEBE (MUST) ser total + IGTF fijo - pagado desde la primera línea, de modo que se precarga base + IGTF con cualquier método de pago y no aparece vuelto espurio.

Con esa precarga, cobrar una factura completa con un método `apply_igtf` deja una segunda línea pendiente por el recargo. Pero NO hay nada que obligue a dos líneas: si el cajero teclea en una sola línea `apply_igtf` la base más el recargo, el excedente de esa misma línea absorbe en `_igtfBaseState` la deuda IGTF que ella acaba de generar (`unpaidIgtf` se reduce con el `excess` de la propia línea), el `igtf_amount` de la orden y de la línea se conserva, `amountPaid` cubre `totalDue + igtf_amount` y `remainingDue` queda en 0 con una única línea.

#### Scenario: Nueva línea tras generar IGTF

- **WHEN** una línea con `apply_igtf` cubrió exactamente la base y se agrega una segunda línea
- **THEN** la segunda línea se precarga con la deuda IGTF pendiente (no con la deuda total del 3% de la factura)

#### Scenario: Cierre en una sola línea

- **WHEN** el cajero teclea en una sola línea con `apply_igtf` la base más el 3%
- **THEN** el excedente de esa línea salda la deuda IGTF que generó y `remainingDue` devuelve 0 sin necesidad de una segunda línea

#### Scenario: Deuda IGTF parcialmente absorbida

- **WHEN** una línea absorbe parte de la deuda IGTF y su propia base genera nuevo recargo
- **THEN** `remainingDue` refleja solo la deuda pendiente real, no la deuda IGTF total acumulada

#### Scenario: Primera línea de un reembolso

- **GIVEN** un reembolso de base 11,95 con IGTF fijo 0,36
- **WHEN** se agrega la primera línea de pago con Efectivo Bs.
- **THEN** se precarga -12,31 y `remainingDue` queda en 0 sin vuelto

### Requirement: El vuelto respeta el total efectivo con IGTF

El getter `change` DEBE (MUST) calcular el vuelto contra el total efectivo `priceIncl + igtf_amount`, conservando la convención de signo del core (vuelto con signo opuesto al total: negativo en ventas), y devolver 0 mientras lo pagado no supere ese total efectivo.

#### Scenario: Sobrepago con IGTF

- **WHEN** lo pagado excede el total de la factura más el IGTF generado
- **THEN** el vuelto es el excedente sobre el total efectivo, con el signo que espera el backend para la línea `is_change`

### Requirement: Captura en divisa consciente del IGTF

`set_foreign_amount` de la línea de pago DEBE (MUST), cuando la orden está a facturar y hay contexto IGTF (método `apply_igtf` o deuda IGTF acumulada), calcular el adeudado como base de factura pendiente más deuda IGTF (excluyendo la propia línea, vía `_igtfBaseState`), y si el monto en divisa tecleado lo cubre, fijar el monto local EXACTO (`dueLocal` más el sobrepago convertido) sin ida y vuelta de conversión; en cualquier otro caso delega en el comportamiento de `l10n_ve_pos`.

Si lo tecleado es ese adeudado MÁS el IGTF que genera la propia línea (venta con método `apply_igtf` que cubre la base pendiente, el "TOTAL a Pagar con IGTF" en una sola línea), el monto local DEBE (MUST) ser la base pendiente más la deuda IGTF más el IGTF del PdV, exactos, sin convertir el IGTF tecleado. DEBE (MUST) aceptar tanto la suma de las partes ya convertidas como la conversión del total, que pueden diferir en un céntimo. El IGTF propio DEBE (MUST) salir del mismo cálculo por línea que usa `update_igtf` (`_igtfLineAmount`). En un reembolso con IGTF fijo la línea no genera IGTF propio, y un monto tecleado sin signo se toma como salida. Lo adeudado en divisa y el sobrepago DEBEN (MUST) convertirse con las conversiones de la orden de `l10n_ve_pos` (`_convertOrderAmount`, `_convertForeignOrderAmount`): en un reembolso, a la tasa de la venta original.

#### Scenario: Pagar deuda IGTF en divisa

- **WHEN** el cajero teclea en divisa el monto que cubre la base pendiente más la deuda IGTF
- **THEN** el monto local de la línea queda exactamente en el restante local sin ruido de redondeo cambiario

#### Scenario: Total con IGTF tecleado en una sola línea (tarea 88776)

- **GIVEN** una venta de 9.983,01 Bs. a 924,3534 Bs./$ con IGTF 299,49 Bs. ($ 0,32) y "TOTAL a Pagar con IGTF" $ 11,12
- **WHEN** el cajero teclea $ 11,12 en Efectivo $
- **THEN** la línea vale 10.282,50 Bs., no queda restante y "Validar" se habilita

#### Scenario: Reembolso tecleado otro día

- **GIVEN** un reembolso cuya venta original se cobró a 36,5 Bs./$ y hoy la tasa es 40 Bs./$
- **WHEN** el cajero teclea en divisa lo adeudado que muestra la pantalla (a la tasa de la venta)
- **THEN** la línea vale exactamente lo adeudado en Bs., sin devolver de más

### Requirement: Recalculo del IGTF en cada mutación de pagos

La pantalla de pago DEBE (MUST) invocar `update_igtf()` y re-renderizar tras agregar una línea (`addNewPaymentLine` y `addPaymentline` del modelo), editar el monto seleccionado (`updateSelectedPaymentline`), alternar facturación (`toggleIsToInvoice`) y eliminar una línea (`deletePaymentLine`).

#### Scenario: Eliminar la línea que generó IGTF

- **WHEN** el cajero elimina la línea de pago con `apply_igtf`
- **THEN** el recargo se recalcula y desaparece del restante y del panel de estado

### Requirement: Persistencia de los campos IGTF al sincronizar

La sincronización DEBE (MUST) enviar `igtf_amount` y `bi_igtf` de la orden en `PosOrder.serializeForORM`, e inyectar `include_igtf`, `igtf_amount` y `foreign_igtf_amount` en los comandos de `payment_ids` emparejando por `uuid` (las líneas hijas se serializan por recursión directa y no pasan por el serializador del pago). Estos campos NO se declaran en `_load_pos_data_fields` para no volverlos reactivos (evita el bucle de render/sync).

#### Scenario: Orden con IGTF validada

- **WHEN** la orden se sincroniza
- **THEN** `pos.order.igtf_amount`/`bi_igtf` y los campos IGTF de cada `pos.payment` quedan almacenados en el backend

### Requirement: Orden pagada solo cuando cubre el total con IGTF

El backend DEBE (MUST) validar el pago contra el total efectivo `amount_total + igtf_amount` (`_get_total_with_igtf`, redondeado con la moneda de la orden; `igtf_amount` es firmado, así que sirve igual para notas de crédito): `action_pos_order_paid` replica la comparación inline del core sustituyendo el total por el total con IGTF (con las mismas tolerancias de cash rounding) y termina escribiendo `state = "paid"`. `_is_pos_order_paid` — el que usa el asistente de pago desde backend — aplica el mismo total pero por la vía del core: lo pasa por `_get_rounded_amount` y CONSERVA la rama especial de reembolso, en la que si `refunded_order_id.amount_total + total_con_igtf` es cero el objetivo pasa a ser `-refunded_order_id.amount_paid` (el IGTF entra ahí solo indirectamente, por lo que se cobró en la orden original). Ambos métodos delegan íntegramente en el comportamiento nativo cuando `currency_id.is_zero(igtf_amount)`.

Además, para órdenes de reembolso, `action_pos_order_paid` DEBE (MUST) lanzar un `ValidationError` si |`igtf_amount`| supera la suma del IGTF pendiente de sus órdenes originales (IGTF cobrado menos el ya reembolsado en órdenes validadas, sin contar la propia orden) más la tolerancia de redondeo de la moneda. Solo se controla el tope, no la igualdad.

#### Scenario: Pago que no cubre el IGTF

- **WHEN** una orden con IGTF generado se intenta marcar pagada cubriendo solo `amount_total`
- **THEN** se lanza el error "Order ... is not fully paid"

#### Scenario: Orden sin IGTF

- **WHEN** la orden no generó IGTF
- **THEN** la validación de pago es exactamente la nativa (vía `super()`)

#### Scenario: Reembolso con más IGTF del cobrado

- **WHEN** un reembolso trae un IGTF mayor que el pendiente de su orden original más la tolerancia
- **THEN** se lanza un `ValidationError` y la orden no se marca pagada

### Requirement: El IGTF nunca entra en el total de la factura, solo en el monto pagado

El sistema DEBE (MUST) mantener el recargo IGTF fuera de `pos.order.amount_total` y de los totales de la factura: no se agrega ninguna línea de producto ni impuesto por él, y la factura solo recibe `bi_igtf` (base imponible). El recargo viaja exclusivamente dentro de `pos.payment.amount` de las líneas con `apply_igtf` —el frontend fija ese monto como base más IGTF— por lo que `pos.order.amount_paid` SÍ lo incluye; de ahí que la comparación de "orden pagada" tenga que usar `amount_total + igtf_amount` en vez de `amount_total`. Su contrapartida contable es la línea separada hacia `customer_account_igtf_id` del asiento de pago.

#### Scenario: Orden facturada con IGTF cobrado

- **WHEN** una orden de 100 se cobra con un método `apply_igtf` que genera 3 de recargo
- **THEN** `amount_total` sigue siendo 100, la factura no lleva línea ni impuesto por los 3, `amount_paid` llega a 103 y los 3 aparecen en la cuenta IGTF del asiento de pago

### Requirement: La factura recibe la base imponible del IGTF

`_create_invoice` DEBE (MUST) escribir en la factura generada `bi_igtf` con el valor absoluto del `bi_igtf` de la orden, alimentando el campo homónimo de `account.move` definido en `l10n_ve_igtf`.

#### Scenario: Facturación de orden con IGTF

- **WHEN** el backend factura una orden cuyo `bi_igtf` es distinto de cero
- **THEN** la factura queda con esa base imponible IGTF registrada

### Requirement: Asientos de pago con línea separada hacia la cuenta IGTF

`pos.payment._create_payment_moves` DEBE (MUST) reimplementar por completo (sin `super()`) la creación del asiento de pago:

- Salta sin crear nada los pagos cuyo método sea `pay_later` y los de monto cero (`float_is_zero` con el redondeo de la moneda de la orden).
- Para el resto crea un `account.move` en el `journal_id` de la caja con contexto `from_pos=True`, lo vincula al pago (`pos_payment_ids`, `account_move_id`) y arma sus apuntes con `_credit_amounts`/`_debit_amounts` de `pos.session`.
- Con `include_igtf`: el IGTF del pago (`igtf_amount`, en la moneda de la caja, redondeado con la moneda del pago) se convierte a la moneda de la compañía con la misma tasa del pago (`pos_session._update_amounts`). Acredita ese IGTF (monto de la caja y convertido) en `order.company_id.customer_account_igtf_id` —la cuenta se lee de la compañía de la ORDEN— con `foreign_debit`/`foreign_credit` del `foreign_igtf_amount` y `not_foreign_recalculate = True`; y SOLO si `amounts["amount"] - igtf["amount"]` no es cero (`order.currency_id.is_zero`) agrega una segunda línea de crédito por la porción base hacia la cuenta por cobrar del cliente, con el resto en la moneda de la caja y el resto convertido (`amount_converted` del pago menos el del IGTF). En una caja en la moneda de la compañía el resultado es el de antes; en una caja en otra moneda (caja USD, tarea 88204) ya no se copia el IGTF de la caja en la columna de la compañía. En un reembolso (montos negativos) los apuntes se invierten y revierten el IGTF por pagar.
- Sin `include_igtf`: par crédito/débito estándar con los montos foráneos del pago.
- Siempre debita el total en la cuenta receivable resuelta según `split_transactions`/`is_reverse` y contabiliza el asiento (`_post()`).
- Tras contabilizar escribe en el asiento `foreign_rate` y `foreign_inverse_rate` AMBOS iguales al `foreign_rate` del pago (no existe `foreign_inverse_rate` en `pos.payment`) con `manually_set_rate = True`, para que `l10n_ve_accountant` no lo recalcule a la tasa del día.

#### Scenario: Pago con IGTF y porción base

- **WHEN** el cierre genera el asiento de un pago con `include_igtf` cuyo monto excede el IGTF
- **THEN** el asiento tiene una línea de crédito hacia la cuenta IGTF por el recargo, otra hacia la cuenta por cobrar por la base, y el débito total, todos con sus montos foráneos y la tasa del pago

#### Scenario: Pago que solo cubre deuda IGTF

- **WHEN** el monto del pago es exactamente igual a su `igtf_amount`
- **THEN** no se crea la línea de la porción base y el asiento queda con la sola línea de crédito a la cuenta IGTF más el débito

#### Scenario: Pago sin IGTF

- **WHEN** el pago no incluye IGTF
- **THEN** el asiento tiene el par crédito/débito estándar con `foreign_debit`/`foreign_credit` del `foreign_amount` del pago

#### Scenario: Método a crédito o pago en cero

- **WHEN** el pago es de un método `pay_later` o su monto es cero
- **THEN** no se crea ningún asiento para ese pago

#### Scenario: Venta en la caja USD (tarea 88204)

- **GIVEN** una compañía en Bs. con la caja en USD y un pago de 103 $ con IGTF de 3 $
- **WHEN** se genera el asiento del pago
- **THEN** la línea de IGTF lleva 3 × tasa en Bs. y la del cliente 100 × tasa
- **AND** el asiento cuadra

#### Scenario: Reembolso en la caja USD

- **GIVEN** un pago de reembolso de -103 $ con IGTF de -3 $ en la caja USD
- **WHEN** se genera el asiento del pago
- **THEN** la cuenta de IGTF por pagar se debita por 3 × tasa en Bs. y la del cliente por 100 × tasa

### Requirement: Panel de estado de pago con desglose IGTF

Cuando alguna línea de pago usa un método `apply_igtf`, o cuando la orden es un reembolso con IGTF fijo distinto de cero, el panel de estado de la pantalla de pago DEBE (MUST) mostrar la base imponible (`bi_igtf`), el IGTF generado, su equivalente foráneo y el renglón fijo "TOTAL a Pagar con IGTF" calculado como total de factura más el porcentaje sobre la factura COMPLETA (`get_total_with_igtf`, valor de referencia que no varía con lo pagado). En un reembolso con IGTF fijo, el total de referencia es el total más el IGTF fijo (con su alterno), no el porcentaje sobre el total; su alterno usa el IGTF convertido a la tasa de la venta original, la misma de los pagos del reembolso. Además, cada línea de pago con `include_igtf` muestra su recargo en formato "local / foráneo".

#### Scenario: Método IGTF seleccionado

- **WHEN** el cajero agrega una línea con un método `apply_igtf`
- **THEN** aparece el bloque con BI IGTF, IGTF, Foreign IGTF y el total de referencia con IGTF

#### Scenario: Reembolso con IGTF fijo y método sin IGTF

- **WHEN** el cajero reembolsa con Efectivo Bs. una orden que cobró IGTF
- **THEN** aparece el bloque de desglose con el IGTF a devolver

### Requirement: Pantalla de pago exitoso con el IGTF realmente cobrado

La pantalla de recibo DEBE (MUST) mostrar el total efectivamente cobrado usando el IGTF real de la orden (`igtf_amount`, vía `orderAmountPlusTip` reescrito y `get_foreign_total_paid_with_igtf` para el foráneo), con un renglón de desglose "IGTF: local / foráneo"; las órdenes sin IGTF delegan en el comportamiento nativo y en el total foráneo puro de `l10n_ve_pos`.

#### Scenario: Cobro parcial con IGTF

- **WHEN** solo parte de la factura se pagó con un método `apply_igtf`
- **THEN** la pantalla muestra factura + IGTF realmente generado (no el 3% de la factura completa)

#### Scenario: Orden sin IGTF

- **WHEN** la orden no generó IGTF
- **THEN** la pantalla muestra exactamente los totales que mostraba sin este módulo

### Requirement: Captura en una moneda de cobro consciente del IGTF

Al teclear un pago en una tercera moneda de cobro (`setTenderAmount` de `l10n_ve_pos`) con la orden a facturar y contexto IGTF (método con `apply_igtf` o deuda IGTF acumulada), lo adeudado DEBE (MUST) ser el mismo restante que usa la captura en divisa: la base de factura pendiente más la deuda IGTF, sin el IGTF que generará la línea. Si lo tecleado es ese restante MÁS el IGTF que genera la propia línea, la línea DEBE (MUST) valer en la caja la base pendiente más el IGTF del PdV, exactos (por partes o por la conversión del total); si es más, lo tecleado convertido.

#### Scenario: Pago en euros que cubre la base pendiente y la deuda IGTF

- **WHEN** la orden tiene deuda IGTF de un pago anterior y el cajero cobra en euros lo que se propone
- **THEN** la línea vale exactamente la base pendiente más la deuda IGTF, sin ruido de conversión

#### Scenario: Total con IGTF tecleado en euros

- **GIVEN** una venta de 9.983,01 Bs. a 1.011,7325 Bs./€ con IGTF 299,49 Bs.
- **WHEN** el cajero teclea € 10,16 o € 10,17 en Efectivo EUR
- **THEN** la línea vale 10.282,50 Bs. y no queda restante

### Requirement: Reembolso devuelve el IGTF cobrado en la orden original

Un reembolso del PdV DEBE (MUST) devolver el IGTF cobrado en la orden original, sin importar con qué métodos de
pago se reembolse. `pos.order.get_refund_igtf(order_ids)` DEBE (MUST) devolver, por orden original, su total,
IGTF y base IGTF, y lo ya reembolsado de cada uno, en valores positivos y en la moneda de la orden. El PdV DEBE
(MUST) usar ese IGTF como fijo, pidiéndolo al montar la pantalla de pago después de asegurar la carga de la
orden original (`ensureRefundedOrderLoaded`): lo prorratea por monto en reembolsos parciales y lo reparte entre las líneas de
pago para el asiento. Una orden original sin IGTF NO DEBE (MUST NOT) generar IGTF al reembolsarse. El backend
DEBE (MUST) rechazar un reembolso cuyo IGTF supere el pendiente de sus órdenes originales más la tolerancia de
redondeo de la moneda, sin exigir igualdad.

#### Scenario: Reembolso con un método sin IGTF (tarea 88206)

- **GIVEN** una orden pagada en Efectivo $ con IGTF, de base 11,95 e IGTF 0,36
- **WHEN** se reembolsa completa con Efectivo Bs.
- **THEN** el PdV precarga -12,31, muestra el desglose IGTF y la nota de crédito queda con IGTF 0,36
- **AND** la cuenta de IGTF por pagar se revierte

#### Scenario: Replicar pagos con Bs. primero (tarea 88207)

- **GIVEN** una venta de Efectivo $ 70,50 con IGTF 2,12 saldado con Efectivo Bs.
- **WHEN** se reembolsa replicando los pagos y la línea de Efectivo Bs. (-2,12) va primero
- **THEN** el IGTF devuelto es 2,12, no 2,05
- **AND** no queda «Cambio foráneo» de 0,07

#### Scenario: Original sin IGTF reembolsada en divisas (escenario 2-B)

- **GIVEN** una orden pagada en Bs., sin IGTF
- **WHEN** se reembolsa con un método `apply_igtf` en $
- **THEN** el IGTF del reembolso es 0 y ninguna línea lleva `include_igtf`

#### Scenario: Orden mixta

- **GIVEN** una orden pagada con $40 con IGTF y $60 en Bs.
- **WHEN** se reembolsa completa
- **THEN** se devuelve solo el IGTF de los $40

#### Scenario: Reembolso parcial prorrateado por monto

- **GIVEN** una orden de 27,61 con 3 productos iguales e IGTF 0,60
- **WHEN** se reembolsa un producto
- **THEN** el IGTF devuelto es 0,20, con la base IGTF prorrateada igual

#### Scenario: El último parcial toma el resto

- **GIVEN** una orden con reembolsos parciales validados que suman parte del IGTF
- **WHEN** el reembolso agota el total pendiente de la orden
- **THEN** devuelve exactamente el IGTF pendiente, sin deriva de redondeo

#### Scenario: Tope en el backend

- **WHEN** se intenta marcar pagado un reembolso cuyo |IGTF| supera el pendiente más la tolerancia
- **THEN** se lanza un `ValidationError` (mensaje en inglés, traducido en `es_VE.po`)
- **AND** un IGTF menor o igual al pendiente no se bloquea

#### Scenario: Cambio con total neto positivo

- **GIVEN** una orden de reembolso con productos nuevos que superan lo devuelto (total neto positivo)
- **WHEN** se registran los pagos
- **THEN** el IGTF se calcula como siempre, con los pagos, y el tope del backend no se aplica

#### Scenario: Cambio con total neto positivo cuenta lo prorrateado de la original

- **GIVEN** un cambio con total neto positivo ya validado que devolvió parte de una orden con IGTF
- **WHEN** se calcula lo ya devuelto de esa orden en `get_refund_igtf`
- **THEN** el cambio aporta la parte prorrateada del IGTF y la base de la ORIGINAL (por monto devuelto), no su propio
  `igtf_amount`
- **AND** un reembolso posterior no devuelve de más

#### Scenario: Sin datos del servidor al validar

- **GIVEN** un reembolso con líneas reembolsadas cuyo IGTF cobrado no se pudo cargar
- **WHEN** el cajero valida el pago
- **THEN** el PdV reintenta la carga y, si sigue sin datos, muestra un aviso y no valida
- **AND** el cálculo con los pagos del reembolso solo se usa mientras se arma la orden

#### Scenario: Los datos del reembolso sobreviven a la sincronización

- **GIVEN** un reembolso con los datos de `get_refund_igtf` cargados
- **WHEN** la orden se sincroniza y el servidor actualiza el registro (se vuelve a ejecutar `setup()`)
- **THEN** `refund_igtf_data` se conserva y el IGTF sigue fijo, sin caer al cálculo por pagos
- **AND** el recibo no muestra un «Change» igual al IGTF

#### Scenario: NC del PdV en estado reversed

- **GIVEN** la nota de crédito de un reembolso del PdV, con `reversed_entry_id`, que el core deja en `payment_state = 'reversed'` aunque se salda con el asiento de pago con IGTF
- **WHEN** se recomputa `compute_bi_igtf`
- **THEN** `_igtf_base_is_computable()` devuelve verdadero y la NC queda con la base y el tope del IGTF del asiento conciliado
- **AND** una NC que no es del PdV en el mismo estado no se calcula

#### Scenario: Todo el IGTF en una línea

- **GIVEN** un reembolso con varias líneas de pago
- **WHEN** se reparte el IGTF fijo
- **THEN** va entero a la primera línea `apply_igtf` cuyo monto lo supere, si no a la de mayor monto que lo supere
- **AND** solo si ninguna lo supera se reparte proporcional al monto, cada parte menor que su línea

#### Scenario: Alterna del IGTF en reembolso

- **WHEN** se fija el IGTF de un reembolso
- **THEN** su equivalente alterno, en la orden y en cada línea, usa la misma conversión que los pagos del reembolso
  (tasa de la venta original)

### Requirement: IGTF de la caja en otra moneda calculado desde los Bs.

En una caja cuya moneda NO es la de la compañía, el IGTF de cada pago en divisa DEBE (MUST) calcularse en la
moneda de la compañía sobre los Bs. de la porción de base que cubre ese pago (el mismo monto que recibe la máquina
fiscal), y el IGTF en la moneda de la caja DEBE (MUST) derivarse de él. `l10n_ve_pos_igtf` DEBE (MUST) consultar
ese cálculo por `_getCompanyIgtfForPayment(payment, excludeLine, base)` solo si el método existe, desde el
único cálculo por línea (`_igtfLineAmounts`, del que sale `_igtfLineAmount`), y guardar el IGTF en Bs. en
`company_igtf_amount` de la línea y de la orden. El total con IGTF tecleado en una línea (`dueWithOwnIgtf`) DEBE
(MUST) consultarlo con la propia línea como `excludeLine`, para esperar el mismo IGTF que `update_igtf` generará.
El renglón «TOTAL a Pagar con IGTF» (`get_total_with_igtf`, `get_foreign_total_with_igtf`) DEBE (MUST) consultarlo
sin línea (`payment` null) con la factura completa como base. Sin ese método, o con resultado nulo, el cálculo NO
DEBE (MUST NOT) cambiar. La caja en la moneda de la compañía NO DEBE (MUST NOT) cambiar.

#### Scenario: Orden de $ 237,63 pagada en divisa

- **GIVEN** una caja USD con la compañía en Bs., orden de $ 237,63 (219.654,10 Bs.) a 924,3534
- **WHEN** se paga con Efectivo $ y el gancho devuelve local 7,13 y company 6.589,62
- **THEN** la línea lleva `igtf_amount` 7,13 y `company_igtf_amount` 6.589,62, igual que la orden

#### Scenario: Total del panel desde los Bs.

- **GIVEN** una orden de $ 10,50 en la caja USD (3 % en la caja: $ 0,32) y el gancho devuelve local 0,31
- **THEN** «TOTAL a Pagar con IGTF» muestra $ 10,81, el total que se cobrará

#### Scenario: Sin el gancho

- **GIVEN** que `_getCompanyIgtfForPayment` no existe, o devuelve null
- **WHEN** se actualiza el IGTF
- **THEN** el IGTF es el 3 % de la base cubierta y `company_igtf_amount` queda en 0

### Requirement: Asiento con el IGTF en Bs. de la caja en otra moneda

El IGTF del pago (`igtf_amount`) DEBE (MUST) convertirse a la moneda de la compañía con la tasa del pago. Si
`company_igtf_amount` no es 0 y la moneda del pago no es la de la compañía, la línea del IGTF DEBE (MUST) usar ese
monto en la moneda de la compañía y la cuenta por cobrar el resto, con el mismo signo. Con 0 se convierte como
siempre.

#### Scenario: Asiento con el IGTF calculado en Bs.

- **GIVEN** un pago de $ 103 con `company_igtf_amount` 2.773,06 en una caja USD
- **WHEN** se crea el asiento de pago
- **THEN** el crédito del IGTF es 2.773,06 y el de la CxC es 103 × tasa − 2.773,06
- **AND** el asiento cuadra

#### Scenario: Orden sin IGTF en Bs.

- **GIVEN** un pago con `company_igtf_amount` 0
- **WHEN** se crea el asiento
- **THEN** el IGTF es `igtf_amount` × tasa, como antes

### Requirement: Reembolso devuelve el IGTF en Bs. cobrado en la orden original

Además del IGTF en la moneda de la caja, `get_refund_igtf` DEBE (MUST) devolver `company_igtf_amount` y
`refunded_company_igtf_amount` (Bs., positivos; 0 si la venta no lo guardó). El PdV DEBE (MUST) repartir el IGTF
en Bs. prorrateado entre las líneas de pago del reembolso y fijar `company_igtf_amount` de la orden; si alguna
original tiene IGTF sin su monto en Bs., `company_igtf_amount` DEBE (MUST) quedar en 0.

#### Scenario: Reembolso total de una venta con IGTF en Bs.

- **GIVEN** una venta con IGTF $ 7,13 y 6.589,62 Bs.
- **WHEN** se reembolsa completa
- **THEN** la orden y la línea llevan `company_igtf_amount` -6.589,62

#### Scenario: Venta anterior sin IGTF en Bs.

- **GIVEN** una venta con IGTF pero `company_igtf_amount` 0
- **WHEN** se reembolsa
- **THEN** `company_igtf_amount` del reembolso es 0 y el asiento convierte como antes
