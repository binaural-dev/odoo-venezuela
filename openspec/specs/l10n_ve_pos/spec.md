# l10n_ve_pos

## Purpose

Adapta el Punto de Venta de Odoo 19 a la operación venezolana: tasa operativa de la caja tomada de `l10n_ve_rate`, manejo dual de montos (moneda principal y moneda alterna) en órdenes, pagos, asientos y reportes, facturación obligatoria de toda orden (SENIAT), reembolsos a la tasa histórica, movimientos de compensación (cross moves) para métodos de pago en divisa, carga de cadenas de listas de precios, formulario reducido de contacto para el cajero y permisos de caja. Extiende `pos.config`, `pos.session`, `pos.order`, `pos.order.line`, `pos.payment`, `pos.payment.method`, `account.move`, `account.partial.reconcile`, `account.tax`, `res.company`, `res.config.settings`, `res.currency`, `res.partner`, `res.users`, `stock.picking`, `product.product`, `product.category`, `product.pricelist` y `pos.load.mixin`, e incluye un frontend OWL extenso bajo `static/src` empaquetado en `point_of_sale._assets_pos`. Depende de `point_of_sale`, `l10n_ve_rate`, `l10n_ve_contact`, `l10n_ve_stock`, `l10n_ve_location` y `l10n_ve_accountant`. El Kiosko y el autopedido móvil los ajusta `l10n_ve_pos_self_order`, con su propia spec en `l10n_ve_pos_self_order/openspec/specs` ("Mostrar solamente los productos disponibles" en `pos-self-order-kiosk-available-products`).

## Requirements

### Requirement: Tasa operativa de la caja calculada desde la tasa registrada

`pos.config` DEBE (MUST) exponer `foreign_currency_id` (related a la compañía) y calcular `foreign_rate` y `foreign_inverse_rate` (`digits=(16,15)`) con `res.currency.rate.compute_rate` de `l10n_ve_rate`, para el día de la sesión activa (`pos.session.foreign_rate_date`) o, sin sesión abierta, el día del usuario.

#### Scenario: Carga de la configuración de caja

- **WHEN** se computa `_compute_rate` de una caja cuya compañía tiene moneda alterna con tasa registrada
- **THEN** `foreign_rate` y `foreign_inverse_rate` toman los valores devueltos por `compute_rate` para esa moneda a la fecha actual, o a la del día de la sesión si hay una abierta

### Requirement: Apertura de sesión exige moneda alterna activa

El sistema DEBE (MUST) impedir abrir la interfaz del PdV (`pos.config._action_to_open_ui`) cuando la sesión no tiene `foreign_currency_id` o esa moneda no está activa, lanzando un error de validación.

#### Scenario: Compañía sin moneda alterna

- **WHEN** un cajero intenta abrir la caja y la compañía no tiene moneda alterna configurada o la moneda está archivada
- **THEN** se lanza un error indicando que la sesión debe tener una moneda alterna activa y la caja no se abre

### Requirement: Conversión centralizada con tasa completa y redondeo solo del resultado

La conversión del PdV DEBE (MUST) multiplicar el monto por la tasa cruda sin redondear y redondear solo el resultado con `to_currency.round()`: principal → alterna con `foreign_inverse_rate`, alterna → principal con `foreign_rate` y, con una moneda de cobro, las tasas de `tender_currency_rates`. Misma moneda devuelve el monto; sin tasa, `0.0`. El contrato está en espejo en `pos.config._convert` y en `PosOrder._convert` del frontend.

#### Scenario: Conversión de bolívares a divisa

- **WHEN** se convierte un monto en moneda principal hacia la moneda alterna
- **THEN** el resultado es `monto * foreign_inverse_rate` redondeado con el redondeo de la moneda alterna

#### Scenario: Sin tasa configurada

- **WHEN** ninguna de las dos monedas involucradas es la alterna ni una moneda de cobro de la caja, o la tasa operativa es cero
- **THEN** la conversión devuelve `0.0` (y el frontend registra una advertencia en consola una sola vez)

#### Scenario: Caja sin tasa del día

- **WHEN** `pos.config._compute_rate` se calcula un día sin tasa cargada para la moneda alterna
- **THEN** llama a `compute_rate` con `raise_if_not_found=False` y no lanza error (la configuración de la caja sigue accesible, aunque `l10n_ve_rate.compute_rate` lance `UserError` por defecto)

#### Scenario: Bolívares y una moneda de cobro

- **WHEN** se convierte entre la moneda principal y una moneda de cobro de los métodos de la caja con tasa del día
- **THEN** la conversión no da `0.0`: usa la tasa de esa moneda en `tender_currency_rates`

### Requirement: Facturación obligatoria de toda orden del PdV

Toda orden del PdV, incluidos los reembolsos, DEBE (MUST) emitir factura: el frontend fuerza `to_invoice = true` en `PosOrder.setup()` y en `setToInvoice()`, el botón nativo "Invoice" de la pantalla de pago se elimina de la plantilla (`payment_screen_button.xml`), y `shouldDownloadInvoice()` devuelve `false` para no descargar el PDF al validar.

#### Scenario: Venta normal

- **WHEN** el cajero crea una orden y la valida
- **THEN** la orden se sincroniza con `to_invoice` verdadero y genera factura, sin que exista botón para desactivarlo

#### Scenario: Reembolso

- **WHEN** se crea una orden de reembolso desde la pantalla de órdenes
- **THEN** el reembolso también lleva `to_invoice` verdadero (emite nota de crédito)

### Requirement: Cantidades negativas solo en líneas de reembolso

El sistema DEBE (MUST) impedir cantidades negativas en líneas que no sean de reembolso, en dos capas con exenciones DISTINTAS:

- Frontend (`pos_order_line.js`, `setQuantity` → `_isRefundLine()`): exime solo las líneas con `refunded_orderline_id` y las de órdenes con `preset_id.is_return`. Una línea añadida a mano a una orden con `is_refund` NO está exenta en esta capa.
- Backend (constraint `_check_qty_not_negative_outside_refund` sobre `pos.order.line.qty`, con `@api.constrains("qty", "refunded_orderline_id", "order_id")`): exime `refunded_orderline_id`, `order_id.is_refund` y `order_id.preset_id.is_return`.

La comparación usa la precisión `Product Unit`, así que la cantidad cero sigue permitida en ambas capas.

#### Scenario: Cantidad negativa desde el numpad

- **WHEN** el cajero intenta fijar una cantidad negativa en una línea de venta normal
- **THEN** `setQuantity` devuelve `{title: "Negative quantity not allowed", body: ...}`, `OrderSummary` lo muestra como diálogo y la cantidad no cambia (poner la línea en cero sigue permitido)

#### Scenario: Línea nueva negativa dentro de una orden de reembolso

- **WHEN** el cajero agrega al carrito de una orden con `is_refund` una línea sin `refunded_orderline_id` (y sin preset de devolución) y la pone en negativo desde el numpad
- **THEN** el frontend la rechaza con el mismo diálogo, aunque el constraint del backend sí la habría aceptado

#### Scenario: Línea negativa por RPC o edición backend

- **WHEN** se escribe una `qty` negativa en una línea sin `refunded_orderline_id` cuya orden no tiene `is_refund` ni preset de devolución
- **THEN** se lanza un error de validación indicando que solo las líneas de reembolso pueden ser negativas

#### Scenario: Línea de reembolso real

- **WHEN** el flujo de reembolso crea una línea con `refunded_orderline_id` y cantidad negativa
- **THEN** la línea se acepta sin error en ambas capas

### Requirement: Totales alternos derivados del total local con una sola conversión

Cada total de la orden en moneda alterna (`get_foreign_total_with_tax`, `get_foreign_total_without_tax`, `get_foreign_total_tax`) DEBE (MUST) obtenerse convirtiendo una sola vez el total local correspondiente (`totalDue`, `prices.taxDetails.base_amount`, `prices.taxDetails.tax_amount_currency`) mediante `localToForeign`, y los montos por línea (`get_foreign_price_with_tax`, etc.) convertir cada precio local del core (`priceIncl`, `priceExcl`) con la misma regla, sin recalcular nunca impuestos en divisa. El restante (`get_foreign_due`) y el vuelto (`get_foreign_change`) se derivan del restante/vuelto LOCAL con una conversión, no de la resta de totales alternos.

#### Scenario: Consistencia línea-total

- **WHEN** una orden sin líneas de reembolso tiene varias líneas con impuestos
- **THEN** cada línea devuelve `localToForeign(priceIncl)` y la orden devuelve `localToForeign(totalDue)` — ambos con la misma tasa cruda y una sola multiplicación — sin recalcular impuestos en divisa; la suma de las líneas puede diferir del total de la orden en múltiplos del paso de redondeo de la moneda alterna, porque cada línea se redondea por separado y el total se redondea una sola vez sobre el agregado

#### Scenario: Pago parcial en moneda local

- **WHEN** el cliente paga parte de la orden con un método en moneda principal
- **THEN** `get_foreign_due()` disminuye, porque se deriva del `remainingDue` local (que descuenta todos los pagos) y no de la suma de `foreign_amount` de las líneas

### Requirement: Reembolsos convertidos a la tasa congelada de la venta original

Una línea de reembolso DEBE (MUST) convertir a moneda alterna usando `foreign_currency_rate` de la orden original (tasa congelada al sincronizarla), no la tasa viva de la caja (`_refundOriginalRate` en `pos_order_line.js`). Cuando la orden tiene líneas de reembolso, los totales alternos se calculan sumando los montos por línea ya convertidos a su tasa, y los montos derivados (restante, vuelto) aplican la razón efectiva total alterno / total local. En el backend, `_prepare_refund_data` propaga `foreign_price` de la línea original a la línea de reembolso.

#### Scenario: Reembolso con tasa distinta a la del día

- **WHEN** se reembolsa una orden vendida con una tasa anterior a la vigente
- **THEN** los montos alternos del reembolso se calculan con la tasa de la venta original y no con la tasa actual de la caja

### Requirement: Persistencia de los montos alternos al sincronizar

Al sincronizar una orden, el frontend DEBE (MUST) enviar `foreign_amount_total` (total alterno con impuestos) y `foreign_currency_rate` (multiplicador local → alterna vigente) en `PosOrder.serializeForORM`, y cada pago enviar `foreign_amount` y `foreign_rate` en `PosPayment.serializeForORM`. En el backend estos campos son `readonly` en `pos.order` y la lectura del loader (`_load_pos_data_read`) los reexpone al frontend.

#### Scenario: Orden sincronizada

- **WHEN** una orden validada llega al backend
- **THEN** `pos.order.foreign_amount_total` y `pos.order.foreign_currency_rate` quedan almacenados con los valores calculados por el frontend, y cada `pos.payment` conserva su `foreign_amount` y `foreign_rate`

### Requirement: Recalculo del monto alterno para todo método de pago

Cuando el monto local de una línea de pago cambia (`setAmount`), el sistema DEBE (MUST) recalcular `foreign_amount = localToForeign(amount)` para TODOS los métodos de pago, incluidos los métodos en moneda local (`_recomputeForeignFromLocal` en `payment_model.js`): el equivalente en divisa se necesita para la contabilidad dual aunque el cajero haya tecleado en bolívares.

#### Scenario: Pago en efectivo local

- **WHEN** el cajero registra un pago con un método sin `is_foreign_currency`
- **THEN** la línea de pago igualmente lleva `foreign_amount` con el equivalente en moneda alterna

### Requirement: Captura de monto en divisa con liquidación exacta del adeudado

Cuando el cajero teclea el monto en divisa (`set_foreign_amount`), el sistema DEBE (MUST): si el monto en divisa cubre el adeudado en divisa (mismo signo e igual o mayor magnitud; comparación con la precisión de la moneda alterna vía `comp`/`isZero`), fijar el `amount` local EXACTAMENTE al restante local (más el sobrepago convertido, si existe), absorbiendo el ruido de redondeo cambiario; si es un pago parcial, aplicar la conversión matemática estricta `foreignToLocal`. El adeudado en divisa se deriva del restante LOCAL antes de esta línea, convertido una sola vez. Con la orden ya sobrepagada, ese adeudado es el vuelto por entregar, de signo contrario al total: un monto en divisa del otro signo es un pago nuevo y DEBE (MUST) valer su conversión estricta.

#### Scenario: Pago que cubre el total

- **WHEN** el monto en divisa tecleado es igual o mayor (dentro de la tolerancia de redondeo) al adeudado en divisa
- **THEN** el `amount` local de la línea queda en el restante local exacto y la orden queda saldada sin residuo de céntimos

#### Scenario: Pago parcial en divisa

- **WHEN** el monto en divisa tecleado es menor al adeudado
- **THEN** el `amount` local es la conversión estricta del monto tecleado

#### Scenario: Pago en divisa con la orden ya sobrepagada

- **WHEN** la orden tiene 12,77 $ de vuelto pendiente y el cajero teclea 20,50 en otra línea en divisa
- **THEN** la línea vale 20,50 $ y su conversión en bolívares, en positivo

#### Scenario: Salida mayor que el vuelto pendiente

- **WHEN** la orden tiene 12,77 $ de vuelto pendiente y el cajero teclea -20,00 en otra línea en divisa
- **THEN** la línea vale el vuelto local exacto más los 7,23 $ restantes convertidos, todo en negativo

