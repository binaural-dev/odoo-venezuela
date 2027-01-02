# l10n_ve_account_mf

## Purpose

Integra las impresoras fiscales TFHKA con Facturación/Contabilidad vía Web Serial API (driver de `l10n_ve_mf_base`), sin dependencia del stack IoT. Extiende `account.move`, `account.journal`, `account.tax`, `res.company` y `res.config.settings`; agrega botones de impresión fiscal en el formulario de factura, un systray de conexión, el Fiscalizador (herramienta de diagnóstico) y el wizard de reportes de máquina fiscal. Depende de `account`, `web`, `l10n_ve_mf_base`, `l10n_ve_invoice` (aporta `is_debit_journal`, `correlative`, `prefix_vat`), `l10n_ve_accountant` y `l10n_ve_stock_account` (botón de forma libre `print_invoice_free_form`). Puede convivir con `l10n_ve_pos_mf` compartiendo campos.

## Requirements

### Requirement: Tipo de impresión de factura por compañía

La compañía DEBE (MUST) poder configurar `invoice_print_type` (`free` = forma libre, default; `fiscal` = máquina fiscal) desde ajustes (campo related en `res.config.settings`, `readonly=False`). En el formulario de factura, los cuatro botones de máquina fiscal solo son visibles cuando el related almacenado `print_type` es `fiscal` y `correlative` está vacío, y además: "Imprimir Factura (MF)" exige `state = posted`, `move_type = out_invoice`, sin `mf_invoice_number` y `is_debit_journal` falso; "Imprimir ND (MF)" las mismas condiciones pero con `is_debit_journal` verdadero; "Imprimir NC (MF)" exige `move_type = out_refund` publicada y sin número fiscal; y "Reimprimir (MF)" exige `mf_invoice_number` presente. El botón de forma libre `print_invoice_free_form` (de `l10n_ve_stock_account`) solo es visible cuando `print_type` es `free` y hay `correlative`.

#### Scenario: Compañía en modo fiscal

- **WHEN** la compañía tiene `invoice_print_type = "fiscal"` y se abre una factura de cliente publicada, de diario no débito, sin número fiscal ni correlativo
- **THEN** se muestra el botón "Imprimir Factura (MF)" y no el de impresión en forma libre ni el de ND

#### Scenario: Compañía en forma libre

- **WHEN** la compañía tiene `invoice_print_type = "free"`
- **THEN** los botones MF no aparecen y la impresión en forma libre aplica con normalidad

### Requirement: Configuración del Flag 21 por compañía

La compañía DEBE (MUST) poder configurar `mf_flag_21` (selección `00`/`01`/`02`/`30`, default `00`) desde ajustes; `_get_mf_flag21()` lo incluye en el payload de impresión para que el driver de `l10n_ve_mf_base` formatee montos, cantidades y pagos con esa configuración.

#### Scenario: Flag configurado

- **WHEN** la compañía tiene `mf_flag_21 = "30"` y se construye el payload de una factura
- **THEN** el payload trae `flag_21 = "30"`

### Requirement: Validaciones para imprimir una factura fiscal

`check_print_out_invoice()` DEBE (MUST) rechazar con `ValidationError` la impresión cuando: la factura ya tiene `mf_invoice_number`; viene de un pedido del PdV marcado «por verificar»; el estado es `draft` o `cancel`; la fecha de la factura no es el día actual según la zona horaria del usuario (`fields.Date.context_today`); la factura es a crédito (`is_credit`) y tiene pagos asociados (`amount_residual != amount_total`), salvo con la compañía en «No imprimir hasta que esté pagada»; o la compañía está en «No imprimir hasta que esté pagada» y la factura tiene saldo. Una factura sin líneas devuelve `{"valid": False}` con mensaje. (Antes: la factura a crédito con pagos se rechazaba siempre y no existía el ajuste de documentos sin pagar completos.)

#### Scenario: Factura ya impresa

- **WHEN** se intenta imprimir una factura que ya tiene `mf_invoice_number`
- **THEN** se lanza un error indicando que ya fue impresa

#### Scenario: Fecha distinta al día actual

- **WHEN** la fecha de la factura no coincide con la fecha de hoy en la zona horaria del usuario
- **THEN** se lanza un error y no se construye el payload

#### Scenario: Factura a crédito pagada, compañía en «No imprimir hasta que esté pagada»

- **WHEN** una factura a crédito ya está pagada completa y la compañía está en «No imprimir hasta que esté pagada»
- **THEN** se imprime con sus pagos

### Requirement: Bloqueo de edición de factura a crédito

