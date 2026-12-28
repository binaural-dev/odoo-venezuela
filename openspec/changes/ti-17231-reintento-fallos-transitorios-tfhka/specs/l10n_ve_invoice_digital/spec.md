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
- si el log muestra que otro documento emitió ese número, o `/UltimoDocumento` es menor, se envía;
- si no se puede saber, queda en `error` para resolverlo a mano.

El número solo se descarta con un `codigo` 203 o 205. Aplica a facturas, notas, retenciones y guías de despacho. Al actualizar, los documentos con un envío sin respuesta en el log quedan marcados.

#### Scenario: TFHKA emitió y la respuesta se perdió

- **WHEN** `/Emision` responde 502 o agota el tiempo y `/EstadoDocumento` devuelve el `transaccionId` del documento
- **THEN** el documento queda `success` con ese número de control y no se envía otra vez

#### Scenario: Rechazo por número duplicado

- **WHEN** `/Emision` responde `codigo` 201 y el documento en TFHKA es el propio
- **THEN** se registra como emitido

### Requirement: Resolución manual de un envío sin confirmar

Un documento en `error` o `data_error` con un envío sin confirmar DEBE (MUST) poder resolverse con «Emitido por TFHKA» (pide el número de control y lo registra sin enviarlo) o «No emitido por TFHKA» (lo devuelve a la cola). Solo DEBE (MUST) poder hacerlo un administrador de contabilidad, y queda anotado en el chatter. Hasta entonces el documento NO DEBE (MUST NOT) poder pasarse a borrador ni cancelarse.

#### Scenario: Sin permiso

- **WHEN** un usuario de facturación que no administra contabilidad intenta resolverlo
- **THEN** se lanza un error de acceso y el documento no cambia

#### Scenario: El reenvío falla por un dato del documento

- **WHEN** un documento sin confirmar pasa a `data_error` al reenviarse
- **THEN** los dos botones siguen disponibles, y tras «No emitido por TFHKA» se puede pasar a borrador para corregirlo

### Requirement: Un documento sin confirmar en Odoo no se envía ni detiene la cola

Un documento cancelado en `error` o `data_error` NO DEBE (MUST NOT) detener su ámbito ni listarse en la alerta. Reintentar un documento en borrador o cancelado NO DEBE (MUST NOT) encolarlo.

#### Scenario: Factura rechazada y cancelada

- **WHEN** se cancela una factura en `data_error` y se pulsa «Reintentar»
- **THEN** la factura no se envía y el resto de la cola avanza

#### Scenario: Factura rechazada y devuelta a borrador

- **WHEN** se pasa a borrador una factura en `data_error` y se vuelve a confirmar
- **THEN** solo entra a la cola al confirmarla

### Requirement: Registro con diarios que comparten numeración

Al registrar el número que asignó TFHKA, si otro documento del mismo diario en cola tiene ese número como nombre, el sistema DEBE (MUST) intercambiar los nombres y anotarlo en el chatter de ese documento. Un documento confirmado que no está en la cola NO DEBE (MUST NOT) cambiar de número: el emitido queda registrado con su número de control y el chatter indica que no se pudo renombrar. La secuencia no vuelve sobre números ya usados.

#### Scenario: El número asignado lo tiene una factura en espera

- **WHEN** dos diarios comparten secuencia y TFHKA asigna a una factura el número que tiene como nombre otra del mismo diario todavía en cola
- **THEN** ambas intercambian el nombre y las dos terminan digitalizadas sin números repetidos

#### Scenario: El número asignado lo tiene una factura anterior a la imprenta digital

- **WHEN** TFHKA asigna el número de una factura confirmada que nunca entró a la cola
- **THEN** la factura anterior conserva su número y la emitida queda `success` con el aviso en el chatter

#### Scenario: Una factura se recupera tarde

- **WHEN** se registra una factura cuyo número es menor que otros ya usados
- **THEN** la siguiente factura toma un número posterior al más alto y se puede publicar

## MODIFIED Requirements

### Requirement: Recuperación de digitalizaciones interrumpidas

Al inicio de cada corrida del cron, por cada modelo, el sistema DEBE (MUST) buscar documentos en `processing` (solo puede haberlos si una corrida anterior fue interrumpida a mitad de una llamada, p. ej. por `limit_time_cron`) y resolverlos antes de tocar la cola de `queued`, en orden `date_state asc` (el más antiguo primero). Para cada uno DEBE (MUST) buscar en `tfhka.api.log` una llamada exitosa a `/Emision` posterior al inicio de ese intento: si existe, DEBE (MUST) reconstruir el resultado exitoso a partir de esa respuesta ya registrada (sin reenviar el documento, evitando un duplicado) y marcarlo `success`; si no existe y ya pasó el período de gracia de un minuto, DEBE (MUST) marcarlo `error` indicando que no hay confirmación de que TFHKA lo haya recibido; si aún no pasó ese período, DEBE (MUST) dejarlo intacto en `processing` y detener por completo el procesamiento de ese modelo en esta corrida (ni siquiera evalúa la cola de `queued`), porque el intento puede seguir genuinamente en curso.

#### Scenario: Interrupción con respuesta ya recibida por TFHKA

- **WHEN** el cron muere mientras un documento está en `processing`, pero TFHKA sí procesó la emisión antes del corte (hay un log exitoso posterior al inicio del intento)
- **THEN** la siguiente corrida marca el documento `success` a partir del log, sin reenviarlo

#### Scenario: Interrupción sin respuesta tras el período de gracia

- **WHEN** un documento lleva más de un minuto en `processing` y no hay ningún log exitoso posterior al inicio del intento
- **THEN** se marca `error` y, al reintentarlo, se consulta a TFHKA antes de volver a enviarlo