### Requirement: Línea de pago en divisa precargada y editada en divisa

En la pantalla de pago, al agregar una línea con un método `is_foreign_currency` y con adeudado local distinto de cero, el sistema DEBE (MUST) precargar la línea con el adeudado local convertido a divisa (`set_foreign_amount`) y poblar el buffer numérico con ese monto en el separador decimal del locale y sin separador de miles (nunca `toFixed`, que rompe el parseo en `es_VE`). Para los métodos NO `is_foreign_currency` solo se reformatea, de la misma forma, el buffer que ya llenó el core. Si la orden ya está sobrepagada (adeudado local en cero), el core propone el vuelto y el buffer DEBE (MUST) quedar con ese vuelto en la moneda en que se teclea: en divisa para los métodos `is_foreign_currency` y en la moneda de la caja para los demás, con el mismo formato.

`updateSelectedPaymentline` se reescribe SOLO para los métodos `is_foreign_currency` (cualquier otro método delega íntegramente en `super()`), y antes de todo, si todas las líneas de pago están marcadas `paid`, agrega una línea nueva con el PRIMER método de la caja. En esa rama en divisa el monto tecleado pasa por `set_foreign_amount`, y el guard de máximo tiene esta forma exacta: solo actúa si ningún método de la caja es de tipo `cash`, y compara el monto TECLEADO EN DIVISA contra el límite en MONEDA LOCAL (`remainingDue + amount de la propia línea`) con la precisión de la moneda local (`pos.currency.comp`); al dispararse fija la línea en cero, repone en el buffer la magnitud del adeudado LOCAL con `toString()` (separador decimal punto) y muestra `showMaxValueError()`. Es decir el guard mezcla monedas: con la moneda local más débil que la divisa, un sobrepago real en divisa normalmente no lo dispara.

#### Scenario: Agregar método en divisa

- **WHEN** el cajero pulsa un método de pago marcado `is_foreign_currency` con adeudado pendiente
- **THEN** la línea nace con el adeudado expresado en divisa y el buffer queda con ese valor, con el separador decimal del locale y sin separador de miles

#### Scenario: Monto mayor al límite local sin efectivo configurado

- **WHEN** el cajero teclea en una línea en divisa un monto cuyo valor absoluto supera el adeudado expresado en MONEDA LOCAL y ningún método de la caja es de efectivo
- **THEN** se muestra el error de valor máximo, la línea se pone en cero y el buffer queda con la magnitud del adeudado local en formato `toString()`

#### Scenario: Sobrepago en divisa con moneda local débil

- **WHEN** el adeudado son 675 Bs (1 divisa) y el cajero teclea 10 en la línea en divisa, sin método de efectivo en la caja
- **THEN** el guard no se dispara (10 no supera 675) y `set_foreign_amount` procesa el monto por su rama de "cubre el adeudado" con el sobrepago convertido

#### Scenario: Segunda línea en divisa con la orden ya sobrepagada

- **WHEN** una orden de 11.249,43 Bs tiene un pago de 25 $, el cajero agrega otra línea en divisa, que nace en -12,77 $, y pulsa +50
- **THEN** la línea queda en 37,23 $ y su conversión en bolívares

#### Scenario: Línea en Bs con la orden ya sobrepagada

- **WHEN** el cajero agrega una línea en bolívares, que nace en -11.746,14, y pulsa borrar
- **THEN** la línea queda en -11.746,1

### Requirement: Validación de orden sin líneas de pago en cero

Al validar la orden, el sistema DEBE (MUST) rechazar la validación con un diálogo "Empty Paymentline" si alguna línea de pago tiene monto `0` o el total de la orden es `0` (`_isOrderValid` en `payment_screen.js`).

#### Scenario: Línea vacía

- **WHEN** el cajero pulsa validar con una línea de pago en cero
- **THEN** aparece el diálogo de error y la orden no se valida

### Requirement: Consulta de pagos de la orden original en reembolsos

En un reembolso, la pantalla de pago DEBE (MUST) ofrecer el botón "View Payments Origin", que consulta por RPC `pos.order.get_payments_order_refund` con las órdenes origen de las líneas reembolsadas y muestra en un popup los pagos originales con método y monto alterno. El monto alterno DEBE (MUST) ser el `foreign_amount` guardado del pago o, si el pago no tiene uno, el que resulta de la tasa de la orden (`_amount_to_foreign`); nunca el monto local con el símbolo de la divisa. Si el pago se cobró en una moneda de cobro (`tender_currency_id`: EUR, o Bs. en la caja USD) distinta de la alterna de la compañía, la etiqueta DEBE (MUST) mostrar además lo cobrado en esa moneda (`tender_amount`), que es la moneda en que se teclea su método, y DEBE (MUST) ponerlo primero, antes del monto local y del alterno, igual que la línea de pago del reembolso; la referencia del pago, si tiene, queda junto al método y no entre los montos. Al elegir un pago, el reembolso DEBE (MUST) recibir una línea con el mismo método y el monto de ese pago en la moneda en que se teclea el método (la de cobro, la alterna o la de la caja), sin devolver más de lo que falta.

#### Scenario: Reembolso con orden origen

- **WHEN** el cajero abre la pantalla de pago de un reembolso y pulsa el botón
- **THEN** se listan los pagos de la orden original (método, etiqueta y monto alterno)

#### Scenario: Pago de unos Bs. que vale 0,00 en divisas

- **WHEN** el cajero abre "View Payments Origin" en el reembolso de una venta pagada con una línea de 3,51 Bs. (o con un vuelto de 3,51 Bs.) a 924,3534 Bs./$
- **THEN** esa línea muestra $ 0,00, no $ 3,51

#### Scenario: Pago guardado sin monto alterno

- **WHEN** el cajero abre "View Payments Origin" y un pago de la orden original no tiene `foreign_amount` (bundle anterior o pago del backend)
- **THEN** la línea muestra el monto local convertido con la tasa de su orden
- **AND** si esa orden tampoco tiene tasa, muestra 0,00

#### Scenario: Pago cobrado en una moneda de cobro

- **WHEN** el cajero abre "View Payments Origin" en el reembolso de una venta de la caja Bs. con 5,00 € en Efectivo EUR (5.058,66 Bs., $ 5,47)
- **THEN** la línea muestra «Efectivo EUR 5,00 € / 5.058,66 Bs.F / $ 5,47»: lo cobrado primero, luego los Bs. y el alterno
- **AND** un pago de 200,00 € (203.479,69 Bs., $ 217,17) se lee «Efectivo EUR 200,00 € / 203.479,69 Bs.F / $ 217,17»
- **AND** ese pago registrado desde el backend con la referencia «REF 203» se lee «Efectivo EUR REF 203 200,00 € / 203.479,69 Bs.F / $ 217,17»
- **AND** en la caja USD, un pago en Efectivo Bs. (USD) de 332,77 Bs. muestra «332,77 Bs. / $ 0,36 / $ 0,36» tras el método

#### Scenario: Pago en una moneda de cobro sin lo cobrado guardado

- **WHEN** un pago de la orden original tiene moneda de cobro pero `tender_amount` en 0 (se sincronizó sin tasa del día de esa moneda, desde un bundle anterior o encolado sin conexión)
- **THEN** la línea muestra solo los Bs. y el alterno

#### Scenario: Elegir un pago lo replica en el reembolso

- **WHEN** en la caja Bs. el cajero elige el pago Efectivo $ de $ 11,95 de una venta con el IGTF saldado en Efectivo Bs.
- **THEN** el reembolso recibe una línea Efectivo $ de -$ 11,95 y queda por devolver el IGTF en Bs.
- **AND** al elegir después el pago Efectivo Bs. de 331,33 Bs., el reembolso queda saldado y «Validar» se habilita

#### Scenario: El orden de los pagos no cambia el resultado

- **WHEN** el cajero elige primero el pago Efectivo Bs. y después el Efectivo $
- **THEN** las líneas son -331,33 Bs. y -$ 11,95 y el IGTF devuelto es el cobrado

#### Scenario: Caja USD con el IGTF pagado en Bs.

- **WHEN** en la caja USD el cajero elige el pago Efectivo $ (USD) de $ 11,95 y el Efectivo Bs. (USD) de 332,77 Bs.
- **THEN** las líneas son -$ 11,95 y -332,77 Bs. ($ -0,36) y el reembolso queda saldado

#### Scenario: Pago en una moneda de cobro

- **WHEN** el pago elegido se cobró en EUR
- **THEN** la línea toma los euros cobrados (`tender_amount`), no el alterno en $

#### Scenario: Reembolso parcial

- **WHEN** el reembolso devuelve menos de lo que vale el pago elegido
- **THEN** la línea toma lo que falta por devolver, no el pago completo

#### Scenario: Diferencia de un céntimo

- **WHEN** lo que falta por devolver en la moneda del método difiere del pago original en un céntimo por redondeo
- **THEN** la línea toma lo que falta y el reembolso queda saldado

#### Scenario: Método que no está en la caja

- **WHEN** el pago elegido es de un método que la caja del reembolso no tiene
- **THEN** se avisa y no se agrega ninguna línea

#### Scenario: Vuelto de la venta

- **WHEN** el pago elegido es el vuelto de la venta
- **THEN** se avisa que el vuelto no se devuelve y no se agrega ninguna línea

#### Scenario: Cerrar el popup sin elegir

- **WHEN** el cajero cierra el popup sin elegir un pago
- **THEN** el reembolso queda igual

### Requirement: Botón de reembolso total en la pantalla de órdenes

La pantalla de tickets DEBE (MUST) incluir el botón "Reembolso total", que fija como cantidad a reembolsar de cada línea la cantidad aún reembolsable (`qty - refundedQty`), omitiendo las líneas ya vinculadas a una orden de reembolso destino y las que no tienen cantidad reembolsable. Si la orden cobrada no tiene línea seleccionada, el botón DEBE (MUST) seleccionar la primera, para que el core cree el reembolso de una orden de un solo producto.

#### Scenario: Orden parcialmente reembolsada

- **WHEN** el cajero pulsa "Reembolso total" sobre una orden con una línea ya parcialmente reembolsada
- **THEN** esa línea queda marcada con la cantidad restante por reembolsar y las demás con su cantidad completa

#### Scenario: Orden de un solo producto recién cobrada

- **WHEN** el cajero cobra una orden de un solo producto, abre «Orders» con esa orden ya seleccionada y pulsa "Reembolso total" y luego "Refund"
- **THEN** se crea el reembolso y se abre su pantalla de pago

### Requirement: La factura del PdV hereda la tasa de la orden

La factura generada por una orden del PdV DEBE (MUST) crearse con `foreign_rate` y `foreign_inverse_rate` iguales a `foreign_currency_rate` de la orden y `manually_set_rate = True` (`_prepare_invoice_vals`), y cada línea de factura recibir el `foreign_price` de su línea de orden (`_get_invoice_lines_values`), de modo que `l10n_ve_accountant` no recalcule la tasa con la del día.

#### Scenario: Facturación de la orden

- **WHEN** el backend factura una orden del PdV
- **THEN** la factura lleva la tasa congelada de la orden y sus líneas el precio alterno de la venta

### Requirement: Asientos de pago de factura con montos alternos y tasa del pago

`pos.payment._create_payment_moves` DEBE (MUST) llamar al core y luego, para cada pago, IDENTIFICAR SU ASIENTO POR MONTO: se queda con los asientos devueltos cuyo `amount_total` sea igual a `abs(payment.amount)` (`float_compare` con el redondeo de la moneda de la orden). Solo sobre ese asiento escribe `foreign_rate` y `foreign_inverse_rate`, AMBOS iguales al `foreign_rate` del pago (no se escribe ningún inverso real), con `manually_set_rate = True`, y en cada apunte del asiento fija `foreign_debit`/`foreign_credit` con el valor absoluto de `foreign_amount` del pago según el lado con saldo (`line.debit > 0` / `line.credit > 0`), marcando `not_foreign_recalculate = True`.

Si ningún asiento coincide en monto, el pago se salta EN SILENCIO (`continue`) y su asiento queda con la tasa que le puso el compute de `l10n_ve_accountant` y sin montos alternos. Si dos pagos de la misma llamada tienen el mismo importe, el `filtered` devuelve los dos asientos y ambos reciben los valores del pago que se esté iterando.

#### Scenario: Pago de orden facturada

- **WHEN** el cierre genera el asiento de pago de una factura del PdV y su `amount_total` coincide con el monto del pago
- **THEN** los apuntes llevan los montos alternos del pago y la tasa pactada, sin que el compute base de `l10n_ve_accountant` los sobreescriba

#### Scenario: Asiento cuyo total no coincide con el pago

- **WHEN** el asiento generado no tiene un `amount_total` igual a `abs(payment.amount)` (p. ej. porque el core agrupó o ajustó importes)
- **THEN** no se escribe nada para ese pago y el asiento queda sin `foreign_debit`/`foreign_credit` ni `manually_set_rate`

### Requirement: Cierre de sesión con montos alternos en la contabilidad