El onchange de `is_credit` DEBE (MUST) impedir marcar/desmarcar el campo cuando la factura ya tiene `mf_invoice_number` (documento impreso en papel), y impedir convertirla a crédito cuando tiene pagos asociados (`amount_residual != amount_total`).

#### Scenario: Factura impresa

- **WHEN** se cambia `is_credit` en una factura con número fiscal
- **THEN** se lanza un error indicando que no puede editarse una factura impresa

### Requirement: Construcción del payload de impresión

El payload de impresión DEBE (MUST) construirse con las claves heredadas del flujo IoT: `flag_21`, `company_id.name`, `partner_id` (`vat` en formato `prefix_vat-vat`, `name` normalizado NFKD sin acentos ni caracteres especiales vía `_normalize_product_name`, `address` = `street`, `phone`), `invoice_lines` y `payment_lines`.

Cada elemento de `invoice_lines` DEBE (MUST) llevar: `tax` (no `fiscal_code`) con el `fiscal_code` del primer impuesto de la línea (`account.tax.fiscal_code`, `0` si la línea no tiene impuestos), `price_unit`, `quantity`, `code` siempre `False` (el backend nunca envía código de producto, por lo que el driver nunca emite el bloque `|code|`) y `name` con el formato `[<default_code>] <nombre normalizado>` cuando la línea tiene producto, o el nombre de la línea normalizado cuando no. `price_unit` DEBE (MUST) ir en Bs, con el descuento porcentual de la línea dentro y sin descuentos por monto (`q-`) ni ítems partidos:

- compañía en Bs, factura en otra moneda: precio neto de descuento × la tasa de la factura (la «Tasa» del documento si está en la moneda alterna; la tasa cargada de esa moneda si es otra), redondeado con «Product Price»;
- compañía en Bs, factura en Bs: precio neto de descuento redondeado con «Product Price»;
- compañía en otra moneda: `foreign_price` con el descuento aplicado.

No se excluyen líneas de precio cero o negativo: el filtrado lo hace el driver.

Cada elemento de `payment_lines` DEBE (MUST) llevar `amount` y `payment_method`. El código se resuelve buscando un `account.journal` cuyo **nombre** coincida con el `journal_name` que trae el widget de pagos (`invoice_payments_widget`) y tomando su `payment_method`; si ninguna coincide, se usa `01`. El monto DEBE (MUST) ir en Bs:

- compañía en Bs, factura en otra moneda: lo conciliado en Bs de cada pago (sin conciliación, lo conciliado en la moneda de la factura × la tasa de la factura); con la factura pagada completa, el último pago se ajusta para que entre todos sumen el total en Bs de la factura;
- en los demás casos, los pagos cuya moneda no es `base.VEF` se multiplican por `foreign_inverse_rate` de la factura.

En una compañía en Bs la diferencia en cambio no se envía como pago, y los pagos se ordenan y completan como dice «Pagos que cierran el documento fiscal». Sin pagos registrados se envía una única línea `{amount: 0, payment_method: "01"}`.

(Antes: `price_unit` iba sin redondear y, en una compañía en Bs, en la moneda de la factura; los pagos en otra moneda se convertían con `foreign_inverse_rate` y la diferencia en cambio iba como un pago `01`.)

#### Scenario: Factura en USD de una compañía en Bs

- **WHEN** se imprime una factura en USD de 5 × $ 2,32 con tasa 803,34
- **THEN** la línea del payload lleva 1.863,75 como `price_unit` y 5 como `quantity`

#### Scenario: Factura en Bs con descuento

- **WHEN** se imprime una factura en Bs con una línea de 2 × 1.999,00 y 12,34 % de descuento
- **THEN** la línea del payload lleva 1.752,32 como `price_unit`, no 1.752,3234

#### Scenario: Factura en moneda extranjera con descuento de línea

- **WHEN** la compañía no opera en VEF y una línea tiene 10 % de descuento
- **THEN** la línea del payload usa `foreign_price * 0.9` como precio unitario

#### Scenario: Pago en moneda distinta a VEF

- **WHEN** en una factura en Bs, o de una compañía en otra moneda, un pago del widget está en una moneda distinta de VEF
- **THEN** su monto se multiplica por `foreign_inverse_rate` de la factura

#### Scenario: Pagos de una factura en USD pagada completa

- **WHEN** una factura en USD de una compañía en Bs está pagada completa, con pagos a otra tasa
- **THEN** cada pago llega en Bs por lo conciliado, entre todos suman el total en Bs de la factura y la diferencia en cambio no se envía

#### Scenario: Diario no localizable por nombre

- **WHEN** el `journal_name` del widget de pagos no coincide con el nombre de ningún `account.journal`
- **THEN** la línea de pago sale con `payment_method = "01"`

