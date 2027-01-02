# l10n_ve_payment_extension

## Purpose

Módulo de retenciones venezolanas (IVA, ISLR y municipales): define el comprobante de retención (`account.retention`) y sus líneas (`account.retention.line`), los catálogos legales (conceptos de pago `payment.concept`, tarifas `fees.retention`, tramos acumulados `accumulated.fees`, tipos de persona `type.person`, tipos de retención `account.withholding.type`, actividades económicas `economic.activity` y unidad tributaria `tax.unit`), la generación y conciliación automática de pagos de retención, y los reportes legales (TXT IVA SENIAT, ARCV, XLSM ISLR, comprobantes PDF). Extiende `account.move`, `account.move.line`, `account.payment`, `account.payment.register`, `account.journal`, `res.partner`, `res.company`, `res.config.settings`, `product.template` y `product.category`. Depende de `account`, `l10n_ve_rate`, `l10n_ve_accountant`, `l10n_ve_invoice`, `l10n_ve_location`, `l10n_ve_contact`, `l10n_ve_tax_payer`, `product` y `stock`.

## Requirements

### Requirement: Comprobante de retención con tipos y ciclo de estados

El comprobante `account.retention` DEBE (MUST) tener un tipo de retención (`type_retention`: `iva`, `islr`, `municipal`, `stamp` —Timbre Fiscal 1x1000— y `social_resp` —Responsabilidad Social—), un tipo de documento origen (`type`: variantes in/out de factura, nota de crédito, débito y contingencia) y un estado (`state`) con ciclo `draft` → `emitted` → `cancel`: `action_post` lo emite, `action_cancel` lo cancela y `action_draft` lo devuelve a borrador. Un comprobante en estado `emitted` NO puede eliminarse: `unlink` DEBE (MUST) lanzar un error exigiendo cancelarlo primero.

#### Scenario: Eliminación de comprobante emitido

- **WHEN** se intenta eliminar un comprobante en estado `emitted`
- **THEN** se lanza un `ValidationError` indicando que debe cancelarse antes de eliminarse

#### Scenario: Emisión de un comprobante en borrador

- **WHEN** se ejecuta `action_post` sobre un comprobante válido en borrador
- **THEN** el comprobante pasa a estado `emitted`

### Requirement: El comprobante de retención clasifica cada documento por sí mismo

El comprobante de retención de IVA (`retention_voucher_template`) DEBE (MUST) llenar las columnas Factura, Nota de Débito, Nota de Crédito, Tipo de Transacción y Factura Afectada según el documento de cada línea: la ND (`account.move._is_debit_note()`, factura con `debit_origin_id`) va en Nota de Débito con `02-REG` y su origen como factura afectada; la NC (`out_refund`, `in_refund`) en Nota de Crédito con `03-REG` y su factura revertida; la factura en Factura con `01-REG`, también en un diario con `is_debit`. Una línea sin documento muestra «--». La columna TD del comprobante de ISLR DEBE rotular NC, ND o FA con el mismo criterio. El signo del pago de la retención no cambia: la ND de proveedor suma deuda como la factura. Origen: ticket #16372 de 19.

#### Scenario: Retención con facturas, notas de débito y notas de crédito intercaladas

- **WHEN** un comprobante de IVA de proveedor tiene facturas, ND nativas y una NC
- **THEN** cada fila sale en su columna con su tipo de transacción y su documento afectado, y la base de la NC en negativo

#### Scenario: ND de proveedor en el comprobante de ISLR

- **WHEN** se imprime el comprobante de ISLR de una ND de proveedor del diario normal de compras
- **THEN** la columna TD dice «ND»

### Requirement: Numeración automática de comprobantes

En `create` el sistema DEBE (MUST) ejecutar `_set_sequence` sobre todo comprobante sin `number` —sin distinguir tipo ni flujo, por lo que también numera los comprobantes de cliente— asignando un correlativo con formato `AAAAMM` (año y mes de `date_accounting`) seguido del siguiente valor de la secuencia de la compañía activa (o de su empresa matriz, según el requisito «Correlativo de retenciones compartido con la empresa matriz»): `retention.iva.control.number` con padding 8 para IVA (resultando 14 dígitos) y `retention.islr.control.number` con padding 5 para ISLR; el correlativo se guarda en `number` y `name`. La excepción en `create` es la retención ISLR de proveedor cuyas líneas están todas en 0, que NO DEBE (MUST NOT) tomar número hasta que se emita; la retención ISLR automática de proveedor se numera después de descartar las líneas sin monto. Además, `action_post` vuelve a invocar `_set_sequence` solo para los comprobantes de proveedor (`in_invoice`, `in_refund`, `in_debit`). La secuencia se crea automáticamente si no existe, pero para municipal la búsqueda usa el código `retention.municipal.control.number` mientras la creación registra la secuencia con el código `retention.iva.control.number` y padding 5, por lo que la búsqueda nunca la reencuentra y cada numeración municipal crea una secuencia nueva que arranca de su primer valor.

#### Scenario: Comprobante IVA de proveedor sin número

- **WHEN** se crea un comprobante de retención IVA de proveedor sin `number`
- **THEN** recibe un número de 14 dígitos compuesto por año, mes y la secuencia de 8 dígitos

#### Scenario: Comprobante de cliente creado sin número

- **WHEN** se crea por código un comprobante de tipo cliente sin `number`
- **THEN** también recibe el correlativo `AAAAMM` + secuencia, porque `_set_sequence` en `create` no filtra por tipo

#### Scenario: Retención ISLR de proveedor sin monto

- **WHEN** se guarda en borrador una retención ISLR de proveedor con todas sus líneas en 0
- **THEN** queda sin `number` y el correlativo no avanza

#### Scenario: Numeración municipal repetida

- **WHEN** se numeran dos comprobantes municipales en una compañía sin secuencia municipal previa
- **THEN** cada uno crea una secuencia nueva registrada con el código de IVA y ambos reciben el mismo valor inicial de secuencia

### Requirement: Correlativo de retenciones compartido con la empresa matriz

`res.company` DEBE (MUST) exponer el booleano `use_parent_retention_sequence` (por defecto `False`), editable desde Ajustes > Localización Venezuela > «Payment Extension Settings» > «General Configuration» y visible solo cuando la compañía activa tiene `parent_id` (sucursal nativa de Odoo). `get_sequence_retention` DEBE (MUST) resolver la compañía dueña de la secuencia con `_get_retention_sequence_company`: devuelve la empresa matriz (`root_id`) únicamente si la compañía activa tiene `parent_id`, el booleano está activo y su RIF (`vat`) es no vacío e igual al de la matriz; en cualquier otro caso devuelve la compañía activa (comportamiento nativo: una secuencia propia por compañía). La búsqueda y la eventual creación de `retention.<tipo>.control.number` usan esa compañía, por lo que aplica por igual a IVA, ISLR y municipal; cuando la dueña es la matriz la secuencia se lee con `sudo()` para no depender de las compañías permitidas del usuario. La secuencia municipal por subsidiaria analítica de `binaural_subsidiary_payment_extension` conserva su prioridad y no se modifica.

#### Scenario: Valor por defecto conserva la numeración propia

- **WHEN** una sucursal con `use_parent_retention_sequence` en `False` emite un comprobante de retención
- **THEN** el número sale de la secuencia de la propia sucursal, como antes del cambio

#### Scenario: Sucursal que comparte el correlativo de la matriz

- **WHEN** una sucursal con el booleano activo y el mismo RIF que la matriz emite comprobantes y la secuencia de la matriz va en 8786
- **THEN** los comprobantes reciben 8786 y 8787 de la secuencia de la matriz y no se crea ninguna secuencia para la sucursal

#### Scenario: RIF distinto al de la matriz

- **WHEN** la sucursal tiene el booleano activo pero un RIF distinto al de la matriz
- **THEN** usa su propia secuencia

#### Scenario: Compañía sin empresa matriz

- **WHEN** una compañía sin `parent_id` tiene el booleano activo
- **THEN** el valor se ignora y usa su propia secuencia

### Requirement: Formato de 14 dígitos del número de comprobante IVA

El sistema DEBE (MUST) validar en `action_post` que el `number` de todo comprobante IVA sea exactamente 14 dígitos numéricos, y el constraint `_check_number` DEBE (MUST) aplicar el mismo formato a los comprobantes de cliente (`out_invoice`, `out_refund`) con número fuera del estado borrador, salvo los de Timbre Fiscal y Responsabilidad Social, cuyo número es el documento que identifica el ente público (por ejemplo, su orden de pago) y no tiene formato fijo.

#### Scenario: Número IVA con formato inválido

- **WHEN** se intenta emitir un comprobante IVA cuyo número no cumple 14 dígitos numéricos
- **THEN** se lanza un `ValidationError` indicando el formato requerido

### Requirement: Número obligatorio en retenciones de cliente

El sistema DEBE (MUST) impedir emitir un comprobante de tipo cliente (`out_invoice`, `out_refund`, `out_debit`) sin `number`, ya que el número lo emite el agente de retención externo. Esta validación se evalúa en `action_post` **después** de la comprobación de retención contra el saldo pendiente y opera solo sobre el valor vigente del campo: como `create` ya numeró todo comprobante que se guardó sin número, el error se produce en la práctica cuando el número fue vaciado o nunca se persistió, no como sustituto de la numeración automática.

#### Scenario: Retención de cliente sin número

- **WHEN** se ejecuta `action_post` sobre una retención de cliente cuyo `number` está vacío
- **THEN** se lanza un `UserError` pidiendo insertar un número

#### Scenario: Retención de cliente numerada automáticamente

- **WHEN** se guarda una retención de cliente sin indicar número y luego se emite
- **THEN** no se lanza el `UserError`, porque `create` le asignó el correlativo automático

### Requirement: Carga automática de líneas de retención IVA por partner

Al cambiar el partner, `onchange_partner_id` DEBE (MUST) primero validar los diarios de retención de la compañía (`_validate_retention_journals`) para todos los comprobantes del recordset —por lo que la falta de configuración de diarios se manifiesta ya al seleccionar el partner— y luego: en comprobantes marcados `is_third_party_retention` con líneas existentes, recalcular esas líneas con `_onchange_move_id` sin reemplazarlas; y en los comprobantes normales de tipo IVA en borrador con partner, reemplazar las líneas cargándolas desde las facturas del partner que estén publicadas, de la misma compañía, con impuestos mayores a cero, sin `iva_voucher_number`, con `amount_residual` mayor a 0 y sin líneas en otra retención IVA en estado `draft` o `emitted` (proveedor: `in_invoice`/`in_refund`; cliente: `out_invoice`/`out_refund`), registrando las facturas elegibles en `available_invoice_ids` y, en el flujo de proveedor, fijando `date_accounting` en la fecha de hoy. Si no existe ninguna factura elegible DEBE (MUST) lanzar un error.

#### Scenario: Comprobante de facturación a terceros

- **WHEN** se cambia el partner de un comprobante con `is_third_party_retention` y líneas existentes
- **THEN** las líneas se conservan y se recalculan con el tipo de retención del nuevo partner, sin cargar facturas nuevas

#### Scenario: Compañía sin diarios configurados al elegir partner

- **WHEN** se selecciona el partner en un comprobante cuyo tipo y flujo no tienen diario de retención configurado
- **THEN** se lanza un `UserError` de configuración de diarios antes de intentar cargar líneas

#### Scenario: Proveedor con facturas pendientes

- **WHEN** se selecciona un proveedor con facturas publicadas con IVA sin retención previa vigente
- **THEN** el comprobante se llena con una línea por cada grupo de impuesto de cada factura elegible

#### Scenario: Partner sin facturas elegibles

- **WHEN** se selecciona un partner sin facturas con impuestos por retener
- **THEN** se lanza un `UserError` indicando que no hay facturas con impuestos por retener

### Requirement: Cálculo de la retención IVA por grupo de impuestos

El sistema DEBE (MUST) calcular cada línea de retención IVA por grupo de impuesto de la factura, recorriendo solo los grupos que tengan impuestos con monto mayor a cero en las líneas de la factura: `iva_amount` es el impuesto del grupo, `invoice_amount` su base imponible, `invoice_total` el total de la factura, `aliquot` la alícuota del primer impuesto del grupo, `related_percentage_tax_base` el porcentaje del tipo de retención y `retention_amount = |iva_amount × porcentaje / 100|`, con los equivalentes en moneda alterna calculados con el mismo porcentaje (sin valor absoluto). El porcentaje se toma del `withholding_type_id.value` del partner fiscal de la factura (`_get_iva_withholding_partner`, ver el requisito de fuente fiscal) en `compute_retention_lines_data`, mientras que el onchange por línea (`_onchange_move_id`) prefiere el partner del comprobante y cae en el de la factura solo si el comprobante no tiene partner; si no hay tipo de retención el porcentaje usado es 0 y la línea queda en 0 sin error. El módulo instala los tipos de retención `75%` y `100%` como data. Una factura sin impuestos con monto mayor a cero DEBE (MUST) interrumpir el cálculo, aunque el mensaje de error se arma con `invoice_id.number` —campo inexistente en `account.move`— por lo que la interrupción se manifiesta como error de atributo y no como el `UserError` previsto; en el onchange de la línea el mismo caso solo devuelve un aviso "The invoice has no tax." sin bloquear. El error explícito por partner sin tipo de retención existe únicamente en la creación de retenciones IVA desde la factura (`_create_retention`).

#### Scenario: Contribuyente especial al 75%

- **WHEN** se calcula la retención IVA de una factura con IVA 16% para un partner con tipo de retención 75%
- **THEN** la línea queda con monto retenido igual al 75% del IVA del grupo de impuesto

#### Scenario: Partner sin tipo de retención al crear desde la factura

- **WHEN** se genera la retención IVA desde una factura (`_create_retention`) cuyo partner fiscal no tiene `withholding_type_id`
- **THEN** se lanza un `UserError` indicando que el partner no tiene tipo de retención

#### Scenario: Partner sin tipo de retención al cargar líneas

- **WHEN** se cargan líneas de retención IVA de un partner sin `withholding_type_id` por el onchange de la línea
- **THEN** la línea se crea con porcentaje y monto retenido en 0, sin lanzar error

#### Scenario: Factura sin impuestos en la carga masiva

- **WHEN** `compute_retention_lines_data` recibe una factura sin impuestos con monto mayor a cero
- **THEN** la operación se interrumpe al construir el mensaje del error, sin llegar a crear líneas

### Requirement: Autollenado configurable del monto en retención IVA de cliente

