## MODIFIED Requirements

### Requirement: Configuración TFHKA por compañía y generación de token

Cada compañía DEBE (MUST) poder configurar sus credenciales TFHKA (`username_tfhka`, `password_tfhka`, `url_tfhka`), el interruptor general `invoice_digital_tfhka` y la validación de secuencia `sequence_validation_tfhka` (por defecto `True`) desde ajustes (campos related con `readonly=False` en `res.config.settings`). El método `generate_token_tfhka` DEBE (MUST) validar que usuario, clave y URL estén configurados, autenticarse contra el endpoint `/Autenticacion` y almacenar el token recibido en `token_auth_tfhka`. Si la respuesta no es un JSON válido (por ejemplo, la página web del portal), DEBE (MUST) pedir que se revise la URL, registrar la llamada en `tfhka.api.log` y conservar el token que había; la cola lo trata como un error de conexión y lo reintenta.

(Antes: una respuesta que no era JSON mostraba un error técnico de Python.)

#### Scenario: Credenciales incompletas

- **WHEN** se solicita generar el token sin usuario, clave o URL configurados
- **THEN** se lanza un error indicando el dato faltante y no se llama a la API

#### Scenario: Autenticación exitosa

- **WHEN** la API responde con código 200 y un campo `token`
- **THEN** el token se guarda en `token_auth_tfhka` de la compañía

#### Scenario: URL del portal en vez de la API

- **WHEN** se genera el token con una URL que responde una página web
- **THEN** el mensaje pide revisar la URL de la API, la llamada queda en el registro y el token anterior no cambia

### Requirement: Mensaje del rechazo por número duplicado

Cuando `/Emision` rechaza un documento con el código de negocio 201 («Documento duplicado»), el error DEBE (MUST) indicar el número enviado, su serie si la tiene, y el diario de la factura; DEBE (MUST) advertir que reintentar envía el mismo número y decir qué revisar antes: si la factura ya se emitió en The Factory y, si no, ajustar la secuencia del diario para que el próximo número esté libre; y DEBE (MUST) conservar la respuesta original de TFHKA. DEBE (MUST) decir además el último número que tiene The Factory y el que espera, consultándolo solo después del rechazo; si la consulta falla o no hay número, el error sale sin ese dato. El error DEBE (MUST) seguir llevando el código 201, de modo que la factura quede en `error` como antes. Los rechazos con otros códigos NO DEBEN (MUST NOT) cambiar su mensaje.

(Antes: no decía qué número esperaba The Factory.)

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

### Requirement: Salto de numeración antes de encolar en modo con pago

En modo «digitalizar con pago», una factura NO DEBE (MUST NOT) entrar a la cola si falta algún número entre ella y la anterior de su numeración, o si la anterior no ha entrado a la cola. Los números que tomó un documento de otro diario (`tfhka_batch_document_number`, según `_tfhka_get_reserved_documents_since`) NO DEBEN (MUST NOT) contarse como salto, y ese documento DEBE (MUST) haber entrado a la cola como cualquier otro anterior. El error DEBE (MUST) decir el primer número que falta, sin contar los que tomó otro diario. La misma regla del salto aplica entre las facturas de un lote. Como el lote numera corrido desde el último de la imprenta, un lote NO DEBE (MUST NOT) incluir una factura si el número anterior lo reservó un documento de otro diario que no se ha digitalizado; el error DEBE (MUST) nombrar ese documento. Una factura que ya tiene un número reservado fuera de un lote NO DEBE (MUST NOT) entrar en uno, porque el lote se lo cambiaría: se digitaliza de forma individual.

(Antes: el error no decía qué número faltaba.)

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

## ADDED Requirements

### Requirement: Avisos de configuración en los diarios de TFHKA

Con TFHKA activa en la compañía, los avisos de configuración de `l10n_ve_invoice` DEBEN (MUST) aparecer en los diarios de TFHKA: en los de venta, por alícuotas y secuencia de notas de crédito; en los de banco o caja marcados como digitales, por los métodos de pago entrantes sin cuenta. NO DEBEN (MUST NOT) aparecer en los diarios de otra imprenta por causa de TFHKA.

#### Scenario: Diario de otra imprenta

- **WHEN** falta la alícuota general y la compañía tiene un diario de TFHKA y otro de otra imprenta que no está activa
- **THEN** solo el de TFHKA muestra el aviso

#### Scenario: Caja digital con un método sin cuenta

- **WHEN** un diario de caja de TFHKA tiene un método de pago entrante sin cuenta
- **THEN** el diario lo avisa; si el diario deja de ser digital, no

### Requirement: Rechazos de TFHKA sin detalle

El error de un rechazo de negocio NO DEBE (MUST NOT) mostrar «None» cuando TFHKA manda vacíos `mensaje` o `validaciones`. Sin `mensaje`, DEBE (MUST) mostrar el código de la respuesta.

#### Scenario: Rechazo sin validaciones

- **WHEN** TFHKA rechaza un documento con `mensaje` y sin `validaciones`
- **THEN** el error muestra solo el mensaje

#### Scenario: Rechazo sin mensaje

- **WHEN** TFHKA rechaza un documento con código 203 y sin `mensaje`
- **THEN** el error dice que no hay mensaje e indica el código 203

### Requirement: Estado de TFHKA en la lista de facturas

En la lista de facturas, la columna del estado de digitalización de TFHKA DEBE (MUST) quedar vacía en las facturas de diarios que no son de TFHKA. La búsqueda DEBE (MUST) ofrecer el filtro «TFHKA: Digitalizado».

#### Scenario: Factura de otro diario

- **WHEN** la lista muestra una factura de TFHKA y otra de un diario que no es digital o es de otra imprenta
- **THEN** solo la primera muestra su estado

#### Scenario: Filtrar las digitalizadas

- **WHEN** se aplica el filtro «TFHKA: Digitalizado»
- **THEN** la lista muestra solo las facturas digitalizadas en TFHKA