### Requirement: Persistencia de los datos fiscales y advertencia de duplicado

Tras una impresión exitosa, `print_out_invoice(values)` DEBE (MUST) escribir `mf_invoice_number`, `mf_serial` y (si viene) `mf_reportz` en la factura; si el número fiscal ya existe en otra factura (`has_printed`, búsqueda con más de un resultado), DEBE (MUST) publicar la advertencia en el chatter y devolver una notificación sticky de tipo warning (`display_notification`). Los tres campos son `copy=False` y con tracking.

#### Scenario: Impresión con número único

- **WHEN** el driver devuelve secuencia, serial y reporte Z
- **THEN** los tres campos quedan persistidos en la factura

#### Scenario: Número fiscal duplicado

- **WHEN** el número devuelto ya existe en otra factura
- **THEN** se publica el aviso en el chatter y el usuario recibe una notificación sticky de advertencia

### Requirement: Nota de crédito exige factura original con datos fiscales

`check_print_out_refund()` DEBE (MUST) validar que la NC no esté impresa, sea del día actual, esté publicada y que `reversed_entry_id` exista y tenga `mf_invoice_number`; el bloque `invoice_affected` se construye con el número fiscal, `mf_serial` y la fecha de la factura original en formato `DD/MM/YYYY`. Para NC originadas en POS (existe un `pos.order` vinculado al move actual o al revertido), los pagos DEBEN (MUST) tomarse de los pagos reales de la orden con su `code_fiscal_printer`, para conservar la separación por método fiscal; en caso contrario se usan los pagos del widget en valor absoluto.

#### Scenario: Factura original sin número fiscal

- **WHEN** la factura revertida no tiene `mf_invoice_number`
- **THEN** se lanza un error y la NC no se imprime

#### Scenario: NC de una orden POS

- **WHEN** existe una orden POS vinculada con pagos registrados
- **THEN** las líneas de pago del payload provienen de `pos.order.payment_ids` con el código fiscal de cada método

### Requirement: Nota de débito con factura de origen

`check_print_debit_note()` DEBE (MUST) validar que la ND no esté impresa, sea del día actual, esté publicada y que `debit_origin_id` exista con `mf_invoice_number`, construyendo `invoice_affected` desde la factura de origen. El botón "Imprimir ND (MF)" solo es visible en facturas de diario de débito (`is_debit_journal` de `l10n_ve_invoice`).

#### Scenario: ND válida

- **WHEN** la ND publicada del día tiene un origen con número fiscal
- **THEN** el payload incluye `invoice_affected` con número, serial y fecha DD/MM/YYYY del origen y el driver imprime vía `printDebitNote`

### Requirement: Reimpresión del documento actual

`check_reprint()` DEBE (MUST) rechazar la reimpresión con `ValidationError` si la factura no tiene `mf_invoice_number`, devolver `{"valid": False}` con mensaje si no tiene líneas, y en caso válido devolver `type` (move_type), `mf_number` e `is_debit_note` (`is_debit_journal`) para que el frontend reimprima vía `TfhkaDriver.reprintDocument`. El frontend pasa `type` y `number` al driver, que solo mapea `out_invoice` → `RF` y `out_refund` → `RC`: `is_debit_note` viaja en el payload pero no altera el comando, por lo que una ND se reimprime como factura (`RF`). Tras una reimpresión exitosa se notifica al usuario sin recargar la vista y sin escribir nada en la factura.

#### Scenario: Documento nunca impreso

- **WHEN** se solicita reimprimir una factura sin número fiscal
- **THEN** se lanza un error indicando que aún no fue impresa

### Requirement: Registro de fallos de impresión en el chatter

`log_mf_print_failure(action, reason)` DEBE (MUST) publicar en el chatter de la factura un mensaje con la acción fallida (Factura, Nota de crédito, Nota de débito o Reimpresión) y el detalle del motivo. El frontend lo invoca ante navegador sin soporte Web Serial, falta de conexión o error del driver, sin bloquear el flujo si el registro falla.

#### Scenario: Impresión sin conexión

- **WHEN** la impresión falla porque no hay máquina fiscal conectada
- **THEN** el chatter de la factura registra el intento fallido con la acción y el motivo

### Requirement: Flujo de impresión desde el formulario de factura

