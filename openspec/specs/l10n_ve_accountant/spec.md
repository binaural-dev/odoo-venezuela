# l10n_ve_accountant

## Purpose

Núcleo contable de la localización venezolana: lleva la contabilidad espejo en la moneda alterna de la compañía (tasa, débito/crédito alterno por apunte, totales alternos en facturas y `tax_totals`), agrega las validaciones fiscales venezolanas (impuesto único por línea, límite de crédito, unicidad de nombres de asientos), la configuración de alícuotas de IVA por compañía, las unidades tributarias (`tax.unit`) y los reportes de detalle de facturas y pagos. Extiende `account.move`, `account.move.line`, `account.tax`, `account.payment`, `account.payment.register`, `account.journal`, `account.bank.statement.line`, `account.partial.reconcile`, `account.invoice.report`, `product.template`, `res.company`, `res.partner` y `res.currency`. Depende de `account`, `account_reports`, `sale`, `purchase`, `l10n_ve_base`, `l10n_ve_rate` (de donde consume `foreign_currency_id` de la compañía y los métodos `compute_rate`/`compute_inverse_rate` de `res.currency.rate`) y `l10n_ve_contact`. Es la base de `l10n_ve_invoice` y `l10n_ve_igtf`.

## Requirements

### Requirement: Moneda alterna por defecto en documentos contables

Los asientos (`account.move`), pagos (`account.payment`) y el wizard de registro de pagos (`account.payment.register`) DEBEN (MUST) inicializar su campo `foreign_currency_id` con la moneda alterna de la compañía activa (`foreign_currency_id` de `res.company`, definido en `l10n_ve_rate`).

#### Scenario: Creación de una factura

- **WHEN** se crea un documento contable en una compañía con moneda alterna configurada
- **THEN** el campo `foreign_currency_id` del documento queda con la moneda alterna de la compañía

### Requirement: Cálculo automático de la tasa según la fecha del documento

El sistema DEBE (MUST) calcular `foreign_rate` y `foreign_inverse_rate` de cada `account.move` invocando `res.currency.rate.compute_rate` sobre la moneda alterna del documento (`foreign_currency_id`) con la fecha de tasa del documento: `invoice_date` ("Rate Date") para todas las facturas, ventas y compras por igual, con `date` como respaldo si está vacía; los asientos (`entry`) usan siempre `date`, porque su `invoice_date` solo trae el "hoy" por defecto; si ninguna está definida usa la fecha actual del usuario (`context_today`). La regla es la misma para todos los tipos de documento: `_compute_rate_for_documents` recibe solo los documentos, sin distinguir ventas de compras. El recálculo (`_compute_rate`) DEBE (MUST) depender tanto de `invoice_date` como de `date`, porque `date` es el respaldo cuando `invoice_date` está vacía: editar únicamente `date` en un documento sin `invoice_date` DEBE (MUST) recalcular la tasa, mientras que en un documento con `invoice_date` (por ejemplo una compra) cambiar solo `date` NO DEBE (MUST NOT) moverla. `foreign_rate` y `foreign_inverse_rate` NO TIENEN (MUST NOT) un `default=` propio: se calculan siempre con la fecha del documento, incluso en la creación (`create`) de cualquier tipo, `in_invoice` incluido. Los documentos con `manually_set_rate` activo y con tasa ya fijada quedan excluidos del recálculo; uno marcado manual sin tasa se calcula. Ticket #16148. `compute_rate` busca la tasa únicamente en la fecha exacta del documento (sin usar la más cercana, anterior ni posterior): si esa fecha no tiene tasa cargada, la creación o contabilización del documento se bloquea con un `UserError` que indica la moneda y la fecha.

#### Scenario: Factura de venta

- **WHEN** se establece o cambia la fecha de factura de un documento de venta sin tasa manual
- **THEN** `foreign_rate` y `foreign_inverse_rate` se recalculan con la tasa vigente a esa fecha

#### Scenario: Factura de compra con la fecha de tasa editada

- **WHEN** se edita `invoice_date` (Rate Date) en un documento de compra (`in_invoice`) sin tasa manual, incluso restablecido a borrador desde el formulario
- **THEN** `foreign_rate` y `foreign_inverse_rate` se recalculan con la tasa vigente a esa fecha, igual que en una factura de venta, y al guardar el formulario queda esa tasa

#### Scenario: Factura de compra con solo la fecha contable editada

- **WHEN** se edita únicamente `date` (sin tocar `invoice_date`) en un documento de compra con `invoice_date` definida, sin tasa manual
- **THEN** `foreign_rate` y `foreign_inverse_rate` conservan la tasa de `invoice_date`

#### Scenario: Asiento sin fecha de tasa con solo la fecha contable editada

- **WHEN** se edita `date` en un asiento (`entry`), o en un documento sin `invoice_date`, sin tasa manual
- **THEN** `foreign_rate` y `foreign_inverse_rate` se recalculan con la tasa vigente a la nueva `date`

#### Scenario: Factura de proveedor o de cliente creada con fecha pasada

- **WHEN** se crea un documento `in_invoice` u `out_invoice` (por código o desde el formulario) con `invoice_date` pasada y sin tasa manual
- **THEN** el documento toma la tasa de esa fecha y no la de hoy

#### Scenario: Tasa fijada manualmente

- **WHEN** un documento tiene `manually_set_rate` en verdadero
- **THEN** el recálculo automático no modifica su tasa

#### Scenario: Tasa manual sin valor útil

- **WHEN** un documento tiene `manually_set_rate` en verdadero pero su `foreign_rate` es cero, o un residuo menor a la precisión `Tasa` (6 decimales)
- **THEN** se trata como "sin tasa" y se calcula por la Rate Date; la comparación contra la tasa vigente para avisar un cambio manual usa esa misma precisión

#### Scenario: Documento con fecha sin tasa cargada

- **WHEN** se crea o contabiliza un documento cuya fecha de tasa no tiene registro de tasa para la moneda alterna, aunque existan tasas de otras fechas
- **THEN** se lanza un `UserError` "There is no rate assigned for <moneda> on <fecha>" y, una vez cargada la tasa de esa fecha, el mismo documento se contabiliza con ella

#### Scenario: Cambio de la tasa después de contabilizar

- **WHEN** se modifica el registro de tasa de la fecha de un documento ya contabilizado y luego se recalcula y cancela el documento
- **THEN** el asiento sigue cuadrado (débito igual a crédito)

### Requirement: Restablecer a borrador conserva la tasa de confirmación

La tasa que muestra el documento (`move_currency_to_company_currency_rate`) DEBE (MUST) salir de la tasa guardada en él (`invoice_currency_rate`, o `foreign_rate` cuando el documento está en la moneda de la compañía) y solo usar la tasa vigente de la fecha cuando el documento no tiene ninguna guardada. Editar después el registro de tasa del día de un documento ya contabilizado NO DEBE (MUST NOT) cambiar la tasa mostrada, `foreign_rate`, `foreign_inverse_rate` ni `invoice_currency_rate`, y restablecer ese documento a borrador DEBE (MUST) conservarlas junto con los importes de todas sus líneas (ventas, impuestos y cuenta por cobrar), de modo que el histórico de la tasa no se pierde y el asiento no se descuadra.

`foreign_rate` y `foreign_inverse_rate` (`_compute_rate`, que depende de `invoice_date` y `date`) e `invoice_currency_rate` (campo del core, que depende de `invoice_date`, `taxable_supply_date`, `currency_id` y `company_id`) son campos calculados guardados, y Odoo los recalcula cada vez que se **escribe** una de sus dependencias, aunque el valor escrito sea el que ya tenía. Para que un documento que ya se confirmó (`posted_before`) conserve sus tasas, el sistema DEBE (MUST):

1. Comparar en `_apply_product_real_portion` (al sincronizar el borrador) contra `invoice_currency_rate`, no contra la tasa vigente de la fecha.
2. Descartar, mediante `_drop_unchanged_rate_dates` invocado al inicio de `write` de `account.move`, las escrituras de `invoice_date`, `invoice_date_display` y `date` cuyo valor es igual al actual, siempre que **todos** los documentos escritos tengan `posted_before` y ninguno esté `posted` (en un lote mixto no se descarta nada; sobre un documento `posted` el core sigue lanzando su error de campos de solo lectura). Así una escritura que no cambia la fecha (RPC, importación u otro módulo) no recalcula las tres tasas.

Límites de esa protección, tal como los implementa el código:

- Solo cubre esas tres fechas: escribir el mismo `currency_id`, `company_id` o `taxable_supply_date` sigue recalculando `invoice_currency_rate`.
- Una fecha que sí cambia nunca se descarta y las tasas la siguen; un borrador que nunca se confirmó (`posted_before` falso) sigue recalculando como siempre.
- No distingue `manually_set_rate`: aplica también a esos documentos. Un documento `posted` queda fuera de la protección, así que escribirle la misma fecha sigue lanzando el error de campos de solo lectura del core.
- El cliente web solo envía los campos que el usuario cambió y la vista del formulario de la factura no incluye `foreign_rate`, por lo que guardar el formulario no escribe la tasa alterna; la protección del punto 2 es para los demás llamadores.

#### Scenario: Restablecer a borrador tras editar la tasa del día

- **GIVEN** una factura en USD confirmada con la tasa 884,75 y luego la tasa de ese mismo día editada a 900
- **WHEN** se restablece la factura a borrador
- **THEN** el cambio de estado se permite, el asiento queda balanceado y todas sus líneas conservan los importes calculados con 884,75

#### Scenario: Restablecer a borrador con un pago conciliado o una nota de crédito

- **GIVEN** una factura confirmada con la tasa 884,75, con un pago conciliado (o una nota de crédito aplicada) y la tasa de ese día editada después a 900
- **WHEN** se restablece la factura a borrador
- **THEN** el cambio de estado se permite y las tasas y los balances de todas sus líneas siguen siendo los de la confirmación

#### Scenario: Factura de proveedor con pago normal conciliado

- **GIVEN** una factura de proveedor confirmada, sin retenciones, con un pago normal conciliado y la tasa de ese día editada después
- **WHEN** se restablece a borrador
- **THEN** el cambio de estado se permite y las tasas y los balances siguen siendo los de la confirmación (el bloqueo por pago real de `l10n_ve_payment_extension` solo aplica a facturas con retenciones)

#### Scenario: Volver a confirmar tras restablecer a borrador

- **GIVEN** la factura del escenario anterior, ya en borrador
- **WHEN** se confirma de nuevo
- **THEN** `foreign_rate`, `foreign_inverse_rate`, `invoice_currency_rate` y los balances siguen siendo los de la primera confirmación

#### Scenario: Guardar el formulario del borrador

- **GIVEN** una factura restablecida a borrador tras editar la tasa de su día
- **WHEN** en el formulario se cambia la fecha del documento y se devuelve a la original antes de guardar
- **THEN** `foreign_rate` y `foreign_inverse_rate` siguen siendo los de la confirmación y la fecha de tasa queda en la original

#### Scenario: Escritura de la misma fecha en un borrador ya confirmado antes

- **GIVEN** una factura restablecida a borrador tras editar la tasa de su día
- **WHEN** se escribe `invoice_date` y `date` con los valores que ya tienen
- **THEN** las escrituras se descartan y las tres tasas no cambian

#### Scenario: Cambio real de fecha

- **GIVEN** una factura restablecida a borrador, y una tasa registrada para el día anterior
- **WHEN** se escribe `invoice_date` con el día anterior
- **THEN** `foreign_rate` y la tasa mostrada pasan a la tasa de ese día

#### Scenario: Borrador que nunca se confirmó

- **GIVEN** una factura en borrador con `posted_before` falso y la tasa de su día editada
- **WHEN** se escribe `invoice_date` con el mismo valor
- **THEN** `foreign_rate` se recalcula con la tasa vigente

#### Scenario: Tasa mostrada de un documento contabilizado

- **WHEN** se abre una factura contabilizada cuya tasa del día se editó después de confirmarla
- **THEN** el formulario muestra la tasa con la que se confirmó y no la tasa vigente

#### Scenario: Factura en la moneda de la compañía

- **WHEN** se restablece a borrador una factura en la moneda de la compañía tras editar la tasa de su día
- **THEN** sus columnas de la moneda alterna (`foreign_debit`, `foreign_credit`, `foreign_balance`) y su `foreign_rate` no cambian

### Requirement: Prohibición de tasas negativas o cero

El sistema DEBE (MUST) rechazar en el formulario del asiento una `foreign_rate` negativa y una `foreign_inverse_rate` negativa o igual a cero (onchanges `_onchange_foreign_rate` y `_onchange_foreign_inverse_rate` de `account.move`), y al editar `foreign_rate` recalcular `foreign_inverse_rate` mediante `compute_inverse_rate` de `l10n_ve_rate`.

#### Scenario: Tasa negativa

- **WHEN** un usuario introduce una tasa negativa en el asiento
- **THEN** se lanza un error de validación indicando que la tasa no puede ser negativa

#### Scenario: Tasa inversa cero

- **WHEN** un usuario introduce una tasa inversa igual a cero
- **THEN** se lanza un error de validación indicando que la tasa no puede ser cero

### Requirement: Las notas de crédito heredan la tasa del documento reversado

Al crear un `account.move` de tipo `out_refund` o `in_refund` con `reversed_entry_id`, el sistema DEBE (MUST) copiar `foreign_rate` y `foreign_inverse_rate` del documento reversado en lugar de usar la tasa de la fecha de la nota. Las notas de débito, que se crean como `in_invoice`/`out_invoice` con `debit_origin_id`, no heredan la tasa por esta vía.

#### Scenario: Nota de crédito de una factura

- **WHEN** se crea una nota de crédito a partir de una factura con tasa registrada
- **THEN** la nota de crédito queda con la misma `foreign_rate` y `foreign_inverse_rate` que la factura origen

#### Scenario: Nota de débito

- **WHEN** se crea una nota de débito con `debit_origin_id`
- **THEN** su tasa no se copia del documento de origen

### Requirement: Fechas de la Nota de Crédito respecto a su documento origen

Al crear una Nota de Crédito con `account.move.reversal` (`_prepare_default_reversal`) sobre un documento facturable (`is_invoice(include_receipts=True)`), de cliente o de proveedor, el sistema DEBE (MUST):

- Tomar `invoice_date` (fecha de tasa) siempre del documento origen, nunca del wizard.
- Tomar `invoice_date_display` y `date` de la fecha del wizard, que por defecto es hoy (`fields.Date.context_today`) y es editable.
- Excepción en compras: si la compañía activa «En compras, la fecha de factura sigue a la fecha de tasa» (`l10n_ve_purchase_date_follows_rate`) y el origen es un documento de compra con `invoice_date` igual a `invoice_date_display`, la nota toma como `invoice_date_display` la fecha de tasa del origen (`account.move._l10n_ve_manual_note_document_date`); `date` sigue siendo la del wizard. Las notas que otros módulos crean por código con el contexto `l10n_ve_note_keeps_document_date` (IGTF) conservan la fecha del wizard.
- Validar con `account.move._l10n_ve_check_note_date` que esa fecha no sea anterior a `invoice_date_display` del origen (con `date` como resguardo) ni posterior a hoy; `reverse_moves` lanza `ValidationError` en caso contrario.
- Emitirse contra UNA sola factura: `default_get` y `reverse_moves` lanzan `UserError` cuando reciben más de un documento facturable.

Ticket #15594.

#### Scenario: Nota de Crédito con fecha entre el origen y hoy

- **WHEN** se revierte una factura con una fecha de wizard entre la de la factura y hoy
- **THEN** la nota queda con `invoice_date_display` y `date` iguales a esa fecha e `invoice_date` igual al de la factura

#### Scenario: Fecha por defecto del wizard

- **WHEN** se abre el wizard de reversión
- **THEN** `date` es hoy según la zona horaria del usuario

#### Scenario: Fecha anterior al origen o futura

- **WHEN** la fecha del wizard es anterior a la del origen o posterior a hoy
- **THEN** `reverse_moves` lanza `ValidationError`

#### Scenario: Wizard sobre varias facturas

- **WHEN** se abre o ejecuta el wizard de reversión con más de una factura seleccionada
- **THEN** se lanza `UserError`

#### Scenario: Nota manual de compra con la fecha de factura que sigue a la tasa

- **GIVEN** la compañía con `l10n_ve_purchase_date_follows_rate` activo y una factura de proveedor con fecha de tasa y fecha de factura iguales
- **WHEN** se crea la nota desde la factura con una fecha de wizard posterior
- **THEN** la nota queda con `invoice_date` e `invoice_date_display` iguales a la fecha de tasa de la factura y `date` igual a la del wizard

#### Scenario: Nota de compra que conserva la fecha del wizard

- **WHEN** la factura de proveedor tiene la fecha de tasa distinta de la de factura, el ajuste está apagado o la nota la crea IGTF con `l10n_ve_note_keeps_document_date`
- **THEN** `invoice_date_display` de la nota es la fecha del wizard, como antes

### Requirement: En compras, la fecha de factura sigue a la fecha de tasa

El ajuste de compañía «En compras, la fecha de factura sigue a la fecha de tasa» (`res.company.l10n_ve_purchase_date_follows_rate`, en Ajustes) DEBE (MUST) estar apagado por defecto. Con el ajuste activo, en documentos de compra (`is_purchase_document(include_receipts=True)`: factura, nota de crédito y recibo de proveedor):

