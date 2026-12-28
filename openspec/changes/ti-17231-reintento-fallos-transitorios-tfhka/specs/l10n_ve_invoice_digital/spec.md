## ADDED Requirements

### Requirement: Reintento de fallos transitorios de The Factory HKA

Un timeout, un fallo de red o un HTTP 500 o superior, 408 o 429 sin `codigo` de negocio, en la autenticación o en cualquier endpoint, DEBE (MUST) tratarse como fallo de conexión: el documento vuelve a `queued` y se reintenta hasta `MAX_CONNECTION_RETRIES`. Igual con `codigo` 99 o 500. Cualquier otro `codigo` es un rechazo y NO DEBE (MUST NOT) reintentarse solo. Agotados los intentos, el documento queda en `error` y lo reintenta una persona.

#### Scenario: 502 del gateway

- **WHEN** `/Emision` responde HTTP 502 sin `codigo`
- **THEN** el documento queda `queued` y el siguiente tick lo procesa de nuevo

#### Scenario: Demasiadas peticiones al iniciar sesión

- **WHEN** el token venció y `/Autenticacion` responde HTTP 429
- **THEN** el documento queda `queued` y se reintenta

#### Scenario: Credenciales rechazadas

- **WHEN** `/Autenticacion` responde con un `codigo` de credenciales inválidas
- **THEN** el documento queda en `error` sin reintentarse

### Requirement: Un documento nunca se emite dos veces

Antes de llamar a `/Emision` el sistema DEBE (MUST) guardar de forma durable el número enviado y un `transaccionId` propio del documento. Mientras ese envío no tenga respuesta definitiva, el siguiente intento DEBE (MUST) consultar `/EstadoDocumento` antes de enviar:

- si el documento es el propio (mismo `transaccionId`), se registra con su número de control sin reenviar;
- si el log muestra que otro documento emitió ese número después de este envío, o `/UltimoDocumento` es menor, se envía; si `/UltimoDocumento` no devuelve un número, se repite el mismo número;
- si no se puede saber, queda en `error` para resolverlo a mano.

El número solo se descarta con un `codigo` 203 o 205. Aplica a facturas, notas, retenciones y guías de despacho. Al actualizar, los documentos con un envío sin respuesta en el log quedan marcados.

#### Scenario: TFHKA emitió y la respuesta se perdió

- **WHEN** `/Emision` responde 502 o agota el tiempo y `/EstadoDocumento` devuelve el `transaccionId` del documento
- **THEN** el documento queda `success` con ese número de control y no se envía otra vez

#### Scenario: El log tiene ese número de un documento anterior

- **WHEN** otro documento emitió ese número antes de este envío (p. ej. en el ambiente de pruebas de TFHKA) y no se puede confirmar de quién es
- **THEN** el documento queda en `error` para resolverlo a mano y no se envía con otro número

#### Scenario: Rechazo por número duplicado

- **WHEN** `/Emision` responde `codigo` 201 y el documento en TFHKA es el propio
- **THEN** se registra como emitido

### Requirement: Resolución manual de un envío sin confirmar

Un documento en `error` o `data_error` con un envío sin confirmar DEBE (MUST) poder resolverse con «Emitido por TFHKA» (pide el número de control y lo registra sin enviarlo) o «No emitido por TFHKA» (olvida ese envío y deja el documento en su estado, para reintentarlo, corregirlo o cancelarlo). «Emitido» exige un número de control y un documento confirmado en Odoo. «No emitido» DEBE (MUST) consultar antes `/EstadoDocumento` y rechazarse si TFHKA tiene el documento con el mismo `transaccionId` o si rechaza la consulta con un `codigo` distinto del de documento inexistente (203), porque no aclara si lo emitió; si tiene ese número sin poder saber de quién es, DEBE (MUST) mostrar su número de control. Solo DEBE (MUST) poder hacerlo un administrador de contabilidad, y queda anotado en el chatter. Hasta entonces el documento NO DEBE (MUST NOT) poder pasarse a borrador ni cancelarse.

#### Scenario: Sin permiso

- **WHEN** un usuario de facturación que no administra contabilidad intenta resolverlo
- **THEN** se lanza un error de acceso y el documento no cambia