El widget `mf-webserial-button` DEBE (MUST) ejecutar el flujo en tres pasos: (1) llamar al método `check_*` correspondiente en `account.move` para validar y obtener el payload; (2) garantizar la conexión Web Serial — reconexión silenciosa primero y, si falla, prompt de autorización de puerto (`requestPermission: true`) — y traducir el payload al formato del driver (líneas con `fiscal_code` sin prefijo `t`, pagos con código a 2 dígitos en valor absoluto, líneas `info` opcionales como `additional_lines`); (3) persistir el resultado con el método `print_*` y recargar la vista. Si el navegador no soporta Web Serial, la conexión falla o el driver devuelve error, DEBE (MUST) notificar el error y registrar el fallo en el chatter sin persistir nada.

#### Scenario: Impresión exitosa

- **WHEN** el usuario pulsa "Imprimir Factura (MF)" y el driver responde con éxito
- **THEN** se llama a `print_out_invoice` con `{valid, data: {sequence, serial_machine, mf_reportz}}` y la página se recarga

#### Scenario: Driver reporta error

- **WHEN** `printInvoice` devuelve `success: false`
- **THEN** no se llama al método de persistencia y el error queda notificado y registrado en el chatter

### Requirement: Sincronización del Reporte Z con las facturas pendientes

`account.move.report_z(serial, response)` DEBE (MUST) lanzar un error si `response.valid` es falso, y en caso contrario asignar `mf_reportz = contador + 1` a todas las facturas cuyo `mf_serial` sea el `_registeredMachineNumber` que viene en `response.data` (el argumento `serial` se descarta y se sobrescribe con ese valor) y que aún no tienen Z (`mf_reportz = False`). El contador es el `_dailyClosureCounter` recibido; si falta, se usa `_get_z_and_add_one(serial)`, que devuelve el `mf_reportz` de la primera factura del serial ordenada `mf_reportz desc` — orden **lexicográfico**, porque `mf_reportz` es un `Char`, de modo que "9" gana a "10" — o `0` si no hay historial. Pese a su nombre, `_get_z_and_add_one` no incrementa: el `+1` lo aplica `report_z`.

#### Scenario: Z impreso con contador

- **WHEN** el frontend llama a `report_z` con el S1 leído tras imprimir el Z (contador N)
- **THEN** todas las facturas pendientes de ese serial quedan con `mf_reportz = N + 1`

#### Scenario: Contador no recuperado con Z de distinta longitud

- **WHEN** el S1 no trae `_dailyClosureCounter` y el serial tiene facturas con `mf_reportz` "9" y "10"
- **THEN** la base tomada es "9" (mayor en orden lexicográfico) y las facturas pendientes quedan con `mf_reportz = 10`

### Requirement: Wizard de reportes de máquina fiscal

El wizard `l10n_ve.mf.reports.wizard` (menú "Reportes Maquina Fiscal" bajo Detalle de Ventas de `l10n_ve_accountant`) DEBE (MUST) presentarse en tres secciones claramente separadas, para no inducir a creer que el rango de fechas aplica a todas las operaciones:

1. **Reportes del día fiscal en curso** — Reporte X (`I0X`, sin confirmación) y Reporte Z / Cierre diario (`I0Z`, con diálogo de confirmación explícito y posterior sincronización: `_readS1Data` + llamada a `account.move.report_z`). Ambos corresponden SIEMPRE al día fiscal en curso por protocolo TFHKA (Manual V8.5.0, Tabla 59) y DEBEN (MUST) ignorar el rango de fechas.
2. **Reporte de memoria fiscal por rango de fechas** — lee la memoria fiscal permanente con el comando `I2<tipo><desde><hasta>` (DDMMYY, timeout 30s), donde `<tipo>` proviene de `memory_report_type`: Resumen (`I2S`), Detallado (`I2A`) o Mensual (`I2M`) (Manual V8.5.0, Tabla 61). Es la vía soportada para obtener los cierres Z de fechas pasadas.
3. **Reimpresión de documentos por número (memoria de auditoría)** — reimprime por rango de **número** (no de fecha) con un selector de documento (`reprint_doc_type`) que mapea a un comando en mayúscula de la Tabla 39: Facturas `RF`, Notas de Crédito `RC`, No fiscales `RT`, Reporte X `RX`, Reporte Z `RZ`, Todos `R@`. El rango `number_from`/`number_to` se rellena a 7 dígitos con ceros a la izquierda (timeout 60s). Restaura la paridad con la herramienta de reimpresión del v17 (`l10n_ve_iot_mf`), perdida en la migración a WebSerial.

El rango `date_from`/`date_to` aplica ÚNICAMENTE a la sección 2 (reporte de memoria fiscal); las secciones 1 y 3 no lo usan. El widget calcula el formato en el navegador leyendo `date_from`/`date_to` del registro (acepta YYYY-MM-DD, DD/MM/YYYY, `Date` y objetos Luxon) y ahí DEBE (MUST) rechazar el rango invertido comparando en formato YYYYMMDD antes de enviar cualquier comando; la reimpresión por número valida análogamente `number_to >= number_from`. Ante un fallo, la notificación DEBE (MUST) mostrar la respuesta que devuelva la propia máquina fiscal.