Durante el cierre de sesión, el sistema DEBE (MUST) acumular `foreign_amount` de cada pago de las órdenes cerradas en los mismos buckets que el core (`_accumulate_amounts`/`_update_amounts`, por pago si `split_transactions` y por método si no, para efectivo, banco y facturas), y escribir `foreign_debit`/`foreign_credit` con `not_foreign_recalculate = True` en las líneas receivable de los asientos de banco, de efectivo (incluida la contrapartida no-receivable del mismo asiento) y de facturas. El asiento de cierre de la sesión y los `account.payment` combinados/split reciben `foreign_rate`/`foreign_inverse_rate` de la configuración de la caja.

#### Scenario: Método bancario combinado

- **WHEN** se cierra una sesión con pagos de un método banco sin `split_transactions`
- **THEN** la línea receivable del asiento combinado lleva como `foreign_debit`/`foreign_credit` la suma de los `foreign_amount` de esos pagos

#### Scenario: Orden en borrador con pago

- **WHEN** existe una orden en estado `draft`/`cancel` con un pago registrado
- **THEN** el acumulador no le crea bucket (solo itera `_get_closed_orders()`) y no se genera un asiento en cero

### Requirement: Cross moves de compensación para métodos en divisa

Al cerrar la sesión, si la compañía usa los cruces (`pos_use_cross_moves`), por cada método que pase `_is_cross_move_eligible` (`is_foreign_currency` o una moneda de cobro, tipo distinto de `pay_later`, sus dos diarios de cruce y una transitoria resoluble), el sistema DEBE (MUST) crear en `cross_account_journal` asientos que pasan el saldo de la transitoria del método a la cuenta real del `cross_journal`, con `foreign_debit`/`foreign_credit`, `not_foreign_recalculate` y la sesión en su `ref` y en la etiqueta de sus líneas. Los DEBE (MUST) publicar al crearlos, salvo que la compañía deje los cruces en borrador (`pos_post_cross_moves`, ver "Publicación de los cruces configurable").

#### Scenario: Método en divisa completo

- **WHEN** se cierra una sesión con pagos de un método `is_foreign_currency` con ambos diarios configurados
- **THEN** se crean asientos en `cross_account_journal`, publicados si la compañía publica los cruces, que acreditan la cuenta transitoria y debitan la cuenta real del `cross_journal` (o a la inversa para montos negativos), con la tasa del pago y `foreign_currency_id` también en el encabezado, sin `name` al crearlos: lo asigna el diario al publicarlos

#### Scenario: Configuración incompleta

- **WHEN** al método le falta `cross_account_journal` o `cross_journal`
- **THEN** no se crea ningún cross move para ese método y el cierre no falla (un método con moneda de cobro no se puede guardar así)

#### Scenario: Cuentas faltantes

- **WHEN** a un método con sus dos diarios le falta alguna cuenta que usa su cruce
- **THEN** la sesión no abre (change `l10n-ve-pos-cross-move-accounts-check`); en una sesión abierta antes, al cerrar, una transitoria que falte omite el cruce con un aviso en el log y una cuenta de las líneas de pago que falte da un error legible

#### Scenario: Cuentas del cruce

- **WHEN** se arma el cruce de un método
- **THEN** la transitoria es la que resuelve `_get_cross_transitory_account` (efectivo: `journal_id.default_account_id`; el resto: `outstanding_account_id` o la del diario; en ambos, como último recurso, la cuenta por cobrar del PdV de la compañía) y la real la `payment_account_id` de las líneas de pago entrantes o salientes del `cross_journal`, según el signo; con `use_suspense=True` el asiento va entre las cuentas transitorias de los dos diarios: una entrada/salida con el sentido invertido y una venta en efectivo como la salida que la lleva al diario real

#### Scenario: Método con moneda de cobro

- **WHEN** se cierra una sesión con pagos de un método con moneda de cobro y sus dos diarios
- **THEN** su cruce se crea como el de un método en divisa y la línea del diario real lleva como `amount_currency` lo cobrado en esa moneda

#### Scenario: Venta en efectivo en el diario de caja de la sesión

- **WHEN** se cierra una sesión con ventas en efectivo de un método en divisa cuyo diario es el de caja de la sesión (`cash_journal_id`, el que recibe las salidas de efectivo del core)
- **THEN** el cruce acredita la transitoria de ese diario (donde la salida de efectivo dejó el dinero en el debe) y debita la del `cross_journal`, y su línea de extracto entra al diario real

#### Scenario: Venta en efectivo en un diario al que no llegan salidas

- **WHEN** se cierra una sesión con ventas en efectivo de un método en divisa en otro diario (un segundo efectivo, o sin `binaural_pos_close`)
- **THEN** el cruce acredita la cuenta de ese diario, donde quedó la venta, y debita la transitoria del `cross_journal`; la cuenta del diario y su transitoria quedan en cero y la venta entra al diario real con su línea de extracto

#### Scenario: Cajero sin permisos contables

- **WHEN** el cruce lo dispara un usuario del PdV sin permisos contables
- **THEN** el asiento y su línea de extracto se crean y publican igual

#### Scenario: Etiqueta con la sesión

- **WHEN** se cierra la sesión `Caja 1/00050` con ventas combinadas de un método en divisa
- **THEN** la `ref` del cruce y la etiqueta de sus líneas son `Caja 1/00050 · Ventas · <método>`

### Requirement: Granularidad del cross move según split_transactions

La granularidad de los cross moves DEBE (MUST) seguir el flag nativo `split_transactions` del método: verdadero, un asiento por cada `pos.payment` (con su orden y pago en la referencia); falso, un único asiento por método y sesión con una pata de entradas y otra de salidas, cada una con el neto de sus pagos, y ninguno si los netos en la caja, la alterna y la moneda de cobro son todos cero. Si el partner de un pago es de otra compañía, se omite del encabezado.

#### Scenario: Método identificando cliente

- **WHEN** el método tiene `split_transactions` activo y la sesión registró tres pagos con él
- **THEN** se crean tres asientos publicados, cada uno con la referencia de su pago

#### Scenario: Neto cero combinado

- **WHEN** el método no divide transacciones y las ventas y devoluciones del método se anulan entre sí en la caja, en la alterna y en la moneda de cobro
- **THEN** no se crea ningún asiento para ese método

#### Scenario: Venta y devolución en divisa a tasas distintas

- **WHEN** el método no divide transacciones y la sesión tiene una venta de 40 a 50 por unidad y una devolución de 60 a 10 (neto −20 en la caja y +1.400 en la alterna)
- **THEN** se crea un asiento con dos pares de líneas, la venta y la devolución, cada línea con saldo y `amount_currency` del mismo signo, y el diario real recibe −20 y +1.400

#### Scenario: Venta y reembolso en euros a tasas distintas

- **WHEN** el método en EUR no divide transacciones y la sesión tiene una venta de 20 € por 1.000 Bs y un reembolso de 25 € por 750 Bs
- **THEN** se crea un asiento con dos pares de líneas y la caja real en EUR lleva +250 Bs con −5 € en `amount_currency` (salió más de lo que entró), sin que el cierre choque con `account_move_line_check_amount_currency_balance_sign`

#### Scenario: Neto cero en la caja con divisas de diferencia

- **WHEN** las ventas y reembolsos del método suman cero en la caja pero no en la alterna o en euros
- **THEN** se crea el asiento y la diferencia en esa moneda pasa al diario real

#### Scenario: Tasa de cada pata

- **WHEN** el reembolso de la sesión se valoró a la tasa de su venta original y la venta a la del día
- **THEN** las líneas de cada pata se arman con la tasa de sus pagos; es informativa, porque la línea guardada toma la del asiento y sus montos alternos son los de sus pagos

### Requirement: Reescritura de totales de las órdenes al cerrar la sesión

Al cerrar la sesión, después de `super().action_pos_session_close(...)` y de `_validate_cross_move()`, el sistema DEBE (MUST) recorrer TODAS las órdenes de la sesión (`pos.order` con `session_id = self.id`, sin filtrar por estado) y reescribir `order.amount_total` y el `price_subtotal` de cada una de sus líneas con `_apply_rounding`, que es `round(amount, 2)` de Python — NO el redondeo de la moneda (`currency_id.round`) ni el `rounding_method` de la caja. `_adjust_accounting_entries(order)` se invoca por cada orden y hoy no hace nada (`pass`).

Esta escritura ocurre después de que el core ya generó los asientos de cierre, así que los asientos no se recalculan a partir de los nuevos valores.

#### Scenario: Cierre de una sesión con órdenes

- **WHEN** un usuario cierra una sesión con órdenes ya facturadas
- **THEN** cada orden queda con `amount_total` y `price_subtotal` de sus líneas redondeados a 2 decimales con `round()` de Python, y los asientos contables ya creados no se ajustan

#### Scenario: Moneda con precisión distinta de 2 decimales

- **WHEN** la moneda de la caja tiene una precisión distinta de dos decimales
- **THEN** el cierre igualmente fuerza dos decimales, porque `_apply_rounding` ignora la moneda

### Requirement: Reasignación de los xml_ids de grupos del módulo antiguo al instalar

El módulo DEBE (MUST) ejecutar el `pre_init_hook` `pre_init_hook` → `reassign_xml_groups_ids`, que por SQL reasigna en `ir_model_data` todas las filas con `module = 'binaural_pos'` y `name` que empiece por `group_` al módulo `l10n_ve_pos`, para que los grupos que ya existían con el nombre viejo del módulo no se dupliquen ni se pierdan las asignaciones de usuarios.

#### Scenario: Instalación sobre una base con el módulo antiguo

- **WHEN** se instala `l10n_ve_pos` en una base donde los grupos fueron creados por `binaural_pos`
- **THEN** los `ir.model.data` de esos grupos pasan a pertenecer a `l10n_ve_pos` antes de cargar los datos del módulo, y los grupos se actualizan en vez de crearse de nuevo

### Requirement: Bloqueo de pasar a borrador asientos de una sesión abierta

`account.move.button_draft` DEBE (MUST) rechazar con error el paso a borrador de un asiento vinculado a una sesión de PdV aún abierta, salvo que la compañía tenga activo `pos_move_to_draft` (configurable en Binaural Settings).

#### Scenario: Sesión abierta sin permiso

- **WHEN** un usuario intenta pasar a borrador un asiento relacionado a una sesión en estado `opened` y `pos_move_to_draft` está desactivado
- **THEN** se lanza un error y el asiento no cambia de estado

### Requirement: Bloqueo de romper conciliaciones de una sesión abierta

El sistema DEBE (MUST) impedir eliminar una conciliación parcial (`account.partial.reconcile`) cuando alguno de sus apuntes pertenece a una factura de una sesión de PdV abierta, salvo que la compañía tenga activo `pos_unreconcile_moves`.

#### Scenario: Romper conciliación con sesión abierta

- **WHEN** se intenta desconciliar un pago de una factura de una sesión abierta con `pos_unreconcile_moves` desactivado
- **THEN** se lanza un error de validación y la conciliación se mantiene

### Requirement: Carga de cadenas de listas de precios encadenadas

La carga de listas de precios al PdV (`product.pricelist._load_pos_data_domain`) DEBE (MUST) incluir el cierre transitivo de las listas base: partiendo de las listas disponibles del core, se agregan recursivamente todas las listas alcanzables por items con `base='pricelist'` a cualquier profundidad, con protección contra ciclos. Además, si una lista base de la cadena usa montos absolutos (`price_surcharge`, `price_round`, `price_min_margin`, `price_max_margin`), se registra una advertencia en el log porque su moneda puede no estar cargada en la caja.

#### Scenario: Cadena de tres niveles

- **WHEN** la lista operativa en Bs se ancla a una intermedia que a su vez se ancla a una lista en divisa con los precios fijos
- **THEN** las tres listas viajan al frontend y `getPrice()` resuelve el precio de la cadena en vez de caer a `list_price`

### Requirement: Carga on-demand de items de listas base

`pos.session.get_pos_ui_product_pricelist_item_by_product` DEBE (MUST) complementar la respuesta del core con los items (y los registros de lista) de las listas base de la cadena que no están entre las disponibles de la caja, aplicando el mismo dominio de vigencia y compañía del core y deduplicando por id, para que los productos cargados por búsqueda lleguen con sus precios fijos.

#### Scenario: Producto encontrado por búsqueda

- **WHEN** el cajero busca un producto no precargado y su precio fijo vive en una lista base en divisa
- **THEN** la respuesta incluye los items de esa lista base y el registro de la lista, y el precio mostrado coincide con el del servidor

### Requirement: Monedas cargadas al PdV restringidas y ordenadas

El loader de `res.currency` DEBE (MUST) restringir las monedas a la de la compañía, la de la caja, la alterna y las de cobro de sus métodos, exponer `inverse_rate`, devolver la de la compañía primero, cargarlas sin el filtro por `write_date` y servir su `rate` del día de la sesión (la alterna, con la tasa exacta de la caja).

#### Scenario: Compañía con moneda alterna

- **WHEN** se abre una caja de una compañía con moneda alterna configurada
- **THEN** al frontend llegan únicamente esas monedas, con la de la compañía primero

#### Scenario: Caja con un método en una moneda de cobro

- **WHEN** la caja tiene un método con moneda de cobro EUR
- **THEN** el EUR también llega al frontend, después de la moneda de la compañía

#### Scenario: Tasa nueva con la caja en caché