El respeto del flag `auto_fill_retention_amount_iva` DEBE (MUST) depender de la vía de carga: en `compute_retention_lines_data` (carga masiva desde el partner, desde la factura y desde el registro de pagos) el flag se aplica a las facturas `out_invoice` **y** `out_refund`, dejando `retention_amount` y `foreign_retention_amount` en 0 cuando está desactivado; en el onchange por línea `_onchange_move_id` el flag solo se consulta cuando el `move_type` es exactamente `out_invoice`, de modo que al elegir manualmente una nota de crédito de cliente (`out_refund`) el monto calculado se precarga aunque el flag esté desactivado. En facturas de proveedor el monto siempre se precarga.

#### Scenario: Compañía sin autollenado

- **WHEN** se cargan líneas de retención IVA de una factura `out_invoice` con `auto_fill_retention_amount_iva` desactivado
- **THEN** las líneas quedan con monto retenido 0

#### Scenario: Compañía con autollenado

- **WHEN** el flag está activo y se cargan líneas de retención IVA de cliente
- **THEN** las líneas quedan con el monto calculado según el tipo de retención del partner

#### Scenario: Nota de crédito de cliente elegida en la línea

- **WHEN** con el flag desactivado el usuario selecciona en una línea de retención IVA una nota de crédito de cliente (`out_refund`)
- **THEN** la línea queda con el monto retenido calculado, porque el onchange solo evalúa el flag para `out_invoice`

### Requirement: Parámetros ISLR según el tipo de persona del sujeto retenido

Al asignar un concepto de pago a una línea ISLR, el sistema DEBE (MUST) tomar los parámetros (`pay_from`, `percentage_tax_base`, porcentaje y sustraendo de la tarifa) de la línea de concepto (`payment.concept.line`) cuyo `type_person_id` coincide con el tipo de persona del sujeto: el del partner del comprobante (o de la factura) en retenciones de proveedor, y el del partner de la propia compañía en retenciones de cliente (`out_invoice`). Si el contacto del comprobante es hijo de una empresa, se usa el tipo de persona de la empresa a la que pertenece (`_get_retention_partner`). Emitir una retención ISLR DEBE (MUST) exigir que el sujeto tenga `type_person_id` y que las líneas tengan concepto de pago.

#### Scenario: Concepto con línea para el tipo de persona

- **WHEN** una línea ISLR de proveedor recibe un concepto que tiene una línea para el tipo de persona del proveedor
- **THEN** la línea de retención copia `related_pay_from`, `related_percentage_tax_base`, `related_percentage_fees` y `related_amount_subtract_fees` de esa línea de concepto

#### Scenario: El código de concepto sale de la misma línea que da el porcentaje

- **WHEN** una línea ISLR recibe un concepto con una línea para persona natural (código 53, 1 %) y otra para persona jurídica (código 55, 2 %)
- **THEN** `code` (almacenado) toma el código de la línea de concepto que corresponde al tipo de persona del sujeto, el mismo que da `related_percentage_fees`, y queda vacío si el concepto no tiene línea para ese tipo; el comprobante, el TXT/XML de ISLR, Unidigital y TFHKA envían ese mismo código

#### Scenario: Sujeto sin tipo de persona

- **WHEN** se emite una retención ISLR cuyo partner no tiene tipo de persona
- **THEN** se lanza un `UserError` pidiendo seleccionar un tipo de persona

### Requirement: Fórmula de retención ISLR con tarifa simple

Para tarifas sin tasa acumulada (y también cuando la tarifa es acumulada pero no se resolvió un valor de unidad tributaria), `_compute_retention_amount` DEBE (MUST) calcular `base × (% base imponible / 100) × (% tarifa / 100) − sustraendo` usando `invoice_amount` para `retention_amount` y `foreign_invoice_amount` para `foreign_retention_amount`. En compañías con base VEF `retention_amount` DEBE (MUST) ser 0 cuando ese resultado es negativo; `foreign_retention_amount`, y `retention_amount` en las demás compañías, toman su valor absoluto. `foreign_retention_amount` se obtiene **siempre** pasando ese resultado por `_convert` desde la moneda de la compañía hacia la moneda alterna a la fecha contable del asiento (`move_id.date`, no `invoice_date`), sea la moneda base VEF o no; y cuando la moneda base de la compañía no es VEF también `retention_amount` se entrega convertido con ese mismo `_convert`. En consecuencia el resultado aritmético directo solo se observa en `retention_amount` de compañías con base VEF.

#### Scenario: Persona jurídica con tarifa porcentual en compañía con base VEF

- **WHEN** una línea ISLR de una compañía con moneda base VEF tiene base 1000, porcentaje de base imponible 100, tarifa 5% y sustraendo 0
- **THEN** `retention_amount` es 50

#### Scenario: Compañía con base distinta de VEF

- **WHEN** la misma línea pertenece a una compañía cuya moneda base no es VEF
- **THEN** `retention_amount` es el resultado de la fórmula convertido con `_convert` de la moneda de la compañía a la moneda alterna a la fecha del asiento

#### Scenario: Tarifa con sustraendo

- **WHEN** la tarifa aplica sustraendo y el resultado de base × porcentajes es menor que el sustraendo
- **THEN** en una compañía con base VEF el monto retenido es 0

#### Scenario: Tarifa acumulada sin valor de unidad tributaria resuelto

- **WHEN** la línea de concepto es acumulada pero no se pudo leer el valor de la unidad tributaria de la tarifa
- **THEN** el cálculo cae en esta fórmula simple en lugar de la fórmula por tramos en UT

### Requirement: Fórmula de retención ISLR con tarifa acumulada por tramos en UT

Para tarifas con `accumulated_rate`, la selección del tramo (`_compute_related_fields`) DEBE (MUST): (1) determinar el inicio del ejercicio fiscal con `fiscalyear_last_day`/`fiscalyear_last_month` de la compañía y buscar las facturas publicadas del mismo partner, de la misma compañía, con `move_type` igual al **tipo del comprobante** (`retention_id.type`) y fecha entre el inicio del ejercicio y la fecha de la factura actual, conservando solo las que ya tienen líneas de retención ISLR; (2) acumular su base: si la moneda de la compañía es exactamente USD se suman las bases por grupo de `groups_by_foreign_subtotal` de esas facturas más la actual, y en cualquier otro caso se suman los `amount_untaxed` de las anteriores junto con el de la factura actual; (3) dividir ese total entre el valor de la UT de la tarifa (`tax_unit_ids.value`, un Many2one) y multiplicarlo por `percentage_tax_base / 100`; y (4) elegir, sobre los tramos ordenados por `start`, el primero cuyo rango `start`–`stop` contenga ese valor, tratando `stop = 0` como tramo infinito (aplica si el valor es mayor o igual a `start`), tomando su porcentaje y un sustraendo igual a `subtract_ut × valor UT`. Si ningún tramo coincide, el sistema DEBE (MUST) dejar en cero `related_pay_from`, `related_percentage_tax_base`, `related_percentage_fees`, `related_amount_subtract_fees` y `foreign_currency_rate` sin lanzar error, con lo que la retención resulta 0. Una tarifa acumulada sin unidad tributaria DEBE (MUST) lanzar un error al computar estos campos. El monto retenido (`_compute_retention_amount`) se calcula sobre la base de la **propia línea** (no sobre la acumulada): base en UT redondeada, por el porcentaje de base imponible, por el porcentaje del tramo, menos el sustraendo expresado en UT, todo multiplicado de vuelta por el valor de la UT; en compañías con base VEF un resultado negativo da 0 y en las demás se toma el valor absoluto. Se usa `invoice_amount` en compañías con base VEF y `foreign_invoice_amount` en las demás, y el importe de la otra moneda se obtiene con `_convert` a la fecha del asiento.

#### Scenario: Base acumulada dentro de un tramo intermedio

- **WHEN** la base acumulada en UT del ejercicio cae dentro del rango `start`–`stop` de un tramo
- **THEN** la línea usa el porcentaje de ese tramo y el sustraendo `subtract_ut × valor UT`

#### Scenario: Base acumulada sobre el último tramo

- **WHEN** la base acumulada supera el `start` del tramo con `stop = 0`
- **THEN** se aplica ese tramo infinito

#### Scenario: Base acumulada fuera de todos los tramos

- **WHEN** la base acumulada en UT no cae en ningún tramo definido de la tarifa
- **THEN** los porcentajes y el sustraendo de la línea quedan en 0 y el monto retenido resulta 0, sin error

#### Scenario: Monto calculado sobre la base de la línea

- **WHEN** la base acumulada del ejercicio ubica la línea en un tramo del 3%
- **THEN** el monto retenido se calcula con la base de esa línea (no con la base acumulada) convertida a UT

#### Scenario: Tarifa acumulada sin unidad tributaria

- **WHEN** se calculan los campos relacionados de una línea con tarifa acumulada cuyo registro no tiene unidad tributaria
- **THEN** se lanza un `UserError` indicando que la tarifa no tiene una unidad tributaria válida

### Requirement: Cálculo del sustraendo de la tarifa

Cuando una tarifa (`fees.retention`) tiene activo `apply_subtracting`, su campo `amount_subtract` DEBE (MUST) calcularse como `valor de la UT × 83.3334 × porcentaje de la tarifa / 100`; con el flag desactivado el sustraendo es 0.

#### Scenario: Tarifa del 3% con sustraendo

- **WHEN** una tarifa con `apply_subtracting` activo tiene porcentaje 3 y la UT vale 9
- **THEN** `amount_subtract` es `9 × 83.3334 × 3 / 100`

### Requirement: Validaciones de la tarifa de retención

El sistema DEBE (MUST) impedir guardar una tarifa con `accumulated_rate` activo sin tramos en `accumulated_rate_ids`, y rechazar porcentajes de tarifa negativos (constraint `_check_data_accumulated`, escrito sin iterar el recordset, por lo que solo puede evaluarse sobre un registro a la vez). La tarifa DEBE (MUST) tener unidad tributaria: `tax_unit_ids` es un Many2one **obligatorio** (pese al nombre en plural) restringido por dominio a unidades tributarias con `status = True`. Un porcentaje mayor a 100 no se rechaza con error sino con un aviso de onchange que devuelve el campo a 0.

#### Scenario: Tarifa acumulada sin tramos

- **WHEN** se guarda una tarifa marcada como acumulada sin líneas de tramos
- **THEN** se lanza un `ValidationError` exigiendo ingresar las tarifas acumuladas

#### Scenario: Porcentaje mayor a 100

- **WHEN** el usuario escribe 150 en el porcentaje de la tarifa
- **THEN** se muestra un aviso indicando que el porcentaje no puede superar 100% y el campo vuelve a 0

#### Scenario: Tarifa sin unidad tributaria

- **WHEN** se intenta guardar una tarifa sin unidad tributaria
- **THEN** la creación falla por ser un campo obligatorio del modelo

### Requirement: Unicidad y vigencia de la unidad tributaria

El modelo `tax.unit` (extendido con `available_date` obligatoria) DEBE (MUST): impedir dos unidades tributarias con la misma fecha de publicación (fecha de gaceta), sin distinguir compañía, porque la unidad tributaria es global; mantener activa (`status`) únicamente la de fecha de publicación más reciente, desactivando las demás automáticamente; impedir editar una unidad tributaria inactiva (salvo su propio `status`); y, al cambiar el valor o la vigencia, reasignar la UT y recalcular el sustraendo de las tarifas activas con `apply_subtracting`, dejando constancia en el chatter.

#### Scenario: Dos unidades con la misma fecha

- **WHEN** se crea una unidad tributaria con la misma `available_date` que otra existente
- **THEN** se lanza un error indicando que no puede haber dos unidades tributarias con la misma fecha

#### Scenario: Misma fecha de gaceta desde otra compañía

- **GIVEN** una unidad tributaria creada con la compañía A activa
- **WHEN** se crea, con la compañía B activa, otra unidad tributaria con la misma `available_date`
- **THEN** se lanza el mismo error de fecha duplicada

#### Scenario: Nueva unidad más reciente

- **WHEN** se crea una unidad tributaria con fecha posterior a las existentes
- **THEN** la nueva queda activa, las anteriores se desactivan y las tarifas con sustraendo se recalculan con el nuevo valor

#### Scenario: Edición de unidad inactiva

- **WHEN** se intenta modificar un campo distinto de `status` en una unidad tributaria inactiva
- **THEN** se lanza un error indicando que no se puede editar una unidad tributaria inactiva

### Requirement: Retención ISLR de proveedor sin monto por el sustraendo

`_discard_zero_islr_lines` DEBE (MUST) quitar las líneas cuyo monto retenido es 0 y cuyo cálculo antes del sustraendo (base × % base imponible × % tarifa) no lo es. Se aplica en la generación automática, en la resincronización y en el asistente por lotes, solo en documentos `in_invoice` e `in_refund`. Un 0 por otra causa (por ejemplo, un concepto sin línea para el tipo de persona) NO DEBE (MUST NOT) descartarse. Cuando no queda ninguna línea, la retención que ya tiene número se anula y la nueva se elimina. La factura que se queda sin retención recibe una nota en su historial.

#### Scenario: Factura nueva sin nada que retener

- **WHEN** se publica una factura de proveedor cuyo sustraendo cubre el cálculo
- **THEN** la factura queda publicada, sin retención, sin número de comprobante y con la nota

#### Scenario: Factura republicada sin nada que retener

- **WHEN** una factura con retención emitida se pasa a borrador, se reduce hasta que el sustraendo cubre el cálculo y se publica
- **THEN** la retención y su pago se anulan y la factura queda publicada sin número de comprobante
- **AND** la factura conserva `generate_islr_retention` como estaba, y si se republica con un monto que sí retiene se crea una retención nueva

#### Scenario: Solo algunos conceptos sin monto

- **WHEN** una retención tiene líneas con monto y líneas cubiertas por el sustraendo
- **THEN** se quitan las segundas y las demás se conservan

#### Scenario: Concepto sin tarifa para el tipo de persona

- **WHEN** se publica una factura cuyo concepto no tiene línea para el tipo de persona del proveedor y la retención debe emitirse
- **THEN** se lanza el error de retención con monto 0

### Requirement: Disponibilidad de retención ISLR en la factura

Una factura DEBE (MUST) considerarse elegible para retención ISLR (`is_isrl_retention_available`) solo cuando alguna de sus líneas tiene un producto de tipo servicio con concepto de pago (`product.template.payment_concept`); al perder la elegibilidad, el flag `generate_islr_retention` se desactiva automáticamente.

#### Scenario: Factura solo de bienes

- **WHEN** una factura no tiene líneas de servicios con concepto de pago
- **THEN** `is_isrl_retention_available` es falso y no puede marcarse para generar retención ISLR

### Requirement: Validaciones para generar la retención ISLR desde la factura