La reimpresión **por fecha** (comandos en minúscula `Rf/Rc/Rt/Rx/Rz/Ra`, Tabla 40) NO se ofrece a propósito: en los equipos probados (HKA80) el firmware acepta el comando pero no devuelve el documento por fecha (imprime en blanco o responde NAK) aunque el rango contenga un Z conocido, mientras que el mismo documento sí se reimprime por número. La vía por fecha soportada es el reporte de memoria fiscal (`I2`).

#### Scenario: Reporte Z desde el wizard

- **WHEN** el usuario confirma "Reporte Z / Cierre diario" con la impresora conectada
- **THEN** el diálogo de confirmación advierte que el Z cierra el día en curso (hoy), que no usa el rango de fechas y que para fechas pasadas se use "Reporte de memoria fiscal por rango de fechas"
- **AND** al confirmar se envía `I0Z`, se lee el S1 y se llama a `account.move.report_z` con el serial y el contador

#### Scenario: Reporte de memoria fiscal por rango

- **WHEN** el usuario selecciona `date_from`/`date_to`, elige `memory_report_type` (Resumen/Detallado/Mensual) y pulsa "Imprimir reporte de memoria fiscal"
- **THEN** se envía `I2<S|A|M><desde><hasta>` en formato DDMMYY con timeout 30s

#### Scenario: Reimpresión por número con selector de documento

- **WHEN** el usuario elige `reprint_doc_type` (p. ej. Reporte Z), completa `number_from`/`number_to` y pulsa "Reimprimir documentos"
- **THEN** se envía el comando en mayúscula correspondiente (`RZ` para Reporte Z) con el rango numérico de 7 dígitos rellenado con ceros y timeout 60s

#### Scenario: Rango de fechas invertido

- **WHEN** `date_to` es anterior a `date_from` y se pulsa el reporte de memoria fiscal
- **THEN** el widget lanza el error "Date To must be greater than or equal to Date From." y no se envía ningún comando a la impresora

#### Scenario: Z sin sincronización posible

- **WHEN** el Z se imprime pero el S1 posterior no se puede leer
- **THEN** se notifica una advertencia indicando que Odoo no quedó sincronizado

### Requirement: Libro de Ventas con máquina fiscal: líneas propias y Resumen Diario

En el Libro de Ventas de documentos de máquina fiscal, los documentos DEBEN (MUST) agruparse por Reporte Z (serial de la máquina y número de Reporte Z). Dentro de cada Reporte Z, las facturas de consumidores finales ordinarios DEBEN (MUST) acumularse en líneas de «Resumen Diario» por rango consecutivo de número de máquina, y DEBEN (MUST) salir en línea propia, cerrando antes el resumen abierto: las notas de crédito, las notas de débito y los documentos de contribuyentes (RIF «J», contribuyente especial o no ordinario). Una nota de débito es un documento con factura de origen (`debit_origin_id`), sin importar el diario: la marca «Es débito» del diario no decide la línea, porque el diario de ventas puede estar marcado para el diferencial cambiario. En 19 se decidía por la marca del diario, y con el diario de ventas marcado cada factura de consumidor final salía en línea propia (tarea 87657).

#### Scenario: Factura de consumidor final en un diario marcado «Es débito»

- **WHEN** una factura de un consumidor final ordinario, sin `debit_origin_id`, está en un diario de ventas marcado «Es débito»
- **THEN** se acumula en el Resumen Diario de su Reporte Z, con las demás facturas de consumidores finales

#### Scenario: Nota de débito

- **WHEN** un documento del Reporte Z tiene factura de origen (`debit_origin_id`)
- **THEN** sale en línea propia como nota de débito, fuera del Resumen Diario, en cualquier diario

#### Scenario: Contribuyente entre consumidores finales

- **WHEN** entre dos facturas de consumidores finales del mismo Reporte Z hay una factura a un contribuyente con RIF «J»
- **THEN** el libro muestra un Resumen Diario con la primera, la línea propia del contribuyente y otro Resumen Diario con la segunda

### Requirement: Systray de estado de conexión