- **WHEN** la caja tiene caché de una carga anterior y se registra una tasa nueva, sin cambiar la moneda
- **THEN** la carga limitada trae la moneda igual, con el `rate` del día de la sesión

### Requirement: Permisos para cambiar cantidad y precio en la caja

El módulo DEBE (MUST) restringir los botones de cantidad y precio del numpad a los usuarios con los grupos `l10n_ve_pos.group_change_qty_on_pos_order` y `l10n_ve_pos.group_change_price_on_pos_order` respectivamente: el loader de `res.users` expone los flags como `_can_change_qty_on_pos_order` / `_can_change_price_on_pos_order` (calculados con `has_group` en servidor) y `ProductScreen.getNumpadButtons` deshabilita el botón correspondiente cuando el flag es falso. Ambos grupos se definen sin `privilege_id` para comportarse como permisos independientes.

#### Scenario: Cajero sin permiso de precio

- **WHEN** un usuario sin el grupo de cambio de precio abre la pantalla de productos
- **THEN** el botón "price" del numpad aparece deshabilitado

#### Scenario: Cajero con ambos grupos

- **WHEN** el usuario pertenece a ambos grupos
- **THEN** los botones de cantidad y precio funcionan normalmente

### Requirement: Visibilidad y orden de productos según disponibilidad

Con el flag de compañía `pos_show_just_products_with_available_qty` activo, el sistema DEBE (MUST) ordenar el `product.product` cargado al PdV por `qty_available` descendente, y la cuadrícula del PdV, también al buscar, NO DEBE (MUST NOT) mostrar los almacenables sin ninguna variante con `qty_available` positiva (`ProductTemplate.canBeDisplayed`). Lo no almacenable se muestra siempre. `qty_available` se calcula en la ubicación de origen de la caja y sus hijas, la que valida "Cantidad en 0".

#### Scenario: Flag activo

- **WHEN** la compañía activa el flag y se abre la caja
- **THEN** los productos llegan ordenados por disponibilidad descendente, computada contra la ubicación de origen de la caja

#### Scenario: Flag activo y almacenable sin stock en la ubicación de origen de la caja

- **WHEN** la compañía activa el flag y un producto almacenable disponible en el PdV tiene stock a mano 0 o negativo en la ubicación de origen de la caja
- **THEN** el producto no aparece en la cuadrícula ni en la búsqueda del PdV

#### Scenario: Stock solo en otro almacén

- **WHEN** el flag está activo y el producto tiene stock en otro almacén de la compañía pero no en el de la caja
- **THEN** el PdV recibe `qty_available` 0 para ese producto y no lo muestra

#### Scenario: Stock en otra ubicación del almacén de la caja

- **WHEN** el flag está activo y el producto tiene stock en una ubicación del almacén de la caja que no es la de origen ni hija de ella
- **THEN** el PdV recibe `qty_available` 0 para ese producto y no lo muestra, igual que "Cantidad en 0" no lo dejaría vender

#### Scenario: Alguna variante con stock

- **WHEN** el flag está activo y al menos una variante del producto tiene stock a mano positivo en la ubicación de origen de la caja
- **THEN** el producto aparece en la cuadrícula

#### Scenario: Producto no almacenable

- **WHEN** el flag está activo y el producto es un servicio, un consumible sin control de stock o un combo
- **THEN** el producto aparece aunque no tenga stock

#### Scenario: Flag apagado

- **WHEN** la compañía no activa el flag
- **THEN** los productos almacenables sin stock aparecen en la cuadrícula y el bloqueo de vender sin stock depende de "Cantidad en 0" (`amount_to_zero`)

### Requirement: Existencia disponible en la tarjeta de producto

Con `pos_show_free_qty` activo en la compañía, la tarjeta de producto DEBE (MUST) mostrar la cantidad disponible obtenida en vivo vía `getProductInfo` (con debounce), leyendo `available_quantity` del primer almacén reportado.

#### Scenario: Consulta de stock de la tarjeta

- **WHEN** se renderiza la tarjeta de un producto con el flag activo
- **THEN** se consulta la información del producto y se muestra la cantidad disponible (0 si la consulta falla)

### Requirement: Endpoints de validación de stock del PdV

El controlador DEBE (MUST) exponer las rutas JSON `/validate_products_order` y `/validate_products_in_warehouse` (ambas `auth="public"`):

- `/validate_products_order` recorre los ids recibidos y devuelve `msg_error` con el nombre del producto en cuanto una PLANTILLA (`product_tmpl_id`) con `is_storable` y `type == "consu"` tiene `qty_available` GLOBAL (sin acotar por almacén) menor a la cantidad pedida. Si se llama sin `lines` o sin `qty` no devuelve nada (`None`).
- `/validate_products_in_warehouse` suma la `available_quantity` de los quants `on_hand` de la plantilla que pertenecen al almacén del `picking_type_id` recibido y distingue DOS fallos con tratamiento distinto:
  - Stock insuficiente en ese almacén (el producto sí está en él): devuelve `msg_error` de inmediato, SIN importar el valor de `sell_kit_from_another_store`.
  - Producto sin quants o sin presencia en el almacén de la caja: se acumula en una lista y solo se convierte en `msg_error` al final `if not sell_kit_from_another_store`.

Es decir, `sell_kit_from_another_store` exime únicamente los productos ausentes del almacén de la caja; nunca el stock insuficiente.

En O19 ningún JS del PdV llama estas rutas (son código heredado de O17). El bloqueo por stock antes del pago con "Cantidad en 0" lo hace `pos.config.check_stock_availability` (ver el requirement «"Cantidad en 0" bloquea el pago sin stock a mano»), con otra semántica: stock a mano de la ubicación origen de la caja, sin kits de otra tienda.

#### Scenario: Stock insuficiente en el almacén de la caja

- **WHEN** se llama `/validate_products_in_warehouse` con una cantidad mayor a la disponible en el almacén del picking type, con `sell_kit_from_another_store` verdadero
- **THEN** la respuesta incluye igualmente un `msg_error` indicando el producto y el almacén

#### Scenario: Producto ausente del almacén de la caja con la venta cruzada habilitada

- **WHEN** el producto no tiene quants en el almacén del picking type y se pasa `sell_kit_from_another_store` verdadero
- **THEN** la respuesta vuelve con `msg_error` en `False` y la venta se permite

### Requirement: "Cantidad en 0" bloquea el pago sin stock a mano

Con "Cantidad en 0" activo en la compañía (`pos_amount_to_zero`, que la caja lee en `amount_to_zero`), al pulsar "Pago" (o al validar con el pago rápido) el PdV DEBE (MUST) comparar la cantidad pedida por producto almacenable (suma de líneas positivas) contra el stock a mano de la ubicación origen de la caja (`pos.config.check_stock_availability`) y, si alguna la supera, mostrar "Stock insuficiente" con el detalle y no pasar a la pantalla de pago. Lo reservado por otras órdenes no reduce el stock a comparar.

#### Scenario: Stock a mano suficiente aunque esté reservado por otra orden

- **WHEN** hay 8 a mano, otra orden confirmada reservó 7 y la orden del PdV lleva 7
- **THEN** el PdV pasa a la pantalla de pago

#### Scenario: Stock a mano insuficiente

- **WHEN** hay 1 a mano y la orden del PdV lleva 7
- **THEN** se muestra "Stock insuficiente" con "pedido 7, a mano 1" y no se abre la pantalla de pago ni se imprime en la MF

#### Scenario: Check apagado o producto no almacenable

- **WHEN** la compañía no tiene "Cantidad en 0", o el producto es servicio/consumible no almacenable
- **THEN** no se valida stock

#### Scenario: Pago rápido

- **WHEN** la caja usa el pago rápido y la orden lleva más de lo que hay a mano
- **THEN** se muestra "Stock insuficiente" y la orden no se valida ni se imprime en la MF

#### Scenario: Producto que ya no existe

- **WHEN** la orden trae el id de un producto borrado después de que la caja lo cargó
- **THEN** ese producto se omite y el resto de la orden se valida normalmente

### Requirement: Formulario reducido de contacto exclusivo del PdV

El PdV DEBE (MUST) abrir la creación/edición de clientes con la vista `l10n_ve_pos.view_partner_form_pos`, derivada de `base.view_partner_form` en `mode="primary"` (hereda los campos de `l10n_ve_contact` y `l10n_ve_location` ya combinados) que elimina botones inteligentes, foto, sitio web, idioma, etiquetas, propiedades y el notebook completo, y sustituye el campo `function` por `barcode`. La acción `point_of_sale.res_partner_action_edit_pos` se sobreescribe para apuntar a esa vista con el contexto `l10n_ve_pos_partner_defaults`, sin modificar el formulario de Contactos del backoffice.

#### Scenario: Crear cliente desde la caja

- **WHEN** el cajero abre el diálogo de cliente del PdV
- **THEN** ve el formulario reducido con el bloque de identificación (`prefix_vat` + `vat`) y la dirección venezolana

#### Scenario: Mismo contacto en el backoffice

- **WHEN** un usuario abre ese contacto desde Contactos
- **THEN** ve el formulario completo de `base.view_partner_form`, intacto

### Requirement: Precarga de la dirección de la compañía en contactos nuevos del PdV

Con el flag de contexto `l10n_ve_pos_partner_defaults`, el `default_get` de `res.partner` DEBE (MUST) precargar `country_id`, `state_id`, `city_id`, `municipality`, `parish_id` y `zip` desde `env.company.partner_id`, respetando cualquier valor ya resuelto por `super()` (claves `default_*` del contexto o defaults de campo), omitiendo los campos vacíos en la compañía, y sin precargar nada cuando el contacto es hijo (`parent_id` o `default_parent_id` presentes) o cuando el contexto no trae el flag.

#### Scenario: Contacto nuevo desde la caja

- **WHEN** el cajero crea un cliente y la compañía tiene la dirección completa
- **THEN** los seis campos aparecen precargados con los valores del partner de la compañía

#### Scenario: Creación desde el backoffice

- **WHEN** se crea un partner sin el flag de contexto
- **THEN** el `default_get` nativo no se altera

#### Scenario: Contacto hijo

- **WHEN** el formulario se abre con `default_parent_id` en el contexto
- **THEN** ningún campo se precarga desde la compañía (hereda del padre por el mecanismo nativo)

### Requirement: El campo city (Char) nunca se escribe por el mecanismo de defaults

El mecanismo de precarga DEBE (MUST) excluir el campo `city` (Char, `related="city_id.name"` almacenado y escribible) de los defaults de compañía: escribirlo directamente renombraría el registro `res.country.city` referenciado. Solo se precarga `city_id`; el Char se completa vía el related.

#### Scenario: Precarga sin efecto colateral

- **WHEN** el `default_get` precarga `city_id` con la ciudad de la compañía
- **THEN** la clave `city` no está entre los defaults y ningún registro `res.country.city` se modifica

### Requirement: Indicador de alícuota y precio alterno por línea de orden

Cada línea del carrito DEBE (MUST) mostrar junto al nombre del producto el indicador fiscal `(G)` (gravado) o `(E)` (exento) — `(E)` cuando la línea no tiene impuestos o el primer impuesto tiene `amount == 0` (`get_aliquot_type`) — y junto al precio local su equivalente en moneda alterna (`get_foreign_price_with_tax`).

#### Scenario: Producto exento

- **WHEN** se agrega al carrito un producto sin impuestos o con impuesto de tasa 0
- **THEN** la línea muestra `(E)` y su precio alterno

### Requirement: Visualización de la tasa de cambio operativa

El PdV DEBE (MUST) mostrar la tasa operativa normalizada a la semántica "1 divisa = X local" (si la tasa cruda es menor a 1 se muestra su inverso), formateada con la precisión decimal `Tasa` (`get_display_rate`/`getConversionRateForDisplay`). Si no hay tasa disponible se muestra "N/D" y se alerta una única vez por orden con un diálogo pidiendo configurar la tasa.

#### Scenario: Tasa cruda invertida

- **WHEN** la configuración expone la tasa como factor menor a 1
- **THEN** en pantalla se muestra `1/tasa` con la precisión de `Tasa`

#### Scenario: Tasa faltante

- **WHEN** no existe tasa operativa
- **THEN** se muestra "N/D" y aparece la alerta "Tasa de conversión faltante" una sola vez

### Requirement: Tasa de la caja en la lista de pedidos

`pos.order` DEBE (MUST) exponer `foreign_currency_inverse_rate` («Tasa»), calculado y guardado con 4 decimales, que muestra la tasa con la que la caja cobró el pedido escrita como la tasa del día en Contabilidad: el resultado de `res.currency.rate.compute_inverse_rate` (`l10n_ve_rate`) con la compañía del pedido aplicado a `foreign_currency_rate` (invertida cuando la moneda alterna es USD, tal cual con otra moneda). Un pedido sin tasa DEBE (MUST) mostrar 0 sin lanzar error. El campo DEBE (MUST) depender solo de `foreign_currency_rate`, de modo que cambiar después la moneda alterna de la compañía no reescribe la tasa de los pedidos ya hechos. La lista de pedidos DEBE (MUST) ofrecerlo como columna opcional (oculta por defecto) después de «Monto Alterno», y la búsqueda DEBE (MUST) ofrecer «Agrupar por › Tasa». Al actualizar desde una versión anterior, la migración `19.0.1.36.0/pre-10` DEBE (MUST) crear la columna y llenarla por SQL con la misma regla, sin recalcular pedido por pedido, y NO DEBE (MUST NOT) correr en una instalación nueva.

