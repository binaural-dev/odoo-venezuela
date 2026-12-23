# l10n_ve_invoice_digital

## Purpose

Integra la facturación con el proveedor de imprenta digital The Factory HKA (TFHKA): emite digitalmente facturas, notas de débito, notas de crédito, comprobantes de retención y guías de despacho contra la API de TFHKA. Extiende `account.move`, `account.retention` (de `l10n_ve_payment_extension`), `stock.picking`, `res.company` y `res.config.settings`, y agrega el wizard `account.retention.alert.wizard`. Depende de `account`, `l10n_ve_igtf`, `account_debit_note`, `l10n_ve_invoice`, `l10n_ve_iot_mf`, `l10n_ve_stock_account`, `l10n_ve_payment_extension` y `stock`.

## Requirements

### Requirement: Configuración TFHKA por compañía y generación de token

Cada compañía DEBE (MUST) poder configurar sus credenciales TFHKA (`username_tfhka`, `password_tfhka`, `url_tfhka`), el interruptor general `invoice_digital_tfhka` y la validación de secuencia `sequence_validation_tfhka` (por defecto `True`) desde ajustes (campos related con `readonly=False` en `res.config.settings`). El método `generate_token_tfhka` DEBE (MUST) validar que usuario, clave y URL estén configurados, autenticarse contra el endpoint `/Autenticacion` y almacenar el token recibido en `token_auth_tfhka`. Si la respuesta no es un JSON válido (por ejemplo, la página web del portal), DEBE (MUST) pedir que se revise la URL, registrar la llamada en `tfhka.api.log` y conservar el token que había; la cola lo trata como un error de conexión y lo reintenta.

#### Scenario: Credenciales incompletas

- **WHEN** se solicita generar el token sin usuario, clave o URL configurados
- **THEN** se lanza un error indicando el dato faltante y no se llama a la API

#### Scenario: Autenticación exitosa

- **WHEN** la API responde con código 200 y un campo `token`
- **THEN** el token se guarda en `token_auth_tfhka` de la compañía

#### Scenario: URL del portal en vez de la API

- **WHEN** se genera el token con una URL que responde una página web
- **THEN** el mensaje pide revisar la URL de la API, la llamada queda en el registro y el token anterior no cambia

### Requirement: Renovación automática del token expirado

Cuando una llamada a la API TFHKA (método `call_tfhka_api`, duplicado en factura, retención y guía) recibe HTTP 401, el sistema DEBE (MUST) regenerar el token con `generate_token_tfhka` y reintentar la misma llamada de forma recursiva sin límite de intentos; cualquier otro error HTTP o de conexión DEBE (MUST) abortar la operación con un `UserError` visible al usuario. En las respuestas HTTP 200 el éxito se determina por `codigo == "200"` **como cadena** (a diferencia de `generate_token_tfhka`, que compara `codigo` con el entero `200`), y el par `codigo == "203"` con `validaciones` se interpreta como "sin documentos previos" devolviendo 0 únicamente para el endpoint `ultimo_documento`; cualquier otro `codigo` DEBE (MUST) abortar con el mensaje y las validaciones de la API. Antes de cualquier llamada, la URL y el token de la compañía deben estar configurados (`get_base_url` / `get_token`).

#### Scenario: Token expirado

- **WHEN** la API responde 401 durante una emisión
- **THEN** se genera un token nuevo y se reintenta la petición con el token renovado

#### Scenario: Error de conexión

- **WHEN** la petición a la API falla por un error de red
- **THEN** se lanza un `UserError` con el detalle y el documento no se marca como digitalizado

### Requirement: Cola de digitalización TFHKA con cron unificado

`account.move`, `account.retention` y `stock.picking` DEBEN (MUST) heredar el modelo abstracto `tfhka.digitalization.mixin`, que agrega el campo `tfhka_digitalization_state` (`none / queued / processing / success / error / data_error / not_applicable`) y `tfhka_queued_at`. Confirmar o publicar un documento elegible DEBE (MUST) únicamente encolarlo (`_tfhka_enqueue_digitalization`, un `write` de campo sin llamada HTTP) y NO DEBE (MUST NOT) emitirlo inline en ese mismo request. Un cron unificado (`_tfhka_cron_process_queue_multi`, corriendo cada minuto sobre `account.move`, `account.retention` y `stock.picking`) es el único punto que llama a TFHKA: por cada modelo procesa los documentos en estado `queued` en orden `tfhka_queued_at asc, id asc` (FIFO, más antiguo primero), intercalando un documento de cada modelo por vuelta en vez de agotar la cola de un modelo antes de pasar al siguiente. Para un modelo dado, NUNCA DEBE (MUST NOT) haber más de un documento en `processing` ni más de uno en `error`/`data_error` a la vez: si el modelo ya tiene un documento en `error` o `data_error`, el cron NO DEBE (MUST NOT) procesar el resto de su cola hasta que ese documento se resuelva (reintento exitoso), sin afectar la cola de los otros modelos. Si la digitalización de un documento falla por el error de negocio de límite de tasa de TFHKA, el sistema DEBE (MUST) reintentar una única vez tras esperar `RATE_LIMIT_RETRY_WAIT` segundos antes de marcarlo `error`.

#### Scenario: Confirmar una factura la encola, no la emite

- **WHEN** se publica una factura elegible para digitalización
- **THEN** queda en estado `queued` y la publicación se completa sin haber llamado a la API de TFHKA

#### Scenario: Un modelo con error no bloquea a los demás

- **WHEN** `account.move` tiene un documento en `error` y `account.retention` tiene documentos `queued` sin errores propios
- **THEN** el cron sigue digitalizando la cola de `account.retention` en esa misma corrida, mientras la de `account.move` permanece detenida

#### Scenario: Reintento por límite de tasa

- **WHEN** TFHKA responde con su error de negocio de límite de tasa al digitalizar un documento
- **THEN** el sistema espera y reintenta una vez esa misma llamada antes de decidir éxito o error

### Requirement: Recuperación de digitalizaciones interrumpidas

Al inicio de cada corrida del cron, por cada modelo, el sistema DEBE (MUST) buscar documentos en `processing` (solo puede haberlos si una corrida anterior fue interrumpida a mitad de una llamada, p. ej. por `limit_time_cron`) y resolverlos antes de tocar la cola de `queued`, en orden `date_state asc` (el más antiguo primero). Para cada uno DEBE (MUST) buscar en `tfhka.api.log` una llamada exitosa a `/Emision` posterior al inicio de ese intento: si existe, DEBE (MUST) reconstruir el resultado exitoso a partir de esa respuesta ya registrada (sin reenviar el documento, evitando un duplicado) y marcarlo `success`; si no existe y ya pasó el período de gracia de un minuto, DEBE (MUST) marcarlo `error` indicando que no hay confirmación de que TFHKA lo haya recibido; si aún no pasó ese período, DEBE (MUST) dejarlo intacto en `processing` y detener por completo el procesamiento de ese modelo en esta corrida (ni siquiera evalúa la cola de `queued`), porque el intento puede seguir genuinamente en curso.