El método `validate_islr` DEBE (MUST) exigir que la factura esté publicada, que tenga al menos una línea cuyo producto tenga concepto de pago (aquí **sin** exigir que el producto sea de tipo servicio, a diferencia del cálculo de `is_isrl_retention_available`), que el sujeto (el partner de la compañía en facturas de cliente `out_invoice`, el proveedor en las demás, o la empresa a la que pertenece si es un contacto hijo) exista y tenga tipo de persona, y que la factura no tenga ya una retención ISLR emitida (considerando solo retenciones no canceladas); si existe una en borrador, se reutiliza y se abre en lugar de crear otra.

#### Scenario: Factura con retención ISLR ya emitida

- **WHEN** se intenta generar una retención ISLR sobre una factura que ya tiene una retención ISLR emitida
- **THEN** se lanza un `UserError` indicando que no puede crearse otra

#### Scenario: Factura en borrador

- **WHEN** se intenta generar la retención sobre una factura no publicada
- **THEN** se lanza un `UserError` exigiendo el estado publicado

### Requirement: La base de una línea ISLR no puede exceder la base de la factura

Al emitir un comprobante ISLR de proveedor, el sistema DEBE (MUST) validar (`_check_retention_vs_move`) que la base imponible (`invoice_amount`) de cada línea no sea mayor que la base imponible (`base_amount`) de su factura.

#### Scenario: Base de línea inflada

- **WHEN** una línea ISLR tiene base imponible mayor que la base de la factura y se intenta emitir
- **THEN** se lanza un `UserError` indicando que la base de la línea supera la de la factura

### Requirement: La retención no puede exceder el saldo pendiente de la factura

Al emitir un comprobante, el sistema DEBE (MUST) validar por factura que la suma de `retention_amount` de sus líneas no supere el valor absoluto de `amount_residual_signed`; si lo supera, la emisión se detiene (notificación de error, o mensaje en el chatter y retorno fallido en ejecuciones automatizadas). Adicionalmente, en compañías con moneda base VEF, escribir en una línea de retención de cliente un monto retenido mayor al residual de una factura no pagada DEBE (MUST) lanzar un error (`check_retention_amount`).

#### Scenario: Retención mayor al residual al emitir

- **WHEN** se emite un comprobante cuya retención por factura supera el saldo pendiente de esa factura
- **THEN** la emisión no se completa y se informa el error con los montos y la factura

#### Scenario: Edición de línea de cliente sobre el residual

- **WHEN** en una compañía con base VEF se guarda una línea de retención de cliente con monto mayor al residual de la factura
- **THEN** se lanza un `ValidationError`

### Requirement: Prohibición de montos en cero en líneas de un comprobante no borrador

El constraint `_constraint_amounts_in_zero` de `account.retention.line` DEBE (MUST) rechazar, para líneas que ya pertenecen a un comprobante cuyo `state` no es `draft`, tener `retention_amount`, `invoice_total` o `invoice_amount` en 0 (los campos en moneda alterna disparan el constraint pero no se evalúan, y las líneas sin `retention_id` se omiten). El constraint se dispara únicamente al escribir esos campos de la línea: el `state` es un campo relacionado no almacenado y no forma parte de sus disparadores, por lo que emitir el comprobante (que solo escribe en `account.retention`) NO reevalúa la restricción y un comprobante puede quedar emitido con líneas en 0.

#### Scenario: Emisión con línea en cero

- **WHEN** un comprobante con una línea de monto retenido 0 pasa a emitido mediante `action_post`
- **THEN** el comprobante se emite sin que el constraint se dispare

#### Scenario: Edición de una línea de un comprobante emitido

- **WHEN** se escribe 0 en el monto retenido, el total facturado o la base de una línea de un comprobante ya emitido
- **THEN** se lanza un `ValidationError` indicando que no se puede crear una retención con monto 0

### Requirement: Prohibición de duplicar una factura de cliente por concepto/alícuota en un comprobante

Al emitir un comprobante de cliente (`type` que empieza en `out_`) de tipo `iva` o `islr`, `action_post` DEBE (MUST) ejecutar `_check_duplicate_retention_lines` sobre las líneas cliente (`is_retention_client`) con `move_id`, con una regla distinta por tipo de retención porque el flujo de auto-generación de líneas ISLR desde la factura (`account_move._get_payment_concepts_from_invoice`) crea una línea por cada producto facturado, no una por concepto — por lo que varios productos con el mismo `payment_concept_id` producen legítimamente varias líneas con ese mismo concepto.

Para ISLR (`_check_islr_concept_amounts`), el sistema NO prohíbe repetir la combinación (`move_id`, `payment_concept_id`); en cambio, DEBE (MUST) sumar el `invoice_amount` de todas las líneas que comparten esa combinación y validar que la suma no exceda la base imponible real de la factura para ese concepto (suma de `price_subtotal` de las líneas de factura cuyo producto tiene ese `payment_concept`), usando la precisión de la moneda de la compañía. Además, cada línea con `payment_concept_id` DEBE (MUST) tener al menos un producto facturado con ese concepto; si no, se rechaza aunque sea la única línea.

Para IVA (`_check_iva_duplicate_lines`), `compute_retention_lines_data` genera como máximo una línea por grupo de impuesto real de la factura, por lo que dos líneas con la misma factura y la misma alícuota real SÍ DEBEN (MUST) rechazarse como duplicado estructural (sin sumar montos): el sistema resuelve el impuesto real (`account.tax`) aplicado en la factura para esa alícuota (mismo criterio que `_onchange_move_id`) y usa su id como diferenciador, cayendo a la alícuota redondeada a 2 decimales solo si no puede resolver un único impuesto; líneas de la misma factura con alícuotas distintas (varios impuestos IVA en la misma factura) son legítimas y no se bloquean. Cada línea con `aliquot` distinto de cero DEBE (MUST) coincidir con el porcentaje de al menos un impuesto realmente aplicado en la factura; si no, se rechaza aunque sea la única línea.

Retenciones de proveedor y de tipo `municipal` NO están sujetas a esta validación.

#### Scenario: Varios productos con el mismo concepto de pago en ISLR dentro de la base real

- **WHEN** se emite un comprobante ISLR de cliente con dos líneas de la misma factura y el mismo `payment_concept_id`, una por cada uno de dos productos facturados bajo ese concepto, y la suma de sus `invoice_amount` no excede la base real de ese concepto en la factura
- **THEN** el comprobante se emite sin error

#### Scenario: Monto declarado por concepto de pago ISLR excede la base real

- **WHEN** se emite un comprobante ISLR de cliente donde la suma de `invoice_amount` de las líneas que comparten `move_id` y `payment_concept_id` excede la base imponible real de ese concepto en la factura (por ejemplo, repitiendo el monto de un mismo producto en más de una línea)
- **THEN** se lanza un `ValidationError` indicando que la base declarada excede la base real facturada bajo ese concepto

#### Scenario: Misma factura con conceptos de pago distintos en ISLR

- **WHEN** se emite un comprobante ISLR de cliente con dos líneas de la misma factura pero concepto de pago distinto (productos distintos)
- **THEN** el comprobante se emite sin error

#### Scenario: Misma factura y misma alícuota real en IVA

- **WHEN** se emite un comprobante IVA de cliente con dos líneas de la misma factura al mismo impuesto/alícuota
- **THEN** se lanza un `ValidationError` indicando que la factura está duplicada para esa tasa

#### Scenario: Misma factura con alícuotas distintas en IVA

- **WHEN** se emite un comprobante IVA de cliente con dos líneas de la misma factura pero alícuotas reales distintas (dos impuestos IVA en la misma factura)
- **THEN** el comprobante se emite sin error

#### Scenario: Retención de proveedor con líneas repetidas

- **WHEN** se emite un comprobante de proveedor (`in_invoice`) con líneas que repiten `move_id`/alícuota
- **THEN** la validación de duplicidad no se dispara (puede fallar por otras validaciones ajenas a esta)

#### Scenario: Alícuota IVA que no existe en la factura

- **WHEN** se emite un comprobante IVA de cliente con una línea cuya `aliquot` no corresponde a ningún impuesto aplicado en la factura de origen
- **THEN** se lanza un `ValidationError` indicando que la tasa no coincide con ningún impuesto de la factura, aunque sea la única línea del comprobante

#### Scenario: Concepto de pago ISLR que no existe en la factura

- **WHEN** se emite un comprobante ISLR de cliente con una línea cuyo `payment_concept_id` no corresponde a ningún producto facturado en la factura de origen
- **THEN** se lanza un `ValidationError` indicando que el concepto no coincide con ningún producto de la factura, aunque sea la única línea del comprobante

### Requirement: Generación y conciliación automática de pagos al emitir

Al emitir un comprobante que aún no tiene pagos, el sistema DEBE (MUST) crear un `account.payment` por cada factura involucrada (agrupando sus líneas por `move_id`), marcado con `is_retention` y `payment_type_retention`, con el diario de retención de la compañía correspondiente al tipo de retención y al flujo (las variantes `in_refund`/`in_debit` se resuelven con el diario de `in_invoice` y las `out_refund`/`out_debit` con el de `out_invoice`), en la moneda de la compañía y con fecha `date_accounting`; el sentido del pago se deriva de si el documento es una nota de crédito del mismo flujo. Los pagos se crean sin monto y este se asigna después con `compute_retention_amount_from_retention_lines`, como suma simple (sin valor absoluto) de los `retention_amount` de las líneas vinculadas. Luego DEBE (MUST) publicarlos todos y conciliarlos contra la línea por cobrar/por pagar del asiento del pago asignándola a las facturas de sus líneas; si el comprobante no generó ningún pago, la conciliación DEBE (MUST) fallar con un `UserError`. Para comprobantes ISLR, antes de crear los pagos se exige que el partner tenga tipo de persona y que exista al menos una línea con concepto de pago. Si el diario correspondiente no está configurado, la emisión DEBE (MUST) fallar con error. Un comprobante que ya tiene pagos se omite en esta etapa.

#### Scenario: Comprobante sin pagos generados

- **WHEN** se emite un comprobante que no produjo ningún pago (por ejemplo sin líneas)
- **THEN** se lanza un `UserError` indicando que no se encontraron pagos para conciliar

#### Scenario: Comprobante con dos facturas

- **WHEN** se emite un comprobante IVA de proveedor con líneas de dos facturas
- **THEN** se crean dos pagos de retención, uno por factura, publicados y conciliados con su factura

#### Scenario: Compañía sin diario de retención

- **WHEN** se emite un comprobante y la compañía no tiene configurado el diario de retención del tipo y flujo correspondiente
- **THEN** se lanza un `UserError` indicando la falta de configuración de diarios

### Requirement: Nombre identificable del asiento del pago de retención

El asiento del pago de retención DEBE (MUST) renombrarse (`_synchronize_to_moves`) con el prefijo `RIV` (IVA), `RIS` (ISLR), `RM` (municipal), `RTF` (Timbre Fiscal) o `RRS` (Responsabilidad Social), seguido del número del comprobante y del nombre de la factura de su **primera** línea; en ISLR se agregan los primeros 5 caracteres del nombre del concepto de pago y en municipal el nombre de la actividad económica y de su ramo. El asiento también queda marcado como `is_manually_modified`. El renombrado se omite cuando el pago no tiene líneas de retención o su comprobante no tiene número.

#### Scenario: Pago de retención IVA emitido

- **WHEN** se sincroniza el asiento de un pago de retención IVA con número de comprobante y línea asociada
- **THEN** el asiento queda nombrado `RIV-<número>-<factura>`

#### Scenario: Pago de retención sin número de comprobante

- **WHEN** se sincroniza el asiento de un pago cuyo comprobante todavía no tiene número
- **THEN** el nombre del asiento se deja sin modificar

### Requirement: Escritura del número de comprobante en la factura

Al emitir un comprobante, el sistema DEBE (MUST) escribir su número en las facturas de sus líneas: `iva_voucher_number`, `islr_voucher_number`, `municipal_voucher_number`, `stamp_voucher_number` o `social_resp_voucher_number` según el tipo de retención; al cancelar el comprobante esos campos DEBEN (MUST) limpiarse.

#### Scenario: Emisión de comprobante IVA

- **WHEN** se emite un comprobante IVA sobre una factura
- **THEN** la factura queda con `iva_voucher_number` igual al número del comprobante

#### Scenario: Cancelación del comprobante

- **WHEN** se cancela el comprobante
- **THEN** el número de comprobante registrado en la factura se limpia

### Requirement: Generación automática de retenciones al publicar la factura

Al publicar una factura (`action_post` de `account.move`), el sistema DEBE (MUST) crear automáticamente: la retención ISLR (`auto_create_islr_retention`) si `generate_islr_retention` está activo y no hay `islr_voucher_number`; la retención IVA si `generate_iva_retention` está activo y no hay `iva_voucher_number` (validando el diario IVA del flujo correspondiente, que existan impuestos aplicables y que el partner tenga `withholding_type_id`); y, solo en facturas de proveedor (`in_invoice`/`in_refund`), la retención municipal cuando hay líneas municipales no emitidas y no hay `municipal_voucher_number`. La emisión automática DEBE (MUST) ocurrir únicamente cuando `create_retentions_of_suppliers_in_draft` está desactivado **y** el `move_type` es exactamente `in_invoice`: las notas de crédito y débito de proveedor y las facturas de cliente crean la retención pero la dejan en borrador. Pese a ello, en los flujos IVA e ISLR el número del comprobante se escribe en `iva_voucher_number` / `islr_voucher_number` de la factura inmediatamente después de crearlo, incluso si la retención quedó en borrador (el flujo municipal no escribe su número en esta ruta). La creación automática de ISLR exige además el diario ISLR **de proveedor** de la compañía y el `type_person_id` del partner de la factura, también cuando la factura es de cliente.

#### Scenario: Factura de proveedor con retención IVA automática

- **WHEN** se publica una factura de proveedor `in_invoice` con `generate_iva_retention` activo y la compañía no crea retenciones en borrador
- **THEN** se crea la retención IVA, se emite automáticamente y la factura recibe el número de comprobante

#### Scenario: Compañía con retenciones en borrador

- **WHEN** `create_retentions_of_suppliers_in_draft` está activo y se publica la factura
- **THEN** la retención se crea en estado borrador sin emitirse, y la factura queda igualmente con el número de comprobante IVA o ISLR

#### Scenario: Nota de crédito de proveedor con retención marcada

- **WHEN** se publica una `in_refund` con `generate_iva_retention` activo y la compañía no crea retenciones en borrador
- **THEN** la retención IVA se crea pero NO se emite, porque la emisión automática solo aplica a `in_invoice`

#### Scenario: Factura de cliente con retención ISLR automática sin diario de proveedor

- **WHEN** se publica una factura de cliente con `generate_islr_retention` activo y la compañía no tiene configurado el diario ISLR de proveedor
- **THEN** se lanza un `UserError` exigiendo ese diario aunque el flujo sea de cliente

#### Scenario: Factura sin impuestos con retención IVA marcada