#### Scenario: Moneda alterna USD

- **WHEN** un pedido tiene `foreign_currency_rate` 0.001087 y la moneda alterna de su compañía es USD
- **THEN** la «Tasa» es 919,9632 (Bs por dólar)

#### Scenario: Otra moneda alterna

- **WHEN** la moneda alterna de la compañía no es USD
- **THEN** la «Tasa» es igual a `foreign_currency_rate`

#### Scenario: Pedido sin tasa

- **WHEN** `foreign_currency_rate` es 0
- **THEN** la «Tasa» es 0

#### Scenario: Cambio posterior de la moneda alterna

- **WHEN** la compañía cambia su moneda alterna después de registrar pedidos
- **THEN** la «Tasa» de esos pedidos no cambia

#### Scenario: Actualización con pedidos existentes

- **WHEN** se actualiza el módulo desde una versión anterior a 19.0.1.36.0
- **THEN** todos los pedidos existentes quedan con su «Tasa» calculada con la misma regla

### Requirement: Recibo y pantallas con totales en moneda alterna

El recibo y las pantallas del PdV DEBE (MUST) exponer los totales alternos: `export_for_printing` agrega `foreign_amount_total`, `foreign_total_without_tax`, `foreign_amount_tax` y `foreign_total_paid` al payload de impresión; la pantalla de recibo muestra el total alterno junto al local; la pantalla de pago muestra el total alterno adeudado y el panel de estado muestra Foreign Total / Foreign Remaining / Foreign Change (con clamp a cero de residuos negativos por redondeo); la pantalla de tickets muestra total, impuesto alterno y tasa de la orden seleccionada. El formateo usa `env.utils.formatForeignCurrency`, registrado por el override del servicio `contextual_utils_service` con la moneda alterna de la caja.

#### Scenario: Impresión del recibo

- **WHEN** se imprime el recibo de una orden
- **THEN** el payload contiene los cuatro totales alternos calculados por los getters de la orden

#### Scenario: Residuo negativo por redondeo

- **WHEN** el restante alterno calculado es un residuo negativo por debajo del redondeo de la moneda
- **THEN** el panel de estado muestra 0 y no un valor negativo

### Requirement: Reporte de detalles de venta con totales en divisa

`get_sale_details` DEBE (MUST) extender el reporte nativo con la moneda alterna de la compañía: agrega `f_total` (suma de `foreign_amount` por método y sesión, vía SQL) a cada pago, el agregado `payments_per_method` con total local y alterno por método, y `foreign_total_paid` como total general en divisa; la plantilla QWeb añade las columnas correspondientes solo si hay moneda alterna.

#### Scenario: Compañía sin moneda alterna

- **WHEN** la compañía no tiene `foreign_currency_id`
- **THEN** el reporte devuelve la estructura nativa con `foreign_total_paid = 0.0` y sin desglose en divisa

#### Scenario: Sesión con pagos en varios métodos

- **WHEN** se genera el detalle de ventas de una sesión con pagos
- **THEN** cada método muestra su total en divisa y el total general en divisa es la suma redondeada con la moneda alterna

### Requirement: Reporte de métodos de pago del PdV

El wizard `pos.payment.report` DEBE (MUST) generar el reporte `l10n_ve_pos.payment_report_pos` filtrado por rango de fechas (convertido a la zona horaria del usuario), cajas, categorías de producto y nivel de categorías (1er nivel, 2do nivel o ambos), mostrando por método de pago y por categoría los montos en moneda principal y en moneda alterna con su porcentaje sobre el total. El formulario del wizard (`l10n_ve_pos.pos_payment_report`) DEBE (MUST) mostrar las cajas (`pos_config_ids`) con `mode="list"` y NO DEBE (MUST NOT) usar `mode="tree"`, que en Odoo 19 hace que el cliente web busque una vista `tree` inexistente y el menú *Punto de venta > Reportes > Reporte de pagos* no abra.

#### Scenario: Apertura del wizard desde el menú

- **WHEN** el usuario entra a *Punto de venta > Reportes > Reporte de pagos*
- **THEN** el formulario abre con la lista de cajas y permite agregar cajas, sin el error «No se encontró ninguna vista predeterminada de tipo 'tree'»

#### Scenario: Generación del reporte

- **WHEN** el usuario selecciona rango, cajas y categorías y pulsa generar
- **THEN** se emite el reporte con los pagos agrupados por método (conteo, monto local y alterno formateados) y el desglose por categorías seleccionadas

### Requirement: Grupo de descuento autorizado en el PdV

El módulo DEBE (MUST) definir el grupo `l10n_ve_pos.group_authorized_discount_pos` ("Authorized discount pos") bajo el privilegio del Punto de Venta, disponible para que las personalizaciones restrinjan la aplicación de descuentos.

#### Scenario: Asignación del grupo

- **WHEN** un administrador edita un usuario
- **THEN** el grupo "Authorized discount pos" está disponible dentro del privilegio del Punto de Venta

### Requirement: La tasa de la caja es la del día del usuario

`pos.config._compute_rate` DEBE (MUST) buscar la tasa de `fields.Date.context_today` y no la de `fields.Date.today()`. Como esa búsqueda usa `raise_if_not_found=False`, usar la fecha UTC dejaba la caja con tasa `0` sin avisar después de las 8 pm de Caracas.

#### Scenario: Caja consultada a las 8:30 pm en Caracas

- **WHEN** se calcula la tasa de la caja a las 00:30 UTC del día siguiente y hay tasa del día del usuario
- **THEN** `foreign_rate` toma la tasa del día del usuario y no queda en 0

### Requirement: "Permitir crear productos" por compañía

La compañía DEBE (MUST) tener `pos_allow_product_creation` ("Permitir crear productos"), apagado por defecto y editable desde Ajustes, que todas sus cajas leen en `pos.config.allow_product_creation_in_pos`. Apagado, el PdV DEBE (MUST) ocultar "Crear producto" del menú y "Crear manualmente" de la pantalla de productos vacía, y `PosStore.editProduct()` sin producto NO DEBE (MUST NOT) abrir el formulario. Solo un `true` explícito la enciende.

#### Scenario: Creación permitida

- **WHEN** la caja tiene "Permitir crear productos" encendido y el usuario tiene permiso para crear productos
- **THEN** el menú del PdV muestra "Crear producto" y abre el formulario de producto nuevo

#### Scenario: Creación apagada

- **WHEN** la caja tiene "Permitir crear productos" apagado
- **THEN** el menú no muestra "Crear producto", la pantalla de productos vacía no muestra "Crear manualmente" y `editProduct()` sin producto no abre nada

#### Scenario: Editar un producto existente con la creación apagada

- **WHEN** la caja tiene "Permitir crear productos" apagado y el cajero edita un producto existente
- **THEN** se abre el formulario de edición como siempre

#### Scenario: Caja cargada antes de actualizar el módulo

- **WHEN** el PdV trae `pos.config` de su caché sin el campo (`undefined`)
- **THEN** la creación se trata como no permitida

#### Scenario: Cajas con valores distintos al actualizar

- **WHEN** se actualiza `l10n_ve_pos` y solo algunas cajas activas de la compañía tenían marcado "Permitir crear productos", "Cantidad en 0", "Vender Kit con Producto de Otro Almacén" o "Activar Modo Estricto Barcode"
- **THEN** la compañía queda con ese ajuste marcado y el log dice qué cajas lo tenían y cuáles no

### Requirement: Stock actual al abrir la caja con "Mostrar solamente los productos disponibles"

Con el flag activo, `pos.session.load_data` DEBE (MUST) cargar `product.template` y `product.product` sin el filtro por `write_date` de la carga incremental, porque un movimiento de stock no lo cambia: una sesión nueva o la entrada desde el backend traen el stock actual aunque la caja tenga caché. F5 con la sesión abierta no consulta al servidor: para eso lo recomendado es "Volver a cargar datos" → "Limitado".

#### Scenario: Stock cambiado con la caja ya cargada

- **WHEN** el flag está activo, la caja cargó un producto almacenable y después su stock cambia en la ubicación de origen de la caja (se repone o se agota) sin que cambie el producto
- **THEN** al abrir una sesión nueva o entrar desde el backend el producto aparece o desaparece según el stock actual

#### Scenario: F5 con la sesión abierta

- **WHEN** el flag está activo, la sesión sigue abierta y se repone el stock de un producto oculto
- **THEN** tras F5 sigue oculto, y aparece tras "Volver a cargar datos" → "Limitado", que vacía la caché del navegador igual que "Completo" y recarga hasta `point_of_sale.limited_product_count` plantillas

#### Scenario: Flag apagado

- **WHEN** la compañía no activa el flag y la caja abre con caché
- **THEN** la carga incremental conserva el filtro por `write_date` del core y solo reenvía los productos modificados

### Requirement: El cross move se fecha en el día del usuario

`_create_cross_move` DEBE (MUST) fechar el asiento en el día del usuario (`fields.Date.context_today`) cuando recibe un Datetime en UTC (`stop_at` de la sesión o `create_date` del pago), y no truncarlo al día UTC. Desde las 8 pm de Caracas el día UTC ya es el siguiente, todavía sin tasa, y `l10n_ve_accountant` detenía el cierre de la sesión.

#### Scenario: Cierre a las 8:30 pm de Caracas con un método que no identifica cliente

- **WHEN** la sesión se cierra con `stop_at` a las 00:30 UTC del día siguiente y solo hay tasa del día del usuario
- **THEN** el cross move del método se crea con la fecha del día del usuario, sin pedir la tasa del día UTC

#### Scenario: Pago registrado a las 8:30 pm de Caracas con un método que identifica cliente

- **WHEN** el pago se registró a las 00:30 UTC del día siguiente y solo hay tasa del día del usuario
- **THEN** el cross move de ese pago se crea con la fecha del día del usuario

### Requirement: Método de pago en una tercera moneda de cobro

Un método de pago DEBE (MUST) poder declararse en una tercera moneda de cobro (`tender_currency_id`), distinta de la moneda de la compañía. No DEBE (MUST) combinarse con `is_foreign_currency` ni con un método de crédito y, si la compañía usa los cruces (`pos_use_cross_moves`), DEBE (MUST) tener sus dos diarios de cruce, el real en esa moneda. Lo que depende de la caja lo DEBE (MUST) validar cada caja del método (`pos.config._get_tender_currency_error`): aquí, solo una caja en la moneda de la compañía y sin la alterna.

#### Scenario: Moneda de cobro igual a la de la compañía o a la alterna

- **WHEN** se le pone a un método como moneda de cobro la moneda de la compañía, o se agrega a una caja en la moneda de la compañía un método con la alterna como moneda de cobro
- **THEN** se rechaza con un error de validación: en esa caja la alterna se cobra con `is_foreign_currency`

#### Scenario: Método sin caja con la alterna

- **WHEN** se crea un método con la alterna como moneda de cobro que todavía no está en ninguna caja
- **THEN** se acepta, y lo valida cada caja a la que se agregue

#### Scenario: Método en divisa con moneda de cobro

- **WHEN** un método tiene a la vez `is_foreign_currency` y una moneda de cobro
- **THEN** se rechaza con un error de validación

#### Scenario: Diario de cruce en otra moneda

- **WHEN** el diario de cruce de un método con moneda de cobro no está en esa moneda
- **THEN** se rechaza con un error de validación

#### Scenario: Método sin diarios de cruce

- **WHEN** a un método con moneda de cobro le falta el diario de cruce o el diario de la cuenta de cruce
- **THEN** se rechaza con un error de validación: sin ellos el cruce se omitiría y los euros no llegarían a la caja real

#### Scenario: Caja en otra moneda

- **WHEN** se agrega un método con moneda de cobro a una caja cuya moneda no es la de la compañía, o se le pone la moneda de cobro a un método de esa caja, y ningún módulo extiende el gancho
- **THEN** se rechaza con un error de validación

### Requirement: Conversión con la tasa del día de la moneda de cobro

El motor de conversión (`pos.config._get_pos_conversion_rate` y su espejo `_getPosConversionRate`) DEBE (MUST) convertir entre la moneda de cobro y la caja con las tasas de `tender_currency_rates` (`compute_rate` a la fecha del usuario, moneda → caja la grande y caja → moneda la chica), y entre la moneda de cobro y la alterna pasando por la caja sin redondear la tasa. Los pares sin moneda de cobro NO DEBEN (MUST NOT) cambiar. Sin tasa del día la conversión DEBE (MUST) dar 0.

#### Scenario: Euros a bolívares

- **WHEN** la tasa del día del EUR es 1.003,8765 Bs y se convierten 100 €
- **THEN** el resultado es 100.387,65 Bs

#### Scenario: Euros a dólares

- **WHEN** se convierte de EUR a USD
- **THEN** la tasa es la del EUR → Bs multiplicada por la de Bs → USD, sin redondear

#### Scenario: Sin tasa del día

- **WHEN** el EUR no tiene tasa en la fecha del usuario
- **THEN** la conversión da 0 y el PdV no agrega la línea del método, con un aviso