#### Scenario: Interrupción con respuesta ya recibida por TFHKA

- **WHEN** el cron muere mientras un documento está en `processing`, pero TFHKA sí procesó la emisión antes del corte (hay un log exitoso posterior al inicio del intento)
- **THEN** la siguiente corrida marca el documento `success` a partir del log, sin reenviarlo

#### Scenario: Interrupción sin respuesta tras el período de gracia

- **WHEN** un documento lleva más de un minuto en `processing` y no hay ningún log exitoso posterior al inicio del intento
- **THEN** se marca `error` con un mensaje que advierte verificar con TFHKA antes de reintentar

### Requirement: Estado `not_applicable` para facturas fuera de alcance de digitalización

Al encolar tras publicar (`_tfhka_enqueue_eligible_for_digitalization`), una factura de cliente (`out_invoice`/`out_refund`) en una compañía con `invoice_digital_tfhka` activo cuyo diario NO sea de TFHKA (sin `digital_invoice`, o digital pero de otra imprenta) DEBE (MUST) marcarse `not_applicable` en vez de quedar en `none` indefinidamente (indistinguible de "todavía no publicada"). Una factura ya digitalizada NUNCA DEBE (MUST NOT) marcarse `not_applicable`, y este marcado NO DEBE (MUST NOT) depender de si la compañía usa el modo "digitalización con pago" (`digitalization_with_payment_tfhka`) -- ese modo solo cambia cómo se encola una factura elegible, no si un diario que no es de TFHKA sigue siendo un caso sin salida.

#### Scenario: Factura en diario no digital

- **WHEN** se publica una factura de cliente en una compañía con TFHKA activo, cuyo diario no tiene facturación digital habilitada
- **THEN** la factura queda en `tfhka_digitalization_state = 'not_applicable'`, no en `'none'` ni en la cola

### Requirement: Solo facturas publicadas entran a la cola de TFHKA

Una factura (`account.move`) DEBE (MUST) estar publicada (`state = 'posted'`) para entrar a la cola de digitalización, tanto desde el botón «Generar …» (`action_tfhka_generate_digital`) como desde cualquier otra vía que la encole (`_tfhka_enqueue_digitalization`). Si alguna factura del recordset está en borrador o cancelada, aunque ya tenga número, el sistema DEBE (MUST) mostrar un error que las nombre, NO DEBE (MUST NOT) encolar ninguna del recordset y NO DEBE (MUST NOT) llamar a TFHKA. En el botón, este error DEBE (MUST) salir antes que las validaciones de secuencia y de pago.

#### Scenario: Factura en borrador llamada por RPC

- **WHEN** se llama `action_tfhka_generate_digital` sobre una factura en borrador
- **THEN** el sistema muestra un error que la nombra y su estado de digitalización sigue en `none`

#### Scenario: Factura cancelada ya numerada

- **WHEN** una factura se publicó, recibió número y se canceló sin enviarse, y se llama `action_tfhka_generate_digital` sobre ella
- **THEN** el sistema muestra un error y la factura no entra a la cola

#### Scenario: Lote con una factura sin publicar

- **WHEN** se llama el botón sobre una factura publicada y otra en borrador a la vez
- **THEN** ninguna de las dos entra a la cola

#### Scenario: Encolado por otra vía

- **WHEN** se llama `_tfhka_enqueue_digitalization` directamente sobre una factura en borrador o cancelada
- **THEN** el sistema muestra un error y la factura no entra a la cola

#### Scenario: Factura publicada

- **WHEN** se llama el botón o se encola una factura publicada
- **THEN** la factura queda en estado `queued`, como antes

#### Scenario: Confirmación que no publica la factura

- **WHEN** se confirma una factura con hijas de terceros en borrador y se abre el asistente de facturas de terceros, con la factura aún en borrador
- **THEN** el sistema no muestra error ni la encola, y entra a la cola cuando ese asistente la publica

### Requirement: Alerta de documentos bloqueados para usuarios internos

El sistema DEBE (MUST) exponer, para usuarios internos únicamente y respetando los derechos de acceso y las reglas de registro normales (sin `sudo()`), la lista de documentos de `account.move`/`account.retention`/`stock.picking` cuyo `tfhka_digitalization_state` esté en `error` o `data_error`, acotada a las compañías de la sesión actual, para el banner mostrado en toda página (`views/tfhka_digitalization_alert.xml`). Para un usuario no interno (portal/público) el método DEBE (MUST) devolver una lista vacía sin ejecutar ninguna búsqueda.

#### Scenario: Usuario interno con documentos bloqueados

- **WHEN** un usuario interno con acceso a la compañía de una factura en `error` visita cualquier página
- **THEN** el banner lista esa factura, enlazando a su registro

#### Scenario: Usuario portal

- **WHEN** un usuario portal/público carga una página
- **THEN** no se ejecuta ninguna búsqueda de documentos bloqueados y el banner no muestra nada

### Requirement: El diario declara su imprenta digital

`account.journal` DEBE (MUST) tener el campo `digital_invoice_provider` (Selection extensible por cada módulo de imprenta); si hay exactamente una opción disponible DEBE (MUST) ser el valor por defecto. Un diario de venta, compra, caja o banco con `digital_invoice` activo DEBE (MUST) tener imprenta; en caso contrario el sistema DEBE (MUST) impedir guardarlo.

#### Scenario: Diario digital sin imprenta

- **WHEN** se guarda un diario de venta con facturación digital y sin imprenta
- **THEN** el sistema lo impide con un error que pide elegirla

#### Scenario: Diario de una compañía que dejó TFHKA

- **GIVEN** un diario sin imprenta con facturas ya digitalizadas en TFHKA y la compañía con TFHKA apagado
- **WHEN** se abre el diario
- **THEN** abre sin error, y la imprenta se pide solo al guardar cambios

#### Scenario: Una sola imprenta instalada

- **WHEN** solo TFHKA está instalada y se crea un diario
- **THEN** su imprenta es `tfhka`

### Requirement: TFHKA solo procesa los diarios de TFHKA