- Al cambiar `invoice_date` (fecha de tasa) en el formulario, el onchange `_onchange_invoice_date_purchase_follows_rate` DEBE (MUST) copiarla a `invoice_date_display` (fecha de factura).
- `invoice_date_display` DEBE (MUST) quedar de solo lectura en el formulario (guardada con `force_save`), salvo para el grupo «Editar la fecha de factura y la fecha de tasa en compras» (`l10n_ve_accountant.group_edit_purchase_dates`), que puede editar las dos fechas por separado.
- La regla NO DEBE (MUST NOT) aplicarse a lo que se crea por código (otros módulos, integraciones): no hay validación al publicar ni cambios en `create`/`write`.
- Las notas creadas a mano desde una factura de compra siguen el requisito de fechas de la Nota de Crédito (y el de la Nota de Débito en `l10n_ve_invoice`).
- Ventas no cambian. Cada compañía (sucursal nativa o independiente) usa su propio ajuste.

Tarea #89203.

#### Scenario: La fecha de factura toma la fecha de tasa

- **GIVEN** el ajuste activo
- **WHEN** en una factura de proveedor se cambia la fecha de tasa
- **THEN** la fecha de factura toma la misma fecha y la tasa es la de esa fecha

#### Scenario: Usuario sin el grupo

- **WHEN** un usuario sin el grupo intenta editar la fecha de factura de una factura de proveedor en borrador
- **THEN** el campo es de solo lectura

#### Scenario: Usuario del grupo

- **WHEN** un usuario del grupo cambia la fecha de tasa y luego la fecha de factura
- **THEN** la factura guarda las dos fechas distintas

#### Scenario: Documento creado por código

- **WHEN** se crea por código una factura de proveedor con fecha de tasa y fecha de factura distintas
- **THEN** conserva las dos fechas

### Requirement: Fecha de tasa de la nota bloqueada en el formulario

En el formulario de `account.move`, `invoice_date` (fecha de tasa) DEBE (MUST) ser de solo lectura cuando `reversed_entry_id` o `debit_origin_id` están definidos, además de la regla previa de solo lectura fuera de borrador. `invoice_date_display` permanece editable en borrador.

#### Scenario: Edición de las fechas de una nota

- **WHEN** un usuario abre en borrador una nota con `reversed_entry_id` o `debit_origin_id`
- **THEN** la fecha de tasa no es editable y la fecha del documento sí

### Requirement: Trazabilidad del cambio manual de tasa

Cuando un documento con `manually_set_rate` activo se crea o modifica con una `foreign_rate` distinta de la tasa vigente (o de la última tasa registrada en `last_foreign_rate`), el sistema DEBE (MUST) publicar un mensaje en el chatter indicando la tasa anterior y la nueva.

#### Scenario: Edición de la tasa manual

- **WHEN** se escribe una nueva `foreign_rate` en un asiento con tasa manual
- **THEN** se registra en el chatter un mensaje "The rate has been updated from X to Y"

### Requirement: Precio y subtotal en moneda alterna por línea

Cada línea de asiento (`account.move.line`) DEBE (MUST) calcular `foreign_price` según la moneda del documento: si es la moneda alterna, el propio `price_unit`; en cualquier otra, la conversión de `price_unit` a la moneda alterna a la fecha de la factura (`res.currency._l10n_ve_foreign_price`). `foreign_price` DEBE (MUST) guardarse sin redondear, igual que `price_unit` en Odoo 19: la precisión «Foreign Product Price» solo fija los decimales que se muestran (`min_display_digits`). A partir de `foreign_price` DEBE (MUST) calcular `foreign_subtotal` y `foreign_price_total` aplicando descuento, cantidad e impuestos (`account.tax._l10n_ve_foreign_amounts`, `compute_all` en la moneda alterna).

#### Scenario: Línea en moneda de la compañía

- **WHEN** una línea de factura está en la moneda de la compañía con tasa inversa registrada
- **THEN** `foreign_price` es el precio unitario multiplicado por `foreign_inverse_rate` y `foreign_subtotal` refleja cantidad y descuento

#### Scenario: Línea en moneda alterna

- **WHEN** la moneda del documento es la moneda alterna de la compañía
- **THEN** `foreign_price` es igual a `price_unit` sin conversión

#### Scenario: La precisión «Foreign Product Price» no cambia los montos

- **GIVEN** «Foreign Product Price» en 2 y una factura en Bs de 1.000 unidades a 9.520,00 Bs con tasa 849,564
- **WHEN** se calcula la línea
- **THEN** `foreign_price` guarda 11,205747889… (se muestra 11,21) y `foreign_subtotal` es 11.205,75, el mismo valor que con cualquier otra precisión (`test_29`)

#### Scenario: Duplicar una factura con el precio alterno redondeado

- **GIVEN** una factura en Bs anterior al ticket 16962, con `foreign_price` 11,21
- **WHEN** se duplica
- **THEN** la copia recalcula `foreign_price`, mientras que su nota de crédito o de débito conserva 11,21

### Requirement: Débito y crédito alterno por apunte contable

Cada apunte DEBE (MUST) calcular `foreign_debit`/`foreign_credit` (y su `foreign_balance` derivado) según la jerarquía de `_get_foreign_value`, evaluada en este orden: (1) líneas `payment_term`/`tax` usan `foreign_balance`, salvo que la línea esté en la moneda alterna con `amount_currency` distinto de cero, que usan `amount_currency` (`_is_in_foreign_currency`), para que una factura en la moneda alterna tenga como montos alternos exactamente los suyos; (2) líneas `line_section`/`line_note` valen 0; (3) el ajuste manual `foreign_debit_adjustment` y (4) el ajuste manual `foreign_credit_adjustment`; (5) líneas cuya moneda es la alterna **y** con `amount_currency` distinto de cero usan `amount_currency`; (6) asientos que no son facturas usan `_get_non_invoice_foreign_value`; (7) líneas `product`/`cogs` usan `foreign_subtotal` con el signo contable del documento; cualquier otro caso devuelve `None` y el apunte no se modifica. Los apuntes del diario de diferencia cambiaria de la compañía y los marcados con `not_foreign_recalculate` quedan excluidos del recálculo.

En asientos que no son facturas, `_get_non_invoice_foreign_value` DEBE (MUST) devolver, en este orden: el negativo de la suma de `amount_currency` de las líneas en moneda alterna cuando esa suma no es cero y existe exactamente una línea en moneda de la compañía; la conversión del balance a la moneda alterna a la fecha del apunte cuando la moneda de la línea no es la alterna; y en el resto de casos el balance multiplicado por `foreign_inverse_rate`.

#### Scenario: Ajuste manual

- **WHEN** un usuario establece `foreign_debit_adjustment` en una línea que no es de impuesto ni de término de pago
- **THEN** `foreign_debit` toma el valor absoluto del ajuste y no se recalcula por tasa

#### Scenario: Ajuste manual en una línea de término de pago

- **WHEN** la línea con ajuste manual tiene `display_type` `payment_term` o `tax`
- **THEN** el importe alterno se toma de `foreign_balance` y el ajuste manual no se aplica

#### Scenario: Asiento manual sin factura

- **WHEN** se crea un asiento de diario en moneda de la compañía sin líneas en moneda alterna
- **THEN** el débito/crédito alterno de cada línea es el balance multiplicado por `foreign_inverse_rate`

#### Scenario: Asiento espejo de una línea en moneda alterna

- **WHEN** un asiento no factura tiene líneas en moneda alterna y exactamente una línea en moneda de la compañía
- **THEN** esa línea recibe como importe alterno el negativo de la suma de `amount_currency` de las líneas en moneda alterna

#### Scenario: Línea excluida del recálculo

- **WHEN** una línea tiene `not_foreign_recalculate` activo
- **THEN** sus importes alternos no se modifican al recalcular el asiento

### Requirement: Distribución del contravalor alterno en líneas de término de pago

Al sincronizar las líneas dinámicas de una factura **en borrador** (`_distribute_foreign_pt_residual` solo actúa sobre `state = draft` que además sea factura y tenga moneda alterna configurada), el sistema DEBE (MUST) distribuir el total alterno entre las líneas `payment_term` proporcionalmente a su balance nativo (asignando el remanente de redondeo a la última línea), forzando que la suma de `foreign_debit` iguale a la de `foreign_credit` del asiento y marcando cada línea reescrita con `not_foreign_recalculate` para que no vuelva a recalcularse por tasa. El total a repartir se toma del **neto** de las líneas que no son `payment_term` ni `cogs` (suma de `foreign_debit` menos suma de `foreign_credit`, y viceversa para el otro lado), volviendo al bruto de cada lado cuando ese neto resulta negativo. Para documentos en una tercera moneda (ni la de la compañía ni la alterna) el total se obtiene convirtiendo `amount_total` a la moneda alterna a la fecha de factura, y una línea no-PT absorbe la diferencia de redondeo.

#### Scenario: Factura con dos cuotas

- **WHEN** una factura en borrador tiene dos líneas de término de pago
- **THEN** cada una recibe una porción del total alterno proporcional a su balance, la suma de ambas iguala el total alterno de las demás líneas y ambas quedan con `not_foreign_recalculate` activo

#### Scenario: Factura con líneas COGS

- **WHEN** el asiento incluye pares autobalanceados de líneas `cogs`
- **THEN** esas líneas se excluyen del total a repartir y no descuadran el importe alterno de las cuotas

#### Scenario: Factura ya publicada

- **WHEN** el asiento no está en borrador
- **THEN** la distribución no se ejecuta

#### Scenario: Factura en tercera moneda

- **WHEN** la factura está en una moneda distinta a la de la compañía y a la alterna
- **THEN** el total alterno distribuido es la conversión de `amount_total` a la moneda alterna a la fecha de factura

### Requirement: Contravalor alterno en los términos de pago calculados

`_compute_needed_terms` de `account.move` DEBE (MUST) agregar a cada entrada de `needed_terms` la clave `foreign_balance`, convirtiendo el `balance` de la entrada desde la moneda de la compañía a `foreign_currency_id` a la fecha de tasa de la factura (`_get_invoice_currency_rate_date`, o la fecha de hoy si no hay). El cálculo se omite cuando `needed_terms` no es un diccionario, cuando el documento no es factura o no tiene líneas, o cuando el documento no tiene moneda alterna.

#### Scenario: Factura con término de pago

- **WHEN** se recalculan los términos de pago de una factura con moneda alterna configurada
- **THEN** cada entrada de `needed_terms` incluye `foreign_balance` con el balance convertido a la moneda alterna a la fecha de tasa del documento

#### Scenario: Documento sin moneda alterna

- **WHEN** el documento no tiene `foreign_currency_id`
- **THEN** las entradas de `needed_terms` no reciben `foreign_balance`

### Requirement: Corrección de redondeo multi-moneda (porción real)

Para facturas en moneda distinta a la de la compañía, el sistema DEBE (MUST) corregir las diferencias de redondeo introducidas por el redondeo línea a línea, en dos pasos independientes que corren en etapas distintas del ciclo de sincronización:

1. Durante `_sync_invoice` (`account.move.line._apply_product_real_portion`), sobre las líneas de producto en moneda foránea: compara la suma de sus balances con la conversión de la suma de `amount_currency` a la tasa guardada del documento (`invoice_currency_rate`; solo si el documento no la tiene cae a `currency_id._convert` a la fecha de factura, nunca a la tasa vigente de esa fecha si esta se editó después de contabilizar), y si difieren reparte esa diferencia entre las líneas de producto proporcionalmente a su balance (`_adjust_product_distribution`).
2. Durante `_sync_tax_lines` (bloque "Fix multi-currency rounding" de `account.move`), tras calcular `tax_results` con el motor estándar de impuestos: el balance de cada línea de impuesto cuyo repartition line pertenece a un impuesto `amount_type = 'percent'` se recalcula NATIVAMENTE en VEF, sumando el `balance` fresco (ya calculado en este mismo ciclo, NO el campo `record.balance` desactualizado) de las líneas de producto que usan ese impuesto y aplicando `% del impuesto x factor_percent de la línea de reparto`; `amount_currency` se deriva multiplicando ese balance por `move.invoice_currency_rate` y redondeando con `move.currency_id` (la moneda del documento, NO la de la compañía -- VEF es el monto "maestro" para `balance`, pero `amount_currency` debe respetar la precisión de la moneda en la que está la factura). El match de las líneas de producto que usan el impuesto considera tanto el impuesto directo (`tax in record.tax_ids`) como su `group_tax_id`: `record.tax_ids` trae el impuesto tal como lo eligió el usuario, que para un `percent` hijo de un `amount_type = 'group'` es el grupo, no el hijo -- sin este segundo criterio la base salía en 0 para esos hijos, sin romper el cuadre del asiento (ver "Requirement" de este mismo bloque, punto 3, que ancla la contrapartida al resto). Para impuestos `fixed`/`division`/`group`, y para las líneas base, se mantiene `amount_currency / rate` como antes. Esto evita que el % del impuesto visible en el asiento diverja de la base real de las líneas de producto (ver `l10n_ve_accountant/tests/test_multi_currency_rounding.py`, tests 15-22, 26 y 27).
3. Durante `_sync_dynamic_lines`, ya con el recompute del core aplicado (`account.move._distribute_invoice_real_portion`): recorre las líneas de impuesto y, para las de un impuesto `fixed`/`division`/`group`, fija `balance = amount_currency / rate` redondeado (ruta real de cálculo para esos tipos). Para impuestos `amount_type = 'percent'` este paso hace `continue` explícito y NO toca el balance -- **no son idempotentes** entre sí: `amount_currency / rate` divide por una tasa pequeña (VEF hacia la moneda del documento), lo que amplifica el redondeo de 2 decimales de `amount_currency` a un error de varios bolívares en VEF (confirmado empíricamente con precios a 6 decimales y cantidades no enteras, `l10n_ve_accountant/tests/test_multi_currency_rounding.py::test_24_distribute_invoice_real_portion_would_diverge_without_the_skip`); si este paso recalculara el balance de esas líneas, revertiría el cálculo VEF-nativo del paso 2. Luego ancla la contrapartida (las líneas de término de pago si existen; si no, el resto de líneas sin `tax_repartition_line_id`) a `-actual_non_pt`, donde `actual_non_pt` es la suma REAL de los balances de todas las líneas que no son de término de pago, COGS, ni sección/subsección/nota (`line_section`/`line_subsection`/`line_note`, excluidas para no violar el `CHECK` de líneas no contables) tal como quedaron después del recompute — NO una conversión directa del total del documento. El ajuste se acumula en `real_portion_amount` e incrementa `real_portion_count`.

Este tercer paso NO recalcula ni fuerza un total "esperado" a partir de `amount_total`: toma como base fiscal la suma real de los balances de producto e impuesto ya corregidos por los pasos anteriores, para que la contrapartida siga siendo consistente aunque el core recompute las líneas de producto en un sync posterior (p. ej. al cambiar la fecha del documento).

`_distribute_final_real_portion` cachea por move (`self.env.cr.cache[('_real_portion_distributed', move.id)]`) para no repetir el paso 3 dentro de la misma transacción. `_sync_tax_lines` borra y recrea la línea de impuesto (en vez de actualizarla in-place) cuando el `_prepare_tax_lines` del core no matchea la línea existente contra la nueva por su clave de agrupación -- típicamente al pasar a borrador un asiento posteado. Ese `unlink()` de `account.move.line` (core) envuelve su propio `_check_balanced()`/`_sync_dynamic_lines()` inmediato alrededor de sí mismo, y otros mecanismos internos del core (p. ej. el reset de banderas "dirty" de `_sync_dynamic_line`) también pueden reentrar `_sync_dynamic_lines` para el mismo move mientras el `write()` original sigue en curso. Si cualquiera de esas reentradas corre DESPUÉS de que la línea vieja se borró pero ANTES de que la nueva se cree, `_distribute_invoice_real_portion` ancla la contrapartida sin el impuesto -- y al marcar la caché como "ya hecho", bloquea que la llamada correcta y tardía (la de la escritura original, ya con la línea nueva creada) corrija el daño. Por eso, al final de `_sync_tax_lines`, se limpia esa marca de caché para los moves cuyas líneas de impuesto se tocaron (crearon o borraron) en este ciclo -- justo cuando se sabe con certeza que quedaron completas -- para que cualquier reentrada prematura deje de bloquear la corrección posterior. `_distribute_invoice_real_portion` es segura de invocar de más: es idempotente (no escribe nada si `remaining`/`actual_non_pt` ya da cero).

#### Scenario: Factura multi-línea en divisa

- **WHEN** la suma de balances redondeados de las líneas de producto difiere de la conversión redondeada del total de esas líneas en la unidad de redondeo
- **THEN** la diferencia se reparte entre las líneas de producto (`_apply_product_real_portion`) y, al sincronizar las líneas dinámicas, la contrapartida se ancla a la suma real de las líneas no-PT resultante

#### Scenario: Restablecer a borrador tras editar la tasa del día no recalcula las líneas de producto

- **GIVEN** una factura en divisa confirmada con una tasa y luego la tasa de su fecha editada
- **WHEN** se restablece a borrador y `_apply_product_real_portion` compara los balances con la conversión esperada
- **THEN** la conversión esperada usa `invoice_currency_rate`, la diferencia es solo de redondeo y no se reescribe ninguna línea de producto ni la contrapartida

#### Scenario: Cambio de fecha a una fecha con la misma tasa vigente no descuadra el asiento (ticket 15089)