### Requirement: La moneda de cobro llega al PdV

El PdV DEBE (MUST) cargar las monedas de cobro de sus métodos, y `res.currency` DEBE (MUST) cargarse completo en cada carga, sin el filtro por `write_date`.

#### Scenario: Moneda de cobro agregada después de la última carga

- **WHEN** la caja tiene datos en caché y se agrega un método en EUR
- **THEN** la próxima carga trae el EUR

### Requirement: Cobro tecleado en la moneda de cobro

Al pagar con un método con moneda de cobro, el PdV DEBE (MUST) proponer lo adeudado en esa moneda y tomar lo tecleado en ella, redondeado a esa moneda. Si es justo lo propuesto, la línea DEBE (MUST) valer en la caja exactamente el restante; si es más, lo tecleado por la tasa, con el signo del restante; si es menos, la conversión de lo tecleado. El pago DEBE (MUST) guardar lo cobrado en `tender_amount` con la moneda del método, y su `foreign_amount` se deriva del monto en la caja.

#### Scenario: Pago exacto en euros

- **WHEN** la venta es de 8.500 Bs y el cajero cobra los 8,47 € propuestos
- **THEN** la línea vale 8.500 Bs, no queda restante y se puede validar

#### Scenario: Pago de más en euros

- **WHEN** la venta es de 8.500 Bs y el cajero teclea 10 €
- **THEN** la línea vale los 10 € convertidos y el vuelto sale en Bs

#### Scenario: Excedente sobre lo adeudado redondeado

- **WHEN** la venta es de 18.560 Bs con el € a 1.004,9565776200 Bs (se proponen 18,47 €) y el cajero teclea 25 €
- **THEN** la línea vale 25.123,91 Bs y el vuelto 6.563,91 Bs, no 25.122,37 y 6.562,37 (excedente medido contra 18,47 €)

#### Scenario: Reembolso con excedente

- **WHEN** un reembolso de una venta cobrada a 1.000 Bs/€ debe 8 € y el cajero teclea 10 €
- **THEN** la línea vale -10.000 Bs, a la tasa original

#### Scenario: Pago parcial en euros

- **WHEN** la venta es de 17.000 Bs y el cajero teclea 5 €
- **THEN** la línea vale la conversión de 5 € y el restante sigue en Bs, en USD y en euros

#### Scenario: Línea y recibo en la moneda de cobro

- **WHEN** se agrega una línea del método en EUR
- **THEN** la línea muestra "€ X / Bs Y" y el recibo muestra los euros junto al nombre del método

#### Scenario: Recibo de un pago anterior a un cambio del método

- **WHEN** después de cobrar en EUR se cambia o se quita la moneda de cobro del método y se reimprime el recibo
- **THEN** el recibo muestra la moneda y el monto con que se cobró, guardados en el pago

### Requirement: Cobro desde el backend en la moneda de cobro

Un pago con un método con moneda de cobro registrado desde el backend (`pos.make.payment`) DEBE (MUST) quedar con la moneda del método y su monto en esa moneda, igual que uno sincronizado desde el PdV: a la tasa del día de la caja, o en un reembolso a la de los cobros originales. Sin tasa del día de esa moneda, el cobro desde el backend DEBE (MUST) rechazarse con el aviso del PdV.

#### Scenario: Cobro de una orden desde el backend

- **WHEN** se cobra desde el backend una orden de 100.387,65 Bs con el método en EUR, a 1.003,8765 Bs/€
- **THEN** el pago queda con moneda EUR y 100 €, y su cajón y su cruce los cuentan

#### Scenario: Reembolso desde el backend

- **WHEN** la venta se cobró con 80 € y se reembolsa entera desde el backend con el método en EUR
- **THEN** el pago del reembolso queda en −80 €, aunque la tasa del día sea otra

#### Scenario: Cobro desde el backend sin tasa del día

- **WHEN** el EUR no tiene tasa del día y se cobra desde el backend una orden con el método en EUR
- **THEN** se rechaza con el mismo aviso del PdV y la orden sigue sin pagos; los demás métodos se cobran igual

#### Scenario: Orden sincronizada sin tasa del día

- **WHEN** llega al servidor una orden de un PdV con un bundle anterior, pagada en EUR sin `tender_amount` y sin tasa del día del EUR
- **THEN** se sincroniza igual, con 0 € en el pago y un aviso en el log del servidor

### Requirement: Reembolso a la tasa con la que se cobró la moneda de cobro

El reembolso de una orden pagada en una moneda de cobro DEBE (MUST) convertir esa moneda con la tasa con la que se cobraron en ella los pagos de las órdenes originales de todas sus líneas (`get_refund_tender_rates`), no con la del día, en el PdV y en el backend.

#### Scenario: Reembolso desde el backend de una venta de otro día

- **WHEN** una venta se cobró con 24,29 € a 1.399,75 Bs/€ y hoy el € vale 1.003,8765 Bs, y su reembolso se paga desde el backend con el método en EUR
- **THEN** el pago del reembolso queda en −24,29 € y no en −33,87 €

#### Scenario: Reembolso de un pago en euros

- **WHEN** la venta original se cobró a 1.000 Bs/€ y hoy el € vale 1.003,8765 Bs
- **THEN** reembolsar 8.000 Bs con el método en EUR devuelve 8 €

#### Scenario: Reembolso con líneas de dos ventas

- **WHEN** un reembolso armado fuera del PdV (`sync_from_ui` del core rechaza uno de varias órdenes) tiene líneas de dos ventas cobradas con 80 € y con 50 € a tasas distintas, y se paga entero desde el backend con el método en EUR
- **THEN** devuelve 130 €, a la tasa de las dos ventas, y no 120 € a la de la primera

### Requirement: El cruce de la moneda de cobro lleva lo cobrado en esa moneda

Un método con moneda de cobro y sus dos diarios de cruce DEBE (MUST) cruzar como un método en divisa, y la línea del diario real DEBE (MUST) llevar como `amount_currency` lo cobrado en esa moneda (`tender_amount`), con el debe/haber en la moneda de la compañía y los montos alternos de los pagos. Sin `currency_amount`, DEBE (MUST) convertir el debe/haber, que está en la moneda de la compañía, a la tasa del día de la caja.

#### Scenario: Venta en efectivo en euros

- **WHEN** se cierra una sesión con una venta de 116 USD pagada con 100 € en el efectivo en EUR
- **THEN** el cruce lleva 116 en la transitoria del método y en la de la caja en EUR, con `amount_currency` de 100 € en esta última

#### Scenario: Método sin moneda de cobro

- **WHEN** se cruza un método en la alterna
- **THEN** su cruce no cambia y no recibe el argumento nuevo

#### Scenario: Llamador sin el monto en la moneda de cobro

- **WHEN** un módulo crea el cruce de un método con moneda de cobro sin pasar `currency_amount`
- **THEN** la línea del diario real lleva la conversión del debe/haber desde la moneda de la compañía a la tasa del día de la caja, no el debe/haber como si fuera esa moneda

### Requirement: El efectivo de la caja es el de su moneda

La apertura de una sesión DEBE (MUST) rechazarse si el primer método de efectivo de la caja tiene moneda de cobro: en ese método el core registra el vuelto y el arqueo.

#### Scenario: Efectivo en euros primero en la lista

- **WHEN** el método en EUR es el primer método de efectivo de la caja
- **THEN** no se puede abrir la sesión y el mensaje pide moverlo después del efectivo de la caja

### Requirement: La línea transitoria del cruce en la moneda del diario del método

Si el llamador pasa `transitory_amount_currency` y el diario del método tiene moneda, la línea transitoria del cruce DEBE (MUST) ir en esa moneda y con ese monto, con el signo de su debe/haber, para que la transitoria quede en cero también en ella. Sin él, la línea DEBE (MUST) seguir en la moneda de la compañía. En el cruce combinado, cada pata DEBE (MUST) llevar el suyo y el neto en esa moneda cuenta para no crear el asiento.

#### Scenario: Diario transitorio en la alterna

- **WHEN** se cruzan 100 € (116 de la caja) de un método cuyo diario está en la alterna, pasando `transitory_amount_currency` = 116
- **THEN** la línea transitoria va en la alterna con `amount_currency` 116 y la del diario real con 100 €, las dos con el mismo debe/haber en la moneda de la compañía

#### Scenario: Sin el monto en la moneda del diario

- **WHEN** se cruza el mismo método sin `transitory_amount_currency`
- **THEN** la línea transitoria va en la moneda de la compañía, como siempre

#### Scenario: Cruce combinado con venta y reembolso

- **WHEN** el cruce combinado de ese método tiene una venta (116) y un reembolso (−58) en la moneda del diario
- **THEN** cada pata lleva su línea transitoria en esa moneda con su monto

### Requirement: Línea de extracto del cruce en el diario real

Al publicarse un cruce, por cada una de sus líneas sobre la Cuenta transitoria del `cross_journal` el sistema DEBE (MUST) crear en ese diario una línea de extracto, una sola vez, con el mismo monto en la moneda del diario, la misma alterna, el mismo socio, la fecha del cruce y su `ref` como etiqueta, y DEBE (MUST) conciliarla enseguida contra su línea del cruce, uno a uno, cuando esa transitoria permite conciliación y las dos suman cero en la moneda de la compañía; si no, la DEBE (MUST) dejar sin conciliar y sin error. NO DEBE (MUST NOT) crearla si esa transitoria es también la del diario del método.

#### Scenario: Salida de efectivo cruzada

- **WHEN** se cruza una salida de 70 $ del cajón a un `cross_journal` en USD con su propia Cuenta transitoria conciliable
- **THEN** el `cross_journal` tiene una línea de extracto de +70 $ con la etiqueta del cruce, conciliada contra la línea del cruce
- **AND** la Cuenta transitoria del `cross_journal` queda sin saldo ni partidas abiertas

#### Scenario: Entrada y salida en la misma sesión

- **WHEN** se cruzan una entrada de 50 $ y una salida de 70 $
- **THEN** el `cross_journal` tiene dos líneas de extracto, −50 $ y +70 $, una por cruce

#### Scenario: Cruce combinado con entradas y salidas

- **WHEN** un cruce combinado tiene una pata de entradas y otra de salidas en la transitoria del `cross_journal`
- **THEN** se crea una línea de extracto por pata y cada una se concilia contra la suya

#### Scenario: Transitoria sin conciliación

- **WHEN** la Cuenta transitoria del `cross_journal` no permite conciliación
- **THEN** la línea de extracto se crea sin conciliar y el cruce no falla

#### Scenario: Cruce a otra tasa

- **WHEN** el cruce va a una tasa distinta de la del día de la línea de extracto y no suman cero en la moneda de la compañía
- **THEN** la línea de extracto queda sin conciliar, para conciliarla a mano (Odoo crea la diferencia en cambio)

#### Scenario: Línea del cruce ya conciliada

- **WHEN** la línea del cruce ya está conciliada
- **THEN** no se vuelve a conciliar y la línea de extracto queda abierta

#### Scenario: Transitorias compartidas

- **WHEN** el diario del método y el `cross_journal` tienen la misma Cuenta transitoria
- **THEN** el cruce se crea y no se crea ninguna línea de extracto

### Requirement: Cruces opcionales por compañía

La compañía DEBE (MUST) tener la opción "Usar los cruces del PdV" (`res.company.pos_use_cross_moves`), marcada por defecto, que aplica a todos sus puntos de venta. Desmarcada, ningún método de esa compañía DEBE (MUST) pasar `_is_cross_move_eligible`: no se cruzan ventas ni entradas/salidas, abrir la sesión no exige las cuentas del cruce y los métodos de pago no exigen los diarios de cruce, su moneda ni transitorias distintas. Las demás reglas de moneda de los métodos se mantienen. "Publicar los cruces del PdV" solo se muestra en Ajustes con la opción marcada.

#### Scenario: Compañía existente o nueva

- **WHEN** se actualiza el módulo o se crea una compañía
- **THEN** la opción queda marcada y los cruces siguen igual que antes

#### Scenario: Sesión de una compañía sin cruces

- **WHEN** se cierra una sesión con pagos en moneda alterna o en una tercera moneda y la compañía tiene la opción desmarcada
- **THEN** no se crea ningún cruce ni línea en el diario real, y el dinero queda en el diario de cada método

#### Scenario: Otra compañía activa

- **WHEN** quien opera tiene activa otra compañía con la opción distinta
- **THEN** decide la de la compañía de la sesión

#### Scenario: Método sin diarios de cruce

- **WHEN** la opción está desmarcada y se guarda un método en moneda alterna o con moneda de cobro sin diarios de cruce
- **THEN** se guarda, y el formulario no marca esos campos como obligatorios

#### Scenario: Se marca la opción con métodos incompletos

- **WHEN** se marca la opción y un método activo de la compañía no cumple lo que exigen los cruces
- **THEN** se rechaza con el error de ese método, en vez de dejarlo sin cruzar en silencio

#### Scenario: Borrador anterior a desmarcar la opción

- **WHEN** contabilidad publica un cruce que quedó en borrador antes de desmarcar la opción
- **THEN** se crea su línea en el diario real, como cualquier otro

### Requirement: Ajustes del PdV separados por compañía y por caja