El backend DEBE (MUST) mostrar un ítem de systray con el estado de la conexión Web Serial (desconectada/conectando/conectada/error): al cargar la página intenta la reconexión silenciosa a un puerto ya autorizado y verifica que la impresora responda al ENQ; el click conecta manualmente — intento silencioso primero y luego prompt de autorización de puerto (`requestPermission: true`) — o desconecta si ya estaba conectada; y el estado se re-sincroniza con el driver compartido cada 5 segundos para reflejar conexiones hechas por otros componentes.

#### Scenario: Reconexión al cargar

- **WHEN** se carga el backend y existe un puerto previamente autorizado que responde al ENQ
- **THEN** el ícono pasa a conectado sin interacción del usuario

#### Scenario: Primera autorización desde el systray

- **WHEN** el usuario hace click estando desconectado y no hay puerto autorizado
- **THEN** se dispara el prompt de selección de puerto de Web Serial

### Requirement: Fiscalizador (herramienta de diagnóstico)

El módulo DEBE (MUST) registrar en el menú de Developer Tools (registry `debug`) el ítem "Fiscalizador MF" que abre un diálogo con acciones técnicas: conectar, estado (ENQ con STS1 y errores), datos S1 (serial, RIF, últimos números y contador Z), medios de pago (S4), Info IGTF, Reporte X, Reporte Z (con confirmación y sincronización de `report_z`) y envío de comando raw, registrando cada resultado en una bitácora con hora. La acción "Info IGTF (S3+S25)" DEBE (MUST) mostrar la tasa IGTF programada y los flags de sistema (S3), el desglose del documento en curso (S25) y clasificar los medios de pago del S4 en nacionales (01-19) vs divisa (20-24), advirtiendo cuando no hay medios en divisa programados.

#### Scenario: Diagnóstico IGTF

- **WHEN** el usuario pulsa "Info IGTF (S3+S25)" con la impresora conectada
- **THEN** la bitácora muestra la tasa IGTF, los flags crudos del S3, el desglose S25 y el conteo de medios nacionales vs divisa

#### Scenario: Impresora sin medios en divisa

- **WHEN** el S4 no contiene métodos con código 20-24
- **THEN** se registra la advertencia de que deben programarse para cobrar en divisas

### Requirement: Código de método de pago fiscal en el diario

`account.journal` DEBE (MUST) tener el campo `payment_method` (Char de 2 caracteres, default `01`) editable en el formulario del diario, que mapea el diario al código de método de pago TFHKA (01-19 nacional, 20-24 divisas/IGTF) usado al construir las líneas de pago.

#### Scenario: Diario de divisas

- **WHEN** un diario se configura con `payment_method = "20"` y un pago de la factura usa ese diario
- **THEN** la línea de pago del payload lleva el código `20`

### Requirement: Montos en Bs iguales a los de la máquina fiscal

En una compañía cuya moneda alterna es el Bs (por ejemplo, en USD) con `invoice_print_type = "fiscal"`, las facturas y notas de crédito de cliente en otra moneda DEBEN (MUST) calcular sus montos en Bs con el precio que imprime la máquina: el precio alterno menos el descuento de la línea, redondeado a los decimales del Flag 21 (`00` y `30`: 2; `01`: 3; `02`: 4), por la cantidad. El payload de impresión lleva ese mismo precio. No aplica a compañías en Bs, en forma libre, a facturas emitidas en Bs ni a las que crea el PdV.

#### Scenario: Compañía en USD con máquina fiscal

- **WHEN** se publica una factura de 1.000 × 11,21 USD con IVA 16 % incluido y tasa 849,564
- **THEN** el asiento en Bs queda en 8.210.008,62 de base, 1.313.601,38 de IVA y 9.523.610,00 de total, y el payload lleva 9.523,61

#### Scenario: Descuento

- **WHEN** la misma factura tiene 10 % de descuento
- **THEN** se redondea el precio neto (8.571,25) y el total es 8.571.250,00

### Requirement: Coexistencia con l10n_ve_pos_mf

Los campos compartidos DEBEN (MUST) definirse con los mismos nombres y semántica que en `l10n_ve_pos_mf` — `mf_invoice_number`, `mf_serial`, `mf_reportz` en `account.move` y `fiscal_code` (Integer, default 0) en `account.tax` — para que Odoo fusione las definiciones cuando ambos módulos están instalados, y `l10n_ve_pos_mf` encadena su override de `report_z` sobre esta implementación vía `super`.

#### Scenario: Ambos módulos instalados

- **WHEN** `l10n_ve_account_mf` y `l10n_ve_pos_mf` están instalados juntos
- **THEN** una impresión desde cualquiera de los dos escribe en los mismos campos de `account.move`, y `report_z` actualiza tanto facturas como pedidos POS pendientes

### Requirement: Documento de un pedido del PdV por verificar