TFHKA DEBE (MUST) tratar como suyo únicamente un diario con `digital_invoice` y `digital_invoice_provider == 'tfhka'` (`_is_tfhka_journal()`), y solo si la compañía de la factura (no la activa del usuario) tiene TFHKA activo. Una factura de un diario de otra imprenta NO DEBE (MUST NOT) entrar a la cola, DEBE (MUST) quedar «No aplica», no se valida su fecha contra las digitalizadas, sus botones TFHKA quedan ocultos y la generación manual y los lotes DEBEN (MUST) rechazarla. Un pago en divisa NO DEBE (MUST NOT) marcarla como multimoneda ni bloquear esa marca: lo decide su imprenta. La facturación mixta estricta sigue bloqueando solo los diarios sin facturación digital.

#### Scenario: Factura de un diario de otra imprenta

- **WHEN** se postea una factura de un diario digital de otra imprenta en una compañía con TFHKA activo
- **THEN** su estado TFHKA es «No aplica» y no se encola

#### Scenario: Pago en divisa de una factura de otra imprenta

- **WHEN** se registra un pago en divisa en una factura de otra imprenta con el cuadro de pago activo
- **THEN** TFHKA no la marca como multimoneda y el pago se registra

#### Scenario: Compañía activa distinta de la de la factura

- **WHEN** la compañía activa del usuario no tiene TFHKA pero la factura es de una compañía que sí lo tiene (o al revés)
- **THEN** la decisión de encolar usa la compañía de la factura

### Requirement: Avisos de configuración en los diarios de TFHKA

Con TFHKA activa en la compañía, los avisos de configuración de `l10n_ve_invoice` DEBEN (MUST) aparecer en los diarios de TFHKA: en los de venta, por alícuotas y secuencia de notas de crédito; en los de banco o caja marcados como digitales, por los métodos de pago entrantes sin cuenta. NO DEBEN (MUST NOT) aparecer en los diarios de otra imprenta por causa de TFHKA.

#### Scenario: Diario de otra imprenta

- **WHEN** falta la alícuota general y la compañía tiene un diario de TFHKA y otro de otra imprenta que no está activa
- **THEN** solo el de TFHKA muestra el aviso

#### Scenario: Caja digital con un método sin cuenta

- **WHEN** un diario de caja de TFHKA tiene un método de pago entrante sin cuenta
- **THEN** el diario lo avisa; si el diario deja de ser digital, no

### Requirement: Estado de TFHKA en la lista de facturas

En la lista de facturas, la columna del estado de digitalización de TFHKA DEBE (MUST) quedar vacía en las facturas de diarios que no son de TFHKA. La búsqueda DEBE (MUST) ofrecer el filtro «TFHKA: Digitalizado».

#### Scenario: Factura de otro diario

- **WHEN** la lista muestra una factura de TFHKA y otra de un diario que no es digital o es de otra imprenta
- **THEN** solo la primera muestra su estado

#### Scenario: Filtrar las digitalizadas

- **WHEN** se aplica el filtro «TFHKA: Digitalizado»
- **THEN** la lista muestra solo las facturas digitalizadas en TFHKA

### Requirement: Una factura de otra imprenta sale de la cola de TFHKA

Si una factura en cola es de un diario que no procesa TFHKA (se encoló antes de que el diario declarara su imprenta, o el diario cambió de imprenta mientras esperaba), el cron DEBE (MUST) pasarla a «No aplica» con una nota en el chatter, sin llamar a TFHKA y sin detener la cola de su diario. La migración DEBE (MUST) hacer lo mismo con las facturas de diarios digitales de otra imprenta en `queued`, `processing`, `error` o `data_error`, salvo una en `processing` con una emisión exitosa en el log de la API, que el cron recupera como digitalizada.

#### Scenario: Factura de Unidigital en la cola de TFHKA

- **WHEN** el cron procesa una factura en cola cuyo diario es de otra imprenta
- **THEN** queda «No aplica», con una nota en el chatter, y TFHKA no recibe ninguna llamada

#### Scenario: Migración con facturas en cola

- **WHEN** se actualiza el módulo con una factura de otra imprenta y una de TFHKA en la cola
- **THEN** la primera queda «No aplica» y la segunda sigue en cola

### Requirement: Migración de los diarios existentes

La migración DEBE (MUST) asignar `tfhka` a los diarios con `digital_invoice` y sin imprenta de compañías con TFHKA activo, omitiendo los que tengan `unidigital_serie_id` cuando esa columna exista.

#### Scenario: Diario de Unidigital

- **WHEN** existe la columna `unidigital_serie_id` y el diario la tiene asignada
- **THEN** la migración no le asigna imprenta

### Requirement: Emisión digital de facturas, notas de débito y notas de crédito

Al publicar una factura de cliente, nota de débito o nota de crédito elegible (diario con `digital_invoice`, compañía con `invoice_digital_tfhka` activo, no ya digitalizada, y sin el modo "digitalización con pago"), el sistema DEBE (MUST) únicamente encolarla (`_tfhka_enqueue_eligible_for_digitalization`); la emisión real contra `/Emision` ocurre exclusivamente en el cron de la cola (ver "Cola de digitalización TFHKA con cron unificado"), nunca en el request de publicación. El método `generate_document_digital` de `account.move` sigue determinando el tipo de documento (`01` factura de cliente, `03` con `debit_origin_id`, `02` con `reversed_entry_id`) y, tras una emisión exitosa del cron, marca `is_digitalized`, asigna al `correlative` el `numeroControl` devuelto por TFHKA y registra un mensaje en el chatter -- eso no cambia, solo el momento y quién dispara la llamada.

#### Scenario: Factura de cliente digitalizada

- **WHEN** el cron digitaliza una factura de cliente previamente encolada y la API responde con éxito
- **THEN** la factura queda con `is_digitalized = True`, su `correlative` es el número de control devuelto y se publica un mensaje de confirmación en el chatter

#### Scenario: Compañía sin facturación digital activa

- **WHEN** se publica una factura con `invoice_digital_tfhka` desactivado
- **THEN** no se encola ningún documento y nada se emite

### Requirement: Validación de secuencia Odoo contra TFHKA en facturas

Antes de emitir una factura el sistema DEBE (MUST) consultar siempre `/ConsultaNumeraciones` y `/UltimoDocumento` (ambas llamadas se hacen con independencia de `sequence_validation_tfhka`) y calcular el siguiente número como `numeroDocumento + 1`; el flag `sequence_validation_tfhka` solo condiciona el error: con el flag activo, si ese siguiente número difiere del `sequence_number` de la factura en Odoo DEBE (MUST) lanzarse un `UserError`, y con el flag desactivado la emisión continúa usando el número calculado por TFHKA. Si la compañía tiene `group_sales_invoicing_series` y el diario tiene `series_correlative_sequence_id`, la serie enviada es el prefijo de la secuencia del diario depurado de caracteres no alfanuméricos, y si esa secuencia no tiene prefijo DEBE (MUST) lanzarse un error de serie no configurada.