En Ajustes, el sistema DEBE (MUST) mostrar los ajustes del PdV de la localización en dos bloques: los de la compañía (`l10n_ve_pos_block`, campos `related` de `company_id`) y los de la caja (`l10n_ve_pos_config_block`, campos `related` de `pos_config_id`), con el selector de caja al inicio del segundo. El segundo NO DEBE (MUST NOT) mostrarse si ningún módulo instalado le agrega un ajuste. Un módulo que agregue un ajuste lo DEBE (MUST) poner en el bloque de su dueño.

#### Scenario: Cruces y selector de caja

- **WHEN** se abre Ajustes con varias cajas en la compañía
- **THEN** "Usar los cruces del PdV" está en el bloque de toda la compañía, y el selector solo aparece si hay ajustes de la caja, encabezándolos

### Requirement: Publicación de los cruces configurable

La compañía DEBE (MUST) tener la opción "Publicar los cruces del PdV" (`res.company.pos_post_cross_moves`), marcada por defecto. Marcada, el sistema DEBE (MUST) publicar cada cruce al crearlo. Desmarcada, DEBE (MUST) dejarlo en borrador, sin su línea de extracto en el diario real, y DEBE (MUST) crearla y conciliarla cuando el cruce se publica.

#### Scenario: Compañía nueva

- **WHEN** se crea una compañía
- **THEN** la opción viene marcada y sus cruces se publican al crearse

#### Scenario: Cruce en borrador

- **WHEN** la opción está desmarcada y se cruza una salida de efectivo
- **THEN** el cruce queda en borrador con su sesión y su método, y el `cross_journal` no tiene línea de extracto

#### Scenario: Contabilidad publica el borrador

- **WHEN** contabilidad publica ese cruce
- **THEN** se crea su línea de extracto en el `cross_journal`, conciliada contra él, y la transitoria queda en cero

#### Scenario: Publicado otra vez

- **WHEN** el cruce se pasa a borrador y se publica otra vez
- **THEN** sigue con una sola línea de extracto, conciliada

#### Scenario: Otra compañía activa

- **WHEN** contabilidad publica el borrador con otra compañía activa
- **THEN** la línea de extracto se crea en el `cross_journal` de la compañía del cruce, conciliada

### Requirement: Cruce cancelado o vuelto a borrador

Cuando un cruce publicado se pasa a borrador o se cancela, el sistema DEBE (MUST) borrar las líneas de extracto que creó en el diario real, lo que deshace su conciliación. Al publicarlo otra vez DEBE (MUST) crearlas con los montos que tenga entonces. Si una de esas líneas está en un extracto validado, el cruce NO DEBE (MUST NOT) cancelarse ni pasar a borrador.

#### Scenario: Cruce cancelado

- **WHEN** contabilidad cancela un cruce publicado
- **THEN** el diario real ya no tiene su línea de extracto y la transitoria queda en cero

#### Scenario: Monto cambiado en borrador

- **WHEN** el cruce se pasa a borrador, se le duplica el monto y se publica otra vez
- **THEN** el diario real tiene una sola línea de extracto, con el monto nuevo, conciliada

#### Scenario: Línea en un extracto validado

- **WHEN** la línea de extracto del cruce está en un extracto validado y se cancela el cruce
- **THEN** la operación falla, el cruce sigue publicado y la línea sigue en el extracto

### Requirement: Cruces en borrador de antes de la tarea 86801

Al actualizar a 19.0.1.38.0 el sistema DEBE (MUST) dejar en el log, por compañía, los cruces del PdV en borrador sin `pos_cross_session_id` (en el `cross_account_journal` de un método y con la `ref` que les daba 19.0: `PoS Payment Method Adjustment - …` en las ventas, `… - #<línea de extracto>` en las entradas y salidas, `… - <sesión>` en las diferencias), separados en ventas —marcando las de efectivo que dejan en el debe la transitoria del diario del método, el signo de la 15219— y otros (entradas, salidas, diferencias). NO DEBE (MUST NOT) publicarlos ni cancelarlos.

#### Scenario: Borradores viejos

- **WHEN** una compañía tiene en borrador un cruce de venta en efectivo con el signo de la 15219 y uno de salida, ambos sin sesión ni método
- **THEN** la migración registra los dos en el log de esa compañía, la venta entre las ventas y marcada con el signo de la 15219, y la salida entre los otros
- **AND** los dos siguen en borrador

#### Scenario: Asiento ajeno en el diario de cruce

- **WHEN** en ese diario hay un borrador hecho a mano cuya referencia no es la de un cruce
- **THEN** la migración no lo registra

#### Scenario: Borrador nuevo

- **WHEN** un cruce en borrador tiene su sesión y su método
- **THEN** la migración no lo registra

### Requirement: Métodos que no cruzan sus ventas

`_validate_cross_move` DEBE (MUST) cruzar las ventas solo de los métodos para los que `_crosses_sales(payment_method)` es verdadero (siempre en este módulo). Un módulo que cruza cada entrada/salida de un cajón (`binaural_pos_close`) lo responde falso para el método de ese cajón: la salida que lo vacía ya lleva al diario real el dinero de las ventas.

#### Scenario: Método que no cruza sus ventas

- **WHEN** `_crosses_sales` es falso para el método de las ventas de la sesión
- **THEN** al cerrar no se crea su cruce de ventas ni su línea de extracto

### Requirement: La sesión trabaja con la tasa del día de su apertura

Al abrir la sesión (`_set_opening_control_data`: caja y kiosko) el sistema DEBE (MUST) guardar en `pos.session.foreign_rate_date` el día del usuario, y la caja DEBE (MUST) usar la tasa de ese día hasta cerrarse. Una corrección de la tasa de ese mismo día entra al recargar los datos; la de otro día, nunca.

#### Scenario: Sesión que pasa la medianoche

- **WHEN** la sesión se abrió el día 1 con tasa 40 y el día 2, ya con tasa 41, se recargan los datos
- **THEN** la caja, su conversión y la moneda que recibe el PdV siguen con la tasa 40

#### Scenario: Sesión nueva del día siguiente

- **WHEN** el día 2 se abre una sesión nueva
- **THEN** trabaja con la tasa 41 del día 2

#### Scenario: Corrección de la tasa del mismo día

- **WHEN** con la sesión del día 1 abierta se corrige la tasa del día 1 a 40,5
- **THEN** al recargar los datos la caja trabaja con 40,5

### Requirement: Día de la tasa de la caja para las conversiones

`pos.session._get_rate_date()` y `pos.config._get_pos_rate_date()` DEBEN (MUST) devolver el día de la tasa de la sesión activa o, sin sesión abierta, el día del usuario. Toda conversión de montos de la caja con la tasa nativa de Odoo DEBE (MUST) usar ese día, no el de hoy.

#### Scenario: Caja con sesión de ayer

- **WHEN** la sesión de la caja se abrió ayer y hoy se pide el día de la tasa
- **THEN** se obtiene el día de ayer, el de la sesión

#### Scenario: Asiento del cierre después de medianoche

- **WHEN** la sesión abierta el día 1 (tasa 40) se cierra el día 2 (tasa 41)
- **THEN** el asiento de la sesión, fechado el día 2, lleva la tasa 40

### Requirement: Tasas de las monedas de cobro del día de la sesión

`pos.config.tender_currency_rates` DEBE (MUST) calcularse con el día de la tasa de la caja (`_get_pos_rate_date`), y `check_opening_rate` DEBE (MUST) comparar también las tasas de cobro que tiene cargadas el navegador.

#### Scenario: EUR de una sesión de ayer

- **WHEN** la sesión se abrió ayer con el EUR a 1,10 y hoy está a 1,16
- **THEN** la caja sigue con 1,10

#### Scenario: Tasa de cobro vieja en el navegador

- **WHEN** el navegador tiene una tasa de cobro del EUR que no es la de la sesión
- **THEN** la caja no abre y recarga los datos

### Requirement: La caja no abre sin la tasa del día

El sistema NO DEBE (MUST NOT) abrir una sesión cuando la moneda alterna no tiene tasa para el día del usuario: `set_opening_control` lanza un `UserError` y el popup de apertura muestra "Sin tasa del día" sin llamarlo.

#### Scenario: Apertura sin tasa del día

- **WHEN** se confirma la apertura y la moneda alterna no tiene tasa del día
- **THEN** la sesión sigue en "Control de apertura", sin día de tasa, y se avisa que falta la tasa

### Requirement: La caja no abre con una tasa cargada que no es la de la sesión

Antes de confirmar la apertura el PdV DEBE (MUST) mandar a `pos.session.check_opening_rate` la tasa de la caja y el `rate` de cada moneda cargados. Si alguno no es el de la sesión NO DEBE (MUST NOT) abrir: avisa "Tasa desactualizada" y recarga los datos. Sin conexión NO DEBE (MUST NOT) abrir, porque no puede comparar las tasas: avisa como el core que la caja no se abre sin conexión. Lo que se registra al abrir va en `_beforeOpeningSession`, después del chequeo.

#### Scenario: Caja cargada la noche anterior

- **WHEN** la caja se cargó el día 1 (tasa 40) y se confirma la apertura el día 2 (tasa 41) sin recargar
- **THEN** la sesión no abre, se avisa la tasa del día y el PdV recarga los datos completos

#### Scenario: Moneda con la tasa de una carga anterior

- **WHEN** la tasa de la caja es la del día pero el `rate` de la moneda alterna cargado es de otro día
- **THEN** la sesión no abre y el PdV recarga los datos

#### Scenario: Tasa cargada al día

- **WHEN** las tasas cargadas son las de la sesión
- **THEN** la sesión abre como siempre

#### Scenario: Tasa vieja con órdenes pagadas sin enviar

- **WHEN** la tasa cargada es vieja y el equipo tiene órdenes pagadas sin sincronizar
- **THEN** la sesión abre para enviarlas y el PdV recarga los datos enseguida

#### Scenario: Apertura sin conexión

- **WHEN** el chequeo de la tasa no llega al servidor (`ConnectionLostError`), aunque la conexión vuelva enseguida
- **THEN** la sesión no abre, se avisa que la caja no se abre sin conexión y no se ejecuta `_beforeOpeningSession`

#### Scenario: Registro de apertura de otros módulos

- **WHEN** la sesión no abre por la tasa
- **THEN** no se ejecuta `_beforeOpeningSession` y nada queda registrado

#### Scenario: Kiosko sin tasa del día

- **WHEN** se abre el kiosko (`action_open_wizard`) sin tasa del día
- **THEN** se lanza el error y no queda sesión

### Requirement: Aviso de sesión de un día anterior

Con la sesión abierta un día anterior al de hoy, el PdV DEBE (MUST) avisar que la sesión cobra con la tasa del día en que se abrió y que se cierre para usar la de hoy, al cargar el PdV y al cobrar, sin bloquear la venta.

#### Scenario: Cobro después de medianoche

- **WHEN** la sesión se abrió ayer y el cajero va a cobrar
- **THEN** ve el aviso como notificación y la venta sigue con la tasa de la sesión

#### Scenario: Equipo que abrió la sesión sin recargar

- **WHEN** el cajero abre la sesión con el popup y vende sin recargar hasta después de medianoche
- **THEN** el navegador tiene el día de la tasa (lo lee al abrir) y el aviso sale al cobrar

### Requirement: Diarios obligatorios para un método en moneda alterna

Si la compañía usa los cruces (`pos_use_cross_moves`), un método de pago con `is_foreign_currency` DEBE (MUST) tener Diario de Cruce de Cuentas (`cross_account_journal`) y Diario afectado de banco o efectivo (`cross_journal`) al activar la moneda alterna o editar alguno de esos diarios.

#### Scenario: Falta uno o ambos diarios

- **WHEN** se marca moneda alterna en un método nuevo o existente sin uno o ambos diarios de cruce
- **THEN** el formulario exige los dos campos y el servidor rechaza el guardado con un mensaje que indica los diarios requeridos

#### Scenario: Se borra un diario

- **WHEN** se intenta quitar uno de los diarios de cruce de un método que mantiene la moneda alterna marcada
- **THEN** se rechaza el guardado

#### Scenario: Ambos diarios configurados

- **WHEN** se guarda un método en moneda alterna con ambos diarios de cruce y las demás validaciones satisfechas
- **THEN** el método se guarda, incluso sin una caja asignada

#### Scenario: Método sin moneda alterna

- **WHEN** se guarda un método sin moneda alterna ni moneda de cobro
- **THEN** puede guardarse sin diarios de cruce

#### Scenario: Método antiguo sin diarios de cruce

- **WHEN** ya existía un método en moneda alterna al que le faltaba un diario de cruce
- **THEN** la actualización conserva el registro. Si el operador abre su formulario para editarlo, los campos obligatorios solicitan completar los diarios al guardar
- **AND** mientras el método siga incompleto, su cruce se omite al cerrar la sesión

### Requirement: Cuentas transitorias distintas en los dos diarios del cruce

Si la compañía usa los cruces (`pos_use_cross_moves`), un método de pago (`pos.payment.method`) en moneda alterna (`is_foreign_currency`) o con moneda de cobro (`tender_currency_id`) NO DEBE (MUST NOT) quedar con su diario (`journal_id`) y su diario afectado (`cross_journal`) en la misma cuenta transitoria (`suspense_account_id`), ni al guardar el método ni al cambiar la transitoria de uno de sus diarios.