- **GIVEN** una factura en divisa ya distribuida, con su contrapartida anclada a `actual_non_pt`
- **WHEN** se cambia la fecha del documento a otra fecha cuya tasa de cambio vigente es idéntica, y el core recompute las líneas de producto a sus valores originales
- **THEN** `_distribute_invoice_real_portion` vuelve a calcular `actual_non_pt` a partir de los balances ya recomputados, y reancla la contrapartida a `-actual_non_pt`, dejando el asiento balanceado sin depender de un ajuste previo que el recompute pudo haber descartado

#### Scenario: Cancelar una factura posteada en divisa con IVA no descuadra el asiento pese a resyncs anidados prematuros

- **GIVEN** una factura posted en moneda distinta a la de la compañía con una línea de IVA cuyo `_prepare_tax_lines` decide borrarla y recrearla (no actualizarla in-place) al pasar a borrador
- **WHEN** se ejecuta `button_draft()`/`button_cancel()` y el `unlink()` de la línea de IVA vieja dispara una reentrada prematura de `_sync_dynamic_lines` para ese move, con la línea vieja ya borrada pero la nueva todavía sin crear
- **THEN** esa reentrada prematura no deja bloqueada la caché `_real_portion_distributed`: `_sync_tax_lines` la limpia al terminar de crear la línea nueva, así que la siguiente invocación de `_distribute_invoice_real_portion` recalcula sobre las líneas ya completas y el asiento queda balanceado

### Requirement: El reparto de la porción real corre con el asiento completo

El reparto de la porción real (`_distribute_final_real_portion` y `_apply_product_real_portion`) NO DEBE (MUST NOT) correr sobre una factura mientras su propio `_sync_dynamic_lines` está en curso. La factura queda marcada en `_dynamic_lines_in_progress` desde el inicio de ese sync. Un sync anidado, abierto por un `write` sobre la misma factura en medio del sync (por ejemplo, el núcleo asignando `tax_country_id` al crear la línea de CxP), no reparte nada. El reparto lo hace el sync externo al terminar, con el asiento completo.

Tampoco DEBE (MUST NOT) repartir sobre una factura que aún no tiene línea de condición de pago, ni marcarla como repartida (`_real_portion_distributed`): esa factura está a medio armar. Pasa al crearla: el núcleo crea las líneas de descuento de la cuenta de asignación de descuentos (`account_discount_expense_allocation_id` en ventas, `account_discount_income_allocation_id` en compras) después del IVA y antes de la condición de pago, y cada `create` abre un sync anidado. Repartir ahí tomaría como residuo el monto completo de la condición de pago que falta. El reparto lo hace el sync en el que la condición de pago ya existe.

#### Scenario: Factura de proveedor en USD armada en un solo guardado (ticket 17016)

- **GIVEN** una factura de proveedor guardada como borrador en VEF y sin proveedor
- **WHEN** desde el formulario se cargan proveedor, moneda USD y líneas con IVA 16 % en un mismo guardado y luego se confirma
- **THEN** la factura se confirma, cada línea tiene saldo e importe en USD del mismo signo, y el saldo de cada línea de producto es su importe en USD por la tasa

#### Scenario: Volver a confirmar una factura con IVA incluido conserva la base en Bs.

- **GIVEN** una factura en divisa con IVA incluido, confirmada y pasada a borrador tras editar la tasa de su fecha
- **WHEN** se vuelve a confirmar
- **THEN** ningún saldo cambia: el reparto por línea no rehace la base como importe en USD por tasa mientras corre el sync de la factura

#### Scenario: Factura en divisa con descuento y cuenta de asignación de descuentos (ticket 17201)

- **GIVEN** una compañía en VEF con moneda alterna USD y cuenta de asignación de descuentos configurada
- **WHEN** se crea una factura de venta o de compra en USD con descuento % en una línea, directamente o desde el asistente «Crear factura» del pedido de venta
- **THEN** la factura se crea y se confirma con el asiento cuadrado, con sus líneas de descuento, y el saldo de cada línea de producto y de descuento es su importe en USD por la tasa

### Requirement: Totales de factura en moneda alterna

Las facturas DEBEN (MUST) exponer `foreign_total_billed`, `foreign_untaxed_total` y `foreign_taxable_income` calculados desde las claves `total_amount_foreign_currency` / `base_amount_foreign_currency` de `tax_totals`; cuando la factura está en una tercera moneda, `foreign_total_billed` y `foreign_untaxed_total` se obtienen convirtiendo `amount_total` / `amount_untaxed` a la moneda alterna a la fecha de factura.

#### Scenario: Factura en moneda de la compañía

- **WHEN** una factura publicada está en la moneda de la compañía
- **THEN** `foreign_total_billed` es el `total_amount_foreign_currency` del resumen de impuestos

#### Scenario: Factura en tercera moneda

- **WHEN** la factura está en una moneda que no es la de la compañía ni la alterna
- **THEN** `foreign_total_billed` es la conversión de `amount_total` a la moneda alterna

### Requirement: Resumen de impuestos con montos en moneda alterna y VES

`_get_tax_totals_summary` de `account.tax` DEBE (MUST) extender el resumen estándar con: los montos base/impuesto/total en la moneda alterna (`base_amount_foreign_currency`, `tax_amount_foreign_currency`, `total_amount_foreign_currency`, calculados con una segunda corrida del resumen sobre las líneas base foráneas), sus equivalentes por subtotal y por grupo de impuestos, las versiones formateadas en moneda del documento, en VES y en moneda alterna, y el total de descuento formateado cuando alguna línea tiene descuento. Además DEBE (MUST) corregir `base_amount` de facturas multi-moneda para que coincida con la suma de balances de las líneas de producto corregidos por la porción real.