#### Scenario: TFHKA sí lo tiene

- **WHEN** se pulsa «No emitido por TFHKA» y `/EstadoDocumento` devuelve el `transaccionId` del documento
- **THEN** se muestra su número de control y el documento no se envía

#### Scenario: TFHKA no aclara si lo emitió

- **WHEN** se pulsa «No emitido por TFHKA» y `/EstadoDocumento` rechaza la consulta, por ejemplo por repetirla antes de tiempo
- **THEN** se muestra la respuesta de TFHKA y el documento sigue sin confirmar

#### Scenario: TFHKA rechaza siempre el número

- **WHEN** el número es fijo (modo con pago), TFHKA ya lo tiene de otro documento y se pulsa «No emitido por TFHKA»
- **THEN** el documento no se reenvía solo y Odoo ya no impide corregirlo, reintentarlo ni pasarlo a borrador

#### Scenario: El reenvío falla por un dato del documento

- **WHEN** un documento sin confirmar pasa a `data_error` al reenviarse
- **THEN** los dos botones siguen disponibles, y tras «No emitido por TFHKA» Odoo ya no impide corregirlo, reintentarlo ni pasarlo a borrador

### Requirement: Un documento sin confirmar en Odoo no se envía ni detiene la cola

Un documento cancelado en `error` o `data_error` NO DEBE (MUST NOT) detener su ámbito ni listarse en la alerta. Reintentar un documento en borrador o cancelado NO DEBE (MUST NOT) encolarlo, y el cron NO DEBE (MUST NOT) tomar un documento en cola que esté en borrador o cancelado. Una retención o guía en cola que se cancela DEBE (MUST) salir de la cola, y un documento cancelado NO DEBE (MUST NOT) volver a encolarse por ninguna acción. Una retención en cola que vuelve a borrador conserva su lugar, para enviarse al emitirla de nuevo. Mientras se está enviando no se puede cancelar ni pasar a borrador.

#### Scenario: Factura rechazada y cancelada

- **WHEN** se cancela una factura en `data_error` y se pulsa «Reintentar»
- **THEN** la factura no se envía y el resto de la cola avanza

#### Scenario: Retención en cola cancelada

- **WHEN** una retención espera un reintento, sin envío pendiente de confirmar, y se cancela
- **THEN** queda en `none` y no se emite

#### Scenario: Revisión de secuencia de una retención cancelada

- **WHEN** se confirma la revisión de secuencia de una retención cancelada
- **THEN** no entra en la cola

#### Scenario: Retención en cola recalculada

- **WHEN** se recalculan las retenciones de una factura cuya retención espera un reintento
- **THEN** no se envía mientras está en borrador y se envía al emitirse de nuevo

#### Scenario: Factura rechazada y devuelta a borrador

- **WHEN** se pasa a borrador una factura en `data_error` y se vuelve a confirmar
- **THEN** solo entra a la cola al confirmarla

### Requirement: Número asignado por The Factory HKA

Odoo envía un `transaccionId`, y con él TFHKA puede asignar un número distinto del enviado. Si la respuesta de `/Emision` trae otro `numeroDocumento`, el sistema DEBE (MUST) registrar ese número y no el enviado, y anotar los dos en el chatter. Aplica a facturas y notas (`tfhka_document_number`), retenciones (`document_number_tfhka`) y guías (`guide_number`), también al recuperar un envío desde `tfhka.api.log`. Si la respuesta no trae número, vale el enviado.

#### Scenario: TFHKA asigna otro número en modo con pago

- **WHEN** Odoo envía el número de la factura y TFHKA la emite con otro
- **THEN** la factura conserva su nombre, `tfhka_document_number` guarda el emitido y el chatter informa los dos

#### Scenario: TFHKA asigna otro número a una retención o guía

- **WHEN** TFHKA emite una retención o una guía con un número distinto del enviado
- **THEN** el documento guarda el número emitido y el chatter informa los dos

#### Scenario: El mismo número con ceros a la izquierda

- **WHEN** TFHKA devuelve el número enviado con ceros a la izquierda
- **THEN** no se trata como otro número