#### Scenario: Secuencias desincronizadas

- **WHEN** el siguiente número según TFHKA difiere del número de secuencia de la factura y la validación de secuencia está activa
- **THEN** se lanza un `UserError` mostrando ambos números y no se emite el documento

#### Scenario: Validación de secuencia desactivada

- **WHEN** `sequence_validation_tfhka` está desactivado y los números no coinciden
- **THEN** igualmente se consultaron `/ConsultaNumeraciones` y `/UltimoDocumento`, y el documento se emite con el número calculado a partir del último documento de TFHKA

#### Scenario: Serie configurada sin prefijo

- **WHEN** la compañía maneja series de facturación y el diario tiene secuencia de serie pero su secuencia no define prefijo
- **THEN** se lanza un `UserError` indicando que la serie seleccionada no está configurada

### Requirement: Alerta confirmable de secuencia en retenciones

En la digitalización de un comprobante de retención (disparada por el cron de la cola, nunca inline), el número a comparar DEBE (MUST) obtenerse como `int(number[6:])`, es decir el correlativo del comprobante sin su prefijo `AAAAMM` de seis caracteres; la consulta de numeración y de último documento del comprobante se hacen siempre sin serie (`serie: ""`, tramo "NO APLICA"). Si ese correlativo no coincide con el siguiente número de TFHKA, la validación de secuencia de la compañía está activa y el contexto `account_retention_alert` no está presente, el sistema DEBE (MUST) lanzar `TfhkaSequenceMismatchError` en vez de emitir -- como corre en el cron, sin un humano presente que pueda contestar un wizard en el acto, el mixin clasifica esa excepción como `data_error` y detiene ahí la cola de retenciones. El botón manual `account.retention.action_tfhka_review_sequence_mismatch` (visible cuando el estado es `data_error`) DEBE (MUST) recalcular esa misma brecha de forma sincrónica (sin emitir nada) y abrir el wizard `account.retention.alert.wizard` con el mensaje; solo si el usuario confirma (`action_confirm`), la retención se reencola con `tfhka_auto_accept_sequence_mismatch = True`, y el contexto `account_retention_alert` hace que el siguiente intento del cron omita la comparación y digitalice, registrando en el chatter que la diferencia de secuencia fue aceptada además del mensaje de digitalización.

#### Scenario: Secuencia desincronizada detenida en el cron

- **WHEN** el cron intenta digitalizar una retención cuya secuencia no coincide con la de TFHKA, sin `tfhka_auto_accept_sequence_mismatch`
- **THEN** la retención queda en `data_error`, con `is_digitalized` en `False` y sin haberse enviado nada a TFHKA

#### Scenario: Usuario revisa y confirma la diferencia

- **WHEN** un usuario abre `action_tfhka_review_sequence_mismatch` sobre una retención en `data_error` por mismatch de secuencia y confirma el wizard
- **THEN** la retención vuelve a `queued`, y el siguiente tick del cron la emite exitosamente registrando en el chatter la aceptación de la diferencia

#### Scenario: Comparación del correlativo sin prefijo de período

- **WHEN** el comprobante tiene `number = "20250800000123"` y TFHKA reporta como siguiente el documento 123
- **THEN** no se lanza `TfhkaSequenceMismatchError`, porque la comparación se hace contra `123` (los caracteres a partir del séptimo) y no contra el número completo

### Requirement: Verificación del rango de numeración disponible

Antes de emitir cualquier documento, el sistema DEBE (MUST) consultar `/ConsultaNumeraciones` (método `query_numbering`) y lanzar un error de rango agotado cuando en la numeración aplicable (la serie usada, o "NO APLICA" si no hay serie) el correlativo actual no es menor que el límite `hasta`.

#### Scenario: Numeración agotada

- **WHEN** el correlativo reportado por TFHKA es mayor o igual al límite del rango
- **THEN** se lanza un `UserError` indicando que el rango de numeración está agotado y no se emite el documento

### Requirement: Datos obligatorios del receptor para digitalizar

Para construir el bloque del comprador o sujeto retenido, el sistema DEBE (MUST) exigir que el contacto tenga RIF (`vat`), país (`country_code`), teléfono (`mobile` o `phone`) y correo (`email`), lanzando un error si falta alguno. El número de identificación se normaliza quitando guiones y puntos, y el prefijo se toma de `prefix_vat` cuando existe.

#### Scenario: Cliente sin RIF

- **WHEN** se intenta digitalizar un documento cuyo contacto no tiene `vat`
- **THEN** se lanza un `UserError` indicando que el campo NIF no puede estar vacío para la digitalización

### Requirement: Fecha de vencimiento no anterior a la fecha de digitalización

En la emisión de facturas, si la factura tiene `invoice_date_due` anterior a la fecha de emisión digital, el sistema DEBE (MUST) lanzar un error de validación; sin fecha de vencimiento se usa la fecha de emisión.

#### Scenario: Factura vencida antes de emitir

- **WHEN** se digitaliza una factura cuya fecha de vencimiento es anterior a la fecha actual
- **THEN** se lanza un `ValidationError` indicando que la fecha de expiración no puede ser menor a la de digitalización

### Requirement: Máximo cinco formas de pago en el documento digital

Al construir los totales del documento, si la factura tiene más de 5 formas de pago registradas (widget de pagos), el sistema DEBE (MUST) lanzar un error, pues TFHKA acepta un máximo de 5 formas de pago.

#### Scenario: Factura con seis pagos

- **WHEN** se digitaliza una factura con más de cinco pagos asociados
- **THEN** se lanza un `UserError` indicando el máximo de formas de pago permitido

### Requirement: Formas de pago completas en el documento TFHKA