- **WHEN** se publica una factura marcada para retención IVA sin impuestos aplicables
- **THEN** se lanza un `UserError` indicando que no puede generarse la retención

### Requirement: Protección de los pagos de retención

El sistema DEBE (MUST) impedir pasar a borrador o cancelar un pago marcado con `is_retention` (`action_draft`/`action_cancel` de `account.payment`), pasar a borrador su asiento (`button_draft` de `account.move`, evaluando `origin_payment_id`) y romper su conciliación desde la factura (`js_remove_outstanding_partial`, que también contempla `origin_payment_advanced_payment_id`). La guarda se evalúa sobre el estado del **pago** (`is_retention` y `state != "cancel"`) y no sobre el estado del comprobante, por lo que también bloquea los pagos de comprobantes en borrador; el mensaje de error, en cambio, nombra el comprobante vinculado. Estas operaciones solo proceden con el contexto interno `bypass_retention_lock` que usa la cancelación del comprobante.

#### Scenario: Cancelación directa del pago

- **WHEN** un usuario intenta cancelar un pago de retención cuyo comprobante sigue emitido
- **THEN** se lanza un `UserError` indicando que debe cancelarse primero el comprobante

#### Scenario: Pago de un comprobante en borrador

- **WHEN** se intenta pasar a borrador un pago con `is_retention` cuyo comprobante está en estado `draft`
- **THEN** se lanza igualmente el `UserError`, porque la guarda solo mira que el pago no esté cancelado

#### Scenario: Desconciliación desde la factura

- **WHEN** se intenta eliminar desde la factura la conciliación de un pago de retención
- **THEN** se lanza un `UserError` indicando que debe cancelarse el comprobante

### Requirement: Un pago real bloquea el borrador solo si la factura tiene retenciones

`_check_retention_paid_lock`, compartida por `button_draft`, `button_cancel` y `action_recalculate_retentions` de las facturas de proveedor, DEBE (MUST) lanzar un `UserError` cuando la factura tiene un pago real conciliado (cualquiera que no sea `is_retention`) **y** al menos una retención emitida (`state == "emitted"`) o en resync (`draft` con `payment_ids`); las de borrador sin pagos y las canceladas no cuentan (`retention_islr_line_ids`, `retention_iva_line_ids` o `retention_municipal_line_ids`), porque en ese caso las retenciones tendrían que desmontarse y reconstruirse. En una factura sin retenciones emitidas ni en resync la guarda NO DEBE (MUST NOT) bloquear: un pago normal conciliado no impide restablecer a borrador, cancelar ni recalcular.

#### Scenario: Pago real sobre una factura con retención

- **GIVEN** una factura de proveedor con una retención emitida y un pago real conciliado
- **WHEN** se intenta restablecerla a borrador, cancelarla o recalcular sus retenciones
- **THEN** se lanza un `UserError` indicando que tiene un pago real aplicado

#### Scenario: Pago real con la retención en resync

- **GIVEN** una factura de proveedor cuya retención quedó en borrador con sus pagos (a medio resincronizar) y un pago real conciliado
- **WHEN** se pulsa "Recalcular retenciones"
- **THEN** se lanza un `UserError` indicando que tiene un pago real aplicado

#### Scenario: Pago real sobre una factura sin retenciones

- **GIVEN** una factura de proveedor confirmada, sin retenciones, con un pago normal conciliado
- **WHEN** se restablece a borrador
- **THEN** el cambio de estado se permite

### Requirement: Cancelación del comprobante revierte sus pagos

`action_cancel` DEBE (MUST): desconciliar los apuntes conciliados de los pagos del comprobante, pasarlos a borrador y cancelarlos (con `bypass_retention_lock`), desmarcarlos como retención y desvincularlos, limpiar los números de comprobante en las facturas y dejar el comprobante en estado `cancel` sin pagos asociados.

Además, al cancelar un comprobante IVA o ISLR, el sistema DEBE (MUST) desmarcar en sus facturas el check de generación del mismo tipo (`generate_iva_retention` o `generate_islr_retention`), salvo en las facturas que sigan teniendo otro comprobante de ese tipo sin cancelar y salvo cuando el sistema anula la retención ISLR porque el sustraendo no deja nada que retener. Así, si la factura vuelve a borrador y se publica de nuevo, no crea una retención que nadie pidió. Los comprobantes municipales no tienen check en la factura. Cambia frente a 19, donde el check queda marcado.

#### Scenario: Cancelar comprobante emitido con pagos conciliados

- **WHEN** se cancela un comprobante emitido cuyos pagos están conciliados con facturas
- **THEN** los pagos quedan cancelados y desvinculados, las facturas pierden el número de comprobante y el comprobante queda en `cancel`

#### Scenario: Cancelar el único comprobante IVA de la factura

- **WHEN** se cancela el comprobante IVA de una factura que se publicó con `generate_iva_retention`
- **THEN** la factura queda con `generate_iva_retention` desmarcado

#### Scenario: Cancelar un comprobante ISLR

- **WHEN** se cancela el comprobante ISLR de una factura que se publicó con `generate_islr_retention`
- **THEN** la factura queda con `generate_islr_retention` desmarcado

#### Scenario: Otro comprobante del mismo tipo sigue vigente

- **WHEN** se cancela un comprobante IVA y la factura tiene otro comprobante IVA sin cancelar
- **THEN** la factura conserva `generate_iva_retention` marcado

### Requirement: Aviso de retenciones de IVA por aprobar

El formulario de la factura DEBE (MUST) mostrar el aviso «Advertencia: Tiene retenciones de IVA por aprobar» cuando la factura tiene al menos un comprobante IVA sin cancelar (`count_iva_retention > 0`) y ninguno emitido (`has_emited_iva_retention` falso), con la misma regla que el aviso de ISLR por aprobar. Cambia frente a 19, que solo avisa de las de ISLR.

#### Scenario: Retención de IVA de cliente en borrador

- **WHEN** se publica una factura de cliente con `generate_iva_retention` y su comprobante IVA queda en borrador
- **THEN** la factura cuenta un comprobante IVA, ninguno emitido, y el aviso se muestra

#### Scenario: Retención de IVA aprobada

- **WHEN** el comprobante IVA de la factura se emite
- **THEN** el aviso deja de mostrarse

### Requirement: Cálculo de la retención municipal por actividad económica

En líneas municipales, al asignar la actividad económica el sistema DEBE (MUST) tomar su alícuota (`economic.activity.aliquot`) y calcular `retention_amount = invoice_amount × alícuota / 100` (y el equivalente en moneda alterna), recalculando al cambiar la base o la alícuota; la actividad económica por defecto de la línea proviene del partner. Además, al modificar las líneas de una factura de proveedor con retenciones municipales, los montos DEBEN (MUST) recalcularse.

#### Scenario: Actividad con alícuota 2%

- **WHEN** una línea municipal con base 1000 recibe una actividad económica con alícuota 2
- **THEN** el monto retenido es 20

### Requirement: Catálogo de actividades económicas válido

El modelo `economic.activity` DEBE (MUST) exigir alícuota mayor que cero y unicidad del código por municipio (`models.Constraint` `_aliquot_mayor_cero` y `_code_uniq`; en Odoo 19 `_sql_constraints` ya no se lee); el ramo económico (`economic.branch`) DEBE (MUST) tener nombre único.

#### Scenario: Actividad duplicada en el municipio

- **WHEN** se crea una actividad con el mismo código y municipio que otra existente
- **THEN** la base de datos rechaza el registro por el constraint de unicidad

### Requirement: Código de concepto de pago único

Cada línea de concepto de pago (`payment.concept.line`) DEBE (MUST) tener un código único a nivel de sistema (`models.Constraint` `_unique_code` sobre `code`, campo obligatorio), y exige tipo de persona (limitado a los activos) y concepto de pago asociado (limitado a los de estado activo, con `ondelete="cascade"`). Un porcentaje de base imponible mayor a 100 no se rechaza con error: un aviso de onchange lo devuelve a 0.

#### Scenario: Código repetido

- **WHEN** se crea una línea de concepto con un código ya existente
- **THEN** el registro se rechaza indicando que el código de concepto ya existe

### Requirement: Retención IVA de cliente desde el registro de pagos

El wizard `account.payment.register` DEBE (MUST) permitir marcar el pago como retención IVA (`is_retention`): al activarlo carga las líneas de retención desde las facturas del contexto, fuerza el diario de retención IVA de clientes, apaga `group_payment` y bloquea la edición de los campos del pago (`edit_retention_fields = False`). Cuando alguna factura no tiene impuestos con monto mayor a cero, o ya tiene una línea en una retención IVA en borrador o emitida, el onchange NO lanza excepción: devuelve un aviso (`warning`) y vuelve a poner `is_retention` en falso, sin cargar líneas. Al confirmar, crea los pagos marcados como retención con monto tomado de las líneas de su propia factura, omite la publicación y la conciliación estándar, y crea un comprobante `account.retention` tipo `iva`/`out_invoice` copiando `retention_ref` en `code`, `number` y `correlative`, que luego emite (la publicación y conciliación las realiza la emisión del comprobante). Como la emisión valida el formato del número IVA, una referencia que no sea exactamente 14 dígitos numéricos DEBE (MUST) hacer fallar la confirmación. Los diarios de retención de proveedor (IVA, ISLR y municipal) DEBEN (MUST) quedar excluidos de los diarios seleccionables del wizard, sea o no un pago de retención.

#### Scenario: Registro de retención de cliente

- **WHEN** el usuario registra un pago de retención IVA sobre una factura de cliente con impuestos, indicando una referencia de 14 dígitos del comprobante del cliente
- **THEN** se crea y emite un comprobante IVA `out_invoice` con esa referencia, con sus pagos conciliados a la factura

#### Scenario: Factura con retención vigente

- **WHEN** se marca `is_retention` y alguna factura seleccionada ya tiene retención IVA en borrador o emitida
- **THEN** el wizard muestra un aviso, desactiva la opción de retención y no carga líneas

#### Scenario: Referencia de comprobante con formato inválido

- **WHEN** se confirma el registro con una `retention_ref` que no tiene 14 dígitos numéricos
- **THEN** la emisión del comprobante lanza el `ValidationError` de formato del número IVA

### Requirement: Retenciones de facturación a terceros solo sobre facturas publicadas

Para comprobantes marcados `is_third_party_retention`, el sistema DEBE (MUST) impedir crearlos o modificarlos cuando alguna factura de sus líneas no está publicada.

#### Scenario: Creación sobre factura en borrador

- **WHEN** se crea una retención de terceros cuyas líneas apuntan a una factura en borrador
- **THEN** se lanza un `UserError` indicando que no pueden crearse retenciones para facturas en borrador o canceladas

### Requirement: Generación masiva de retenciones ISLR

El wizard `batch.retentions.wizard` DEBE (MUST) separar las facturas seleccionadas en válidas (`is_isrl_retention_available`, sin retención ISLR emitida, `count_islr_retention = 0` y estado `posted`) e inválidas —a las inválidas les apaga la marca `post_retention`— y generar retenciones **siempre de tipo ISLR** en `create_muti_retencion` (el campo `type_retention` del wizard solo alimenta el nombre mostrado, no el tipo creado): una por factura, o una por partner agrupando sus facturas si `group_retentions` está activo. Las facturas válidas sin conceptos de pago se omiten en silencio. En el modo por factura, la retención se emite cuando `create_retentions_of_suppliers_in_draft` está desactivado, el `move_type` es de proveedor (`in_invoice`, `in_refund`, `in_debit`) y la línea tiene `post_retention`; en el modo agrupado se emite con las mismas condiciones sobre la factura de referencia y cuando alguna línea del proveedor tiene `post_retention`. En ambos modos las facturas sin nada que retener por el sustraendo se omiten sin abortar el lote. En ambos modos el número del comprobante se escribe en `islr_voucher_number` de las facturas. Si no hay facturas válidas DEBE (MUST) lanzar un error.

#### Scenario: Lote sin facturas válidas

- **WHEN** se procesa el lote y ninguna factura cumple las condiciones
- **THEN** se lanza un `UserError` indicando que no hay retenciones válidas para procesar

#### Scenario: Lote agrupado por proveedor

- **WHEN** se procesa un lote con `group_retentions` activo y varias facturas de un mismo proveedor
- **THEN** se crea un único comprobante ISLR con las líneas de todas las facturas de ese proveedor

#### Scenario: Lote agrupado con emisión automática

- **WHEN** en el modo agrupado alguna línea tiene `post_retention` y la compañía no crea retenciones en borrador para una factura de proveedor
- **THEN** el comprobante agrupado se emite

#### Scenario: Lote con una factura sin nada que retener

- **WHEN** el lote incluye una factura cuyo sustraendo cubre el cálculo
- **THEN** las demás generan su retención y esa queda sin comprobante y con la nota

#### Scenario: Factura válida sin conceptos de pago

- **WHEN** una factura clasificada como válida no devuelve conceptos de pago desde sus líneas
- **THEN** se omite sin crear comprobante y sin avisar al usuario

### Requirement: Exportación TXT de retenciones IVA para el SENIAT

El wizard `wizard.retention.iva` DEBE (MUST) validar antes de generar el TXT que exista rango de fechas, que la compañía tenga RIF (`vat`) y que existan comprobantes emitidos en el período con `type_retention = iva` y `type` `in_invoice` o `in_refund` de la compañía activa, filtrando por el campo `date` (fecha del comprobante) y no por la fecha contable; los comprobantes de proveedor de tipo `in_debit` quedan fuera tanto del conteo como del archivo. El conteo del wizard y la búsqueda del controlador comparten un único dominio (`_get_retention_iva_domain`). El tipo de documento es `01` para facturas, `03` para notas de crédito (`in_refund`, con el documento afectado tomado de `reversed_entry_id`) y `02` para notas de débito, que se reconocen por el documento (`account.move._is_debit_note()`: factura con `debit_origin_id`, en cualquier diario) y cuyo comprobante es `in_invoice`, con su origen como documento afectado; una factura sin origen de un diario con `is_debit` sale `01`; el documento afectado es `0` cuando no hay documento origen y el número de control sale vacío si el documento no lo tiene. El archivo se entrega por el controlador `/web/binary/download_retention_iva_txt` con una fila por línea de retención, separada por tabuladores en orden fijo (RIF del agente tomado del partner de la compañía, período `AAAAMM`, fecha de factura, tipo de operación "C", tipo de documento, RIF del proveedor con `prefix_vat`, número de documento, número de control, monto total, base imponible, IVA retenido, documento afectado, número de comprobante, monto exento, alícuota y número de expediente "0"), usando los montos en moneda alterna cuando la moneda base de la compañía no es VEF.

#### Scenario: Período sin retenciones