### Requirement: Registro con diarios que comparten numeración

Al registrar el número que asignó TFHKA, si otro documento del mismo diario en cola tiene ese número como nombre, el sistema DEBE (MUST) intercambiar los nombres y anotarlo en el chatter de ese documento. Un documento confirmado que no está en la cola NO DEBE (MUST NOT) cambiar de número: si el índice único de la base no admite repetirlo, la emitida conserva el suyo y el chatter indica que no se pudo renombrar. El número que aceptó TFHKA se guarda siempre en `tfhka_document_number`, y es el que usan la descarga del PDF, el correo al cliente y el número de la factura afectada en notas y retenciones. La secuencia no vuelve sobre números ya usados.

#### Scenario: El número asignado lo tiene una factura en espera

- **WHEN** dos diarios comparten secuencia y TFHKA asigna a una factura el número que tiene como nombre otra del mismo diario todavía en cola
- **THEN** ambas intercambian el nombre y las dos terminan digitalizadas sin números repetidos

#### Scenario: El número asignado lo tiene una factura anterior a la imprenta digital

- **WHEN** TFHKA asigna el número de una factura confirmada que nunca entró a la cola
- **THEN** la factura anterior conserva su número, la emitida queda `success` con el aviso en el chatter y sus notas de crédito informan el número de TFHKA

#### Scenario: Una factura se recupera tarde

- **WHEN** se registra una factura cuyo número es menor que otros ya usados
- **THEN** la siguiente factura toma un número posterior al más alto y se puede publicar

## MODIFIED Requirements

### Requirement: Renovación automática del token expirado

Cuando una llamada a la API TFHKA (método `call_tfhka_api`, duplicado en factura, retención y guía) recibe HTTP 401, el sistema DEBE (MUST) regenerar el token con `generate_token_tfhka` y reintentar la misma llamada una sola vez; cualquier otro error HTTP o de conexión DEBE (MUST) abortar la operación con un `UserError`; si es un fallo transitorio, con un `TfhkaConnectionError`, que la cola reintenta (ver "Reintento de fallos transitorios de The Factory HKA"). En las respuestas HTTP 200 el éxito se determina por `codigo == "200"` **como cadena** (a diferencia de `generate_token_tfhka`, que compara `codigo` con el entero `200`), y el par `codigo == "203"` con `validaciones` se interpreta como "sin documentos previos" devolviendo 0 únicamente para el endpoint `ultimo_documento`; cualquier otro `codigo` DEBE (MUST) abortar con el mensaje y las validaciones de la API. Antes de cualquier llamada, la URL y el token de la compañía deben estar configurados (`get_base_url` / `get_token`).

#### Scenario: Token expirado

- **WHEN** la API responde 401 durante una emisión
- **THEN** se genera un token nuevo y se reintenta la petición con el token renovado

#### Scenario: Error de conexión

- **WHEN** la petición a la API falla por un error de red
- **THEN** se lanza un `TfhkaConnectionError` con el detalle, el documento no se marca como digitalizado y la cola lo reintenta

### Requirement: Cola de digitalización TFHKA con cron unificado

`account.move`, `account.retention` y `stock.picking` DEBEN (MUST) heredar el modelo abstracto `tfhka.digitalization.mixin`, que agrega el campo `tfhka_digitalization_state` (`none / queued / processing / success / error / data_error / not_applicable`) y `tfhka_queued_at`. Confirmar o publicar un documento elegible DEBE (MUST) únicamente encolarlo (`_tfhka_enqueue_digitalization`, un `write` de campo sin llamada HTTP) y NO DEBE (MUST NOT) emitirlo inline en ese mismo request. Un cron unificado (`_tfhka_cron_process_queue_multi`, corriendo cada minuto sobre `account.move`, `account.retention` y `stock.picking`) es el único punto que llama a TFHKA: por cada modelo procesa los documentos en estado `queued` que no estén en borrador ni cancelados, en orden `tfhka_queued_at asc, id asc` (FIFO, más antiguo primero), intercalando un documento de cada modelo por vuelta en vez de agotar la cola de un modelo antes de pasar al siguiente. Para un modelo dado, NUNCA DEBE (MUST NOT) haber más de un documento en `processing` ni más de uno en `error`/`data_error` a la vez: si el modelo ya tiene un documento no cancelado en `error` o `data_error`, el cron NO DEBE (MUST NOT) procesar el resto de su cola hasta que ese documento se resuelva (reintento exitoso), sin afectar la cola de los otros modelos. Si la digitalización de un documento falla por el error de negocio de límite de tasa de TFHKA, el sistema DEBE (MUST) reintentar una única vez tras esperar `RATE_LIMIT_RETRY_WAIT` segundos antes de marcarlo `error`.