Con «Mostrar cuadro de pago» activo, antes de enviar una factura a TFHKA el sistema DEBE (MUST) verificar que todos sus pagos lleguen a `formasPago`. Si la factura tiene pagos sin asiento contable (método de pago sin cuenta de pago) cuyo monto no cubre ninguna conciliación de la factura, el sistema DEBE (MUST) dejarla en error de datos, sin llamar a TFHKA, con un mensaje que nombre cada pago, su diario y su método de pago. Cada pago DEBE (MUST) informarse por lo que el cliente pagó de esta factura, en la moneda del pago, más la parte del IGTF que le toca, también si es un anticipo cruzado: sin lo que se llevó a otra cuenta (diferencia marcada como pagada o descuento por pronto pago) y sin el sobrante de un cobro de más. Un error al armar `formasPago` NO DEBE (MUST NOT) enviar la factura sin ese bloque: DEBE (MUST) dejarla en error de datos con el motivo. La suma de `formasPago` en bolívares (las formas en divisa convertidas con su `tipoCambio`) DEBE (MUST) ser igual a lo pagado de la factura en la moneda de la compañía, sin los cruces con otras facturas o notas de crédito ni lo que se llevó a otra cuenta, más el IGTF del documento. El margen DEBE (MUST) cubrir solo el redondeo de cada forma (monto y tipo de cambio), el del IGTF en la moneda del pago y la diferencia de cambio de la factura con su porcentaje de IGTF (con dólares a 860, unos 9 Bs. por forma, cerca de un centavo de dólar, más esa diferencia); si no coincide, el sistema DEBE (MUST) dejarla en error de datos mostrando ambos montos.

#### Scenario: Pago sin asiento

- **WHEN** la factura tiene un pago del diario Efectivo Bs. cuyo método de pago no tiene cuenta, y se genera su factura digital
- **THEN** queda en error de datos con un mensaje que nombra el pago, el diario y el método de pago, sin llamar a TFHKA

#### Scenario: Formas de pago completas

- **WHEN** la factura de 116 se pagó con Efectivo Bs. 40, Banesco 40 y BNC 36, todos con asiento
- **THEN** sale con las tres formas (08, 02 y 05) y la suma coincide con el total

#### Scenario: Un pago para varias facturas

- **WHEN** una sola transferencia de 200 paga una factura de 116 y otra de 84
- **THEN** cada factura informa lo que se le aplicó (116 y 84) y la suma cuadra

#### Scenario: Cobro de más

- **WHEN** un pago de 150 paga una factura de 116
- **THEN** la factura informa 116

#### Scenario: Pago sin asiento cubierto por una conciliación

- **WHEN** un pago sin asiento de 116 quedó `reconciled` porque la factura se concilió con un asiento de banco por 116
- **THEN** la factura sale con la forma de ese asiento y no se bloquea

#### Scenario: Pago sin asiento validado sin conciliar

- **WHEN** un pago sin asiento quedó `reconciled` con «Validar», sin conciliar nada
- **THEN** la factura queda en error de datos nombrando el pago

#### Scenario: Falta un pago en formasPago

- **WHEN** la suma de `formasPago` es 76 y la factura se pagó 116
- **THEN** queda en error de datos con los dos montos

#### Scenario: IGTF y pagos en divisa

- **WHEN** un pago en USD con IGTF, a una tasa distinta de la de la factura, paga una o varias facturas
- **THEN** cada factura informa lo aplicado más su parte del IGTF, y la suma en bolívares cuadra con lo pagado más el IGTF

#### Scenario: Factura en bolívares pagada en USD con IGTF

- **WHEN** una factura de 116.000 Bs. se paga con 138,91 USD, IGTF incluido, a 860,1753
- **THEN** la factura sale: la diferencia de 6,95 Bs. es el redondeo del pago y del IGTF en dólares

#### Scenario: Diferencia marcada como pagada

- **WHEN** una factura de 116.000 se paga con 115.000 y la diferencia se marca como pagada
- **THEN** la factura sale e informa 115.000, lo que entró al banco

#### Scenario: Anticipo con IGTF

- **WHEN** un anticipo de 1.030 USD con IGTF se cruza con una factura de 1.000 USD
- **THEN** la forma informa 1.030, con el IGTF del cruce, y la suma cuadra

#### Scenario: Falta un pago y hay diferencia de cambio

- **WHEN** una factura en USD se pagó con dos pagos a otra tasa y uno no está en `formasPago`
- **THEN** queda en error de datos: el margen por la diferencia de cambio no tapa el pago que falta

#### Scenario: Cruce con nota de crédito

- **WHEN** la factura de 116 se cruzó con una nota de crédito de 58 y se cobraron 58
- **THEN** una sola forma de 58 cuadra: el cruce no es forma de pago

#### Scenario: Error al armar formasPago

- **WHEN** falla el armado de una forma de pago
- **THEN** la factura queda en error de datos con el motivo, en vez de salir sin `formasPago`

### Requirement: Totales en moneda alterna cuando la compañía no lleva VEF

Cuando la moneda de la compañía no es VEF, el payload de emisión de la factura DEBE (MUST) tomar los totales principales de los campos `foreign_*` de `tax_totals` (el espejo en VEF) e incluir el bloque `totalesOtraMoneda` con los totales expresados en la moneda de la compañía y `tipoCambio` igual a `foreign_rate` redondeado a 2 decimales. En ese bloque el campo `moneda` se llena con `company_id.foreign_currency_id.name` (la moneda espejo, típicamente VEF) y no con el nombre de la moneda de la compañía a la que corresponden esos montos; el `moneda` de `identificacionDocumento` es la constante `"VEF"` en todos los casos. Los subtotales de impuestos se envían cruzados (`impuestosSubtotal` principal con los grupos en moneda espejo y el del bloque alterno con los grupos en moneda de compañía) y el IGTF se repite con los mismos `totalIGTF`/`totalIGTF_VES` en ambos bloques.

#### Scenario: Compañía en USD

- **WHEN** se digitaliza una factura de una compañía cuya moneda base no es VEF
- **THEN** el documento se emite con los montos principales del espejo en VEF y el bloque `totalesOtraMoneda` con los montos en la moneda de la compañía y la tasa de cambio de la factura

#### Scenario: Etiqueta de moneda del bloque alterno

- **WHEN** una compañía en USD con moneda espejo VEF digitaliza una factura
- **THEN** el bloque `totalesOtraMoneda` viaja con `moneda = "VEF"` (el nombre de `foreign_currency_id`) aunque sus montos estén en USD

#### Scenario: Compañía en VEF

- **WHEN** la moneda de la compañía es VEF
- **THEN** los totales se toman de los campos no `foreign_*` y el payload no incluye el bloque `totalesOtraMoneda`

### Requirement: Emisión digital de comprobantes de retención IVA e ISLR