#### Scenario: Misma transitoria al guardar el método

- **WHEN** se guarda un método en moneda alterna cuyo diario y diario afectado tienen la misma cuenta transitoria, por ejemplo la que Odoo pone por defecto a todos los diarios de la compañía
- **THEN** se rechaza con un error de validación que nombra los dos diarios, el método y la cuenta, y pide una cuenta transitoria para cada diario

#### Scenario: Método con moneda de cobro

- **WHEN** se guarda un método con moneda de cobro (p. ej. EUR) cuyo diario transitorio y cuya caja real en EUR tienen la misma cuenta transitoria
- **THEN** se rechaza con el mismo error

#### Scenario: Misma transitoria al editar el diario

- **WHEN** en el diario afectado de un método en moneda alterna se pone la cuenta transitoria que ya tiene el diario del método, o al revés
- **THEN** se rechaza al guardar el diario, con el mismo error

#### Scenario: Transitorias distintas

- **WHEN** el diario y el diario afectado de un método en moneda alterna tienen cada uno su cuenta transitoria
- **THEN** el método y los diarios se guardan

#### Scenario: Diario sin cuenta transitoria

- **WHEN** un método en moneda alterna tiene sus dos diarios de cruce, pero su diario no tiene cuenta transitoria
- **THEN** la regla de transitorias distintas permite guardarlo. La validación de apertura aplica a los métodos que resulten elegibles para cruce

#### Scenario: Método sin cruce

- **WHEN** un método que no es de moneda alterna ni tiene moneda de cobro tiene un diario afectado con la misma cuenta transitoria que su diario
- **THEN** se guarda: ese método no hace cruce

#### Scenario: Método guardado antes de la regla

- **WHEN** un método en moneda alterna quedó guardado con las dos transitorias iguales antes de esta regla y no se edita
- **THEN** se sigue usando, y el cruce de su venta en efectivo se crea sin efecto contable
- **AND** si se le cambia un diario, la moneda alterna o la moneda de cobro, se rechaza hasta separar las transitorias

### Requirement: Diario del método en la moneda de sus cajas al guardar el método

Un método de pago (`pos.payment.method`) NO DEBE (MUST NOT) guardarse con un diario cuya moneda es distinta de la moneda de alguna de sus cajas (`config_ids`). Un diario sin moneda DEBE (MUST) aceptarse, porque trabaja en la moneda de la compañía. Es la regla del core (`pos.config._check_currencies`), que hasta ahora solo se revisaba al guardar la caja o al abrir la sesión. Un método sin caja DEBE (MUST) guardarse con un diario en cualquier moneda.

#### Scenario: Diario en otra moneda que la caja

- **WHEN** a un método de una caja en Bs se le pone un diario en USD
- **THEN** se rechaza al guardar el método, con un error que nombra el diario, el método, la caja y las dos monedas
- **AND** ya no hace falta abrir la caja para ver el error

#### Scenario: Caja agregada desde el método

- **WHEN** desde el formulario del método se le agrega una caja en Bs a un método con diario en USD
- **THEN** se rechaza con el mismo error

#### Scenario: Diario en la moneda de la caja

- **WHEN** el diario del método está en la moneda de cada una de sus cajas, también un método con moneda de cobro en EUR con su diario transitorio en USD en una caja en USD (`binaural_pos_multicurrency`)
- **THEN** se guarda

#### Scenario: Diario sin moneda

- **WHEN** el diario del método no tiene moneda
- **THEN** se guarda en cualquier caja: en una caja en la moneda de la compañía es el cobro en esa moneda, y en una caja en otra moneda (`binaural_pos_multicurrency`) también

#### Scenario: Método sin caja

- **WHEN** se guarda un método sin caja con un diario en cualquier moneda, también uno en moneda alterna o con moneda de cobro
- **THEN** se guarda, y se valida cuando se le agregue una caja, desde el método o desde la caja

### Requirement: Creación concurrente de sesiones

`create` de `pos.session` DEBE (MUST), para las cajas de los vals que no sean `rescue`, modificar la fila de la caja (UPDATE no-op) antes de crear la sesión, de modo que dos creaciones concurrentes se serialicen. Aplica a todos los caminos (`open_ui`, el asistente de `pos_self_order`, otros). NO DEBE (MUST NOT) usar un bloqueo sin escritura (`FOR UPDATE`).

#### Scenario: Caja sin sesión

- **WHEN** un cajero abre una caja sin sesión actual
- **THEN** se crea exactamente una sesión abierta

#### Scenario: Caja con sesión

- **WHEN** se abre otra vez una caja que ya tiene sesión abierta
- **THEN** no se crea otra sesión y se entra a la existente

#### Scenario: Apertura simultánea

- **WHEN** dos cajeros abren la misma caja a la vez desde la interfaz
- **THEN** la segunda transacción se reintenta sola, ve la sesión de la primera y no queda un duplicado; la interfaz no muestra ningún error
- **AND** vale para el botón «Abrir caja registradora», que no pasa por la ruta `/pos/ui` del núcleo (esa ya bloquea con `FOR UPDATE NOWAIT`)

#### Scenario: Creación concurrente fuera de una petición con reintento

- **WHEN** dos creaciones concurrentes de sesión para la misma caja vienen de un cron o del shell
- **THEN** la segunda falla por serialización en vez de crear un duplicado (sin reintento automático, el error sí se ve)

### Requirement: Opción por caja para exigir el vuelto en cero

El modelo `pos.config` DEBE (MUST) disponer del campo booleano `require_zero_change`, desactivado por defecto, editable desde los Ajustes del Punto de Venta (sección Pagos) mediante el campo relacionado `res.config.settings.pos_require_zero_change`.

#### Scenario: Caja nueva

- **WHEN** se crea una caja del Punto de Venta
- **THEN** `require_zero_change` queda desactivado

#### Scenario: Activar la opción desde Ajustes

- **WHEN** un usuario marca «Exigir vuelto en cero para validar» en los Ajustes del Punto de Venta y guarda
- **THEN** la caja seleccionada queda con `require_zero_change = True`

### Requirement: La exigencia de vuelto en cero llega al frontend

El campo `require_zero_change` DEBE (MUST) cargarse en el frontend del Punto de Venta. Si el core devuelve la lista vacía en `pos.config._load_pos_data_fields` (todos los campos), se respeta; si otro módulo devuelve una lista explícita, se agrega `require_zero_change` una sola vez.

#### Scenario: Otro módulo define una lista explícita de campos

- **WHEN** un módulo instalado devuelve una lista explícita de campos de `pos.config`
- **THEN** la lista incluye `require_zero_change` sin duplicarlo

### Requirement: Validar solo con el pedido cuadrado

Con `require_zero_change` activo, el botón **Validar** de la pantalla de pago DEBE (MUST) permanecer deshabilitado mientras el vuelto del pedido sea distinto de cero según el redondeo de la moneda, además de las condiciones que ya exige el core (pedido pagado). Con la opción desactivada, el comportamiento es el del core.

#### Scenario: Opción desactivada (valor por defecto)

- **WHEN** la opción está desactivada y el cajero cobra 20,00 por un pedido de 10,00
- **THEN** **Validar** está habilitado y el pedido se puede validar con vuelto, como en el core

#### Scenario: Opción activa con vuelto distinto de cero

- **WHEN** la opción está activa y el cajero cobra 20,00 por un pedido de 10,00
- **THEN** **Validar** queda deshabilitado mientras haya 10,00 de vuelto pendiente

#### Scenario: Opción activa y monto exacto cobrado

- **WHEN** la opción está activa y el cajero cobra exactamente 10,00 por un pedido de 10,00
- **THEN** **Validar** está habilitado

#### Scenario: Opción activa y vuelto registrado

- **WHEN** la opción está activa, el cajero cobra 20,00 por un pedido de 10,00 y registra el vuelto con una línea de pago de -10,00
- **THEN** el vuelto queda en cero y **Validar** se habilita

#### Scenario: Opción activa con saldo restante

- **WHEN** la opción está activa y el pedido todavía tiene saldo restante
- **THEN** **Validar** sigue deshabilitado, como en el core

#### Scenario: Reembolso con vuelto pendiente

- **WHEN** la opción está activa y en un reembolso se devuelve más de lo que corresponde, dejando vuelto pendiente
- **THEN** **Validar** queda deshabilitado igual que en una venta, hasta que el vuelto quede en cero

### Requirement: Bloqueo de la validación por teclado con vuelto pendiente

Con `require_zero_change` activo y vuelto pendiente, cualquier intento de validar el pedido que no pase por el botón (teclado, acceso directo o una llamada a `validateOrder` desde otro módulo) DEBE (MUST) cortarse en `OrderPaymentValidation.askBeforeValidation`, antes de modificar el pedido, mostrando un aviso al cajero.

#### Scenario: Validación por teclado con vuelto pendiente

- **WHEN** la opción está activa, hay vuelto pendiente y el cajero intenta validar con el teclado o un acceso directo
- **THEN** se muestra el aviso «Vuelto pendiente» indicando que debe cobrar el monto exacto o registrar cómo se dará el vuelto, y el pedido no se valida

#### Scenario: Validación por teclado sin vuelto pendiente

- **WHEN** la opción está activa, el vuelto es cero y el cajero valida con el teclado
- **THEN** no se muestra el aviso y la validación continúa con el flujo del core

### Requirement: Absorción del módulo binaural_pos_orden_cuadrada

Al actualizar a `19.0.1.32.8`, `l10n_ve_pos` DEBE (MUST) quedarse con lo que era de `binaural_pos_orden_cuadrada`, que deja de existir en `integra-addons`, y quitar el registro de ese módulo, sin perder el valor de `require_zero_change` de cada caja.

#### Scenario: Base con el módulo anterior instalado y la opción activa

- **WHEN** se actualiza `l10n_ve_pos` en una base con `binaural_pos_orden_cuadrada` instalado y una caja con la opción activa
- **THEN** la caja conserva la opción activa, los Ajustes la muestran una sola vez y el módulo anterior ya no aparece instalado

#### Scenario: Base sin el módulo anterior

- **WHEN** se actualiza `l10n_ve_pos` en una base que nunca tuvo `binaural_pos_orden_cuadrada`
- **THEN** la opción queda disponible y desactivada en todas las cajas

### Requirement: Botones de suma rápida sobre el monto propuesto

En la pantalla de pago, los botones +10/+20/+50 DEBEN (MUST) sumar su valor al monto propuesto de la línea, en la
moneda en que se teclea (la de la caja, la divisa o la moneda de cobro), sin importar el tamaño del monto ni los
separadores del idioma. Para eso, el monto propuesto DEBE (MUST) cargarse en el teclado con el separador decimal del
idioma y sin separador de miles.

#### Scenario: Suma sobre un pago en Bs de más de mil

- **WHEN** el idioma es `es_VE`, la línea en Bs se propone en 11.249,43 y el cajero pulsa +50
- **THEN** la línea queda en 11.299,43

#### Scenario: Suma sobre un pago en divisa de más de mil

- **WHEN** el idioma es `es_VE`, la línea en divisa se propone en 1.234,56 y el cajero pulsa +10
- **THEN** la línea queda en 1.244,56 en divisa

#### Scenario: Teclear y borrar después de la propuesta

- **WHEN** la línea se propone en 11.249,43 y el cajero teclea una cifra, o pulsa borrar
- **THEN** la cifra reemplaza el monto propuesto, y borrar quita su última cifra (11.249,4)

### Requirement: El reembolso conserva la posición fiscal de la venta

Una orden de reembolso creada desde la pantalla de órdenes del PdV DEBE (MUST) quedar con la posición fiscal de la orden que reembolsa, o sin posición fiscal si esa orden no tenía, y su nota de crédito con la misma. NO DEBE (MUST NOT) tomar la posición fiscal por defecto de la caja ni la del cliente, ni al crearla ni si se vuelve a asignar el cliente antes de validarla. Elegir el cliente en una venta DEBE (MUST) seguir calculando su posición fiscal.

#### Scenario: Venta Fiscal en una caja con Operativo por defecto

- **WHEN** el cajero reembolsa una venta con posición Fiscal en una caja cuya posición por defecto es Operativo, y la orden destino está vacía y sin cliente
- **THEN** el reembolso y su nota de crédito quedan con posición Fiscal, sin que el cajero la cambie

#### Scenario: Venta Operativa

- **WHEN** el cajero reembolsa una venta con posición Operativo
- **THEN** el reembolso y su nota de crédito quedan con posición Operativo, aunque la caja tenga otra por defecto

#### Scenario: Cliente con posición fiscal propia

- **WHEN** el cliente de la venta tiene una posición fiscal distinta a la de la venta
- **THEN** el reembolso queda con la de la venta

#### Scenario: Venta sin posición fiscal

- **WHEN** el cajero reembolsa una venta sin posición fiscal en una caja que tiene una por defecto
- **THEN** el reembolso queda sin posición fiscal

#### Scenario: Cliente reasignado durante el pago del reembolso

- **WHEN** otro módulo vuelve a asignar el cliente de un reembolso abierto, como hace el «Cambio» de Sitef al guardar el teléfono
- **THEN** el reembolso conserva la posición fiscal de la venta y su total no cambia