`check_print_out_invoice()` y `check_print_out_refund()` DEBEN (MUST) rechazar con `ValidationError`, antes de las demás validaciones de impresión, el documento cuyo `pos.order` tiene `mf_print_verification`: no se sabe si la máquina ya lo emitió, e imprimirlo podría duplicarlo. El mensaje DEBE (MUST) nombrar el pedido. Sin `l10n_ve_pos_mf` instalado (sin el campo) no se comprueba nada.

#### Scenario: Factura de un pedido por verificar

- **GIVEN** una factura publicada sin número fiscal cuyo pedido del PdV está por verificar
- **WHEN** se intenta imprimirla desde el formulario de la factura
- **THEN** se lanza un error que nombra el pedido y no se envía nada a la máquina

#### Scenario: Nota de crédito de un pedido por verificar

- **WHEN** se intenta imprimir la nota de crédito de un pedido del PdV por verificar
- **THEN** se lanza el mismo error

#### Scenario: Pedido ya resuelto

- **GIVEN** que el pedido se resolvió como "no emitido"
- **WHEN** se intenta imprimir su factura
- **THEN** se aplican las validaciones de siempre

### Requirement: Montos en Bs iguales a lo que imprime la máquina fiscal

En una compañía en Bs con `invoice_print_type = "fiscal"`, una factura o nota de crédito de cliente en borrador, en otra moneda o en Bs, DEBE (MUST) sumar en Bs lo mismo que imprime la MF con los unitarios del payload: cada ítem es unitario × cantidad sin redondear; con IVA excluido se redondea el IVA de cada alícuota; con IVA incluido, la base de cada alícuota (total ÷ (1 + tasa)), y el IVA sale por diferencia; el total es la suma exacta redondeada una vez.

#### Scenario: Factura en USD, IVA excluido (ticket 631)

- **WHEN** se valora la factura del ticket 631 (5 × 2,32 y 3 × 12,95 al 16 %, 1,5 × 7,49 al 8 % y 0,33 × 19,99 exento, en USD) a 919,8227
- **THEN** el IVA G es 7.424,81, el R 826,74 y el total 71.058,60, no 71.058,61

#### Scenario: Factura en Bs con descuento (ticket 636)

- **WHEN** se publica una factura en Bs de 3 × 1.000,00 −7,5 %, 2 × 1.999,00 −12,34 %, 4 × 749,00 −50 % y 1 × 555,00 −99 %, con IVA 16 % excluido
- **THEN** la base es 7.783,19, el IVA 1.245,31 y el total 9.028,50
- **AND** con IVA 16 % incluido el total es 7.783,19, la base 6.709,65 y el IVA 1.073,54

#### Scenario: Factura en Bs con IVA incluido (MF-17)

- **WHEN** se publica una factura en Bs de 4 × 333,00, 1 × 2.730,00 y 2 × 99,00 con IVA 16 % incluido
- **THEN** el total es 4.260,00, la base round(4.260,00 ÷ 1,16) = 3.672,41 y el IVA 587,59

#### Scenario: Cantidades fraccionarias con IVA incluido

- **WHEN** se publica una factura en Bs de dos líneas de 1,5 × 10,01 con IVA 16 % incluido
- **THEN** el total es 30,03 (la MF suma 15,015 + 15,015), no 30,04

### Requirement: Dónde se ven los montos de la máquina fiscal

Las líneas de producto, el IVA, la cuenta por cobrar y el bloque de totales DEBEN (MUST) mostrar los montos de la MF, también en el formulario antes de guardar. Lo que la MF no redondea (la base en excluido, el IVA en incluido) DEBE (MUST) llevarse a céntimos para que el documento sume su total. En una factura en otra moneda, los montos en esa moneda NO DEBEN (MUST NOT) cambiar; en una factura en Bs, el subtotal de cada línea y los totales de la factura son los del asiento.

#### Scenario: Céntimo de lo que la MF no redondea

- **WHEN** se publica la factura del ticket 631
- **THEN** la base R8 del asiento es 10.334,20 (la MF imprime 10.334,21) para que el asiento sume 71.058,60

#### Scenario: Subtotal de línea en Bs

- **WHEN** se publica la factura en Bs del ticket 636
- **THEN** el subtotal de la línea de 2 × 1.999,00 −12,34 % es 3.504,64

#### Scenario: Formulario antes de guardar

- **WHEN** se arma en el formulario una factura en Bs con descuentos, todavía sin guardar
- **THEN** el bloque de totales muestra los mismos montos que al guardarla

#### Scenario: Montos en USD

- **WHEN** se publica una factura en USD
- **THEN** sus montos en USD son los mismos que sin este cálculo; solo cambian los de Bs