Al publicar un comprobante de retención elegible en el flujo automático, o al usar el botón manual, el sistema DEBE (MUST) únicamente encolarlo; la emisión real contra `/Emision` ocurre exclusivamente en el cron de la cola. El método `generate_document_digital` de `account.retention` sigue construyendo el tipo de documento (`05` IVA / `06` ISLR) y delegando en `tfhka.retention.service.send_retention`, que arma sujeto retenido, totales y detalle por línea exactamente igual que antes: `totalBaseImponible` es `total_invoice_amount` y `tipoComprobante` queda vacío cuando hay `total_iva_amount` y en `"1"` cuando no lo hay; para el tipo `05` se envían `totalRetenido` (`total_retention_amount`) y `totalIVA` (`total_iva_amount`), mientras que para cualquier otro tipo se envía `TotalISRL` tomado también de **`total_iva_amount`** (no del total retenido). En el detalle, `numeroDocumento` es el `sequence_number` de la factura, `numeroControl` su `correlative`, `montoTotal`/`baseImponible`/`retenido` los montos de la línea y `moneda` el nombre de la moneda de la compañía; para `05` se agregan `montoIVA` (`iva_amount`), `porcentaje` (`aliquot` de la línea) y `retenidoIVA` (`related_percentage_tax_base`, el porcentaje del tipo de retención), y para `06` el `CodigoConcepto` rellenado a 3 dígitos tomado del campo `code` de la línea (relacionado a las líneas del concepto de pago, sin filtrar por tipo de persona, a diferencia del reporte XLSM) más `porcentaje` (`related_percentage_fees`). Tras el éxito el cron DEBE (MUST) marcar `is_digitalized`, guardar el `numeroControl` en `control_number_tfhka` y registrar mensaje en el chatter; una retención ya digitalizada DEBE (MUST) rechazarse con error al intentar reenviarla, salvo que la compañía tenga `invoice_digital_tfhka` desactivado, caso en el que el método retorna sin validar nada.

#### Scenario: Retención ya digitalizada

- **WHEN** se intenta encolar o reenviar una retención con `is_digitalized = True` en una compañía con facturación digital activa
- **THEN** se lanza un `UserError` indicando que el documento ya fue digitalizado

#### Scenario: Emisión exitosa de retención IVA

- **WHEN** el cron digitaliza una retención IVA previamente encolada y la API acepta la emisión
- **THEN** la retención queda digitalizada con su número de control TFHKA registrado

#### Scenario: Total del comprobante ISLR

- **WHEN** el cron digitaliza una retención ISLR (tipo `06`)
- **THEN** el campo `TotalISRL` del payload lleva el valor de `total_iva_amount` del comprobante

#### Scenario: Facturación digital desactivada

- **WHEN** se invoca la emisión digital de una retención con `invoice_digital_tfhka` desactivado
- **THEN** el método retorna sin llamar a la API y sin lanzar el error de documento ya digitalizado

### Requirement: Digitalización automática de guías de despacho

Al validar un `stock.picking` (`button_validate`) elegible (compañía con `invoice_digital_tfhka` activo, guía de despacho (`is_dispatch_guide`), no digitalizada, no es recepción (`picking_type_id.code != "incoming"`)), el sistema DEBE (MUST) únicamente encolarlo; la emisión real como documento tipo `04` ocurre exclusivamente en el cron de la cola, comparando en ese momento el siguiente número de TFHKA contra el `number_next_actual` de la secuencia `guide.number` de la compañía (buscada con `sudo`) y lanzando error solo cuando `sequence_validation_tfhka` está activo. Tras el éxito el cron DEBE (MUST) guardar `control_number_tfhka`, marcar `is_digitalized` y ejecutar `_set_guide_number`, que sigue asignando `guide_number` **solo si el picking tiene `dispatch_guide_controls`**: con facturación digital activa lo asigna únicamente a pickings ya digitalizados, y sin ella lo asigna directamente.

#### Scenario: Validación de una entrega con guía

- **WHEN** se valida un picking de salida marcado como guía de despacho, con `dispatch_guide_controls`, en una compañía con facturación digital activa
- **THEN** el picking queda `queued`, y el cron lo digitaliza como tipo `04`, dejándolo con número de control y número de guía asignados

#### Scenario: Secuencia de guía desincronizada

- **WHEN** el siguiente número de TFHKA no coincide con el `number_next_actual` de la secuencia `guide.number` y la validación de secuencia está activa
- **THEN** el cron marca el picking en error con ambos números y la guía no se emite

#### Scenario: Picking digitalizado sin controles de guía

- **WHEN** el cron digitaliza con éxito un picking que no tiene `dispatch_guide_controls`
- **THEN** queda con `is_digitalized` y `control_number_tfhka`, pero sin `guide_number` asignado

### Requirement: Conjunto cerrado de grupos y alícuotas de impuesto admitidos

La construcción de los subtotales de impuestos (`impuestosSubtotal`) y de los ítems DEBE (MUST) traducir cada impuesto a TFHKA por su alícuota, no por el nombre del grupo, que depende del idioma y de cada cliente. Las alícuotas aceptadas son `0.0` → código `E`, `8.0` → `R`, `16.0` → `G` y `31.0` → `A`, y la alícuota enviada es la del propio impuesto (`0.0`, `8.0`, `16.0`, `31.0`).

La alícuota de un grupo de `tax_totals` DEBE (MUST) leerse de sus impuestos (`involved_tax_ids`) cuando todos son porcentuales y tienen la misma alícuota. Solo si el grupo no trae sus impuestos, o estos tienen alícuotas distintas, DEBE (MUST) usarse como respaldo el nombre del plan en español: `Exento` e `IVA 0%` → `0.0`, `IVA 8%` → `8.0`, `IVA 16%` → `16.0` e `IVA 31%` → `31.0`. Un grupo es exento cuando su código es `E`, y esa misma regla separa `montoExentoTotal` de `montoGravadoTotal` en los totales y calcula `montoExento` de la factura afectada en la retención.

Cualquier grupo de impuesto o alícuota fuera de ese conjunto DEBE (MUST) interrumpir la digitalización con un error de datos antes de llamar a la API. El IGTF se envía con código `IGTF` y su alícuota se busca por el nombre que le da `l10n_ve_igtf` (`3.0 %`), con `3.0` como valor por defecto.

#### Scenario: Grupos con el nombre del plan en inglés

- **WHEN** se digitaliza una factura con un grupo «VAT 8%» (impuesto al 8 %) y un grupo «VAT 0%» (impuesto al 0 %)
- **THEN** los subtotales viajan con códigos `R` y `E` y alícuotas `8.0` y `0.0`
- **AND** la base del grupo «VAT 0%» se suma a `montoExentoTotal` y no a `montoGravadoTotal`

#### Scenario: Grupo renombrado por el cliente

- **WHEN** el grupo de un impuesto al 16 % se llama «Impuesto general», o se llama «Exento» pero su impuesto es al 16 %
- **THEN** se envía con código `G`, por la alícuota de su impuesto