- **WHEN** se genera el TXT de un período sin comprobantes IVA de proveedor emitidos
- **THEN** se lanza un `UserError` indicando que no se encontraron retenciones en el período

#### Scenario: Período con solo retenciones sobre notas de crédito

- **WHEN** en el período únicamente existen comprobantes IVA emitidos con `type = in_refund`
- **THEN** el wizard no lanza el error de período sin retenciones y el archivo trae una fila por cada línea de esos comprobantes

#### Scenario: Facturas y notas de crédito en el mismo período

- **WHEN** en el período existen comprobantes IVA emitidos de una factura y de una nota de crédito de proveedor
- **THEN** el TXT incluye ambos; la fila de la nota de crédito lleva tipo de documento `03`, el número de la factura revertida como documento afectado y base e IVA retenido en positivo

#### Scenario: Nota de débito nativa de proveedor

- **WHEN** el comprobante corresponde a una ND creada con el asistente `account.debit.note` en el diario normal de compras
- **THEN** la fila lleva tipo de documento `02`, la factura de origen como documento afectado y la fecha propia de la ND

#### Scenario: Factura en un diario marcado «Es débito»

- **WHEN** el comprobante corresponde a una factura sin `debit_origin_id` de un diario con `is_debit`
- **THEN** la fila lleva tipo de documento `01` y `0` como documento afectado

#### Scenario: Compañía sin RIF

- **WHEN** se genera el TXT y la compañía no tiene `vat`
- **THEN** se lanza un `UserError` indicando la falta del RIF

### Requirement: Reporte ARCV de retenciones ISLR por proveedor

El wizard `arcv.report` DEBE (MUST) generar el comprobante ARCV de un proveedor agrupando las líneas de retención ISLR emitidas (`type = in_invoice`) del rango de fechas por año, mes y porcentaje de tarifa, totalizando base retenida y monto retenido (en moneda base y alterna) por grupo, e incluyendo el monto pagado de las facturas no asociado a retenciones.

#### Scenario: Proveedor con retenciones en dos meses

- **WHEN** se imprime el ARCV de un proveedor con retenciones ISLR emitidas en dos meses distintos
- **THEN** el reporte muestra una fila por combinación período/porcentaje con sus totales

### Requirement: Reporte XLSM de ISLR del período

El wizard `wizard.retention.islr` DEBE (MUST) generar el Excel con macro (XLSM) de los comprobantes con `type_retention = islr`, `type = in_invoice` y estado `emitted` cuya `date_accounting` cae en el rango, con una fila por línea (RIF retenido con `prefix_vat`, número de factura y número de control recortados a sus últimos 10 caracteres sin guiones, fecha de operación, código de concepto de la línea de concepto que coincide con el tipo de persona del partner, monto de operación y porcentaje de la tarifa de esa línea), ordenadas por fecha, y lanzar un `ValidationError` si no existen comprobantes en el período. El dominio construido desde `print_report` NO filtra por compañía: el alcance queda determinado por las reglas de registro del usuario, de modo que el archivo puede incluir comprobantes de otras compañías permitidas mientras el encabezado imprime el RIF y el período de la compañía activa. El monto de operación se toma de `foreign_invoice_amount` cuando la moneda alterna de la compañía es VEF y de `invoice_amount` en caso contrario.

#### Scenario: Período sin retenciones ISLR

- **WHEN** se genera el reporte y no hay comprobantes ISLR de proveedor emitidos en el rango
- **THEN** se lanza un `ValidationError` indicando que no se encontraron retenciones en el período

#### Scenario: Usuario con acceso a varias compañías

- **WHEN** un usuario con acceso a dos compañías genera el XLSM desde una de ellas
- **THEN** el archivo incluye las retenciones ISLR emitidas de ambas compañías, con el encabezado de la compañía activa

### Requirement: Bloqueo de impresión del comprobante en borrador

El sistema DEBE (MUST) impedir descargar el PDF del comprobante de retención (`l10n_ve_payment_extension.retention_voucher_template`) cuando el comprobante está en estado borrador (override de `_render_qweb_pdf` en `ir.actions.report`).

#### Scenario: Descarga de comprobante en borrador

- **WHEN** se intenta imprimir el comprobante de una retención en estado `draft`
- **THEN** se lanza un `ValidationError` indicando que no puede descargarse en borrador

### Requirement: Aislamiento multi-compañía de las retenciones

El comprobante y sus líneas DEBE (MUST) restringirlos una regla de registro global (`ir.rule`) por modelo a las compañías del usuario (`company_id` en `company_ids` o vacío), con `company_id` obligatorio y por defecto la compañía activa en ambos modelos (en el comprobante además `readonly`). La verificación de coherencia entre compañías de Odoo solo está activa en `account.retention` (`_check_company_auto = True`): en `account.retention.line` y en el wizard `wizard.retention.islr` el atributo se escribió como `check_company = True`, que no es reconocido por el ORM y por lo tanto no valida nada.

#### Scenario: Usuario de otra compañía

- **WHEN** un usuario sin acceso a la compañía de un comprobante consulta las retenciones
- **THEN** ese comprobante y sus líneas no aparecen en los resultados

#### Scenario: Línea con factura de otra compañía

- **WHEN** se asigna a una línea de retención una factura de una compañía distinta a la de la línea
- **THEN** el ORM no bloquea la asignación, porque la línea no declara `_check_company_auto`

### Requirement: Borrado en cascada de líneas de retención y de sus pagos

Las relaciones de `account.retention.line` DEBEN (MUST) declararse con `ondelete="cascade"` hacia el comprobante (`retention_id`), la factura (`move_id`), el concepto de pago (`payment_concept_id`) y la actividad económica (`economic_activity_id`), de modo que eliminar cualquiera de esos registros elimina también las líneas de retención que lo referencian. Además, `unlink` de la línea DEBE (MUST) eliminar el `account.payment` asociado (`payment_id`) antes de borrarse, y `unlink` del pago DEBE (MUST) desvincular sus líneas de retención; el `retention_id` del pago también es `ondelete="cascade"`, por lo que borrar un comprobante en borrador arrastra sus pagos.

#### Scenario: Eliminación de una línea con pago

- **WHEN** se elimina una línea de retención que tiene un pago asociado
- **THEN** el pago se elimina junto con la línea

#### Scenario: Eliminación de un catálogo referenciado

- **WHEN** se elimina un concepto de pago o una actividad económica usados por líneas de retención
- **THEN** esas líneas de retención se eliminan por la cascada de la base de datos

### Requirement: Propagación de la condición de retención de la compañía al contacto

Al escribir `condition_withholding_id` en `res.company`, el sistema DEBE (MUST) copiar ese valor al `withholding_type_id` del partner de la compañía, de modo que el porcentaje usado en las retenciones IVA de cliente (que se lee del partner de la compañía) quede alineado con la configuración de la compañía. La copia ocurre solo en el `write` de la compañía: una compañía que nunca se editó queda sin tipo de retención y no puede generar retenciones IVA de cliente hasta configurarla.

#### Scenario: Cambio de la condición de retención en ajustes

- **WHEN** se guarda en la compañía una nueva condición de retención
- **THEN** el partner de la compañía queda con ese mismo tipo de retención en `withholding_type_id`

#### Scenario: Compañía sin partner

- **WHEN** se escribe la condición de retención en una compañía sin partner asociado
- **THEN** la escritura se completa sin propagar el valor

### Requirement: Tipo de persona permitido según el tipo de contacto

El dominio de `type_person_id` en el formulario del contacto DEBE (MUST) ofrecer solo los tipos de persona activos que corresponden a `is_company`, calculados en `allowed_type_person_ids`: una persona (`is_company` falso) solo puede ser `PN Residente` o `PN No Residente`; una compañía solo puede ser alguno de los demás tipos, todos personas jurídicas (`PJ Domiciliada`, `PJ No Domiciliada`, `Instituciones Financieras No Domiciliadas`, `Otras PJ No Domiciliada` y `PJ Empresa Emisora De Radio Domiciliada`). Al cambiar `is_company`, el `onchange` DEBE (MUST) vaciar `type_person_id` si el tipo elegido deja de estar permitido.

#### Scenario: Contacto de tipo persona

- **WHEN** se abre el selector de tipo de persona de un contacto con `is_company` falso
- **THEN** solo se ofrecen `PN Residente` y `PN No Residente`

#### Scenario: Contacto de tipo compañía

- **WHEN** se abre el selector de tipo de persona de un contacto con `is_company` verdadero
- **THEN** se ofrecen los cinco tipos de persona jurídica y no los dos de persona natural

#### Scenario: Cambio de persona a compañía

- **WHEN** un contacto con tipo `PN Residente` cambia a compañía
- **THEN** `type_person_id` queda vacío

### Requirement: Tipo de contribuyente según el tipo de persona

El campo `taxpayer_type` del contacto DEBE (MUST) ofrecer solo `ordinary` y `formal` cuando el tipo de persona es `PN Residente` (`allowed_taxpayer_types`, aplicado con el widget `filterable_selection`), y al elegir `PN Residente` con contribuyente `special` el `onchange` DEBE (MUST) pasarlo a `ordinary`. Para un tipo de persona no residente (`PN No Residente`, `PJ No Domiciliada`, `Instituciones Financieras No Domiciliadas` y `Otras PJ No Domiciliada`) el campo DEBE (MUST) ocultarse y quedar en `ordinary` al elegir el tipo, y una restricción (`_check_non_resident_taxpayer_type`) DEBE (MUST) rechazar el guardado de un no residente con contribuyente `special`, también por importación o API. El contacto de la propia compañía no se modifica por estas reglas.

#### Scenario: PN Residente no ofrece contribuyente especial

- **WHEN** el tipo de persona del contacto es `PN Residente`
- **THEN** el selector de tipo de contribuyente ofrece solo `ordinary` y `formal`

#### Scenario: Elegir PN Residente con contribuyente especial

- **WHEN** un contacto con contribuyente `special` cambia su tipo de persona a `PN Residente`
- **THEN** `taxpayer_type` pasa a `ordinary`

#### Scenario: Tipo de persona no residente

- **WHEN** se elige un tipo de persona no residente
- **THEN** el campo de contribuyente se oculta y `taxpayer_type` queda en `ordinary`

#### Scenario: No residente con contribuyente especial

- **WHEN** se guarda un contacto no residente con `taxpayer_type` en `special`
- **THEN** se lanza un `ValidationError` indicando que un contacto no residente no puede ser contribuyente especial

### Requirement: Tipo de retención por defecto del contacto según la tabla de retención de IVA

El método `_apply_default_withholding_type`, disparado por el `onchange` de `type_person_id` y de `taxpayer_type`, DEBE (MUST) fijar `withholding_type_id` según la tabla de retención de IVA validada por funcional en la tarea 86944: no se propone ningún valor mientras el contacto no tenga tipo de persona; con contribuyente `formal` queda vacío porque no cobra IVA; un tipo de persona no residente tiene siempre 100 %; `PN Residente` tiene 100 % por defecto; cualquier otro residente (`PJ Domiciliada` y `PJ Empresa Emisora De Radio Domiciliada`) tiene 75 % por defecto. Un valor ya elegido (75 % o 100 %) DEBE (MUST) conservarse al cambiar el tipo de persona o de contribuyente, salvo para un no residente o un contribuyente `formal`. El contacto de la propia compañía NO DEBE (MUST NOT) modificarse, porque su tipo de retención viene de la configuración de la compañía. La regla vive en el formulario: la creación por importación o API no ejecuta los `onchange`.

En la vista, `withholding_type_id` DEBE (MUST) ocultarse únicamente con contribuyente `formal`, ser obligatorio para un contribuyente `special` residente y para `PN Residente` (siempre que no sea el contacto de la compañía, donde es de solo lectura) y opcional en el resto.

#### Scenario: Contacto nuevo sin tipo de persona

- **WHEN** se abre un contacto nuevo y todavía no se elige el tipo de persona
- **THEN** `withholding_type_id` queda vacío

#### Scenario: PJ Domiciliada con contribuyente ordinario o especial

- **WHEN** un contacto con tipo `PJ Domiciliada` tiene contribuyente `ordinary` o `special` y el campo está vacío
- **THEN** `withholding_type_id` toma el valor de 75 % y el campo es visible y editable a 100 %

#### Scenario: Contribuyente formal

- **WHEN** un contacto residente tiene contribuyente `formal`
- **THEN** `withholding_type_id` queda vacío y el campo se oculta

#### Scenario: PN Residente

- **WHEN** un contacto de tipo `PN Residente` con contribuyente `ordinary` tiene el campo vacío
- **THEN** `withholding_type_id` toma el valor de 100 % y el campo es obligatorio

#### Scenario: Tipo de persona no residente

- **WHEN** se elige un tipo de persona no residente
- **THEN** `withholding_type_id` queda en 100 %, aunque tuviera otro valor, para que la retención de IVA de sus facturas pueda generarse

#### Scenario: Valor elegido a mano

- **WHEN** un contacto `PJ Domiciliada` con 100 % elegido a mano pasa de contribuyente `special` a `ordinary`
- **THEN** `withholding_type_id` se conserva en 100 %

#### Scenario: Del contribuyente formal al ordinario

- **WHEN** un contacto `PJ Domiciliada` pasa de contribuyente `formal` a `ordinary`
- **THEN** `withholding_type_id`, vacío, vuelve a tomar el valor por defecto de 75 %

#### Scenario: Contacto de la propia compañía

- **WHEN** se evalúa el contacto de la propia compañía
- **THEN** `withholding_type_id` no se modifica y el campo es de solo lectura

### Requirement: Fuente de la información fiscal de la retención según el flujo y el contacto

La información fiscal que usa una retención DEBE (MUST) resolverse en tiempo de ejecución, sin copiar datos al contacto hijo ni agregar campos. Para la retención de IVA, `account.move._get_iva_withholding_partner(partner=None)` DEBE (MUST) devolver el partner de la compañía en facturas de venta (`out_invoice`, `out_refund`, `out_receipt`), porque el porcentaje lo define la condición de retención de la compañía (`condition_withholding_id`), y en facturas de compra el contacto de la factura (o `partner`, si se indica) resuelto con `res.partner._get_retention_partner()`. `_get_retention_partner()` DEBE (MUST) devolver el `commercial_partner_id` del contacto, o el propio contacto si no pertenece a una empresa. Este partner fiscal se usa en `_create_retention`, `compute_retention_lines_data`, el onchange de la línea de retención y el reporte de líneas de retención (`retention_line_report`, que une la compañía en ventas y el partner comercial en compras). Para el ISLR, el tipo de persona (`_get_islr_type_person_id`, `validate_islr`, `_validate_islr_retention_fields` y el TXT del wizard) se toma del contacto resuelto con `_get_retention_partner()` en compras, y de la compañía en `out_invoice`. Un contacto hijo NO DEBE (MUST NOT) recibir un error por no tener datos fiscales propios mientras su empresa los tenga. Las notas de crédito de cliente (`out_refund`) siguen hoy la rama del cliente en el ISLR; ese caso queda fuera de este requisito.