### Requirement: Documentos que conservan el cálculo de Odoo

NO DEBEN (MUST NOT) recalcularse con el cálculo de la MF: las facturas ya publicadas, la nota de crédito creada por reverso (conserva los saldos de la factura), los documentos del PdV, las compras, las compañías en forma libre, las compañías en otra moneda y un documento con algo que la MF no imprime (varios impuestos en una línea, un impuesto no porcentual o que afecta la base de otro, redondeo de efectivo, descuento por pronto pago).

#### Scenario: Factura publicada antes del cambio

- **WHEN** se abre o se imprime una factura en Bs publicada con el cálculo anterior
- **THEN** su asiento y su bloque de totales no cambian; si se pasa a borrador y se vuelve a publicar, se valora como la MF

#### Scenario: Borrador creado antes del cambio (límite conocido)

- **WHEN** un borrador guardado antes de actualizar el módulo se publica sin editarlo
- **THEN** conserva los montos de Odoo aunque el payload mande el unitario redondeado (ticket 636 con IVA incluido: 7.783,20 en Odoo y 7.783,19 en la MF); cualquier cambio guardado en el borrador (una línea, la referencia, la nota) lo valora como la MF. Se acepta porque todavía no hay clientes con este desarrollo

#### Scenario: Nota de crédito por reverso

- **WHEN** se crea la nota de crédito de una factura valorada como la MF
- **THEN** conserva los saldos de la factura; una nota de crédito hecha a mano se valora igual que una factura

#### Scenario: Factura del PdV

- **WHEN** el PdV crea la factura de una orden (`pos_order_ids`) en una compañía fiscal en Bs
- **THEN** queda como la calcula Odoo (9.028,51 en el ticket 636 con IVA excluido, 7.783,20 con IVA incluido) y los pagos de la orden la cierran como antes

#### Scenario: Forma libre

- **WHEN** la compañía imprime en forma libre
- **THEN** la factura en Bs con descuento queda como la calcula Odoo (9.028,51 en el ticket 636)

#### Scenario: Documento que la MF no imprime

- **WHEN** el documento tiene redondeo de efectivo, descuento por pronto pago o un impuesto no porcentual
- **THEN** el asiento queda como lo calcula Odoo

### Requirement: Pagos que cierran el documento fiscal

En una compañía en Bs, los pagos que se envían a la máquina fiscal desde Contabilidad DEBEN (MUST) sumar lo que la máquina cobra para cerrar el documento (`199`): el total más el IGTF que ella calcula sobre los pagos en divisas (códigos 20-24). Los pagos en Bs DEBEN (MUST) ir primero, el saldo después y los pagos en divisas al final, con el IGTF de todos sumado al último. Un pago con código de divisa cuyo diario no cobra IGTF en Odoo DEBE (MUST) impedir la impresión.

#### Scenario: Pago en divisas con IGTF

- **WHEN** la factura se pagó una parte en Bs y el resto con un diario IGTF en divisas (código 20)
- **THEN** el pago en Bs va primero y el de divisas al final, con el IGTF (3 % de lo pagado en divisas) sumado

#### Scenario: Código de divisa sin IGTF

- **WHEN** un pago usa un diario con código 20-24 que no cobra IGTF en Odoo
- **THEN** la impresión se rechaza con un mensaje que nombra el diario

#### Scenario: Factura pagada en parte

- **WHEN** la factura tiene pagos pero no está pagada completa y la compañía está en «Imprimir»
- **THEN** el saldo va como pago `01` y los pagos suman el total de la factura

#### Scenario: Diferencia en cambio en una factura en Bs

- **WHEN** una factura en Bs tiene una diferencia en cambio conciliada
- **THEN** la diferencia no se envía como pago

### Requirement: Documentos sin pagar completos

`res.company` DEBE (MUST) tener el ajuste `mf_unpaid_balance` para la impresión fiscal de una factura o nota de débito que no está pagada completa: «Imprimir» (por defecto: el saldo sale por el medio de pago 01, como hasta ahora) o «No imprimir hasta que esté pagada». Las notas de crédito NO DEBEN (MUST NOT) bloquearse.

#### Scenario: No imprimir hasta que esté pagada

- **WHEN** la compañía está en «No imprimir hasta que esté pagada» y la factura o nota de débito no tiene pagos o está pagada en parte
- **THEN** la impresión se rechaza con un mensaje que dice que falta el pago

#### Scenario: Imprimir con saldo

- **WHEN** la compañía está en «Imprimir» y la factura está pagada en parte
- **THEN** se imprime y el saldo sale por el medio de pago 01