El documento (`record`) sobre el que se calcula este resumen DEBE (MUST) derivarse PRIMERO de `base_lines[0]['record']` (el documento real para el que se está armando el summary) y solo caer al `active_model`/`active_id` del contexto de la UI como último recurso -- ese contexto es AMBIENTE (el registro que el usuario tenía abierto cuando se disparó el cómputo, no necesariamente el que se está calculando ahora) y puede pertenecer a un documento distinto en flujos de pago en lote o recomputes encadenados. Ver `l10n_ve_accountant/models/account_tax.py:_get_tax_totals_summary` (ticket 14119, PR #1163).

#### Scenario: Factura con moneda alterna configurada

- **WHEN** se calcula `tax_totals` de una factura
- **THEN** el resultado incluye `base_amount_foreign_currency`, `tax_amount_foreign_currency` y `total_amount_foreign_currency` junto a sus valores formateados

#### Scenario: `active_id` obsoleto en el contexto no contamina el resumen de otra factura

- **GIVEN** dos facturas A (sin descuento) y B (con descuento en su línea)
- **AND** el contexto trae `active_model='account.move'`/`active_id=<id de B>` colgando (ej. un wizard de pago en lote, o un recompute encadenado disparado por B)
- **WHEN** se recalcula `tax_totals` de A bajo ese contexto
- **THEN** el resumen de A sigue derivándose de sus propias `invoice_line_ids` (vía `base_lines[0]['record']`), no de B
- **AND** `formatted_total_discount` de A permanece el float `0.0` (sin descuento), no el string formateado que tendría si hubiera heredado el descuento de B

(`_compute_tax_totals` de `account.move`, `l10n_ve_accountant/models/account_move.py`, delega directo a `super()` sin fijar `active_id`/`active_model` por registro -- ese `with_context()` por registro causaba un `RecursionError` real en cadenas de `super()` profundas al conciliar pagos; la prioridad de `base_lines` sobre el contexto de arriba es lo que hace seguro quitarlo. Cubierto por `l10n_ve_accountant/tests/test_coverage_gaps.py::test_39b_tax_totals_record_derived_from_base_lines_ignores_stale_active_id`.)

### Requirement: Edición manual del resumen de impuestos (`tax_totals`) vía lápiz

Cuando el usuario pertenece al grupo `l10n_ve_accountant.group_fiscal_config_support`, el formulario de factura DEBE (MUST) permitir editar manualmente el monto de un grupo de impuesto directamente en el widget `tax_totals`, mientras la factura está en borrador (`state == 'draft'`) -- con el mismo ícono de lápiz (`fa fa-pencil`) que el widget nativo de Odoo junto al monto editable, no solo el click habilitado sin esa señal visual. Usuarios fuera de ese grupo NO DEBEN (SHALL NOT) poder aplicar el cambio aunque lo intenten por escritura directa (no solo oculto en la vista): `_inverse_tax_totals` DEBE (MUST) rechazar la escritura con un `UserError` del lado servidor.

El lápiz DEBE (MUST) estar oculto para los usuarios fuera del grupo en los dos widgets de totales presentes en el formulario de factura: el nativo (`account-tax-totals-field`, pestaña principal) y el de VES (`account-tax-ves-totals-field`). Los dos comparten la condición `not can_edit_tax_totals` en su `readonly`, de modo que un usuario sin el grupo nunca ve el lápiz ni recibe el error de permiso recién al guardar.

`tax_totals_edit_tolerance` DEBE (MUST) estar entre 0 y 1 (constraint de `res.company`); fuera de ese rango se rechaza el guardado.

La edición SOLO DEBE (MUST) aplicarse si el delta entre el monto calculado y el editado no supera `company_id.tax_totals_edit_tolerance` (configurable por compañía, default 0,03 en la moneda del documento); fuera de esa tolerancia el sistema DEBE (MUST) rechazar la escritura con un `UserError` que indique la diferencia y la tolerancia permitida, aunque el usuario sí pertenezca al grupo.

Toda edición que efectivamente se aplique (delta distinto de cero y dentro de tolerancia) DEBE (MUST) dejar un rastro de auditoría en el chatter de la factura (`message_post`), consolidado en un único mensaje por guardado aunque hayan cambiado varios grupos de impuesto a la vez, indicando el usuario que hizo el cambio y, por cada grupo afectado, el monto anterior y el nuevo.

La edición manual escribe directamente sobre `amount_currency`/`balance` de la línea de impuesto, sin tocar ninguna línea base/producto -- por eso el sistema DEBE (MUST) resincronizar también el lado de moneda alterna (`foreign_balance`/`foreign_debit`/`foreign_credit`) de esa misma línea de impuesto y de la línea `payment_term` que la cuadra (`_sync_tax_lines`/`_round_mode`, rama `'reapply_tax_lines'` -- ver el requirement "Corrección de redondeo multi-moneda (porción real)"), para que el asiento no quede descuadrado en moneda alterna tras la edición. Esa resincronización NO DEBE (SHALL NOT) recalcular el lado de moneda de la compañía (`balance`) a partir de las líneas base, ya que eso descartaría silenciosamente la edición manual recién validada por la tolerancia.

Core escribe `tax_totals` dos veces por cada `write()` de la factura: una transitoria, dentro de `_sync_dynamic_lines` (antes de que las líneas de impuesto terminen de resincronizarse contra el nuevo estado de las líneas base), y la real, después. Core marca la pasada transitoria con `_disable_recursion(..., 'skip_invoice_sync')`, y su propio `_inverse_tax_totals` ya respeta ese guard; `_inverse_tax_totals` de este módulo DEBE (MUST) respetarlo también, delegando directo a `super()` sin validar ni auditar durante esa pasada -- de lo contrario cualquier edición normal de línea (no el lápiz) puede disparar ahí un `UserError` espurio de tolerancia, y una edición real del lápiz deja dos mensajes de chatter por un solo guardado.

`_sync_dynamic_lines` DEBE (MUST) ejecutar `_distribute_final_real_portion`/`_distribute_foreign_pt_residual` solo mientras no haya ya una ejecución en curso para el mismo move en la pila actual (guarda de reentrancia, liberada en `finally`), porque ambos métodos escriben campos (`foreign_balance`, `balance` de línea de impuesto) cuyo propio write/inverse reentra `_sync_dynamic_lines`. Esta guarda es un endurecimiento defensivo: en el escenario de prueba cubierto (dos líneas de producto, tres cuotas de payment_term) la reentrada observada es real pero de profundidad acotada (3-6 niveles) y converge sola incluso sin la guarda -- NO reproduce el `RecursionError` real reportado en producción (que supera 150 frames e involucra módulos enterprise/integra-addons fuera de este escenario mínimo). Esta guarda NO DEBE (MUST NOT) presentarse como una corrección confirmada de ese incidente; queda pendiente reproducirlo con el escenario completo antes de cerrar ese hallazgo.

#### Scenario: Edición dentro de tolerancia se aplica y queda auditada

- **GIVEN** un usuario del grupo `group_fiscal_config_support` editando una factura en borrador
- **WHEN** edita el monto de un grupo de impuesto con un delta dentro de `tax_totals_edit_tolerance`
- **THEN** la línea de impuesto queda con el nuevo monto, y el chatter de la factura registra un mensaje con el usuario, el grupo afectado y el monto anterior y el nuevo (`test_56_tax_totals_edit_within_company_tolerance_succeeds`, `test_60_tax_totals_edit_logs_chatter_message`)

#### Scenario: Usuario con el grupo de soporte fiscal

- **GIVEN** un usuario en `group_fiscal_config_support` y una factura de proveedor en borrador
- **WHEN** edita el monto de un grupo de impuesto dentro de la tolerancia
- **THEN** `can_edit_tax_totals` es verdadero y la edición se aplica (`test_58b`)

#### Scenario: Usuario sin el grupo de soporte fiscal

- **GIVEN** un usuario fuera de `group_fiscal_config_support`
- **WHEN** abre el formulario o intenta escribir `tax_totals`
- **THEN** `can_edit_tax_totals` es falso, el `readonly` de los dos widgets de totales (nativo y VES) incluye `not can_edit_tax_totals`, y la escritura se rechaza con `UserError` sin modificar la línea de impuesto (`test_58`, `test_58c`)

#### Scenario: Edición fuera de tolerancia se rechaza

- **WHEN** el delta editado supera `tax_totals_edit_tolerance`
- **THEN** el sistema rechaza la escritura con un `UserError`, aunque el usuario pertenezca al grupo (`test_57_tax_totals_edit_beyond_company_tolerance_blocked`)

#### Scenario: Usuario sin el grupo no puede editar ni por escritura directa

- **WHEN** un usuario fuera de `group_fiscal_config_support` intenta aplicar el mismo cambio
- **THEN** el sistema lo rechaza con un `UserError`, incluso si el intento no pasa por el widget (`test_58_tax_totals_edit_denied_for_user_without_fiscal_support_group`)

#### Scenario: La edición resincroniza el lado de moneda alterna y la línea de payment_term

- **GIVEN** una compañía con `currency_id` VEF y `foreign_currency_id` USD, y una factura en USD
- **WHEN** se edita el monto de un grupo de impuesto dentro de tolerancia
- **THEN** `foreign_balance` de la línea de impuesto y de la línea `payment_term` se recalculan a partir del nuevo monto, el total de `foreign_debit` sigue igualando al de `foreign_credit` en toda la factura, y `balance` (moneda de la compañía) permanece exactamente el que dejó la edición manual (`test_59_tax_totals_edit_resyncs_foreign_balance_and_payment_term`)

#### Scenario: Un guardado normal que reenvía tax_totals ya recalculado no se bloquea

- **GIVEN** una factura en borrador donde el usuario edita una línea de producto (no el lápiz de `tax_totals`)
- **WHEN** el mismo `write()` incluye también el `tax_totals` ya recalculado del lado cliente (como hace el webclient en cualquier guardado donde el widget cambió)
- **THEN** el guardado no lanza `UserError` y el impuesto final refleja la edición real de la línea (`test_61_normal_line_edit_with_tax_totals_in_vals_does_not_raise`)

#### Scenario: La guarda de reentrancia de _sync_dynamic_lines no rompe un guardado normal multi-línea/multi-cuota

- **GIVEN** una factura en borrador con dos líneas de producto y tres cuotas de `payment_term`
- **WHEN** se edita `price_unit` de una línea de producto
- **THEN** el guardado no lanza `RecursionError`, el asiento queda cuadrado, el número de cuotas de `payment_term` no cambia y `foreign_debit`/`foreign_credit` quedan consistentes en todas las líneas (`test_62_sync_dynamic_lines_reentrancy_guard_does_not_break_normal_save`)

### Requirement: Las líneas con impuesto porcentual incluido calculan base e impuesto por línea

Para toda factura en borrador, en cualquiera de los dos modos de redondeo, la base de cada línea de producto cuyos impuestos sean todos porcentuales, con precio incluido y sin `include_base_amount` DEBE (MUST) calcularse a partir de su propio precio (`_fix_price_included_base_per_line`). El impuesto de esa línea DEBE (MUST) ser el precio incluido menos su base, de modo que la suma de base e impuesto de cada línea sea exactamente su precio y el total del documento coincida con el tipeado. Dos líneas idénticas DEBEN (MUST) registrar los mismos montos, y el resumen `tax_totals` DEBE (MUST) leer el impuesto de las líneas posteadas también en `round_globally` cuando existan estos impuestos.

#### Scenario: Dos líneas idénticas con IVA 16% incluido en `round_globally` y `round_per_line`

- **GIVEN** una factura de proveedor en USD con dos líneas de 12,95 USD, IVA 16% incluido en el precio
- **WHEN** se publica la factura en cualquiera de los dos modos de redondeo
- **THEN** ambas líneas registran la misma base (11,16 USD), el impuesto es 3,58 USD y `amount_total` es 25,90 USD (`test_33`)

### Requirement: Las órdenes de venta y compra con impuesto incluido usan la regla de la factura

Las líneas de `sale.order.line` y `purchase.order.line` cuyos impuestos sean todos porcentuales, con precio incluido y sin `include_base_amount` DEBEN (MUST) calcular base e impuesto con la misma regla que la factura (`account.tax._l10n_ve_price_included_split`): base = precio incluido / (1 + tasa) redondeada, e impuesto = precio incluido redondeado − base. Se aplica en `account.tax._round_base_lines_tax_details`, así que cubre los montos de la orden, su `tax_totals` y su resumen en moneda alterna. Las líneas con montos de impuesto manuales o con impuesto de cargo revertido conservan el cálculo del núcleo.

#### Scenario: Orden en USD con IVA 16 % incluido

- **GIVEN** una orden en USD de 3,5 unidades a 0,117707… USD con IVA 16 % incluido
- **WHEN** se calculan sus montos y luego se factura
- **THEN** la orden muestra base 0,36, IVA 0,05 y total 0,41, lo mismo que su factura (el núcleo daba 0,35 + 0,06) (`test_10` de `l10n_ve_sale`)

### Requirement: La orden y su factura calculan los montos con la misma regla

Las líneas de documento (orden de venta, orden de compra y factura) DEBEN (MUST) calcular los montos en moneda de la compañía desde la base redondeada en la moneda del documento convertida con la tasa de la factura, y el impuesto sobre esa base convertida (`account.tax._apply_tax_on_company_base`). El resumen en moneda alterna de una orden y de una factura sin guardar DEBE (MUST) coincidir con el de la factura publicada.

#### Scenario: Orden facturada

- **WHEN** una orden en VEF, USD o EUR se factura, con IVA incluido o excluido y redondeo por línea o global
- **THEN** la base, el IVA y el total en moneda de la compañía y alterna de la orden coinciden con los de su factura (`test_11` y `test_14` de `l10n_ve_sale`)

#### Scenario: Factura sin guardar

- **WHEN** se edita una factura en el formulario sin guardarla
- **THEN** `tax_totals` muestra los mismos montos alternos que tendrá al guardarse (`test_13`)

### Requirement: Impuesto alterno que redondea a cero

En una factura en la moneda alterna, el apunte de impuesto DEBE (MUST) llevar en moneda alterna su propio `amount_currency`. En las demás monedas, con redondeo por línea, cuando el cálculo alterno de un apunte de impuesto da cero, se toma la conversión del impuesto en moneda de la compañía; `tax_totals` DEBE (MUST) mostrar el mismo valor.

#### Scenario: Factura en USD con impuesto de céntimos

- **WHEN** el IVA de una factura en USD redondea a 0,00 USD y su equivalente en VEF no es cero
- **THEN** el apunte de impuesto registra 0,00 en moneda alterna (`test_14`)

### Requirement: base_amount por grupo de impuesto coincide con el balance real

Cuando una factura (`account.move`, `out_invoice`/`in_invoice`/`out_refund`/`in_refund`) tiene dos o más grupos de impuesto (`account.tax.group`) distintos, el sistema DEBE (MUST) reportar en `tax_totals` un `base_amount` (moneda de la compañía) por cada `tax_group` que coincida, al céntimo, con la suma real del `balance` de las líneas de producto (`account.move.line`, `display_type='product'`) que pagan ese impuesto -- directamente o, para un impuesto tipo 'group', a través de sus `children_tax_ids`.

Esto aplica a TODOS los grupos por igual, incluido el último: ningún grupo se calcula como "el remanente" del resto (`subtotal['base_amount']` menos la suma de los demás grupos). Esa resta, usada en una versión anterior de este fix, arrastra a un grupo cualquier balance que no pertenezca a NINGÚN grupo (una línea sin impuesto, posible con `unique_tax` desactivado) y descuenta dos veces el balance de una línea que sí pertenece a DOS grupos distintos (impuesto legítimo: la misma base paga dos impuestos, cada grupo debe reportarla completa, no repartida). Como respaldo defensivo, si no se pueden identificar las líneas propias de un grupo puntual (`tg_lines` vacío, setup de impuestos exótico), el sistema recurre al reparto proporcional del diferencial agregado solo para ese grupo.

El total agregado de la factura y el reparto entre subtotales (cuando existe cash rounding) no cambian por esta corrección.

#### Scenario: Dos grupos de impuesto distintos en una factura de proveedor

- **WHEN** una factura de proveedor en USD (compañía en VEF) tiene una línea exenta (0%, grupo propio) y otra al 16% (otro grupo), con una tasa BCV de varios decimales
- **THEN** el `base_amount` de cada `tax_group` en `tax_totals` coincide con el `balance` real posteado de su propia línea, no con un reparto proporcional del diferencial agregado

#### Scenario: Mismo escenario en una factura de cliente

- **WHEN** el mismo escenario ocurre en una factura de cliente (`out_invoice`)
- **THEN** el `base_amount` de cada grupo también coincide con el balance real, sin distinción por dirección del documento

#### Scenario: Tres o más grupos distintos

- **WHEN** una factura tiene tres grupos de impuesto distintos (no solo dos)
- **THEN** el grupo del medio (no solo el primero o el último) también coincide con su balance real

#### Scenario: Impuesto tipo 'group' con hijos que comparten base

- **WHEN** una línea usa un impuesto tipo 'group' (dos hijos porcentuales que comparten la misma base), combinado con un grupo de impuesto independiente en otra línea
- **THEN** el sistema identifica las líneas de cada grupo también a través de `children_tax_ids`, y ambos grupos reportados coinciden con su balance real

#### Scenario: Línea sin impuesto junto a una línea gravada (un solo grupo)

- **GIVEN** una factura con una línea gravada al 16% y otra sin ningún impuesto (`unique_tax` desactivado)
- **WHEN** solo existe un grupo de impuesto en la factura -- ese grupo ES "el último" por construcción, ya que ningún grupo se salta con el criterio de "no es el último"
- **THEN** el `base_amount` del grupo 16% refleja únicamente el balance de su propia línea, sin arrastrar el balance de la línea sin impuesto

#### Scenario: Una línea con impuestos de dos grupos distintos

- **GIVEN** una única línea de producto con dos impuestos, cada uno en su propio `tax_group`
- **WHEN** se calcula `tax_totals`
- **THEN** ambos grupos reportan el balance completo de esa línea como su propia base -- la misma base pagando dos impuestos, no un reparto ni un remanente en cero para el segundo grupo

### Requirement: Unicidad del nombre del asiento por partner, compañía y diario

El sistema DEBE (MUST) crear un índice único (`account_move_unique_name` / `account_move_unique_name_ve`) sobre (`name`, `partner_id`, `company_id`, `journal_id`) para asientos publicados con nombre distinto de `/`, renombrando previamente los duplicados históricos de documentos de compra con sufijos `(n)`.

#### Scenario: Factura de proveedor duplicada

- **WHEN** se intenta publicar un documento con el mismo `name`, mismo partner, misma compañía y mismo diario que otro ya publicado
- **THEN** la base de datos rechaza la operación por el índice único

### Requirement: Impuesto único por línea de factura

Cuando la compañía tiene activo `unique_tax`, cada línea de producto de una factura (todo `move_type` distinto de `entry`) DEBE (MUST) tener exactamente un impuesto (constraint `_check_taxes_id` de `account.move`).

#### Scenario: Línea con dos impuestos

- **WHEN** se guarda una factura con una línea de producto con dos impuestos y `unique_tax` activo
- **THEN** se lanza un error de validación "This product must have only one tax."

### Requirement: Producto obligatorio en líneas de factura

Toda línea con `display_type` `product` de un documento distinto de `entry` DEBE (MUST) tener un producto asignado (constraint `_check_product_id`).

#### Scenario: Línea sin producto

- **WHEN** se guarda una factura con una línea de producto sin `product_id`
- **THEN** se lanza un error de validación indicando que todas las líneas deben indicar el producto

### Requirement: Descuento máximo por línea

El sistema DEBE (MUST) impedir guardar líneas de factura con producto cuyo `discount` sea mayor o igual a 100% (constraint `_check_max_discount` de `account.move.line`).

#### Scenario: Descuento del 100%

- **WHEN** una línea con producto tiene descuento 100 o superior
- **THEN** se lanza un error indicando que no se permiten descuentos de 100% o más

### Requirement: Cantidad y precio no negativos en el formulario

El formulario de líneas DEBE (MUST) rechazar cantidades negativas (`_onchange_quantity`) y precios unitarios negativos (`_onchange_price_unit`) con un error de validación.

#### Scenario: Cantidad negativa

- **WHEN** un usuario introduce una cantidad negativa en una línea
- **THEN** se lanza un error de validación al salir del campo

### Requirement: Confirmación de facturas de venta con alerta previa

`action_post` de `account.move` DEBE (MUST) interceptar la confirmación cuando falta la clave de contexto `move_action_post_alert` y el recordset contiene algún documento `out_invoice`/`out_refund`, devolviendo la acción del wizard `move.action.post.alert.wizard` con `default_move_id` del primer documento de venta encontrado y abortando la publicación de todo el recordset; la publicación solo procede cuando el usuario confirma en el wizard (que reinvoca `action_post` con la clave en contexto).

#### Scenario: Confirmación directa

- **WHEN** un usuario pulsa confirmar en una factura de cliente
- **THEN** se abre el wizard de alerta y la factura no se publica hasta confirmar en él

#### Scenario: Confirmación masiva mixta

- **WHEN** se confirman a la vez documentos de venta y de compra sin la clave de contexto
- **THEN** se abre el wizard para el primer documento de venta y ningún documento del lote se publica en esa llamada

### Requirement: Límite de crédito del cliente al confirmar

Cuando la compañía tiene `account_use_credit_limit` y el partner `use_partner_credit_limit`, `action_post` DEBE (MUST) impedir confirmar el asiento si el crédito actual del partner (`partner_id.credit`) más el residual del asiento supera su `credit_limit`. La verificación se aplica a todos los asientos del recordset sin filtrar por tipo de documento, de modo que también alcanza a documentos de compra del mismo partner.

#### Scenario: Límite excedido

- **WHEN** la suma del saldo por cobrar del cliente y el residual de la factura supera el límite de crédito
- **THEN** se lanza un error de validación con los montos y la factura no se confirma

#### Scenario: Documento de compra del mismo partner

- **WHEN** se confirma una factura de proveedor de un partner con límite de crédito activo ya excedido
- **THEN** la confirmación también se bloquea con el mismo error

### Requirement: Registro de pago para una sola tasa a la vez

El registro de pagos de `account.move` DEBE (MUST) rechazar la operación cuando los documentos seleccionados tienen más de una `foreign_rate` distinta. La validación vive en `action_force_register_payment`, por donde pasan el botón del formulario de la factura (`action_register_payment`) y el botón «Pagar» de la lista. `action_register_payment` DEBE (MUST) además propagar `default_foreign_rate` y `default_foreign_inverse_rate` al contexto del wizard.

#### Scenario: Facturas con tasas distintas

- **WHEN** se registran pagos sobre facturas con dos tasas alternas diferentes
- **THEN** se lanza un error "You can only register payments for one foreign rate at a time."

#### Scenario: Facturas de distinta tasa desde la lista

- **WHEN** se seleccionan en la lista facturas con distinta tasa y se pulsa «Pagar»
- **THEN** no se abre el wizard y se muestra «Solo puedes registrar pagos para una tasa alterna a la vez»

### Requirement: El pago sincroniza su tasa al asiento

Al crear un `account.payment` y al sincronizar cambios de `foreign_rate`/`foreign_inverse_rate` (`_synchronize_to_moves`), el sistema DEBE (MUST) escribir esas tasas en el `move_id` del pago. El pago calcula sus tasas por defecto con `compute_rate` a la fecha del pago, y expone `other_rate`/`other_rate_inverse` con la tasa de la moneda del pago cuando esta no es ni la de la compañía ni la alterna.

#### Scenario: Creación de un pago

- **WHEN** se crea un pago con tasa alterna
- **THEN** el asiento del pago queda con la misma `foreign_rate` y `foreign_inverse_rate`

#### Scenario: Pago en tercera moneda

- **WHEN** el pago está en una moneda distinta a la de la compañía y a la alterna
- **THEN** `other_rate` y `other_rate_inverse` reflejan la tasa de esa moneda a la fecha del pago

### Requirement: Cancelación de pagos preservando la trazabilidad fiscal

`action_cancel` de `account.payment` DEBE (MUST) eliminar el asiento del pago solo cuando está en borrador y nunca fue publicado (`posted_before` falso); en cualquier otro caso el asiento se cancela con `button_cancel` en lugar de eliminarse, y el pago pasa a estado `canceled`. Complementariamente, `account.move` DEBE (MUST) impedir eliminar asientos con `posted_before` verdadero salvo contexto `force_delete` (`_unlink_except_posted_or_was_posted`).

#### Scenario: Cancelar un pago publicado

- **WHEN** se cancela un pago cuyo asiento fue publicado alguna vez
- **THEN** el asiento queda en estado cancelado y no se elimina de la base de datos

#### Scenario: Eliminar un asiento que fue publicado

- **WHEN** se intenta eliminar un asiento con `posted_before` verdadero sin `force_delete`
- **THEN** se lanza un error y el asiento no se elimina

### Requirement: Bloqueo del partner del pago tras publicar

Al publicar un pago, el sistema DEBE (MUST) marcar `block_change_partner_after_post` en verdadero para bloquear el cambio de beneficiario del pago publicado.

#### Scenario: Publicación del pago

- **WHEN** se ejecuta `action_post` de un pago
- **THEN** `block_change_partner_after_post` queda en verdadero

### Requirement: Tipos de diario restringidos al grupo de soporte

Al crear un diario o cambiar su tipo, los usuarios sin el grupo `l10n_ve_accountant.group_support_user` DEBEN (MUST) quedar limitados a los tipos `bank`, `general` y `cash` (`_validate_support_user_group` de `account.journal`).

#### Scenario: Usuario sin grupo crea diario de venta

- **WHEN** un usuario sin el grupo de soporte crea un diario de tipo venta
- **THEN** se lanza un error de permisos y el diario no se crea

### Requirement: Cuenta bancaria obligatoria en diarios tipo banco

Todo diario de tipo `bank` DEBE (MUST) tener `default_account_id` ("Cuenta Bancaria") asignado (constraint `_check_default_account_id_required_for_bank` de `account.journal`). Esto es independiente de la propagación a los métodos de pago (ver el siguiente requirement): un diario banco sin esta cuenta no se puede guardar bajo ninguna circunstancia.

#### Scenario: Diario banco sin cuenta bancaria

- **WHEN** se crea o guarda un diario de tipo `bank` sin `default_account_id`
- **THEN** se lanza un error "Bank journals require a default account (Bank Account)."

### Requirement: Propagación automática de la cuenta bancaria a los métodos de pago

Cuando un diario de tipo `bank` tiene `default_account_id` asignado, esa cuenta DEBE (MUST) propagarse automáticamente a `payment_account_id` en todas sus líneas de método de pago (entrantes y salientes) que no tengan ya una cuenta propia (`_fill_payment_account_id_from_default` de `account.journal`), sin intervención manual del usuario. Esto aplica tanto a las líneas generadas por el compute nativo de Odoo al crear/editar el diario, como a líneas de método de pago agregadas manualmente después, vía el `default` de `payment_account_id` en `account.payment.method.line` (`_default_payment_account_id`, usa el contexto `default_journal_id`).

Editar `default_account_id` en un diario ya guardado con líneas de método de pago adicionales (más allá de las nativas) NO DEBE (MUST NOT) desvincular ni eliminar esas líneas extra, ni los pagos que ya las usan -- la propagación solo rellena cuentas vacías, nunca reconstruye las líneas desde cero.

#### Scenario: Creación del diario en una sola llamada API

- **WHEN** se crea un diario de tipo `bank` con `default_account_id` ya en los valores, sin pasar por ningún onchange
- **THEN** todas las líneas de método de pago generadas (entrantes y salientes) toman esa cuenta en `payment_account_id`

#### Scenario: Línea de método de pago agregada manualmente

- **WHEN** se crea una `account.payment.method.line` para un diario `bank` existente (con el contexto `default_journal_id` del diario)
- **THEN** la línea toma `default_account_id` del diario como su `payment_account_id`, sin que el usuario la configure a mano

#### Scenario: Edición de la cuenta bancaria no borra líneas extra

- **WHEN** se edita `default_account_id` en un diario `bank` ya guardado que tiene una línea de método de pago agregada manualmente (además de las nativas)
- **THEN** esa línea extra sigue existiendo, vinculada al mismo diario, con su nombre intacto

#### Scenario: Diario no bancario no hereda cuenta

- **WHEN** se crea una línea de método de pago para un diario de tipo distinto a `bank` (ej. `cash`)
- **THEN** `payment_account_id` queda vacío, sin tomar ninguna cuenta por defecto

### Requirement: Métodos de pago bancarios con cuenta obligatoria

Todo método de pago (entrante o saliente) de un diario de tipo `bank` DEBE (MUST) tener `payment_account_id` asignada. Esto se garantiza con dos constraints independientes, salvo durante la carga de plantillas contables o instalación:

- `_check_payment_method_line_accounts` de `account.journal` -- se dispara cuando cambia la relación o two2many `inbound_payment_method_line_ids`/`outbound_payment_method_line_ids` del diario (ej. al guardar el diario con líneas sin cuenta, o al vaciar la colección de un lado).
- `_check_payment_account_id_required_for_bank` de `account.payment.method.line` -- se dispara al escribir directamente sobre la línea, camino que el constrains del diario NO cubre (Odoo no reevalúa un constrains sobre un campo o2m cuando se edita un campo propio del registro hijo). Su propio `create()` rellena `payment_account_id` desde `default_account_id` del diario ANTES de validar, para que este constrains pueda ser estricto sin romper la creación de diarios banco por ningún camino (compute nativo, `_auto_link_payment_methods`, payment providers).

Un diario `bank` también DEBE (MUST) tener al menos una línea de método de pago entrante y una saliente.

#### Scenario: Diario sin líneas entrantes o salientes

- **WHEN** se vacía `inbound_payment_method_line_ids` o `outbound_payment_method_line_ids` de un diario `bank` ya guardado
- **THEN** se lanza un error indicando que el diario debe tener al menos un método de pago de ese lado

#### Scenario: Ninguna línea tiene cuenta

- **WHEN** se guarda un diario bancario donde ninguna línea de método de pago (entrante ni saliente) tiene cuenta
- **THEN** se lanza un error "All payment methods must have an assigned account."

#### Scenario: Una línea con cuenta y otra sin

- **WHEN** un diario bancario tiene una línea con cuenta asignada y otra sin, del mismo lado (entrante o saliente)
- **THEN** se lanza el mismo error -- el constrains falla si CUALQUIER línea carece de cuenta, no solo cuando todas carecen

#### Scenario: Escritura directa sobre la línea

- **WHEN** se escribe `payment_account_id = False` directamente sobre una línea de un diario `bank`, sin pasar por el campo o2m del diario
- **THEN** se lanza un error "must have an assigned account" (vía el constrains propio de `account.payment.method.line`)

#### Scenario: Diario de caja no se ve afectado

- **WHEN** se crea o edita un diario de tipo `cash` con líneas de método de pago sin cuenta
- **THEN** no se lanza ningún error -- ambos constraints están acotados a `type == 'bank'`

### Requirement: Bloqueo de confirmación de pagos de banco sin cuenta contable

Un `account.payment` cuyo diario es de tipo `bank` y cuya línea de método de pago (`payment_method_line_id`) no tiene `payment_account_id` NO DEBE (MUST NOT) poder confirmarse (`action_post`), ni quedar con un asiento contable generado usando una cuenta genérica distinta a la configurada.

El core de Odoo, al confirmar un pago sin `outstanding_account_id`, normalmente cae en un fallback silencioso (`company.transfer_account_id` o una cuenta del chart template) cuando la app completa de Contabilidad no está instalada, o directamente omite ese fallback -- dejando el pago confirmado sin asiento y sin error -- cuando sí está instalada. `_get_outstanding_account` (override de `account.payment`) DEBE (MUST) deshabilitar ese fallback para diarios `bank` sin cuenta en su línea, dejando `outstanding_account_id` en `False`; `action_post` (override de `account.payment`) DEBE (MUST) rechazar la confirmación en ese caso con un error explícito, antes de intentar generar el asiento.

#### Scenario: Pago correctamente configurado

- **WHEN** se confirma un pago cuyo diario `bank` y método de pago tienen cuenta asignada
- **THEN** el pago genera su asiento contable normalmente

#### Scenario: Línea sin cuenta, app de Contabilidad no instalada

- **WHEN** se crea y confirma un pago contra una línea de método de pago de un diario `bank` sin `payment_account_id` (incluso si la compañía tiene `transfer_account_id` configurado, que en otro caso habría sido usado en silencio)
- **THEN** el pago se crea con `outstanding_account_id` en `False`, y `action_post` lanza un error explícito en vez de confirmar sin asiento

### Requirement: Migración de diarios banco existentes sin cuenta

Al actualizar el módulo, los diarios de tipo `bank` ya existentes cuyas líneas de método de pago no tengan `payment_account_id` DEBEN (MUST) recibir automáticamente la cuenta de `default_account_id` del propio diario (migración `19.0.1.0.28`, idempotente), para no quedar bloqueados por los constraints de este documento apenas se actualice el sistema. Los diarios que tampoco tengan `default_account_id` configurado quedan registrados en el log del servidor, sin bloquear la migración.

### Requirement: Un único diario de compra internacional

El sistema DEBE (MUST) permitir a lo sumo un diario con `is_purchase_international` activo (constraint `_check_single_international_purchase_journal` de `account.journal`). Al cambiar el diario de una factura a uno no internacional, las líneas pierden la marca `international_purchase_exent_product`.

#### Scenario: Segundo diario internacional

- **WHEN** se marca `is_purchase_international` en un diario cuando ya existe otro con la marca
- **THEN** se lanza un error de validación indicando que solo se permite uno

### Requirement: Impuesto exento automático en compras internacionales

Cuando una línea de factura tiene `international_purchase_exent_product` activo y la compañía tiene configurado `exent_aliquot_purchase_international`, `_get_computed_taxes` DEBE (MUST) devolver ese impuesto exento en lugar del impuesto por defecto del producto.

#### Scenario: Producto exento en compra internacional

- **WHEN** se marca la línea como producto exento de compra internacional
- **THEN** el impuesto calculado de la línea es el `exent_aliquot_purchase_international` de la compañía

### Requirement: Exactamente un impuesto por producto

Al crear o modificar un `product.template`, el sistema DEBE (MUST) garantizar que `taxes_id` y `supplier_taxes_id` queden con exactamente un impuesto: si el resultado neto de los comandos M2M no deja ninguno, asigna el impuesto por defecto de la compañía (`account_sale_tax_id`/`account_purchase_tax_id`) o lanza un error si no existe; si deja más de uno, lanza un error consolidado (`_enforce_single_tax_vals`).

#### Scenario: Producto con dos impuestos de venta

- **WHEN** se guarda un producto con dos impuestos de cliente
- **THEN** se lanza un error indicando que se requiere exactamente un impuesto por política fiscal

#### Scenario: Producto sin impuesto con default configurado

- **WHEN** se guarda un producto sin impuestos y la compañía tiene impuesto por defecto
- **THEN** el producto queda con el impuesto por defecto de la compañía

### Requirement: Indexación de pagos configurable

La compañía DEBE (MUST) poder configurar el criterio de tasa aplicado al registrar pagos (`indexaxion_payment_mode`: `indexed`, `not_indexed`, `to_agreed`; y `indexed_default`). `indexed_default` es solo la elección (de la compañía o, en «A convenir», del usuario): el pago no indexado aplica únicamente al pago en Bs de documentos en moneda extranjera. Cualquier otro pago, incluidos todos los pagos en divisa y su IGTF, DEBE (MUST) ser indexado: `_get_conversion_date` devuelve siempre la fecha de pago. En «A convenir» la casilla solo se muestra en ese caso.

Cuando el pago es en la moneda de la compañía (Bs), todos los documentos a pagar están en moneda extranjera y `indexed_default` está desactivado (`_l10n_ve_fixed_invoice_rate`), el wizard DEBE (MUST) proponer el residual en Bs de los documentos (los Bs de emisión), sin importar la fecha de pago, y conciliar con la tasa de emisión de la factura (`invoice_currency_rate`, solo de facturas en moneda extranjera; la de las facturas en Bs siempre es 1 y no se fuerza), que es la misma en todas las que se pagan juntas, de modo que no quede diferencial cambiario en Bs. El pago NO DEBE (MUST NOT) ajustar su tasa alterna: conserva la de su fecha, y el diferencial en moneda alterna DEBE (MUST) registrarse como en cualquier pago. Si Odoo ya fuerza una tasa de conciliación (ajuste de la diferencia a la cuenta de diferencial cambiario), DEBE (MUST) respetarse. La casilla `indexed_default` del wizard DEBE (MUST) poder editarse solo en ese caso. Al cambiar la moneda del pago, la casilla DEBE (MUST) mostrarse indexada mientras el pago sea en divisa y, al volver a Bs, DEBE (MUST) mostrar lo que eligió el usuario (o, si no eligió, el valor de la compañía).

#### Scenario: Pago en divisa con la compañía no indexada

- **WHEN** el wizard se abre con `indexed_default` falso y el pago es en divisa
- **THEN** el pago es indexado: las conversiones y el IGTF usan la tasa de la fecha de pago
- **AND** en «A convenir» la casilla no se muestra

#### Scenario: Pago indexado

- **WHEN** `indexed_default` está activo
- **THEN** las conversiones usan la tasa de la fecha de pago

#### Scenario: Pago en Bs no indexado de una factura en USD

- **GIVEN** una factura de USD 100 a tasa 40 (4.000 Bs) y tasa 45 el día del pago
- **WHEN** se paga en Bs con la casilla «Pago indexado» desmarcada
- **THEN** el wizard propone 4.000 Bs, la factura queda pagada y no se crea diferencial en Bs
- **AND** el pago conserva la tasa alterna 45 (USD 88,89) y se registra el diferencial en moneda alterna por USD 11,11

#### Scenario: La casilla conserva la elección al cambiar de moneda

- **GIVEN** la compañía en «A convenir» e indexada, y una factura en USD
- **WHEN** el usuario desmarca la casilla pagando en Bs, cambia a USD y vuelve a Bs
- **THEN** en USD la casilla está marcada y de solo lectura
- **AND** de vuelta en Bs está desmarcada, como la dejó el usuario, y el monto propuesto son los Bs de emisión

#### Scenario: Cambio de fecha

- **WHEN** en un pago en Bs no indexado se cambia la fecha de pago
- **THEN** el monto propuesto sigue en los Bs de emisión

#### Scenario: Pago de menos marcado como pagado

- **WHEN** en un pago en Bs no indexado se paga menos de lo propuesto y se marca como pagado
- **THEN** con otra cuenta, la línea de ajuste toma los Bs que faltan y no hay diferencial en Bs
- **AND** con la cuenta de diferencial, la factura queda pagada y los Bs que faltan van a diferencial

#### Scenario: Pago de más

- **WHEN** en un pago en Bs no indexado se paga más de lo propuesto y se deja abierta la diferencia
- **THEN** la factura queda pagada sin diferencial en Bs y el excedente queda como saldo a favor

#### Scenario: Varias facturas

- **WHEN** se pagan en Bs, sin indexar, varias facturas en divisa con la misma tasa
- **THEN** agrupadas, el pago es por los Bs de emisión de todas; separadas, cada pago es por los Bs de emisión de su factura; en ambos casos sin diferencial en Bs ni excedente

### Requirement: Tasa del wizard de registro de pagos según su moneda

El wizard `account.payment.register` DEBE (MUST) calcular `foreign_rate` y `foreign_inverse_rate` con `compute_rate` usando la moneda del wizard cuando difiere de la de la compañía, o la moneda alterna de la compañía en caso contrario, y propagar ambas tasas a los valores del pago creado (`_create_payment_vals_from_wizard`).

#### Scenario: Pago desde el wizard

- **WHEN** se crea un pago desde el wizard con tasa calculada
- **THEN** el pago resultante tiene la `foreign_rate` y `foreign_inverse_rate` del wizard

### Requirement: Los usuarios de soporte fiscal no pueden archivar impuestos

Una regla de registro (`tax_support_no_archive_rule`) DEBE (MUST) limitar al grupo `group_fiscal_config_support` a los impuestos activos (`active = True`) en escritura y creación, sin permiso de eliminación. La regla NO DEBE (MUST NOT) aplicar a la lectura: un impuesto archivado DEBE (MUST) poder leerse, para que los documentos que ya lo usan (facturas, libros, declaraciones, reportes) se puedan abrir e imprimir.

Con esa regla, el grupo no puede editar ni desarchivar un impuesto archivado, ni crear uno archivado. Como Odoo revisa las reglas de registro antes de escribir, la regla no impide archivar un impuesto activo. Eliminar impuestos lo impide `ir.model.access.csv`, no esta regla.

Leer impuestos archivados NO DEBE (MUST NOT) abrir los impuestos de otra compañía: la regla multicompañía del núcleo se mantiene.

#### Scenario: Abrir e imprimir una factura con un impuesto archivado

- **GIVEN** una factura publicada con un impuesto que después se archiva
- **WHEN** un usuario del grupo de soporte fiscal abre la factura y la imprime
- **THEN** ve la factura y sus líneas con el impuesto archivado, y el reporte se genera sin error de acceso

#### Scenario: Buscar un impuesto archivado

- **WHEN** un usuario del grupo de soporte fiscal busca impuestos incluyendo los archivados
- **THEN** encuentra el impuesto archivado y puede leer sus datos

#### Scenario: Editar o desarchivar un impuesto archivado

- **GIVEN** un impuesto archivado
- **WHEN** un usuario del grupo de soporte fiscal intenta editarlo o desarchivarlo
- **THEN** la regla de registro rechaza la operación con un error de acceso y el impuesto no cambia

#### Scenario: Sucursal con el impuesto de la compañía madre

- **GIVEN** una sucursal nativa que factura con un impuesto de su compañía madre, y ese impuesto se archiva
- **WHEN** un usuario del grupo de soporte fiscal de la sucursal abre la factura
- **THEN** la ve sin error de acceso

#### Scenario: Compañía independiente

- **GIVEN** un impuesto archivado de otra compañía que no es la madre del usuario
- **WHEN** un usuario del grupo de soporte fiscal de una compañía independiente intenta leerlo
- **THEN** sigue sin acceso a él

### Requirement: El grupo de soporte fiscal no se asigna solo

El grupo `group_fiscal_config_support` NO DEBE (MUST NOT) asignarse a ningún usuario al instalar o actualizar `l10n_ve_accountant`, tampoco a OdooBot ni al administrador. Lo recibe solo el usuario al que se le asigne a mano. Al asignarlo, el usuario DEBE (MUST) recibir también `group_fiscal_config_user` (`implied_ids`). Actualizar el módulo NO DEBE (MUST NOT) quitar las asignaciones que ya existen.

#### Scenario: Instalación nueva

- **WHEN** se instala `l10n_ve_accountant` en una base nueva
- **THEN** ningún usuario tiene el grupo `group_fiscal_config_support`, ni el administrador

#### Scenario: Asignación manual

- **WHEN** se le asigna el grupo de soporte fiscal a un usuario
- **THEN** el usuario también tiene `group_fiscal_config_user`

### Requirement: Acceso a asientos limitado a borradores para el grupo de facturación

Una regla de registro (`account_move_unlink_draft_only`) DEBE (MUST) aplicar al grupo `account.group_account_invoice` el dominio `[('state','=','draft')]` sobre `account.move` con los cuatro permisos activos (`perm_read`, `perm_write`, `perm_create` y `perm_unlink`), de modo que la restricción no se limita a la eliminación: los asientos que no están en borrador quedan fuera del alcance de ese grupo también en lectura y escritura.

#### Scenario: Eliminar factura publicada

- **WHEN** un facturador intenta eliminar un asiento que no está en borrador
- **THEN** la regla de registro impide la eliminación

#### Scenario: Lectura de un asiento publicado

- **WHEN** un usuario cuyo único grupo contable es `account.group_account_invoice` consulta un asiento publicado
- **THEN** la regla lo excluye del dominio y el acceso es denegado

### Requirement: Fecha de factura desacoplada de la fecha contable

El campo `invoice_date_display` DEBE (MUST) ser la fuente de la fecha contable (`_get_accounting_date_source` devuelve `invoice_date_display` o `date`), permitiendo que `invoice_date` quede reservada al cálculo de tasa; en documentos de venta, cambiar `invoice_date_display` sincroniza `invoice_date` con el mismo valor. El recálculo de `date` (`_compute_date`) DEBE (MUST) depender de `invoice_date_display` **y** de `company_id`, `move_type` y `taxable_supply_date` — las mismas dependencias adicionales que ya declara `_compute_date` del core (`account`), que su cuerpo (heredado vía `super()`) sigue usando internamente (`_get_accounting_date`, `is_sale_document`, `_affect_tax_report`); omitir alguna de ellas al sobreescribir `@api.depends` (que reemplaza la lista del padre en vez de extenderla) dejaría `date` sin recalcularse ante un cambio de compañía, tipo de documento, o fecha de suministro imponible que no toque también `invoice_date_display`.

#### Scenario: Cambio de fecha en factura de venta

- **WHEN** un usuario cambia `invoice_date_display` en una factura de cliente
- **THEN** `invoice_date` toma la misma fecha y la fecha contable se deriva de ella

### Requirement: Importe alterno manual en líneas de extracto bancario

Cuando una línea de extracto (`account.bank.statement.line`) tiene `foreign_amount` distinto de cero, los apuntes generados DEBEN (MUST) tomar ese importe como débito/crédito alterno según su signo, marcados con `not_foreign_recalculate` para que no se recalculen por tasa.

#### Scenario: Extracto con importe alterno

- **WHEN** se registra una línea de extracto con `foreign_amount` positivo
- **THEN** la línea de liquidez recibe ese monto como `foreign_debit` y la contrapartida como `foreign_credit`, ambas sin recálculo posterior

### Requirement: El redondeo por línea de la máquina fiscal agrupa por producto, no por impuesto

Cuando `company.tax_calculation_rounding_method` es `round_per_line`, el sistema DEBE (MUST) calcular y redondear el impuesto de cada línea de producto individualmente -- en la moneda de la compañía (`_per_line_tax_sums`) y en la moneda del documento -- antes de sumar los montos ya redondeados en la línea de impuesto consolidada. NO DEBE (SHALL NOT) sumar las bases de todas las líneas que comparten un mismo impuesto y redondear una sola vez sobre esa suma, aunque Odoo agrupe esas líneas en una sola `tax_line` por impuesto. La máquina fiscal venezolana (Providencia de Máquinas Fiscales del SENIAT) calcula y redondea el impuesto de cada renglón antes de acumularlo por alícuota; el motor de impuestos de Odoo 19 agrupa por impuesto y calcula una sola vez sobre la base total sin importar el modo configurado -- `round_per_line` en Odoo controla en qué paso interno se redondea dentro de ese cálculo ya agrupado, no si se calcula por línea de factura.

Esta misma corrección DEBE (MUST) aplicarse también al resumen que alimenta el widget de totales y el reporte impreso: `account.tax._get_tax_totals_summary` (vía `_fix_tax_amount_for_round_per_line`) DEBE (MUST) sobrescribir `tax_amount`/`tax_amount_currency` (y los de cada subtotal/grupo de impuesto) desde las líneas de impuesto reales ya posteadas cuando el modo es `round_per_line`, en lugar de dejar el cálculo independiente que hace el motor del core sobre `base_lines` (que sigue sumando bases y redondeando una sola vez, sin importar el modo) -- de lo contrario la factura mostrada al cliente y el asiento contable divergirían en el mismo caso que este requirement corrige. Esto aplica en cualquier dirección de documento (`out_invoice`, `in_invoice`, `out_refund`, `in_refund`), independientemente del signo de `direction_sign`.

Ninguna línea de producto puede tener monto negativo (ni siquiera para representar un descuento): las líneas que comparten un impuesto son siempre positivas y su contribución por línea se suma tal cual.

Cuando `record` es un registro virtual (`NewId`, típico de un onchange en vivo sobre un borrador todavía no guardado), el sistema NO DEBE (SHALL NOT) aplicar esta corrección: no existe ningún asiento real que igualar todavía, y `record.line_ids` puede reflejar el estado de un paso de onchange ANTERIOR (ej. el usuario cambió la moneda del documento y luego el precio de una línea, dentro del mismo borrador sin guardar entre medio) en vez del precio actual. Sin este resguardo, el `tax_amount` recién calculado por el core para el precio actual quedaría pisado por el monto obsoleto de esas líneas, congelando el widget de totales en un valor que no corresponde a lo que el usuario está viendo en pantalla.

#### Scenario: Onchange en vivo sobre un borrador duplicado no pisa el monto fresco con líneas obsoletas

- **GIVEN** una factura duplicada de otra ya posteada, con la moneda del documento cambiada y luego el precio de una línea editado, todo dentro del mismo borrador sin guardar
- **WHEN** `_fix_tax_amount_for_round_per_line` se ejecuta sobre ese registro virtual (`NewId`), antes de cualquier guardado
- **THEN** el método retorna sin modificar `res`, dejando el `tax_amount` que el core ya calculó para el precio actual

#### Scenario: Dos líneas con el mismo impuesto, método de la máquina fiscal

- **GIVEN** una compañía VEF con alterna USD, `round_per_line`, y una tasa de 803,34 VEF por USD
- **AND** una factura en USD con dos líneas de 11,16 USD cada una, ambas con IVA 16%
- **WHEN** se calcula la línea de impuesto consolidada
- **THEN** el impuesto total es 2.868,88 VEF (1.434,44 + 1.434,44, cada uno redondeado por línea), y no 2.868,89 VEF (bases sumadas y redondeadas una sola vez)

#### Scenario: El widget de totales y el PDF coinciden con lo posteado, en cualquier dirección de documento

- **GIVEN** una factura con `round_per_line`
- **WHEN** se lee `amount_tax`/`tax_totals` (lo que muestra el formulario y el reporte impreso) de una factura de venta (`out_invoice`), una de compra (`in_invoice`) o una nota de crédito (`out_refund`)
- **THEN** el monto coincide con la suma de `balance`/`amount_currency` de las líneas de impuesto reales ya posteadas, en las tres direcciones (`test_43`/`test_44`/`test_45` de `test_multi_currency_rounding.py`)

#### Scenario: Dos líneas positivas bajo el mismo impuesto en ambos modos

- **GIVEN** una factura con dos líneas positivas bajo el mismo impuesto
- **WHEN** se calcula el impuesto en `round_per_line` y en `round_globally`
- **THEN** cada modo coincide con su propia fórmula esperada (`test_31b_two_lines_same_tax_both_rounding_modes`)

### Requirement: Un impuesto encadenado (`include_base_amount`) suma su propio monto a la base del siguiente impuesto de la misma línea

Cuando un impuesto tiene `include_base_amount=True`, el sistema DEBE (MUST) sumar el monto de ese impuesto -- ya calculado para esa misma línea de producto -- a la base de los impuestos siguientes de la misma línea antes de calcularlos, tanto en `round_per_line` como en `round_globally`. Ese monto DEBE (MUST) derivarse exclusivamente de valores ya calculados en el mismo ciclo (`extra_base_by_line_id`, alimentado con montos frescos por línea), y NO DEBE (SHALL NOT) leerse de `base_line['tax_details']` del motor de impuestos del core: esa estructura usa una tasa interna que puede estar tan desactualizada como `record.balance` en este mismo ciclo -- leer de ahí se probó durante el desarrollo y produjo una regresión verificable en la suite de tests. Los repartition lines se procesan ordenados por `tax.sequence`, para que el impuesto que encadena se calcule antes que su dependiente.

#### Scenario: Impuesto A (10%, encadenado) seguido de Impuesto B (5%)

- **GIVEN** una factura con dos líneas de producto, cada una con el Impuesto A (10%, `include_base_amount=True`) y el Impuesto B (5%)
- **WHEN** se calcula el Impuesto B en `round_per_line`
- **THEN** la base de cada línea para el Impuesto B incluye el monto del Impuesto A ya calculado para esa misma línea, y el total del Impuesto B difiere del que resultaría de calcularlo sobre la base sin el Impuesto A sumado

### Requirement: El alcance del redondeo por línea se limita a impuestos `percent`

El sistema DEBE (MUST) corregir el redondeo por línea (`round_per_line`) únicamente para impuestos con `amount_type == 'percent'`, incluidos los impuestos hijos `percent` de un impuesto `group` (el motor de Odoo los expande a cálculos individuales antes de generar las líneas contables, así que cada hijo ya pasa por el mismo camino que un `percent` suelto). El sistema NO DEBE (SHALL NOT) extender esta corrección a otros `amount_type` (`fixed`, `division`, `code`), aunque `division` presente el mismo tipo de descuadre que tenía `percent` antes de este fix -- es una decisión de negocio/alcance: en la localización venezolana no se utiliza ningún tipo de impuesto fuera de porcentual. Verificado con `tax.compute_all()` como oráculo independiente: `fixed` no se ve afectado por el modo de redondeo (no hay base multiplicada por un porcentaje que pueda desalinearse); `division` sí tiene el mismo bug (nativo `round_per_line` dio 1.582,58 Bs cuando el método de la máquina fiscal exige 1.576,33 Bs) y queda sin corregir a propósito.

#### Scenario: Impuesto tipo `division` en `round_per_line`

- **GIVEN** una factura con un impuesto tipo `division` y `round_per_line`
- **WHEN** se compara el monto posteado contra el método de la máquina fiscal (`tax.compute_all()` línea por línea)
- **THEN** el sistema no garantiza que coincidan -- descuadre conocido y sin corregir, aceptado porque este tipo de impuesto no se usa en Venezuela

#### Scenario: Impuesto tipo `fixed`

- **GIVEN** una factura con un impuesto tipo `fixed` (monto plano por unidad)
- **WHEN** se compara el resultado entre `round_per_line` y `round_globally`
- **THEN** el resultado es idéntico en ambos modos

### Requirement: Una compañía nueva nace con `round_per_line`; una compañía ya existente al instalar/actualizar el módulo NO se migra

La normativa de máquinas fiscales de Venezuela exige el método de redondeo por línea. El sistema DEBE (MUST) usar `'round_per_line'` como valor por defecto de `tax_calculation_rounding_method` en `res.company` (sobreescribiendo el default `'round_globally'` heredado de `account`) para cualquier compañía CREADA después de instalar/actualizar `l10n_ve_accountant`.

Este default NO DEBE (SHALL NOT) migrar retroactivamente compañías que ya existían al momento de instalar o actualizar el módulo: la columna ya fue poblada por `account` antes de que este default cargue en el registro, y una actualización de módulo no re-ejecuta el default sobre filas existentes. Este alcance -- solo compañías nuevas, sin migración retroactiva de las existentes -- es una decisión de negocio: por petición de los superiores, el encargado de la vertical (Saul Ortega) mantiene este alcance, no es un gap pendiente de resolver.

#### Scenario: Compañía nueva creada con el módulo ya instalado

- **GIVEN** `l10n_ve_accountant` instalado
- **WHEN** se crea una nueva `res.company` sin declarar `tax_calculation_rounding_method` explícitamente
- **THEN** su `tax_calculation_rounding_method` SHALL ser `'round_per_line'`

#### Scenario: Compañía ya existente al instalar o actualizar el módulo

- **GIVEN** una compañía ya existente con `tax_calculation_rounding_method = 'round_globally'`
- **WHEN** se instala o actualiza `l10n_ve_accountant`
- **THEN** su valor SHALL permanecer sin cambios (`round_globally`), sin ninguna migración automática

### Requirement: Desglose por línea de factura en moneda de la compañía

El sistema DEBE (MUST) exponer, por cada línea de producto de una factura, un desglose en la moneda de la compañía (`account.move.company_currency_line_totals`, JSON indexado por id de línea) con precio unitario, cantidad, subtotal sin impuesto, subtotal con impuesto, monto de impuesto, monto y tipo de descuento, e impuestos aplicados (id, nombre, si el impuesto está incluido en el precio). El subtotal y el monto de impuesto de cada línea DEBEN (MUST) reconciliar exactamente con el `balance` real posteado en el asiento -- nunca una conversión de moneda independiente que pueda diferir del asiento por redondeo.

Cuando varias líneas comparten un mismo impuesto, su monto de impuesto DEBE (MUST) repartirse proporcionalmente al `balance` de cada línea, sin perder ni inventar ninguna unidad de la moneda. Los impuestos de tipo `group` DEBEN (MUST) resolverse por su jerarquía completa de impuestos hijos, no solo por coincidencia directa con `tax_ids` de la línea.

#### Scenario: Factura en moneda distinta a la de la compañía

- **WHEN** se crea una factura en USD o EUR con líneas de producto e impuestos
- **THEN** `company_currency_line_totals` contiene, para cada línea, los montos equivalentes en la moneda de la compañía, y la suma de esos montos coincide exactamente con los `balance` de las líneas de producto e impuesto del asiento

#### Scenario: Varias líneas bajo el mismo impuesto

- **WHEN** tres o más líneas de producto comparten la misma tasa de impuesto
- **THEN** el monto de impuesto de cada línea es proporcional a su propio `balance`, y la suma de los montos por línea coincide exactamente con el `balance` de la línea de impuesto del asiento

#### Scenario: Impuesto de tipo grupo

- **WHEN** una línea lleva un impuesto compuesto (`amount_type='group'`) con varios impuestos hijos
- **THEN** el monto de impuesto de la línea incluye la suma de todos los impuestos hijos del grupo, no se descarta

### Requirement: El widget de pagos no falla con registros sin guardar

`_get_all_reconciled_invoice_partials` DEBE (MUST) devolver el resultado del núcleo sin consultar los asientos de diferencial en moneda alterna cuando el registro no tiene id de base de datos (`self._origin.id` vacío, por ejemplo un `account.move` nuevo en el formulario).

#### Scenario: Factura nueva sin guardar

- **WHEN** se evalúa el widget de pagos de un `account.move` aún sin guardar
- **THEN** no se lanza ningún error y no se agrega ninguna fila sintética

### Requirement: Sin página "Foreign currency" ni grupo de visibilidad en la factura

El formulario de `account.move` NO DEBE (MUST NOT) incluir la página `foreign_currency` ni el widget `account-tax-foreign-totals-field`, y el grupo `l10n_ve_accountant.group_foreign_currency_view_accountant` NO DEBE (MUST NOT) existir (eliminados por ti-83943: la página era invisible en la práctica y el grupo solo gobernaba su visibilidad). Los montos y la tasa alternos siguen disponibles en las líneas, en las vistas de lista y en `tax_totals` (claves `*_foreign_currency`), que no dependen de esa página. El widget `account-tax-foreign-totals-field` permanece registrado en el frontend pero ningún formulario lo usa.

#### Scenario: Formulario de factura con moneda alterna configurada

- **WHEN** se obtiene el formulario de `account.move` en una compañía con `foreign_currency_id`
- **THEN** no existe `//page[@name='foreign_currency']` ni el widget `account-tax-foreign-totals-field`, y el grupo no existe (`test_no_foreign_currency_page`)

### Requirement: El descuento de una línea de factura pasa por `_get_effective_discount_percent()`

`account.move.line._get_effective_discount_percent()` DEBE (MUST) devolver el porcentaje de descuento que realmente se aplica a la línea (por defecto `discount or 0.0`) y ser la única fuente que lean el cálculo de impuestos de la línea (override de `account.tax._prepare_base_line_for_taxes_computation`, que asigna `discount` solo cuando el registro es un `account.move.line`), `_compute_foreign_subtotal`, `company_currency_line_totals`, `detailed_amounts` y la reconstrucción del apunte de las líneas con impuesto de precio incluido (`_price_included_split`). Un módulo que descuenta a través de un campo propio DEBE (MUST) extender solo este método. Sin ninguna extensión el comportamiento es idéntico al de leer `discount`. `l10n_ve_deductible` lo extiende; `discount_fixed` de `l10n_ve_invoice` mantiene su propio override.

#### Scenario: Módulo con descuento propio

- **WHEN** un módulo extiende `_get_effective_discount_percent()` para devolver su porcentaje en una línea con `discount = 0`
- **THEN** el subtotal, el total, el apunte, el subtotal en moneda alterna, el desglose en moneda de la compañía y el detalle de importes de esa línea usan ese porcentaje

### Requirement: `_sync_tax_lines` resincroniza los apuntes cuando cambian los campos de `_get_base_line_sync_extra_fields()`

`account.move._get_base_line_sync_extra_fields()` DEBE (MUST) devolver los campos de línea de factura, además de los de agrupación, cuyo cambio obliga a `_sync_tax_lines` a resincronizar los apuntes (por defecto `price_unit`, `quantity` y `discount`). Un módulo que altera los importes de la línea con un campo propio DEBE (MUST) añadirlo extendiendo este método; de lo contrario, cambiar solo ese campo en una factura guardada no actualizaría los apuntes.

#### Scenario: Cambia solo el campo propio de un módulo

- **WHEN** en una factura guardada cambia únicamente el campo que un módulo añadió a `_get_base_line_sync_extra_fields()`
- **THEN** los apuntes de las líneas de producto se resincronizan con el nuevo importe

### Requirement: No se puede confirmar un pago con importe cero

`account.payment.action_post` DEBE (MUST) lanzar `UserError` cuando algún pago a confirmar tiene importe cero (según la precisión de su moneda), antes de generar o publicar el asiento.

#### Scenario: Confirmar un pago con importe 0.0

- **WHEN** se confirma desde la vista de pagos un pago cuyo importe es 0.0
- **THEN** se lanza un `UserError` y el pago permanece en borrador

#### Scenario: Confirmar un pago con importe mayor a cero

- **WHEN** se confirma un pago con importe mayor a cero
- **THEN** el pago se confirma con normalidad

#### Scenario: Registrar pago por wizard en divisa cuyo importe convertido redondea a 0.0

- **GIVEN** una factura en Bs cuyo saldo, convertido a USD, es menor a 0,01 USD
- **WHEN** se registra el pago con `account.payment.register` en un diario USD con IGTF
- **THEN** se lanza un `UserError` que indica la moneda y que el importe convertido es menor a la unidad mínima
- **AND** no se crea ni concilia ningún pago, y la factura conserva su saldo

#### Scenario: Cierre de sesión POS con neto cero

- **WHEN** el cierre de sesión POS crea el pago agrupado de un método de banco cuyo neto es 0 (contexto `from_pos`)
- **THEN** la guarda no aplica y la sesión puede cerrarse
### Requirement: Un pago no puede tener fecha futura

La fecha de un pago (`account.payment.date`) y la fecha del asistente de registrar pago
(`account.payment.register.payment_date`) NO PUEDEN (MUST NOT) ser posteriores a `fields.Date.context_today` (zona
horaria del usuario). La validación es una constraint de guardado, de modo que aplica al crear y al escribir desde el
formulario de pagos, desde el asistente y desde cualquier otro flujo. Ticket #15682.

#### Scenario: Pago con fecha de hoy o pasada

- **WHEN** se crea un pago con fecha de hoy o anterior
- **THEN** se crea con normalidad

#### Scenario: Pago con fecha futura desde el formulario

- **WHEN** se crea un pago con fecha posterior a hoy, o se cambia la fecha de un pago existente a una fecha posterior a hoy
- **THEN** se lanza un error de validación y no se guarda

#### Scenario: Asistente de registrar pago con fecha futura

- **WHEN** se abre el asistente de registrar pago y se fija una fecha posterior a hoy
- **THEN** se lanza un error de validación antes de crear ningún pago

### Requirement: Las fechas de tasa de facturas, asientos y pagos son las del usuario

Todo cálculo de tasa o conversión de `account.move` y `account.payment` que use una fecha de respaldo (`invoice_date`, `date` o `l10n_ve_conversion_date` vacíos) DEBE (MUST) usar `fields.Date.context_today`, nunca `fields.Date.today()`. Las facturas, asientos y pagos creados sin fecha explícita ya toman su fecha de `invoice_date_display` / `date`, que usan `context_today`, y DEBEN (MUST) seguir haciéndolo.

#### Scenario: Factura, asiento o pago a las 8:30 pm en Caracas

- **WHEN** se crea una factura de venta o compra, un asiento o un pago sin fecha explícita a las 00:30 UTC del día siguiente, con tasa del día del usuario y no del día UTC
- **THEN** el documento toma la tasa del día del usuario y no se lanza error de tasa

#### Scenario: Asiento con fecha contable distinta de hoy

- **WHEN** se crea un asiento (`entry`) con `date` pasada o futura, hay tasa para esa fecha y no la hay para el día de hoy
- **THEN** el asiento toma la tasa de su `date`; la consulta de tasa del `create` usa `date` en los asientos y `invoice_date` (o el «hoy» del usuario) en los demás documentos

### Requirement: Los campos de tasa viajan en el formulario de la factura

El formulario de `account.move` DEBE (MUST) incluir `foreign_rate` y `foreign_inverse_rate` ocultos (`invisible="1"`) con `force_save="1"`, para que el onchange de `invoice_date` / `invoice_date_display` los recalcule en el formulario y lo calculado sea lo que se guarda. Ticket #16148.

#### Scenario: Cambio de la fecha en el formulario

- **WHEN** se cambia la fecha de una factura (nueva o guardada en borrador) desde el formulario
- **THEN** el formulario ya muestra la tasa de esa fecha y al guardar se persiste esa misma tasa

#### Scenario: Borrador que vuelve a su fecha original

- **WHEN** en un borrador ya guardado la fecha se cambia y se devuelve a la original dentro del mismo formulario
- **THEN** la tasa vuelve a la que el documento ya tenía y no se recalcula con la tasa actual del día

### Requirement: La fecha tasa de la factura la fija la configuración al crearla

La fecha tasa (`invoice_date`, "Rate Date") es la única que determina la tasa de la factura; la configuración solo decide qué fecha se le pone al crearla desde una orden y si queda bloqueada. Con el ajuste "usar la tasa de la orden en la factura" de su tipo (ventas→`out_invoice`, compras→`in_invoice`) y una sola orden vinculada, la factura nace con la fecha de tasa de la orden y la Rate Date queda en solo lectura con un aviso arriba; sin el ajuste, la factura nace con su propia fecha y se recalcula si esta cambia. `account.move` expone el gancho `_is_rate_date_locked()` (falso por defecto) que ventas implementa para que `_onchange_invoice_date_display` no copie la fecha de la factura a la Rate Date cuando está bloqueada. Activar o desactivar el ajuste NO DEBE (MUST NOT) recalcular ningún documento existente: solo afecta a las facturas que se creen después. `manually_set_rate` no interviene en este flujo y nunca se establece desde él. La vista decide el bloqueo con el ajuste, el tipo de documento y el contador de órdenes vinculadas del core (`sale_order_count` / `purchase_order_count`). Ticket #16148.

#### Scenario: Ajuste desactivado

- **WHEN** el ajuste del tipo de documento no está activo
- **THEN** la tasa sigue a `invoice_date` y se recalcula si esta cambia

#### Scenario: Ajuste activo

- **WHEN** el ajuste está activo y se cambia la fecha de la factura
- **THEN** la Rate Date no se mueve y la tasa sigue siendo la de la orden

#### Scenario: Cambio del ajuste con facturas existentes

- **WHEN** se activa o desactiva el ajuste de la compañía
- **THEN** ninguna factura existente (borrador o publicada) cambia su tasa
### Requirement: Segundo bloque de totales con la moneda alterna cuando el documento está en la moneda de la compañía

El widget `account-tax-ves-totals-field` (segundo bloque de totales de la pestaña principal, debajo del nativo) DEBE (MUST) mostrar los montos de `tax_totals` según la moneda del documento: si `currency_id` es distinta de la moneda de la compañía muestra los montos en VES (`*_currency_ves`); si `currency_id` es la moneda de la compañía muestra los montos en la moneda alterna (`foreign_currency_id`: claves `*_foreign_currency` de subtotal, Total G de cada grupo de impuestos, impuesto y total), formateados con esa moneda. Si el documento está en la moneda de la compañía y la compañía no tiene `foreign_currency_id`, el bloque NO DEBE (MUST NOT) mostrarse. En la vista de factura el grupo contenedor (`o_ve_invoice_totals`) solo se oculta con `currency_id == company_currency_id and not foreign_currency_id`. El widget solo presenta los montos que `_get_tax_totals_summary` ya calcula; no los recalcula (ti-85450). El bloque alterno NO DEBE (MUST NOT) mostrar ningún monto adeudado: el formulario no incluye `amount_residual_company` ("residual amount" / "Importe adeudado" en la moneda de la compañía), con el documento en cualquier moneda. El único monto adeudado visible es el nativo (`amount_residual`). Motivo: `amount_residual_company` está en la moneda de la compañía (VEF) y no corresponde a los montos alternos que calcula `tax_totals` (moneda de referencia), ni necesariamente a la moneda del documento; por ejemplo, con un documento en EUR el bloque alterno está en USD, `amount_residual_company` en VEF y `amount_residual` en EUR, tres monedas distintas, por lo que no se usa en este bloque.

#### Scenario: Factura en la moneda de la compañía con moneda alterna configurada

- **GIVEN** una compañía con moneda VEF y `foreign_currency_id` USD, y una factura en VEF
- **WHEN** se abre la pestaña principal de la factura
- **THEN** debajo de los totales en VEF aparece el bloque con subtotal, Total G, impuesto y total en USD (`total_amount_foreign_currency`), no los montos en VEF (`test_alternate_totals_block`)

#### Scenario: Factura en moneda extranjera

- **GIVEN** una factura en USD en una compañía con moneda VEF
- **WHEN** se abre la pestaña principal de la factura
- **THEN** el bloque inferior muestra los totales en VEF, sin cambios respecto al comportamiento previo (`test_alternate_totals_block`)

#### Scenario: Monto adeudado

- **GIVEN** una factura en cualquier moneda
- **WHEN** se abre la pestaña principal
- **THEN** el bloque alterno solo muestra `tax_totals`; el único monto adeudado es el nativo y `amount_residual_company` no está en el formulario (`test_alternate_totals_block`)

#### Scenario: Compañía sin moneda alterna

- **GIVEN** una factura en la moneda de la compañía y una compañía sin `foreign_currency_id`
- **WHEN** se abre la pestaña principal
- **THEN** el bloque inferior no se muestra

### Requirement: El asiento de base efectivo trae el monto alterno en todas sus líneas

Con la base efectivo activa, el asiento que genera el core al conciliar el pago de una factura (`tax_cash_basis_origin_move_id`) DEBE (MUST) traer el monto alterno (`foreign_debit`, `foreign_credit` y `foreign_balance`) en todas sus líneas, incluidas las de impuesto. Sus líneas `tax` copian el `display_type` de la factura pero nacen con `foreign_balance = 0`, por lo que NO DEBEN (MUST NOT) valorarse con ese saldo: se valoran por `amount_currency` o por la tasa, como el resto de los asientos que no son factura. Las facturas conservan su cálculo.

#### Scenario: Cobro de una factura con impuesto exigible al pagar

- **WHEN** se cobra una factura de 100 USD + 16% de IVA con impuesto exigible al pagar, a tasa 889,5754
- **THEN** el asiento de base efectivo tiene 4 líneas con monto alterno: base 100 USD (débito y crédito) e IVA 16 USD (débito en la cuenta transitoria y crédito en la definitiva)
- **AND** el asiento cuadra en bolívares y en moneda alterna

#### Scenario: Cobro parcial

- **WHEN** se cobra el 50% de la factura
- **THEN** el asiento de base efectivo mueve 8 USD de IVA, también en moneda alterna

### Requirement: El Detalle de ventas agrupa por moneda y cierra en la moneda de la compañía

El reporte Detalle de ventas (`account.invoices.details`) DEBE (MUST) poder imprimirse con facturas y pagos en cualquier combinación de monedas. `_compute_detailed_amounts` DEBE (MUST) formatear cada factura con su propia moneda aunque el campo se calcule por lote. Facturas y pagos se agrupan por moneda dentro de cada plazo y diario; cada grupo lleva su subtotal en esa moneda, sin convertir. El reporte DEBE (MUST) cerrar con el total general de ventas y de pagos en la moneda de la compañía, convertido con la tasa de cada documento (`tax_totals['total_amount']` y `amount_company_currency_signed`). NO DEBE (MUST NOT) sumar montos de monedas distintas en un mismo total. Los pagos incluidos son los publicados (`in_process` y `paid`). Los impuestos y el total de cada documento se leen de `tax_totals` (`tax_amount_currency`, `total_amount_currency`) y `gross_discount_amount` es el bruto menos el descuento.

#### Scenario: Facturas en VEF y USD en el mismo período

- **GIVEN** dos facturas en VEF y dos en USD con IVA 16% publicadas el mismo día
- **WHEN** se imprime el Detalle de ventas
- **THEN** el reporte no falla con `Expected singleton`
- **AND** hay un grupo por moneda, cada uno con su subtotal en esa moneda
- **AND** la última fila "Total Sales" está en la moneda de la compañía y suma cada factura con su tasa

#### Scenario: Pagos en distintas monedas

- **GIVEN** pagos publicados de 2.320 Bs.F, 100 USD y 30 USD en el mismo diario
- **WHEN** se imprime el Detalle de ventas
- **THEN** el diario muestra un subtotal de 130 USD y otro de 2.320 Bs.F
- **AND** "Total Payments" está en la moneda de la compañía y suma los tres con su tasa

#### Scenario: Pago en borrador

- **WHEN** existe un pago en borrador en el período
- **THEN** no aparece en el reporte

#### Scenario: Lote con un asiento sin totales

- **GIVEN** un asiento contable (sin `tax_totals`) y una factura en el mismo recordset, el asiento primero
- **WHEN** se calcula `detailed_amounts` sobre el lote
- **THEN** el asiento queda con `detailed_amounts` vacío y la factura se calcula igual

### Requirement: La unidad tributaria es global

El modelo `tax.unit` NO DEBE (MUST NOT) tener compañía: no define `company_id`
y cada unidad tributaria es visible y utilizable desde cualquier compañía,
porque la UT es un valor nacional publicado por el SENIAT. La migración
19.0.1.0.55 DEBE (MUST) quitar la compañía de las unidades tributarias
existentes (deja `company_id` en `NULL` y sin `NOT NULL` antes de que el ORM
elimine la columna).

#### Scenario: Otra compañía ve la unidad tributaria

- **GIVEN** una unidad tributaria creada con la compañía A activa
- **WHEN** se buscan unidades tributarias con la compañía B como única compañía permitida
- **THEN** la unidad tributaria aparece en el resultado

#### Scenario: Base con unidades tributarias de una compañía

- **GIVEN** una base anterior a 19.0.1.0.55 con unidades tributarias que tienen `company_id`
- **WHEN** se actualiza `l10n_ve_accountant`
- **THEN** las unidades tributarias quedan sin compañía y conservan su valor, fecha y estado

### Requirement: La tarifa de la factura solo cambia con el cliente

Una factura que ya tiene tarifa DEBE (MUST) conservarla al cambiar el diario o la compañía; la tarifa solo DEBE (MUST) recalcularse cuando cambia el cliente, o cuando la tarifa pertenece a una compañía que no es la de la factura ni una de sus padres. La tarifa y la factura DEBEN (MUST) tener la misma divisa, por lo que la moneda y los precios de las líneas no cambian al cambiar el diario.

#### Scenario: Cambio de diario en una factura creada desde un pedido en USD

- **WHEN** una factura en borrador con tarifa USD cambia a un diario sin moneda de otra sucursal, y el cliente web envía también `company_id` y `currency_id`
- **THEN** la tarifa, la moneda (USD) y los precios de las líneas no cambian y el guardado no falla

#### Scenario: Cambio de cliente

- **WHEN** se cambia el cliente de la factura
- **THEN** la tarifa se recalcula con la del nuevo cliente

#### Scenario: Cambio de cliente y luego de diario

- **WHEN** en la misma transacción se cambia el cliente y después el diario
- **THEN** el cambio de diario conserva la tarifa vigente

#### Scenario: Tarifa de una compañía no emparentada

- **WHEN** la tarifa de la factura pertenece a una compañía que no es la de la factura ni una de sus padres
- **THEN** la tarifa se recalcula

### Requirement: El diario de la factura se muestra siempre

El campo Diario de la factura DEBE (MUST) mostrarse siempre (`show_journal` verdadero), aunque la compañía tenga un solo diario adecuado para el tipo de documento, porque define la serie, el libro fiscal y la numeración.

#### Scenario: Factura nueva con un solo diario

- **GIVEN** una compañía con un solo diario de ventas
- **WHEN** se abre el formulario de una factura de cliente nueva
- **THEN** el diario se muestra y se puede asignar

#### Scenario: Factura guardada con un solo diario

- **GIVEN** una compañía con un solo diario de compras
- **WHEN** se guarda una factura de proveedor
- **THEN** la factura guardada sigue mostrando el diario

### Requirement: Aviso de periodo bloqueado al crear un pago

Antes de publicar un pago cuya fecha viola un bloqueo contable, el sistema DEBE (MUST) mostrar la fecha de bloqueo, la fecha en que se publicará y el monto, usando el mismo cálculo de Odoo (`_get_accounting_date`) y respetando las excepciones de bloqueo del usuario.

#### Scenario: Pago en borrador con la fecha en un periodo bloqueado

- **WHEN** el usuario confirma desde el botón un pago cuya fecha está bloqueada
- **THEN** se abre un diálogo con la fecha real de publicación; al confirmar se publica en esa fecha y queda una nota en el chatter; al volver no se publica

#### Scenario: Usuario con excepción de bloqueo

- **WHEN** el usuario tiene una excepción vigente para ese bloqueo
- **THEN** no hay aviso y el pago se publica en su fecha

#### Scenario: Publicación desde código

- **WHEN** el pago se publica sin el contexto del botón
- **THEN** no se abre el diálogo; si la fecha cambia, queda la nota en el chatter

### Requirement: Diferencial cambiario visible antes de guardar

Los cruces iniciados desde el wizard de pago, el pago múltiple, «Agregar» en la factura y la conciliación bancaria DEBEN (MUST) mostrar el diferencial exacto (nativo y alterno), su documento, diario y fecha antes de guardarlo, y solo guardarlo si al aplicar sale idéntico a lo mostrado.

#### Scenario: Cruce sin diferencial

- **WHEN** el cruce no crea diferencial ni cambia la fecha
- **THEN** se guarda directo, sin wizard

#### Scenario: Cruce con diferencial

- **WHEN** el cruce crea un diferencial
- **THEN** no se guarda nada y se muestra el monto; al confirmar se aplica y el asiento creado es el mostrado

#### Scenario: Cambió desde que se mostró

- **WHEN** al aplicar el diferencial ya no es el mostrado
- **THEN** no se guarda y se vuelve a mostrar el nuevo resultado

### Requirement: Módulos que envían a otro sistema durante el ensayo

El ensayo y la vista previa DEBEN (MUST) dejar una marca en el cursor que cualquier módulo consulta con `account.move._l10n_ve_skip_external()` antes de enviar algo a otro sistema (pagos, números fiscales, documentos digitales). Si la marca está, el módulo NO DEBE enviar. Si el ensayo se iba a conservar y algún módulo omitió un envío, se DEBE deshacer y ejecutar de verdad sin la marca. Los documentos del cruce DEBEN (MUST) bloquearse antes del savepoint para que nadie los cambie entre el ensayo y la ejecución real.

#### Scenario: Pago sin nada que avisar con un módulo que envía

- **WHEN** el ensayo no trae revisión y un módulo omitió su envío
- **THEN** se deshace, se ejecuta de verdad y el módulo envía una sola vez, solo lo que queda guardado

#### Scenario: Revisión y confirmación con un módulo que envía

- **WHEN** el pago, «Agregar» o la conciliación bancaria muestran la revisión y luego se confirma
- **THEN** ninguno de los ensayos envía y solo la ejecución real envía

#### Scenario: Vista previa de anticipos en Mixto

- **WHEN** se abre el wizard de cruce de anticipos
- **THEN** la vista previa de las dos opciones no envía nada

#### Scenario: Sin módulos que envían

- **WHEN** ningún módulo consulta la marca
- **THEN** el ensayo conservado es la ejecución real y no se repite

#### Scenario: Otro usuario cambia los documentos entre el ensayo y la ejecución real

- **WHEN** otro usuario intenta escribir en los mismos documentos mientras se repite el ensayo
- **THEN** espera hasta el commit; los demás documentos no se bloquean

### Requirement: Fechas que Odoo mueve en los asientos de un pago o un cruce

Las revisiones del pago (wizard de la factura y pago múltiple), de «Agregar», de la conciliación bancaria y del wizard de anticipos DEBEN (MUST) avisar, antes de guardar, cada asiento cuya fecha mueve Odoo (`_get_accounting_date`), con el diario, la fecha original, la fecha en que se publicará y el motivo: el período bloqueado (con sus fechas de bloqueo) o la secuencia del diario: un asiento de un mes o año anterior al actual va al último día de ese período, y en un diario que no es de ventas un asiento con fecha anterior dentro del período en curso va a hoy (el asiento de diferencial toma siempre la fecha que calcula Odoo estándar). Solo se avisan las fechas que quedan en un asiento creado de verdad; si ninguna se mueve, no hay aviso de fecha.

#### Scenario: Pago en un período bloqueado

- **WHEN** se crea desde la factura un pago con fecha en un período bloqueado
- **THEN** la revisión nombra el diario del banco, la fecha del pago y la fecha en que se publicará

#### Scenario: Cruce de anticipo con el período de la factura bloqueado

- **WHEN** se aplica un anticipo en Bs a una factura cuyo período se bloqueó después de publicarla
- **THEN** cada asiento del cruce cuya fecha se mueve aparece en el aviso con su fecha real, y es la fecha con la que queda

#### Scenario: Nada se mueve

- **WHEN** «Agregar» cruza con un asiento de hoy, aunque los documentos sean de un período bloqueado
- **THEN** no hay aviso de fecha y el diferencial queda con la fecha mostrada

#### Scenario: Fecha anterior dentro del período en curso

- **WHEN** un asiento de un diario que no es de ventas, con secuencia mensual o anual, tiene una fecha anterior a hoy dentro del período en curso
- **THEN** el aviso dice que se publicará hoy, con la fecha original y la de hoy

### Requirement: Ubicación de la revisión en el wizard de pago

En el wizard de pago los avisos (período bloqueado, diferencial y fechas movidas) DEBEN (MUST) ir arriba, y la sección «Revisar antes de crear el pago» DEBE (MUST) ir debajo de los campos nativos, justo antes de los botones. En el wizard de pago no hay casilla: con la revisión en pantalla el botón pasa a ser «Confirmar pago», y confirma solo el resultado mostrado (monto, diferencial y fechas); si cambia, se muestra de nuevo. En la revisión de «Agregar» y de la conciliación bancaria y en el wizard de anticipos la casilla de confirmación DEBE (MUST) quedar en la misma línea que su texto, fuera de la grilla del grupo. La sección va dentro de un `div`, no como `<group>` suelto bajo `<form>`, para no correr los xpath posicionales de otros módulos (`//form/group/group[1]` de `l10n_ve_igtf`).

#### Scenario: Pago con revisión

- **WHEN** al pulsar «Crear pago» el wizard vuelve con la revisión
- **THEN** los avisos están arriba, los campos nativos en medio y la revisión al final, antes de «Confirmar pago»

### Requirement: Traducciones es_VE de los textos del cambio

Todo texto que agrega este cambio frente a su base (mensajes, campos, ayudas, vistas y JS) DEBE (MUST) tener traducción en el `es_VE.po` de su módulo. Se verifica exportando la plantilla de cada módulo con el código del cambio y con el de la base y comparando los `msgid` que solo existen en el cambio.

#### Scenario: Texto nuevo sin traducción

- **WHEN** la plantilla del cambio tiene un `msgid` que no está en la de la base
- **THEN** el `es_VE.po` del módulo lo traduce, y con `-u <módulo> --load-language=es_VE --i18n-overwrite` el texto sale en español

### Requirement: La importación de facturas valida la tasa de cambio

Al importar facturas desde el asistente de importación, la Tasa de cambio (`invoice_currency_rate`) DEBE (MUST) ser una tasa registrada, y si no lo es, la importación DEBE bloquearse. En una factura en la moneda de la compañía la tasa debe ser 1. En otra moneda debe coincidir con la tasa registrada en la fecha de la factura. También DEBE existir una tasa registrada en esa fecha para la moneda de la factura y para la moneda alterna de la compañía. Una celda de tasa vacía se toma como la tasa registrada.

#### Scenario: Factura en la moneda de la compañía con tasa distinta de 1

- **GIVEN** un archivo con una factura en Bs y la Tasa de cambio 349,9272
- **WHEN** se pulsa Probar o Importar en el asistente
- **THEN** aparece el aviso «La Tasa de cambio (349.9272) debe ser 1…» y no se crea ninguna factura

#### Scenario: Factura en otra moneda con una tasa que no es la registrada

- **GIVEN** una factura en USD con una tasa que no corresponde a la registrada en su fecha
- **WHEN** se importa
- **THEN** el aviso muestra la tasa registrada y no se crea ninguna factura

#### Scenario: Compañía en USD y factura en Bs con una tasa cercana a la registrada

- **GIVEN** una compañía en USD con Bs como moneda alterna y la tasa 349,9272 registrada en la fecha de la factura
- **WHEN** se importa una factura en Bs con la Tasa de cambio 349,90
- **THEN** la importación se bloquea: la tasa y su inversa deben coincidir con las registradas con la precisión «Tasa», sea cual sea la moneda de la compañía

#### Scenario: Falta la tasa del día

- **GIVEN** una factura cuya fecha no tiene tasa registrada para su moneda o para la moneda alterna
- **WHEN** se importa
- **THEN** el aviso pide registrar la tasa y no se crea ninguna factura

#### Scenario: Varias facturas y una sola con problema

- **GIVEN** un archivo con dos facturas y solo la primera con la tasa mal
- **WHEN** se pulsa Probar
- **THEN** el aviso señala solo la fila de la primera, y no se importa ninguna

#### Scenario: Celda vacía o sin columna

- **WHEN** la columna de tasa está vacía o no existe
- **THEN** la factura toma la tasa registrada (1 en la moneda de la compañía)

### Requirement: El asistente de importación no ofrece los campos de moneda alterna calculados

En facturas y sus líneas, el asistente de importación NO DEBE (MUST NOT) ofrecer:
- los campos `foreign_*`, salvo `foreign_debit_adjustment` y `foreign_credit_adjustment`;
- `manually_set_rate`, `last_foreign_rate` y `not_foreign_recalculate`;
- los `l10n_ve_exchange_foreign_*`.

Esos campos se calculan a partir de los montos nativos o solo los asigna el código.

#### Scenario: Columna de un campo alterno calculado

- **GIVEN** un archivo con la columna `invoice_line_ids/foreign_price`
- **WHEN** se carga en el asistente
- **THEN** la columna queda sin campo asociado, y la factura importada tiene los montos alternos calculados

#### Scenario: Otros modelos

- **WHEN** se importa un modelo distinto de facturas y apuntes
- **THEN** sus campos `foreign_*` se siguen ofreciendo

### Requirement: Los asientos que no son facturas cuadran en moneda alterna

En un asiento que no es factura, los apuntes que valoran su balance a la tasa (rama de conversión de `_get_non_invoice_foreign_value`) DEBEN (MUST) sumar en la moneda alterna el redondeo de su total exacto. La diferencia entre la suma de sus valores redondeados y ese redondeo DEBE (MUST) repartirse de a una unidad de la moneda alterna entre los apuntes que pueden absorberla, empezando por los que más perdieron al redondear (mayor resto).

NO DEBEN (MUST NOT) absorber la diferencia los apuntes de banco o caja, CxC, CxP, cuentas de anticipo, las cuentas del diario (principal, transitoria, pagos o cobros pendientes) ni las de origen y destino del pago, porque su monto alterno se concilia contra la factura o el extracto. La decisión va por el papel de la cuenta y no por la marca `reconcile`: una cuenta de gasto, ingreso o diferencial cambiario marcada como conciliable sí puede absorberla. Si ningún apunte puede absorberla, el asiento DEBE (MUST) quedar como estaba.

Las líneas en la moneda alterna, con ajuste manual o con `not_foreign_recalculate` DEBEN (MUST) conservar su monto y no entran al reparto: si su valor viene de otra tasa, la diferencia es real y DEBE (MUST) quedar a la vista. Los importes en la moneda de la compañía NO cambian. Al cambiar el debe, el haber, la cuenta, el ajuste manual o `not_foreign_recalculate` de un apunte, el reparto DEBE (MUST) recalcularse con todos los apuntes del asiento.

#### Scenario: Asiento con tres débitos y un crédito

- **WHEN** a 40 Bs/USD se registra un asiento manual con tres débitos de 10,21 Bs y un crédito de 30,63 Bs
- **THEN** dos débitos quedan en 0,26 USD, uno en 0,25 USD, el crédito en 0,77 USD y el asiento cuadra en USD

#### Scenario: Asiento ya cuadrado

- **WHEN** la suma de los alternos redondeados ya es igual al redondeo del total exacto
- **THEN** ningún apunte cambia

#### Scenario: Pago con diferencia cancelada contra una cuenta conciliable

- **GIVEN** una cuenta de pérdida en diferencial cambiario marcada como conciliable, como en el plan `l10n_ve`
- **WHEN** a 40 Bs/USD una factura de 20,59 Bs se paga con 10,30 Bs y la diferencia de 10,29 Bs se cancela contra esa cuenta
- **THEN** el banco queda en 0,26 USD, la CxC en 0,51 USD, la diferencia en 0,25 USD, el asiento cuadra en USD y al conciliar no se crea un asiento de diferencia en cambio

#### Scenario: Pago de más con la ganancia en una cuenta conciliable

- **WHEN** a 40 Bs/USD una factura de 20,59 Bs se paga con 31,01 Bs y la diferencia de 10,42 Bs va a una cuenta de ganancia en diferencial conciliable
- **THEN** el banco queda en 0,78 USD, la CxC en 0,51 USD y la ganancia en 0,27 USD

#### Scenario: Banco y CxC conservan su conversión

- **WHEN** un asiento tiene banco 10,30 Bs y gasto 10,29 Bs contra CxC 20,59 Bs a 40 Bs/USD
- **THEN** el banco queda en 0,26 USD y la CxC en 0,51 USD aunque sea la que más perdió al redondear, y el gasto absorbe el céntimo (0,25 USD)

#### Scenario: Ningún apunte puede absorber la diferencia

- **WHEN** todos los apuntes valorados a la tasa son de banco o CxC
- **THEN** cada uno conserva su conversión y el asiento queda como estaba

#### Scenario: Línea fija de otra tasa

- **WHEN** dos débitos de 1.800 Bs se valoran a la tasa y el crédito trae 100,00 USD fijos en la moneda alterna
- **THEN** los débitos suman 90,00 USD, el crédito sigue en 100,00 USD y la diferencia no se esconde

#### Scenario: Quitar un ajuste manual

- **WHEN** se quita el ajuste manual de un apunte del asiento
- **THEN** se recalcula el reparto de todos los apuntes y el asiento vuelve a cuadrar en USD

#### Scenario: Línea excluida del recálculo

- **WHEN** un apunte tiene `not_foreign_recalculate` y cambian los ajustes de los demás
- **THEN** su monto alterno no cambia

### Requirement: El diferencial cambiario alterno cuadra el libro alterno con un solo método

`l10n_ve_accountant` SHALL calcular el diferencial alterno como el neto alterno consumido de las dos líneas conciliadas
(cada una con su alterno fijo), sin excluir las facturas en moneda alterna, y escribirlo en el asiento nativo si el
core crea uno o en un asiento alterno independiente si no. La diferencia SHALL ser la misma con los módulos de
diferencial por nota de débito/crédito (`l10n_ve_exchange_difference`).

#### Scenario: Pago en Bs contra factura en USD

- **WHEN** un pago normal en Bs cierra una factura en USD con otra tasa
- **THEN** el libro alterno de la cuenta por cobrar/pagar queda en 0,00 y la diferencia queda en un asiento alterno independiente (Bs 0,00) si el core no creó diferencial nativo.

#### Scenario: Cruce de anticipo con redondeo de IGTF

- **THEN** Las líneas de redondeo de IGTF (cuentas de diferencia por redondeo de cliente/proveedor) siguen siendo solo en Bs y con alterno 0,00; el cruce balancea siempre y no afecta el neto alterno.

#### Scenario: Factura en USD, pago en VEF con alterno propio distinto

- **GIVEN** una factura de 21,64 USD (20.003,01 VEF) y un pago normal de 20.003,01 VEF cuyo alterno quedó en 22,49 USD (tasa de su fecha)
- **WHEN** se concilian y el widget valora el pago a la fecha mayor
- **THEN** los VEF cuadran exactos y no se crea asiento nativo
- **AND** se crea un asiento solo alterno por la diferencia de 0,85 USD y el alterno de la cuenta por cobrar queda en 0,00

### Requirement: Pagar toda la deuda en moneda de la compañía salda también la deuda en divisa

Cuando un pago en la moneda de la compañía cubre todo lo que una factura en divisa debe en esa moneda, a la tasa de la propia factura, la conciliación DEBE (MUST) saldar también todo lo que la factura debe en su moneda, aunque los dos saldos no se conviertan entre sí por el redondeo por línea (ticket 17315). Con otra tasa, o si el pago no cubre todo el saldo, DEBE (MUST) aplicarse la conversión nativa.

#### Scenario: Dos líneas redondeadas por línea

- **WHEN** una factura en USD por 4,00 debe 3.791,06 Bs a la tasa 950,0484 y se pagan 3.791,06 Bs a esa tasa
- **THEN** la factura queda pagada, sin saldo en Bs ni en USD
- **AND** el sistema DEBE (MUST) dejar en cero el diferencial cambiario en la moneda de la compañía y en la de la factura
- **AND** el sistema DEBE (MUST) publicar un asiento que solo mueve la moneda alterna, para cerrar la diferencia de 0,01 entre el monto alterno de la factura (4,00) y el del pago (3,99), aunque la moneda alterna sea la misma de la factura

### Requirement: Un crédito en la moneda de la compañía se consume completo

Cuando un pago o un cruce de anticipo en la moneda de la compañía es menor que lo que debe una factura en divisa, la conciliación DEBE (MUST) consumirlo por su monto exacto en la moneda de la compañía, aunque su equivalente en divisa se redondee. Todo el diferencial cambiario DEBE (MUST) quedar del lado de la factura, en un solo documento, el mismo que anuncia la conciliación.

#### Scenario: Anticipo en Bs aplicado con «Histórico»

- **WHEN** un anticipo de 9.000 Bs (10,12 USD a su tasa de 889,2553) se aplica con «Histórico» a una factura de 30 USD a la tasa 924,3534
- **THEN** el anticipo queda conciliado por los 9.000 Bs, sin saldo abierto
- **AND** el sistema DEBE (MUST) crear una sola nota de crédito de 354,46 Bs (10,12 × 924,3534 − 9.000), la misma que muestra la conciliación, desde la factura y desde Apuntes contables
- **AND** el sistema NO DEBE (MUST NOT) crear una segunda nota por los 0,74 Bs de redondeo

### Requirement: Impuesto fijo expresado en moneda de la compañía

En compañías con país fiscal Venezuela, el monto de un impuesto de tipo fijo SHALL interpretarse en la moneda de la compañía y convertirse con la tasa del documento, tanto a la moneda del documento como a la moneda alterna. La línea de impuesto en moneda de la compañía SHALL conservar el monto exacto (cantidad × monto del impuesto), salvo que el usuario haya escrito a mano el monto en la moneda del documento.

#### Scenario: Factura en moneda extranjera

- **GIVEN** una compañía en VEF con moneda alterna USD, tasas USD 500 y EUR 600, y un impuesto fijo de 100 Bs
- **WHEN** se factura una cantidad de 10 en EUR
- **THEN** el impuesto fijo es 1,67 EUR, 1.000,00 VEF y 2,00 USD, y el asiento cuadra en las dos monedas (`test_third_currency_invoice`)

#### Scenario: Factura en la moneda de la compañía

- **WHEN** la misma factura se hace en VEF
- **THEN** el impuesto fijo es 1.000,00 VEF y 2,00 USD (`test_company_currency_invoice`)

### Requirement: El total en moneda de la compañía es la suma de sus montos

El total de una orden y de una factura en moneda extranjera en moneda de la compañía DEBE (MUST) ser la suma de las bases convertidas a la tasa más el impuesto calculado sobre esas bases, redondeado según `tax_calculation_rounding_method`. NO se exige que coincida con el total en moneda extranjera multiplicado por la tasa, y NO DEBE (MUST NOT) ajustarse ningún monto para forzar esa coincidencia.

#### Scenario: Total en divisa por la tasa

- **WHEN** una factura en USD tiene las líneas 3 × 33,33 y 1,5 × 7,77, IVA 16 % no incluido, redondeo por línea y tasa 950,0484
- **THEN** la base es 106.072,90 Bs, el IVA 16.971,66 Bs y el total 123.044,56 Bs, igual en la orden, la factura y el asiento
- **AND** el total en USD (129,52) por la tasa da 123.050,27 Bs: los 5,71 Bs vienen de redondear el IVA en USD (17,864 a 17,87) y no son un error

### Requirement: Impuesto fijo igual en la orden y en su factura

El impuesto fijo en moneda de la compañía de una orden en otra moneda DEBE (MUST) salir de la cantidad por el monto fijo, igual que el apunte de la factura. NO DEBE (MUST NOT) obtenerse convirtiendo el monto ya redondeado en la moneda del documento. El asiento DEBE (MUST) seguir aplicando `account.move._l10n_ve_keep_fixed_tax_amounts` en `_sync_tax_lines`.

#### Scenario: Orden en USD con impuesto fijo

- **WHEN** una orden en USD de 7 unidades con un impuesto fijo de 100 Bs se factura a la tasa 950,0484, con redondeo por línea o global
- **THEN** la orden y la factura muestran 700,00 Bs de impuesto fijo, y no 703,04 (`test_order_company_amounts_match_invoice_with_cents`)

#### Scenario: Editar un borrador

- **WHEN** se edita una factura en borrador en otra moneda con un impuesto fijo
- **THEN** el apunte conserva el monto exacto en moneda de la compañía (`test_draft_edit_keeps_exact_amount`)