#### Scenario: Factura con IVA 16% y renglón exento

- **WHEN** se digitaliza una factura con grupos `IVA 16%` y `Exento`
- **THEN** los subtotales viajan con códigos `G` y `E` y alícuotas `16.0` y `0.0`

#### Scenario: Grupo sin impuestos reconocibles

- **WHEN** un grupo tiene impuestos de alícuotas distintas y su nombre no está entre los del respaldo, o su alícuota no es 0, 8, 16 ni 31
- **THEN** la construcción de los subtotales falla con un error de datos y el documento no se emite

#### Scenario: Monto exento de la factura afectada en la retención

- **WHEN** la factura de proveedor retenida tiene un grupo «VAT 0%» con un impuesto al 0 %
- **THEN** su base se reporta en `montoExento` de la retención

#### Scenario: Ítem con alícuota no mapeada

- **WHEN** una línea de la factura tiene un impuesto con alícuota distinta de 0, 8, 16 o 31
- **THEN** el detalle del ítem no se puede construir y la digitalización se interrumpe

### Requirement: Una base neutralizada no se conecta a The Factory HKA

Al neutralizar una base (la copia de producción que se restaura en staging o en un ambiente de pruebas), el módulo DEBE (MUST) borrar en todas las compañías las credenciales de The Factory HKA: URL (`url_tfhka`), usuario (`username_tfhka`), clave (`password_tfhka`) y token (`token_auth_tfhka`). Sin URL ni token, `tfhka.api.client` NO DEBE (MUST NOT) hacer ninguna llamada: la autenticación, la emisión, la anulación y las demás consultas se detienen con un error que pide configurar la URL o el token. El neutralizado del núcleo desactiva además todas las tareas programadas, entre ellas la cola de digitalización. El cliente no consulta si la base está neutralizada: la protección es la falta de credenciales. Viene de 19.

#### Scenario: Copia de producción restaurada en staging

- **WHEN** se neutraliza una base con The Factory HKA configurado en una compañía
- **THEN** la compañía queda sin URL, usuario, clave ni token de The Factory HKA, y la cola de digitalización queda desactivada

#### Scenario: Digitalizar en una base neutralizada

- **WHEN** un usuario intenta digitalizar un documento o generar el token en la base neutralizada, sin volver a configurar las credenciales
- **THEN** no sale ninguna llamada a The Factory HKA y el usuario ve el error que pide registrar el usuario, la clave, la URL o el token

### Requirement: Mensaje del rechazo por número duplicado

Cuando `/Emision` rechaza un documento con el código de negocio 201 («Documento duplicado»), el error DEBE (MUST) indicar el número enviado, su serie si la tiene, y el diario de la factura; DEBE (MUST) advertir que reintentar envía el mismo número y decir qué revisar antes: si la factura ya se emitió en The Factory y, si no, ajustar la secuencia del diario para que el próximo número esté libre; y DEBE (MUST) conservar la respuesta original de TFHKA. DEBE (MUST) decir además el último número que tiene The Factory y el que espera, consultándolo solo después del rechazo; si la consulta falla o no hay número, el error sale sin ese dato. El error DEBE (MUST) seguir llevando el código 201, de modo que la factura quede en `error` como antes. Los rechazos con otros códigos NO DEBEN (MUST NOT) cambiar su mensaje.

#### Scenario: Número ya registrado en The Factory

- **WHEN** se digitaliza una factura del diario FDT con número 1 y TFHKA responde 201 «Documento duplicado»
- **THEN** el error dice que The Factory rechazó el número 1 del diario FDT por duplicado, qué revisar antes de reintentar, e incluye la respuesta de TFHKA
- **AND** la factura queda en `error` y no se marca como digitalizada

#### Scenario: Próximo número esperado

- **WHEN** TFHKA rechaza el número por duplicado y su último número es el 3181
- **THEN** el error dice que espera el 3182

#### Scenario: La consulta del último número falla

- **WHEN** TFHKA rechaza el número por duplicado y no responde a la consulta del último número
- **THEN** el error del duplicado sale igual, sin el número esperado

#### Scenario: Documento con serie

- **WHEN** el documento rechazado por duplicado lleva serie B
- **THEN** el error indica el número con su serie («número 7 (serie B)»)

#### Scenario: Otro rechazo de TFHKA

- **WHEN** TFHKA rechaza el documento con otro código (por ejemplo 203)
- **THEN** el error sube sin cambios

### Requirement: Rechazos de TFHKA sin detalle

El error de un rechazo de negocio NO DEBE (MUST NOT) mostrar «None» cuando TFHKA manda vacíos `mensaje` o `validaciones`. Sin `mensaje`, DEBE (MUST) mostrar el código de la respuesta.

#### Scenario: Rechazo sin validaciones

- **WHEN** TFHKA rechaza un documento con `mensaje` y sin `validaciones`
- **THEN** el error muestra solo el mensaje

#### Scenario: Rechazo sin mensaje

- **WHEN** TFHKA rechaza un documento con código 203 y sin `mensaje`
- **THEN** el error dice que no hay mensaje e indica el código 203

### Requirement: Tipo y número de identificación del contacto

El tipo y el número de identificación que viajan a TFHKA (comprador, sujeto retenido y el bloque `Tercero` de facturación a terceros) DEBEN (MUST) salir de `prefix_vat` y de los dígitos de `vat`. Si `vat` empieza con una letra igual a `prefix_vat`, la letra DEBE (MUST) quitarse del número. Si empieza con una letra distinta de `prefix_vat`, la digitalización DEBE (MUST) detenerse con un error que nombre el contacto, la letra y el prefijo, sin adivinar cuál es el correcto. El número DEBE (MUST) quedar solo con dígitos; si no, la digitalización DEBE (MUST) detenerse con un error que nombre el contacto. Estas validaciones de letra y dígitos DEBEN (MUST) aplicarse solo a contactos de Venezuela o sin país: un contacto de otro país viaja con su prefijo y el número sin la letra inicial, sin validarse. Con prefijo P (pasaporte) el número DEBE (MUST) viajar completo, con todas sus letras.

#### Scenario: Letra del RIF igual al prefijo

- **WHEN** el contacto tiene `vat` «J-50123457-0» y `prefix_vat` J
- **THEN** viaja tipo J y número «501234570»

#### Scenario: Letra del RIF distinta del prefijo

- **WHEN** el tercero tiene `vat` «J501234570» y `prefix_vat` V (el valor por defecto)
- **THEN** la digitalización se detiene con un error que nombra el contacto y dice que el RIF empieza con J pero el prefijo es V
- **AND** no se envía nada a TFHKA

