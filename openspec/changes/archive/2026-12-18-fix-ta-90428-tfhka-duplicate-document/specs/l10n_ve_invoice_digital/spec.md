## ADDED Requirements

### Requirement: Mensaje del rechazo por número duplicado

Cuando `/Emision` rechaza un documento con el código de negocio 201 («Documento duplicado»), el error DEBE (MUST) indicar el número enviado, su serie si la tiene, y el diario de la factura; DEBE (MUST) advertir que reintentar envía el mismo número y decir qué revisar antes: si la factura ya se emitió en The Factory y, si no, ajustar la secuencia del diario para que el próximo número esté libre; y DEBE (MUST) conservar la respuesta original de TFHKA. El error DEBE (MUST) seguir llevando el código 201, de modo que la factura quede en `error` como antes. Los rechazos con otros códigos NO DEBEN (MUST NOT) cambiar su mensaje.

#### Scenario: Número ya registrado en The Factory

- **WHEN** se digitaliza una factura del diario FDT con número 1 y TFHKA responde 201 «Documento duplicado»
- **THEN** el error dice que The Factory rechazó el número 1 del diario FDT por duplicado, qué revisar antes de reintentar, e incluye la respuesta de TFHKA
- **AND** la factura queda en `error` y no se marca como digitalizada

#### Scenario: Documento con serie

- **WHEN** el documento rechazado por duplicado lleva serie B
- **THEN** el error indica el número con su serie («número 7 (serie B)»)

#### Scenario: Otro rechazo de TFHKA

- **WHEN** TFHKA rechaza el documento con otro código (por ejemplo 203)
- **THEN** el error sube sin cambios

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

En modo «digitalizar con pago», una factura NO DEBE (MUST NOT) entrar a la cola si falta algún número entre ella y la anterior de su numeración, o si la anterior no ha entrado a la cola. Los números que tomó un documento de otro diario (`tfhka_batch_document_number`, según `_tfhka_get_reserved_documents_since`) NO DEBEN (MUST NOT) contarse como salto, y ese documento DEBE (MUST) haber entrado a la cola como cualquier otro anterior. La misma regla del salto aplica entre las facturas de un lote. Como el lote numera corrido desde el último de la imprenta, un lote NO DEBE (MUST NOT) incluir una factura si el número anterior lo reservó un documento de otro diario que no se ha digitalizado; el error DEBE (MUST) nombrar ese documento. Una factura que ya tiene un número reservado fuera de un lote NO DEBE (MUST NOT) entrar en uno, porque el lote se lo cambiaría: se digitaliza de forma individual.

#### Scenario: Número tomado por la hija de terceros

- **WHEN** la padre tiene el 3178, su hija reservó el 3179 en el diario de terceros y ambas entraron a la cola
- **THEN** la factura 3180 entra a la cola sin renumerarse

#### Scenario: La hija no ha entrado a la cola

- **WHEN** la hija con el 3179 no se ha enviado a digitalizar
- **THEN** la 3180 no entra a la cola y el error nombra a la hija

#### Scenario: Salto real

- **WHEN** falta un número que ningún documento reservó
- **THEN** la factura no entra a la cola y el error dice que hay un salto de numeración

#### Scenario: Lote que saltaría el número de la hija

- **WHEN** la hija tiene reservado el 3179 sin digitalizar y se arma un lote con la 3180, sola o junto con la 3178
- **THEN** el lote se rechaza con un error que nombra a la hija, sin reservar números en The Factory

#### Scenario: Lote después de digitalizada la hija

- **WHEN** la hija ya se digitalizó con el 3179 y se arma un lote que empieza en la 3180
- **THEN** la 3180 recibe el número 3180

#### Scenario: La hija dentro de un lote

- **WHEN** se arma un lote que incluye una hija con el 3179 reservado
- **THEN** el lote se rechaza con un error que nombra a la hija y su número, y ella conserva el 3179