#### Scenario: Compra a un contacto hijo de una empresa

- **WHEN** se publica una factura de proveedor de un contacto hijo sin tipo de retención propio, cuya empresa tiene 75 %
- **THEN** la retención de IVA se genera con 75 % y la factura se publica sin error

#### Scenario: Venta a un cliente con retención de IVA

- **WHEN** se genera la retención de IVA de una factura de venta
- **THEN** el porcentaje sale del tipo de retención del partner de la compañía, aunque el cliente tenga otro valor en su ficha

#### Scenario: Venta con la compañía sin condición de retención

- **WHEN** se genera la retención de IVA de una factura de venta y el partner de la compañía no tiene `withholding_type_id`
- **THEN** se lanza un `UserError` indicando que el partner no tiene tipo de retención

#### Scenario: ISLR de un contacto hijo

- **WHEN** se valida la retención ISLR de una factura de proveedor de un contacto hijo sin tipo de persona propio
- **THEN** se usa el tipo de persona de su empresa para emparejar el concepto de pago y no se lanza error por tipo de persona

### Requirement: Los montos de una línea de retención de IVA de proveedor deben ser de solo lectura

El sistema SHALL mostrar `invoice_total`, `invoice_amount`, `iva_amount` y `retention_amount` como campos de solo lectura (con su valor preservado al guardar, vía `force_save`) en cada línea de `account.retention.line` cuando la retención (`account.retention.type`) sea de proveedor (`in_invoice`, `in_refund` o `in_debit`).

Para retenciones de cliente (`out_invoice`, `out_refund`, `out_debit`) estos campos SHALL permanecer editables, sujeto solo a las reglas de `state` ya existentes.

#### Scenario: Retención de proveedor

- **GIVEN** una retención de IVA con `type = 'in_invoice'`
- **WHEN** se abre su formulario
- **THEN** `invoice_total`, `invoice_amount`, `iva_amount` y `retention_amount` de cada línea SHALL aparecer de solo lectura

#### Scenario: Retención de cliente

- **GIVEN** una retención de IVA con `type = 'out_invoice'`
- **WHEN** se abre su formulario
- **THEN** `invoice_total`, `invoice_amount`, `iva_amount` y `retention_amount` de cada línea SHALL seguir siendo editables (según el estado de la retención)

### Requirement: Una factura no puede estar en dos comprobantes de retención del mismo tipo, partner y diferenciador al emitir

Al ejecutar `action_post`, el sistema DEBE (MUST) llamar a `_check_duplicate_invoices_all_states` ANTES de las validaciones específicas de `_check_duplicate_retention_lines`. Si alguna factura del comprobante ya figura en otro comprobante en estado `draft` o `emitted` con el mismo `type_retention`, el mismo `partner_id` y el mismo diferenciador, DEBE (MUST) lanzar un `UserError` (mensaje en inglés con traducción al español en `i18n/es_VE.po`) indicando la factura, el otro comprobante y su estado. El diferenciador es: IVA, la alícuota (`aliquot`); ISLR, el concepto de pago (`payment_concept_id`); municipal, la actividad económica (`economic_activity_id`). Los comprobantes `cancel` y los de otro `type_retention` NO bloquean. El sistema NO cancela ni elimina automáticamente ningún borrador: dos borradores sobre la misma factura pueden coexistir hasta que se intente emitir alguno.