#### Scenario: Número con letras

- **WHEN** el contacto tiene `prefix_vat` J y `vat` «5012A4570»
- **THEN** la digitalización se detiene con un error que pide dejar solo dígitos

#### Scenario: Pasaporte

- **WHEN** el contacto tiene `prefix_vat` P y `vat` «AB123456» o «P1234567»
- **THEN** viaja tipo P y el número completo, «AB123456» o «P1234567»

#### Scenario: Contacto extranjero

- **WHEN** el contacto es de España, con `vat` «B12345678» y `prefix_vat` V
- **THEN** no se valida y viaja tipo V y número «12345678»

#### Scenario: Contacto sin país

- **WHEN** el contacto no tiene país, con `vat` «B12345678» y `prefix_vat` V
- **THEN** la digitalización se detiene con el error de la letra distinta del prefijo

### Requirement: Número reservado y número en TFHKA

En modo «digitalizar con pago», un documento DEBE (MUST) enviar su correlativo local, salvo que tenga un número reservado en `tfhka_batch_document_number` (un lote, o la factura hija de terceros): entonces DEBE (MUST) enviar ese número, sin renombrarse ni mover la secuencia de su propio diario. El número aceptado por TFHKA DEBE (MUST) guardarse en `tfhka_document_number`, y la descarga del PDF y el número de la factura afectada de NC/ND y retenciones DEBEN (MUST) usarlo cuando exista. Al quitar `is_digitalized`, `tfhka_document_number` DEBE (MUST) vaciarse. Al actualizar a 20.0.1.0.4, los documentos ya digitalizados DEBEN (MUST) recibir su número reservado o, si no tienen, el del diario.

#### Scenario: Factura normal en modo con pago

- **WHEN** la compañía digitaliza con pago y la factura no tiene número reservado
- **THEN** viaja el correlativo local de la factura, aunque el último de la imprenta sea otro

#### Scenario: Documento con número reservado

- **WHEN** la compañía digitaliza con pago y la factura tiene reservado el 3143
- **THEN** viaja `numeroDocumento` 3143
- **AND** al aceptarse, `tfhka_document_number` queda en 3143 y la factura conserva su nombre

#### Scenario: NC sobre ese documento

- **WHEN** se digitaliza una NC sobre una factura con `tfhka_document_number` 3138
- **THEN** `numeroFacturaAfectada` es 3138

### Requirement: Documento que espera en la cola

Si `_tfhka_get_blocking_document` devuelve un documento, el cron NO DEBE (MUST NOT) enviar el que espera ni sacarlo de `queued`, y DEBE (MUST) seguir con los de detrás de su mismo ámbito (diario). El hook DEBE (MUST) ser una consulta, sin escribir ni publicar. El sistema DEBE (MUST) guardar a quién espera y desde cuándo, mostrar el motivo en la factura y publicar una sola nota en el chatter por documento esperado, sin depender del idioma. Mientras el esperado no esté en cola ni procesándose (borrador, sin pagar, en error), el documento DEBE (MUST) salir en un bloque «En espera» del banner, con las mismas reglas de acceso que los bloqueados. El aviso DEBE (MUST) borrarse al dejar de esperar, y el de un error ya resuelto en su diario NO DEBE (MUST NOT) quedarse mientras espera. Los documentos en espera NO DEBEN (MUST NOT) ocupar el lote de la corrida.

#### Scenario: Documento en espera

- **WHEN** el primer documento en cola de un diario espera a otro
- **THEN** sigue en `queued` y los de detrás de su diario se procesan en esa corrida

#### Scenario: Aviso de la espera

- **WHEN** el cron corre dos veces, en idiomas distintos, con el documento esperando a una factura sin pagar
- **THEN** el chatter tiene una sola nota, la factura muestra el motivo y el banner la lista en «En espera» con enlace al documento esperado

#### Scenario: El esperado ya está en cola

- **WHEN** el documento esperado entra a la cola
- **THEN** el que espera deja de salir en el banner y conserva el motivo en la factura

#### Scenario: Fin de la espera

- **WHEN** el documento esperado se digitaliza
- **THEN** el que esperaba se envía en la siguiente corrida y su aviso desaparece

### Requirement: Salto de numeración antes de encolar en modo con pago

En modo «digitalizar con pago», una factura NO DEBE (MUST NOT) entrar a la cola si falta algún número entre ella y la anterior de su numeración, o si la anterior no ha entrado a la cola. Los números que tomó un documento de otro diario (`tfhka_batch_document_number`, según `_tfhka_get_reserved_documents_since`) NO DEBEN (MUST NOT) contarse como salto, y ese documento DEBE (MUST) haber entrado a la cola como cualquier otro anterior. El error DEBE (MUST) decir el primer número que falta, sin contar los que tomó otro diario. La misma regla del salto aplica entre las facturas de un lote. Como el lote numera corrido desde el último de la imprenta, un lote NO DEBE (MUST NOT) incluir una factura si el número anterior lo reservó un documento de otro diario que no se ha digitalizado; el error DEBE (MUST) nombrar ese documento. Una factura que ya tiene un número reservado fuera de un lote NO DEBE (MUST NOT) entrar en uno, porque el lote se lo cambiaría: se digitaliza de forma individual.

#### Scenario: Número tomado por la hija de terceros

- **WHEN** la padre tiene el 3178, su hija reservó el 3179 en el diario de terceros y ambas entraron a la cola
- **THEN** la factura 3180 entra a la cola sin renumerarse

#### Scenario: La hija no ha entrado a la cola

- **WHEN** la hija con el 3179 no se ha enviado a digitalizar
- **THEN** la 3180 no entra a la cola y el error nombra a la hija

#### Scenario: Salto real

- **WHEN** falta un número que ningún documento reservó
- **THEN** la factura no entra a la cola y el error dice que hay un salto de numeración y qué número seguía

#### Scenario: Lote que saltaría el número de la hija

- **WHEN** la hija tiene reservado el 3179 sin digitalizar y se arma un lote con la 3180, sola o junto con la 3178
- **THEN** el lote se rechaza con un error que nombra a la hija, sin reservar números en The Factory

#### Scenario: Lote después de digitalizada la hija

- **WHEN** la hija ya se digitalizó con el 3179 y se arma un lote que empieza en la 3180
- **THEN** la 3180 recibe el número 3180

#### Scenario: La hija dentro de un lote

- **WHEN** se arma un lote que incluye una hija con el 3179 reservado
- **THEN** el lote se rechaza con un error que nombra a la hija y su número, y ella conserva el 3179