#### Scenario: Confirmar una factura la encola, no la emite

- **WHEN** se publica una factura elegible para digitalización
- **THEN** queda en estado `queued` y la publicación se completa sin haber llamado a la API de TFHKA

#### Scenario: Un modelo con error no bloquea a los demás

- **WHEN** `account.move` tiene un documento en `error` y `account.retention` tiene documentos `queued` sin errores propios
- **THEN** el cron sigue digitalizando la cola de `account.retention` en esa misma corrida, mientras la de `account.move` permanece detenida

#### Scenario: Reintento por límite de tasa

- **WHEN** TFHKA responde con su error de negocio de límite de tasa al digitalizar un documento
- **THEN** el sistema espera y reintenta una vez esa misma llamada antes de decidir éxito o error

### Requirement: Alerta de documentos bloqueados para usuarios internos

El sistema DEBE (MUST) exponer, para usuarios internos únicamente y respetando los derechos de acceso y las reglas de registro normales (sin `sudo()`), la lista de documentos de `account.move`/`account.retention`/`stock.picking` cuyo `tfhka_digitalization_state` esté en `error` o `data_error` y que no estén cancelados, acotada a las compañías de la sesión actual, para el banner mostrado en toda página (`views/tfhka_digitalization_alert.xml`). Para un usuario no interno (portal/público) el método DEBE (MUST) devolver una lista vacía sin ejecutar ninguna búsqueda.

#### Scenario: Usuario interno con documentos bloqueados

- **WHEN** un usuario interno con acceso a la compañía de una factura en `error` visita cualquier página
- **THEN** el banner lista esa factura, enlazando a su registro

#### Scenario: Usuario portal

- **WHEN** un usuario portal/público carga una página
- **THEN** no se ejecuta ninguna búsqueda de documentos bloqueados y el banner no muestra nada

### Requirement: Recuperación de digitalizaciones interrumpidas

Al inicio de cada corrida del cron, por cada modelo, el sistema DEBE (MUST) buscar documentos en `processing` (solo puede haberlos si una corrida anterior fue interrumpida a mitad de una llamada, p. ej. por `limit_time_cron`) y resolverlos antes de tocar la cola de `queued`, en orden `date_state asc` (el más antiguo primero). Para cada uno DEBE (MUST) buscar en `tfhka.api.log` una llamada exitosa a `/Emision` posterior al inicio de ese intento: si existe, DEBE (MUST) reconstruir el resultado exitoso a partir de esa respuesta ya registrada (sin reenviar el documento, evitando un duplicado) y marcarlo `success`; si no existe y ya pasó el período de gracia de un minuto, DEBE (MUST) marcarlo `error` indicando que no hay confirmación de que TFHKA lo haya recibido; si aún no pasó ese período, DEBE (MUST) dejarlo intacto en `processing` y detener por completo el procesamiento de ese modelo en esta corrida (ni siquiera evalúa la cola de `queued`), porque el intento puede seguir genuinamente en curso.

#### Scenario: Interrupción con respuesta ya recibida por TFHKA

- **WHEN** el cron muere mientras un documento está en `processing`, pero TFHKA sí procesó la emisión antes del corte (hay un log exitoso posterior al inicio del intento)
- **THEN** la siguiente corrida marca el documento `success` a partir del log, sin reenviarlo

#### Scenario: Interrupción sin respuesta tras el período de gracia

- **WHEN** un documento lleva más de un minuto en `processing` y no hay ningún log exitoso posterior al inicio del intento
- **THEN** se marca `error` y, al reintentarlo, se consulta a TFHKA antes de volver a enviarlo