La misma factura PUEDE (MAY) estar en varios comprobantes del mismo tipo y partner cuando el diferenciador es distinto (por ejemplo, ISLR de conceptos distintos o IVA de alícuotas distintas). El duplicado se detecta en la primera emisión, aun cuando el otro comprobante siga en borrador (caso de la factura consolidada en otro comprobante, ticket #15531). Comprobantes de distinto partner sobre la misma factura (facturación a cuenta de terceros, ta #65929) NO se bloquean entre sí por este control; entre ellos siguen aplicando las reglas de `_check_duplicate_retention_lines` (ISLR por base acumulada por concepto, IVA por alícuota, municipal por actividad). En particular, el IVA de terceros a la misma alícuota sigue bloqueado por `_check_iva_duplicate_lines` (preexistente, #1303) cuando el otro comprobante ya está emitido.

Decisión de diseño (responsable de la vertical, por exigencia de la gerencia): el bloqueo aplica solo con misma factura, mismo tipo de retención, mismo partner y mismo diferenciador.

En acciones automatizadas/cron (`automated_action`/`cron_id` en el contexto) el bloqueo deja una nota en el chatter del comprobante y `action_post` devuelve `False`, igual que el resto de las validaciones.

#### Scenario: Factura consolidada en otro comprobante

- **GIVEN** la factura B en la retención A (consolidada) y en su retención individual B en borrador, con el mismo diferenciador
- **WHEN** se emite A, o luego B
- **THEN** se lanza un `UserError` que nombra el otro comprobante y su estado

#### Scenario: Misma factura con distinto diferenciador

- **GIVEN** dos comprobantes del mismo tipo y partner sobre la misma factura, con alícuota (IVA), concepto (ISLR) o actividad (municipal) distintos
- **WHEN** se emite cualquiera de ellos
- **THEN** no se lanza el error de duplicidad

#### Scenario: Diferenciador vacío no actúa como comodín

- **GIVEN** dos comprobantes del mismo tipo y partner sobre la misma factura, donde el diferenciador de uno está vacío (sin concepto de pago o sin actividad económica) y el del otro tiene valor
- **WHEN** se emite cualquiera de ellos
- **THEN** no se lanza el error de duplicidad, en ningún sentido; el vacío se trata como un valor más y solo bloquea contra otro comprobante igualmente vacío

#### Scenario: Línea de IVA con alícuota 0

- **GIVEN** un comprobante de retención de IVA al que el usuario agrega una línea con "Agregar una línea"
- **WHEN** la factura elegida no tiene IVA, o el usuario escribe alícuota 0 en la línea
- **THEN** no se crea una línea con alícuota 0: si la factura no tiene IVA se limpia la factura y se avisa, y si el usuario escribe 0 la línea vuelve a la alícuota de la factura y se avisa. No existe retención de IVA con alícuota 0 (no hay IVA que retener) y una línea así escondería la factura de los chequeos de duplicidad

#### Scenario: Aprobar una retención de IVA con una línea de alícuota 0
- **GIVEN** una retención de IVA en borrador con una línea de alícuota 0 (creada por cualquier vía)
- **WHEN** el usuario pulsa Aprobar (`action_post`)
- **THEN** se muestra un error claro con las facturas afectadas y la retención no se emite; la línea no se ignora (no existe retención de IVA al 0%). En acciones automatizadas o cron se deja nota en el chatter y se devuelve `False`. ISLR y municipal no se ven afectados

#### Scenario: Facturas ofrecidas por "Agregar una línea" en una retención de IVA
- **GIVEN** una retención de IVA en borrador (nueva, reabierta, o creada al confirmar la factura)
- **WHEN** se abre el formulario
- **THEN** `available_invoice_ids` es un campo computado, no almacenado, que se recalcula al abrir: las facturas publicadas del cliente con IVA, saldo pendiente, sin comprobante de IVA y sin línea de retención de IVA en borrador o emitida de otra retención. Las facturas de las líneas de la propia retención siempre se incluyen (no se las quita la línea ni el número de comprobante que Odoo les asigna al crearla). En retenciones de terceros son las facturas de sus propias líneas. ISLR y municipal siguen usando `allowed_lines_move_ids`, y una retención ya emitida no ofrece facturas

#### Scenario: Comprobantes de terceros distintos sobre la misma factura

- **GIVEN** dos comprobantes del mismo tipo con partners distintos sobre la misma factura
- **WHEN** se emite cualquiera de ellos
- **THEN** no se lanza el error de duplicidad por factura (sí aplican las reglas por concepto/alícuota/actividad contra los ya emitidos)

#### Scenario: Comprobante cancelado o de otro tipo

- **WHEN** la otra retención con la misma factura está `cancel`, o es de otro `type_retention`
- **THEN** no se lanza el error de duplicidad

### Requirement: Los botones de retenciones de la factura abren las vistas de su tipo

`account.move.action_view_retention` DEBE (MUST) abrir las retenciones de la factura según `retention_type` del contexto (`iva`, `islr` o `municipal`) con las vistas de ese tipo indicadas de forma explícita (formulario, y lista cuando hay más de una; ISLR no tiene lista propia). Con una sola retención abre su formulario; con varias, la lista filtrada por esas retenciones. Un `retention_type` ausente o desconocido, o una factura sin retenciones de ese tipo, no devuelve acción.

#### Scenario: Retención ISLR única

- **GIVEN** una factura con una retención ISLR
- **WHEN** se pulsa el botón de retención ISLR
- **THEN** se abre el formulario ISLR de esa retención, no el de otro tipo

#### Scenario: Varias retenciones municipales

- **GIVEN** una factura con dos retenciones municipales
- **WHEN** se pulsa el botón de retención municipal
- **THEN** se abre la lista municipal filtrada por esas dos retenciones y, al abrir una, el formulario municipal

### Requirement: Retenciones de IVA en los libros fiscales según el alcance del libro

El módulo DEBE (MUST) extender `wizard.accounting.reports` para que las retenciones de IVA emitidas (`account.retention` en estado `emitted`, tipo `iva`) se seleccionen para las compañías del alcance del libro (`report_company_ids`) y no solo para la compañía activa, de modo que el libro consolidado incluya las retenciones de la matriz y de sus sucursales del mismo RIF y que el total de retenciones del resumen se calcule sobre ese mismo conjunto.

Las facturas traídas por sus retenciones y las líneas RET del libro de ventas DEBEN (MUST) pasar por `_filter_retention_moves()`, para que un módulo que segmente los libros por flujo (Estándar / Operativo) también segmente las retenciones.

#### Scenario: Retención de una sucursal en el libro consolidado

- **WHEN** se genera el libro de ventas con alcance consolidado y una sucursal tiene una retención de IVA emitida en el período
- **THEN** la retención aparece en el libro y en el total de retenciones del resumen

#### Scenario: Libro solo de la matriz

- **WHEN** el alcance es `main` y la retención pertenece a una sucursal
- **THEN** la retención no aparece en el libro

#### Scenario: Módulo que segmenta el libro excluye la factura retenida

- **WHEN** se genera el libro y el hook excluye una factura con retención de IVA emitida en el período
- **THEN** la factura, su fila RET y su monto no aparecen en el libro ni en el total de retenciones

### Requirement: Fechas por defecto de los wizards y respaldo de la línea de retención

Las fechas por defecto de los wizards de retención IVA e ISLR DEBEN (MUST) evaluarse al abrir el wizard con `fields.Date.context_today`, no al importar el módulo (`date.today()` quedaba fijo hasta reiniciar el servidor). El respaldo de fecha de la línea de retención DEBE (MUST) usar `context_today`.

#### Scenario: Wizard abierto un mes después de arrancar el servidor

- **WHEN** se abre el wizard de retención IVA o ISLR
- **THEN** el rango por defecto es el del mes actual del usuario

### Requirement: Las diferencias de precisión entre monedas al cerrar una factura en moneda extranjera se registran en diferencial cambiario

Cuando una retención (IVA, ISLR o Municipal; sobre facturas, notas de crédito o notas de débito, de cliente o de proveedor) recae sobre un documento en moneda extranjera, el sistema DEBE (MUST) comparar el monto retenido (moneda de la compañía) contra lo adeudado del documento llevando los montos a la moneda del documento con `_convert()` a la fecha del documento (la fecha de la tasa manda; si la tasa de esa fecha cambia, el proceso es regresar el documento a borrador y volver a fijar la fecha para que recalcule). Si esa diferencia, en cualquiera de los dos sentidos (excedente o faltante), es redondeo entre monedas (ver las dos reglas del siguiente requisito), el sistema DEBE (MUST) tratarla como redondeo entre monedas: aceptar la retención y declarar la diferencia exacta como línea de `write_off` en el MISMO asiento del pago de retención, de modo que el documento quede en cero y conciliado por completo en ambas monedas. Si no se cumple ninguna de las dos reglas, el sistema DEBE (MUST) tratarla como un monto real: un excedente se rechaza (`action_post`, `check_retention_amount`) y un faltante deja el saldo abierto sin writeoff. En un documento en moneda de la compañía la comparación SIGUE siendo estricta.

La cuenta y el signo del writeoff dependen de la dirección del pago de retención (`inbound`: cliente, nota de crédito de proveedor y nota de débito de cliente; `outbound`: proveedor, nota de crédito de cliente y nota de débito de proveedor): en `inbound` el excedente es crédito a la cuenta de ganancia por diferencial cambiario y el faltante es débito a la de pérdida; en `outbound` el excedente es débito a pérdida y el faltante es crédito a ganancia. Si la cuenta que corresponde no está configurada en la compañía, el sistema DEBE (MUST) detener la emisión con un error que nombre esa cuenta, en vez de dejar un residual silencioso en la cuenta por cobrar/pagar.

#### Scenario: Excedente por redondeo en factura de cliente en dólares

- **GIVEN** una factura de cliente en moneda extranjera con adeudado de 45.600 VES
- **WHEN** se emite una retención por 45.600,01 VES
- **THEN** la retención se emite y el pago lleva una línea de writeoff de 0,01 VES (crédito a ganancia)
- **AND** la factura queda en 0 VES / 0 USD, pagada y conciliada

#### Scenario: Faltante por redondeo en factura de cliente en dólares

- **GIVEN** la misma factura
- **WHEN** se emite una retención por 45.599,99 VES
- **THEN** el pago lleva una línea de writeoff de 0,01 VES (débito a pérdida)
- **AND** la factura queda en 0 VES / 0 USD, pagada y conciliada, sin polvo en VES

#### Scenario: Faltante real

- **WHEN** la diferencia equivale a un centavo de la moneda del documento
- **THEN** no se crea writeoff y la factura queda en estado parcial con ese saldo

### Requirement: El monto de la retención de IVA y la tolerancia de redondeo entre monedas se calculan en un solo lugar

El monto de la retención de IVA en moneda de compañía DEBE (MUST) calcularse únicamente con `account.retention.compute_iva_retention_amount(monto_impuesto, porcentaje)`: lo usan la carga de líneas (`compute_retention_lines_data`), la línea de retención (`_apply_iva_tax_group_values`) y los portales, que pasan su propio porcentaje. Un cambio en la regla de cálculo DEBE (MUST) propagarse a todos.

La diferencia entre lo retenido y lo adeudado, en moneda de compañía, DEBE (MUST) tratarse como redondeo entre monedas únicamente por `account.move._retention_difference_within_currency_precision`, con `_convert()` a la fecha del documento y estas dos reglas (cualquiera de ellas):

1. `abs(diff) <= _retention_amount_tolerance()`: el mayor paso de la moneda de compañía que, llevado a la moneda del documento, queda por debajo de medio centavo de esa moneda.
2. La retención, llevada a la moneda del documento, cierra la deuda comercial (`amount_residual`) a la precisión de esa moneda Y `abs(diff) <= _retention_max_accepted_difference()` (menos de un centavo completo de la moneda del documento).

Ambos límites son 0 en documentos en moneda de compañía (comparación estricta). El redondeo entre monedas SOLO aplica cuando la moneda de la compañía es el bolívar (VEF/VES, `is_venezuelan_bolivar()`); en otra moneda base la comparación es estricta y no se declara diferencia. Las cuentas de ganancia y pérdida por diferencial se toman de la compañía de la factura (`move.company_id`), no de la compañía activa. Los portales DEBEN (MUST) usar esos mismos métodos.

Los valores alternos `foreign_*` de las líneas de retención son heredados: no se usan en cálculos. Cualquier cifra alterna de una retención que se muestre DEBE (MUST) ser referencial y salir de convertir el monto en moneda de compañía con `currency._convert()`.

#### Scenario: Cambio en la regla de cálculo del monto

- **WHEN** se modifica `compute_iva_retention_amount`
- **THEN** las líneas cargadas por `compute_retention_lines_data` y por la línea de retención usan el nuevo cálculo

#### Scenario: Diferencia dentro y fuera de la tolerancia

- **WHEN** la retención difiere de lo adeudado por una cantidad menor o igual a `_retention_amount_tolerance()` en una factura en moneda extranjera
- **THEN** la diferencia se trata como redondeo y se lleva a diferencial cambiario
- **AND** una diferencia mayor (un paso más de la moneda de compañía) se trata como diferencia real salvo que se cumpla la regla 2

#### Scenario: La regla 2 respeta su tope

- **WHEN** la retención cierra la deuda comercial en la moneda del documento pero la diferencia supera `_retention_max_accepted_difference()`
- **THEN** la diferencia se trata como monto real y no se lleva a diferencial cambiario

### Requirement: Tasa editada tras crear la factura bloquea las reglas de redondeo

Cuando `_retention_difference_within_currency_precision` tenga que evaluar una diferencia no nula sobre un documento en moneda extranjera, el sistema DEBE (MUST) comparar la tasa de la fecha del documento con `invoice_currency_rate` y lanzar `UserError` si difieren, tanto al crear/editar las líneas de la retención como al emitirla. Sin diferencia, o en moneda de compañía, no se revisa nada.

#### Scenario: Tasa del día editada después de confirmar la factura
- **GIVEN** una factura en USD confirmada con una tasa y la tasa de su fecha editada después
- **WHEN** la retención tiene una diferencia contra el pendiente
- **THEN** el sistema lanza `UserError` indicando que la tasa registrada difiere de la de la factura y que se corrija la factura o la tasa registrada

### Requirement: El importe alterno del pago de una retención usa la fecha de tasa de su asiento

El importe alterno (`foreign_amount`) de un pago de retención (`is_retention`) DEBE (MUST) calcularse con la misma fecha de tasa con la que se valoran las líneas de su asiento: la fecha de la factura retenida (`invoice_date`, o `date` si falta) cuando todas las líneas del pago pertenecen a una única factura, y no con `payment.date` (la fecha contable de la retención). Ambos lados DEBEN (MUST) compartir la misma regla (`account.payment._get_retention_foreign_rate_date`) para que no puedan diverger. Los pagos que no son retención conservan el cálculo por `payment.date`. La fecha contable del pago y de su asiento no cambia.

#### Scenario: Tasa distinta entre la fecha de la factura y la fecha contable de la retención

- **WHEN** se emite una retención (IVA, ISLR o municipal, de cliente o de proveedor; sobre factura, nota de crédito o nota de débito) en una fecha cuya tasa difiere de la tasa de la fecha de la factura retenida
- **THEN** `foreign_amount` del pago es igual al monto alterno de cada línea del asiento, calculado con la tasa de la fecha de la factura
- **AND** `payment.date` y la fecha del asiento siguen siendo la fecha contable de la retención

#### Scenario: Pago que no es retención

- **WHEN** el pago no es una retención (creado con el formulario del pago o con el asistente "Registrar pago")
- **THEN** `foreign_amount` se calcula con `payment.date` como antes
- **AND** coincide con el monto alterno de cada línea de su asiento

### Requirement: Las sucursales heredan los datos fiscales del contacto de su compañía raíz

El sistema DEBE (MUST) mantener iguales, en el contacto de cada sucursal y en el
de su compañía raíz, los campos `type_person_id`, `withholding_type_id` y
`taxpayer_type`:

- Al escribir cualquiera de esos campos en el contacto de una compañía
  raíz, el sistema DEBE (MUST) escribir en los contactos de todas sus sucursales
  (descendientes, activas o archivadas) solo los campos que se escribieron,
  con el mismo valor, incluido el vaciado explícito de un campo. Los
  campos que no se escribieron NO DEBE (MUST NOT) tocarse en las sucursales.
- Al crear una sucursal, el sistema DEBE (MUST) aplicar al contacto de esa
  sucursal los campos que tienen valor en el contacto de la raíz, y NO DEBE (MUST NOT)
  tocar los contactos de las demás sucursales.
- El sistema DEBE (MUST) bloquear con `ValidationError` (vía `@api.constrains`)
  cualquier escritura que deje en el contacto de una sucursal un valor
  distinto al de su raíz, indicando que se edite en la compañía raíz. Un
  campo vacío en la raíz NO DEBE (MUST NOT) compararse: la raíz no tiene valor que
  imponer en él.

#### Scenario: Cambiar el tipo de persona en la matriz lo propaga

- **GIVEN** una compañía raíz con dos niveles de sucursales
- **WHEN** se cambia `type_person_id` en el contacto de la raíz
- **THEN** los contactos de las sucursales de ambos niveles tienen el mismo
  `type_person_id`

#### Scenario: Editar el tipo de persona de una sucursal está bloqueado

- **GIVEN** una sucursal cuyo contacto tiene los valores de su raíz
- **WHEN** se escribe un `type_person_id` distinto en el contacto de la
  sucursal
- **THEN** se lanza `ValidationError`
- **AND** el cambio no se persiste

#### Scenario: Una sucursal nueva nace con los valores de la raíz

- **GIVEN** una compañía raíz con `type_person_id`, `withholding_type_id` y
  `taxpayer_type` configurados
- **WHEN** se crea una sucursal con esa raíz como padre
- **THEN** el contacto de la sucursal tiene los tres valores de la raíz

#### Scenario: Escribir un campo en la matriz no toca los demás en las sucursales

- **GIVEN** una raíz con `type_person_id` vacío y sucursales que conservan
  su propio `type_person_id`
- **WHEN** se escribe `withholding_type_id` en el contacto de la raíz
- **THEN** las sucursales tienen el nuevo `withholding_type_id`
- **AND** conservan su `type_person_id`

#### Scenario: Crear una sucursal no toca las existentes

- **GIVEN** una raíz con `type_person_id` vacío y sucursales que conservan
  su propio `type_person_id`
- **WHEN** se crea una sucursal nueva con esa raíz como padre
- **THEN** la sucursal nueva tiene los campos con valor en la raíz
- **AND** las sucursales existentes conservan su `type_person_id`

#### Scenario: Vaciar un campo en la matriz lo vacía en las sucursales

- **GIVEN** una raíz con `withholding_type_id` configurado y sus sucursales
- **WHEN** se vacía `withholding_type_id` en el contacto de la raíz
- **THEN** los contactos de las sucursales quedan con `withholding_type_id`
  vacío

#### Scenario: La constraint no compara los campos vacíos en la raíz

- **GIVEN** una raíz con `type_person_id` vacío y una sucursal que conserva
  su propio `type_person_id`
- **WHEN** se escribe en el contacto de la sucursal un `taxpayer_type` igual
  al de la raíz
- **THEN** la escritura se acepta

### Requirement: La migración iguala las sucursales a su raíz

La migración 19.0.2.2.14 DEBE (MUST) escribir en los contactos de las sucursales
existentes los valores del contacto de su raíz, sobrescribiendo los que
tuvieran, solo para los campos que tienen valor en la raíz. Un campo vacío
en la raíz NO DEBE (MUST NOT) tocarse en ninguna sucursal, para no borrar valores
configurados a mano. El sistema DEBE (MUST) registrar un `warning` por cada valor
de sucursal que se sobrescriba con uno distinto y por cada sucursal que
conserve un valor no vacío porque la raíz tiene ese campo vacío (con el
campo, el valor y la raíz, indicando que debe configurarse la matriz).

Con los campos vacíos en la raíz la sucursal queda distinta a su raíz a
propósito. Ese valor se respeta en todo el módulo: ni la propagación de
otros campos, ni la creación de otras sucursales, ni la constraint lo
tocan, hasta que se configure el contacto de la matriz.

#### Scenario: Raíz con valor y sucursal con otro valor

- **GIVEN** una raíz con `type_person_id` configurado y una sucursal con
  otro `type_person_id`
- **WHEN** se ejecuta la migración
- **THEN** la sucursal queda con el `type_person_id` de la raíz
- **AND** se registra un `warning` con la sucursal y el campo

#### Scenario: Raíz sin tipo de persona y sucursal con tipo de persona

- **GIVEN** una raíz con `type_person_id` vacío y una sucursal con
  `type_person_id` configurado
- **WHEN** se ejecuta la migración
- **THEN** la sucursal conserva su `type_person_id`
- **AND** se registra un `warning` con la sucursal, el campo, el valor y la
  raíz que debe configurarse
- **AND** los demás campos con valor en la raíz sí se propagan a la sucursal

### Requirement: La retención ISLR de cliente de una sucursal calcula con los datos de la raíz

El sistema DEBE (MUST) calcular la línea de una retención ISLR de cliente con la
sucursal como empresa activa igual que con la compañía raíz, porque el
tipo de persona de la sucursal es el de su raíz.

#### Scenario: Tipo de persona de la línea con la sucursal activa

- **GIVEN** una raíz con `type_person_id` configurado y su sucursal
- **WHEN** se evalúa `_get_islr_type_person_id()` de una línea ISLR de
  cliente con la sucursal como `company_id`
- **THEN** devuelve el `type_person_id` de la raíz

#### Scenario: Retención automática al publicar la factura

- **GIVEN** una raíz con los tres campos configurados y la sucursal como
  empresa activa
- **WHEN** se publica una factura de venta con un concepto de ISLR y se
  genera la retención automática
- **THEN** el total de la factura, el % de base, el % de tarifa y el monto
  retenido son distintos de 0 e iguales a los que da la compañía raíz

#### Scenario: Retención manual desde su vista

- **GIVEN** una raíz con los tres campos configurados y la sucursal como
  empresa activa
- **WHEN** se crea la retención ISLR de cliente con `action_retention_islr_client`
  y su vista
- **THEN** el total de la factura, el % de base, el % de tarifa y el monto
  retenido son distintos de 0 e iguales a los que da la compañía raíz

#### Scenario: Sin datos propagados la retención queda en 0

- **GIVEN** una sucursal sin `type_person_id` ni `withholding_type_id`
- **WHEN** se generan las retenciones ISLR de cliente de los dos flujos
- **THEN** el monto retenido queda en 0 (control del bug original)

### Requirement: Lectura de actividades económicas para todo usuario interno

La ficha del producto muestra las actividades económicas (`ciu_ids`) a cualquier usuario, por lo que todo usuario interno (`base.group_user`) DEBE (MUST) poder leer `economic.activity`, sin necesitar un grupo de configuración fiscal. Crear, modificar y eliminar actividades económicas DEBE (MUST) seguir reservado a los grupos de configuración fiscal de soporte (sin eliminar) y al administrador contable.

#### Scenario: Ficha de producto sin grupos fiscales

- **GIVEN** un usuario interno de facturación, inventario, ventas o punto de venta sin grupos de configuración fiscal
- **WHEN** abre la ficha de un producto, con o sin actividad económica asignada
- **THEN** la ficha abre sin error de acceso

#### Scenario: Edición de una actividad económica sin grupos fiscales

- **GIVEN** un usuario interno sin grupos de configuración fiscal
- **WHEN** intenta crear, modificar o eliminar una actividad económica
- **THEN** el sistema lo rechaza con un error de acceso
### Requirement: Configuración de las retenciones de entes públicos

La compañía DEBE (MUST) tener diarios de retención de Timbre Fiscal 1x1000 y de Responsabilidad Social para clientes (`stamp_customer_retention_journal_id`, `social_resp_customer_retention_journal_id`), editables en Ajustes como los de IVA, ISLR y municipal. El lado proveedor (la compañía como ente que retiene) no existe todavía: no hay diarios de proveedor para estos tipos y el comprobante es siempre de clientes. Estos diarios DEBEN (MUST) ser de tipo banco y estar marcados como diario de retención de entes públicos (`is_public_entity_retention`, visible solo en diarios de tipo banco): los campos de diario de clientes de ambos tipos solo ofrecen esos diarios, y solo en ellos la cuenta del diario puede ser de gasto, porque lo retenido es un costo para la compañía. La cuenta que recibe el gasto es la del método de pago entrante del diario, que toma la cuenta del diario. Emitir una retención con un diario sin métodos de pago del sentido del pago (por ejemplo, uno de tipo varios) DEBE (MUST) lanzar un `UserError` que indique que el diario debe ser de tipo banco. La compañía DEBE (MUST) tener además los valores por defecto `stamp_default_rate` (tasa por mil, 1,00 por defecto), `stamp_default_base` (base del timbre: `base_minus_advance` por defecto, `advance`, `base` o `total`) y `social_resp_default_rate` (3,00 % por defecto). La tasa del timbre DEBE (MUST) ser mayor que 0 y como máximo 1 por mil, y el porcentaje de Responsabilidad Social DEBE (MUST) estar entre 1 % y 5 %. Emitir o crear desde la factura una retención de estos tipos sin su diario de clientes DEBE (MUST) lanzar un `UserError`.

#### Scenario: Tasa fuera de rango en la compañía

- **WHEN** se guarda una tasa de timbre de 0 o mayor que 1 por mil, o un porcentaje de Responsabilidad Social menor que 1 % o mayor que 5 %
- **THEN** se lanza un `ValidationError`

#### Scenario: Diario de retención de entes públicos con cuenta de gasto

- **WHEN** se crea un diario de tipo banco marcado como diario de retención de entes públicos con una cuenta de gasto
- **THEN** el diario acepta la cuenta, su método de pago entrante la toma y el diario se puede elegir para el Timbre Fiscal y la Responsabilidad Social de clientes

#### Scenario: Diario de tipo varios

- **WHEN** se emite una retención de Timbre Fiscal cuyo diario de clientes es de tipo varios
- **THEN** se lanza un `UserError` que indica que el diario debe ser de tipo banco y la retención sigue en borrador

#### Scenario: Factura sin diario configurado

- **WHEN** se usa el botón de la factura para crear la retención de Timbre Fiscal y la compañía no tiene diario de clientes para ese tipo
- **THEN** se lanza un `UserError` y no se crea la retención

### Requirement: Contacto ente público

El contacto DEBE (MUST) poder marcarse como ente público contratante (`is_public_entity`) y, como tal, como agente de retención del timbre (`is_stamp_agent`, con jurisdicción `stamp_state_id`, tasa `stamp_rate` y base `stamp_base`) y como agente de Responsabilidad Social (`withholds_social_resp`, con porcentaje `social_resp_rate`), además del porcentaje de anticipo de su contrato (`contract_advance_percentage`). Al activar cada retención, el contacto DEBE (MUST) proponer los valores por defecto de la compañía sin pisar un valor ya cargado. Los límites de la compañía DEBEN (MUST) aplicarse en el contacto solo si es ente público y solo para las retenciones que tiene activas; en un ente público el anticipo DEBE (MUST) estar entre 0 % y 100 %. Sin la marca de ente público no se activa nada de estas retenciones: ni los campos de la factura, ni sus botones, ni su comprobante. No existe un modelo de contrato: los porcentajes del contrato vigente se cargan a mano en el contacto.

#### Scenario: Contacto que pasa a ser agente

- **WHEN** se marca un contacto como agente del timbre y de Responsabilidad Social sin tasas propias
- **THEN** toma la tasa, la base y el porcentaje por defecto de la compañía

#### Scenario: Porcentaje de una retención que el contacto no aplica

- **WHEN** el contacto no retiene Responsabilidad Social y su porcentaje queda fuera de rango
- **THEN** se guarda sin error

#### Scenario: Contacto que deja de ser ente público

- **WHEN** se desmarca `is_public_entity` y la tasa del timbre que queda oculta está fuera de rango
- **THEN** se guarda sin error, y al volver a marcarlo como ente público se exige una tasa válida

### Requirement: Valores de las retenciones de entes públicos en la factura

Una factura de cliente (`out_invoice`) de un ente público DEBE (MUST) copiar del contacto comercial, al elegirlo, la tasa y la base del timbre y el porcentaje de Responsabilidad Social (`stamp_rate`, `stamp_base`, `social_resp_rate`), y DEBE (MUST) proponer mientras está en borrador el anticipo amortizado (`advance_amortized_amount`) como base imponible × porcentaje de anticipo del contrato, redondeado a la moneda. La base imponible es el subtotal de las líneas con un impuesto mayor que cero: el monto exento no forma parte de ella. Los cuatro valores DEBEN (MUST) poder editarse en la factura mientras está en borrador y NO DEBEN (MUST NOT) poder editarse una vez publicada; un anticipo amortizado editado a mano NO DEBE (MUST NOT) recalcularse al cambiar las líneas, y uno sin editar sigue a la base imponible; el anticipo amortizado solo DEBE (MUST) mostrarse cuando el timbre aplica y su base usa el anticipo (anticipo amortizado o base imponible menos anticipo); cambiar después el contacto NO DEBE (MUST NOT) cambiar las facturas ya hechas. En la factura una tasa en cero significa usar la del contacto (y si no, la de la compañía); una tasa distinta de cero DEBE (MUST) respetar los mismos límites, y el anticipo amortizado DEBE (MUST) estar entre 0 y la base imponible.

#### Scenario: Factura con anticipo y monto exento

- **WHEN** se factura a un ente con anticipo del 50 % una base imponible de 34.948.774,76 más 0,01 exento
- **THEN** el anticipo amortizado propuesto es 17.474.387,38

#### Scenario: Anticipo editado a mano

- **WHEN** en una factura en borrador se cambia a mano el anticipo amortizado y después se agrega una línea
- **THEN** el anticipo conserva el valor escrito, también al publicar la factura

#### Scenario: Anticipo mayor que la base

- **WHEN** se escribe un anticipo amortizado mayor que la base imponible de la factura
- **THEN** se lanza un `ValidationError`

### Requirement: Cálculo por factura de las retenciones de entes públicos

Cada línea de retención de Timbre Fiscal o de Responsabilidad Social DEBE (MUST) calcularse por factura y redondearse a la moneda: el timbre como `round(base × tasa / 1000, 2)`, donde la base es, según `stamp_base`, la base imponible menos el anticipo amortizado, el anticipo amortizado, la base imponible o el total de la factura; la Responsabilidad Social como `round(base imponible × porcentaje / 100, 2)`. La línea DEBE (MUST) guardar además la base imponible (`taxable_base_amount`) y el anticipo (`advance_amount`) de la factura. Al elegir la factura en la línea los montos se cargan solos, y al editar la base o la tasa de la línea el monto retenido se recalcula. El ente retiene en bolívares: en una compañía cuya moneda no es el bolívar, el monto en bolívares DEBE (MUST) calcularse primero sobre la base en bolívares y redondearse, y el monto en la moneda de la compañía DEBE (MUST) ser su contravalor a la tasa de la factura; la base editable de la línea es la de bolívares.

#### Scenario: Orden de pago de un ente con cuatro facturas

- **WHEN** un ente con anticipo del 50 %, tasa de 1 por mil y Responsabilidad Social del 3 % retiene en un mismo comprobante cuatro facturas con bases imponibles 34.948.774,76, 35.328.356,78, 38.400.356,45 y 94.324.959,86
- **THEN** el timbre da 17.474,39, 17.664,18, 19.200,18 y 47.162,48 (101.501,23 en total) y la Responsabilidad Social 1.048.463,24, 1.059.850,70, 1.152.010,69 y 2.829.748,80 (6.090.073,43 en total)

#### Scenario: Compañía en dólares

- **WHEN** una compañía en USD, con el bolívar como moneda alterna y tasa de 400, emite el timbre de una factura en bolívares con base imponible 34.948.774,76 y anticipo del 50 %
- **THEN** la línea retiene 17.474,39 Bs sobre una base de 17.474.387,38 Bs, y su contravalor es 43,69 USD

#### Scenario: Factura sin anticipo

- **WHEN** el contacto no tiene anticipo de contrato
- **THEN** la base del timbre es la base imponible completa

### Requirement: Emisión de las retenciones de entes públicos

Una factura de cliente publicada a un ente que retiene el timbre o la Responsabilidad Social DEBE (MUST) ofrecer un botón por cada tipo que abre la retención en borrador de ese tipo, creándola con la línea de la factura si no existe, sin número: el número lo da el ente y el usuario lo escribe antes de emitir. La retención también puede crearse desde su menú en Clientes, agrupando varias facturas del mismo ente, incluidas las facturas a sus contactos (por ejemplo, su dirección de administración): el comprobante va siempre a nombre del ente, también cuando se crea desde la factura de uno de sus contactos, y el comprobante DEBE (MUST) ofrecer como cliente solo entes públicos que retienen ese tipo y como líneas solo facturas de cliente, no notas de crédito ni de débito. Al emitirlo DEBE (MUST) rechazar un cliente que no retiene ese tipo o un documento que no es factura, aunque el comprobante llegue por importación o por API. Al emitirla, el pago de cada factura DEBE (MUST) debitar la cuenta de gasto del diario del tipo y acreditar la cuenta por cobrar del cliente, conciliándose con la factura; la factura muestra la pestaña y el botón inteligente de cada tipo. Una factura NO DEBE (MUST NOT) estar dos veces en retenciones no canceladas del mismo tipo, ni repetirse dentro de una misma retención, y deja de ofrecerse para un nuevo comprobante de ese tipo una vez emitido. En una compañía cuya moneda no es el bolívar, el pago de estos tipos DEBE (MUST) hacerse en bolívares por el monto del comprobante, para que la factura se rebaje exactamente en lo que retuvo el ente. Cancelar la retención DEBE (MUST) revertir sus pagos y limpiar el número en la factura, que puede retenerse de nuevo. Cancelar la factura DEBE (MUST) cancelar antes sus retenciones de estos tipos, salvo que la factura tenga aplicado un pago que no sea de retención: en ese caso la cancelación DEBE (MUST) rechazarse con un `UserError`. El comprobante emitido de estos tipos se puede descargar en PDF (ver «Comprobante PDF de las retenciones de entes públicos»).

#### Scenario: Retención emitida desde la factura

- **WHEN** se usa el botón de Timbre Fiscal de una factura publicada, se escribe el número del ente y se aprueba
- **THEN** la factura queda con `stamp_voucher_number`, el gasto del timbre debitado y la cuenta por cobrar acreditada por el monto retenido

#### Scenario: La factura queda pagada con el cobro del neto

- **WHEN** después de emitir el timbre y la Responsabilidad Social se registra el cobro del saldo de la factura
- **THEN** la factura queda pagada sin diferencias

#### Scenario: Pago completo del ente con IVA, anticipo y neto

- **WHEN** a una factura de 40.540.578,73 (base imponible 34.948.774,76) se le emiten la retención de IVA al 100 % (5.591.803,96), el timbre (17.474,39) y la Responsabilidad Social (1.048.463,24), y se concilia el anticipo del contrato (17.474.387,38)
- **THEN** el saldo es exactamente el neto pagado por el ente (16.408.449,76) y, al cobrarlo, la factura queda pagada sin diferencias

#### Scenario: Factura a un contacto del ente

- **WHEN** se arma desde el menú un comprobante de Responsabilidad Social del ente con una factura al ente y otra a su dirección de administración
- **THEN** ambas facturas se ofrecen, el comprobante se emite y ambas quedan con `social_resp_voucher_number`

#### Scenario: Compañía en dólares cobra el neto en bolívares

- **WHEN** en una compañía en USD se emiten el timbre y la Responsabilidad Social de una factura en bolívares y se cobra el neto en bolívares
- **THEN** los pagos de las retenciones son en bolívares por el monto de cada comprobante, la factura queda pagada y no queda saldo abierto en la cuenta por cobrar del ente

#### Scenario: Cancelación de la factura

- **WHEN** se cancela una factura con timbre y Responsabilidad Social emitidos y sin otros pagos
- **THEN** ambos comprobantes quedan cancelados, sus pagos cancelados y sin conciliar, y la factura sin números de comprobante

#### Scenario: Cancelación de una factura ya cobrada

- **WHEN** se intenta cancelar una factura con timbre emitido y el neto ya cobrado
- **THEN** se lanza un `UserError` y la factura y el comprobante quedan como estaban

#### Scenario: Comprobante a quien no retiene ese tipo

- **WHEN** se intenta emitir una retención de Responsabilidad Social a un ente que solo retiene el timbre, o una retención de timbre con una nota de crédito como línea
- **THEN** la emisión se rechaza con un mensaje que indica qué falta configurar o qué documento sobra

#### Scenario: Cancelación de un comprobante emitido

- **WHEN** se cancela una retención de Responsabilidad Social emitida
- **THEN** la factura recupera su saldo, pierde `social_resp_voucher_number` y puede retenerse en otro comprobante

### Requirement: Comprobante PDF de las retenciones de entes públicos

El comprobante emitido de Timbre Fiscal (1x1000) y de Responsabilidad Social DEBE (MUST) imprimirse con su propia plantilla (`report_public_entity_customer`), no con la de ISLR, desde el botón «Download voucher PDF» o desde Imprimir. Cada tipo DEBE (MUST) llevar su título y su base legal: el timbre, el texto libre del campo `stamp_legal_basis` del contacto del ente, que se omite si está vacío, y la jurisdicción (`stamp_state_id`); la Responsabilidad Social, la Ley de Contrataciones Públicas (G.O. N.º 6.154 Extraordinario), artículos 29 al 34, y su Reglamento. El encabezado DEBE (MUST) mostrar el número del comprobante (el que da el ente), la fecha de emisión y el período fiscal; no lleva hora ni correo. En un comprobante de cliente el ente es el agente de retención y la compañía el sujeto retenido (en Responsabilidad Social, «órgano o ente contratante» y «contratista»), con nombre, RIF y dirección, y las firmas siguen esos roles. La tabla DEBE (MUST) tener una fila por factura de la retención y una fila de totales, sin las columnas de ISLR (concepto, código de retención y sustraendo): el timbre muestra fecha, número y número de control de la factura, total, base imponible, anticipo amortizado, base 1x1000, tasa en por mil (‰) e impuesto retenido; la Responsabilidad Social muestra fecha, número y número de control, total, monto exento, base imponible, porcentaje (%) y aporte retenido. Todos los montos DEBEN (MUST) mostrarse en bolívares, también en una compañía cuya moneda no es el bolívar, y el monto retenido se escribe además en letras.

#### Scenario: Timbre con anticipo

- **WHEN** se imprime el comprobante de timbre de una factura con base imponible 94.324.959,86 y anticipo amortizado 47.162.479,93 a 1 ‰
- **THEN** el PDF muestra la base 1x1000 47.162.479,93, la tasa 1,00 ‰ y el impuesto retenido 47.162,48, con el ente como agente de retención y la compañía como sujeto retenido

#### Scenario: Responsabilidad Social

- **WHEN** se imprime el comprobante de Responsabilidad Social de una factura con base imponible 34.948.774,76 y exento 0,01 al 3 %
- **THEN** el PDF muestra el monto exento 0,01, la base 34.948.774,76, el 3,00 % y el aporte retenido 1.048.463,24, sin columnas de ISLR

#### Scenario: Compañía en dólares

- **WHEN** la compañía lleva sus libros en USD y el bolívar es la moneda alterna
- **THEN** el comprobante muestra los montos en bolívares del ente

#### Scenario: Varias facturas

- **WHEN** la retención tiene varias facturas del mismo ente
- **THEN** el comprobante muestra una fila por factura y la fila de totales

### Requirement: El reporte de análisis de retenciones incluye los tipos de entes públicos

El reporte de análisis de retenciones (`retention.line.report`) DEBE (MUST) incluir, además del IVA, las líneas de Timbre Fiscal y de Responsabilidad Social, con el tipo de retención (`type_retention`) para filtrar y agrupar. Para el timbre la alícuota se muestra por mil (‰) y el porcentaje de retención queda vacío. Las líneas de IVA siguen exigiendo el tipo de retención del contacto, como antes, y el reporte abre filtrado por IVA.

#### Scenario: Filtro por Timbre Fiscal

- **WHEN** se filtra el reporte por el tipo Timbre Fiscal
- **THEN** se ven las líneas de las retenciones de timbre con su tasa por mil y su monto retenido
