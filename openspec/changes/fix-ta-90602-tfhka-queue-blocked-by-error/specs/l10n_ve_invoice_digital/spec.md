## MODIFIED Requirements

### Requirement: Cola de digitalización TFHKA con cron unificado

`account.move`, `account.retention` y `stock.picking` DEBEN (MUST) heredar el modelo abstracto `tfhka.digitalization.mixin`, que agrega el campo `tfhka_digitalization_state` (`none / queued / processing / success / error / data_error / not_applicable`) y `tfhka_queued_at`. Confirmar o publicar un documento elegible DEBE (MUST) únicamente encolarlo (`_tfhka_enqueue_digitalization`, un `write` de campo sin llamada HTTP) y NO DEBE (MUST NOT) emitirlo inline en ese mismo request. Un cron unificado (`_tfhka_cron_process_queue_multi`, corriendo cada minuto sobre `account.move`, `account.retention` y `stock.picking`) es el único punto que llama a TFHKA: por cada modelo y ámbito de cola (el diario en `account.move`; el modelo completo en los demás) procesa los documentos en estado `queued` en orden `tfhka_queued_at asc, id asc` (FIFO, más antiguo primero), intercalando un documento de cada ámbito por vuelta en vez de agotar uno antes de pasar al siguiente.

Un documento en `error` o `data_error` que no esté cancelado DEBE (MUST) detener la cola de su ámbito hasta que se resuelva (reintento exitoso), sin afectar a los otros ámbitos: los documentos se envían en orden estricto. Un documento cancelado NO DEBE (MUST NOT) detenerla, porque ya no se va a enviar; uno devuelto a borrador sí, porque conserva su número. Mientras la cola de un ámbito está detenida, cada documento en cola DEBE (MUST) recibir, una sola vez por documento que lo bloquea, un aviso en `tfhka_digitalization_error` y en el chatter con el nombre y el estado de ese documento, y el formulario DEBE (MUST) mostrarlo. El banner de documentos bloqueados DEBE (MUST) seguir la misma regla. Si la digitalización de un documento falla por el error de negocio de límite de tasa de TFHKA, el sistema DEBE (MUST) reintentar una única vez tras esperar `RATE_LIMIT_RETRY_WAIT` segundos antes de marcarlo `error`.

#### Scenario: Confirmar una factura la encola, no la emite

- **WHEN** se publica una factura elegible para digitalización
- **THEN** queda en estado `queued` y la publicación se completa sin haber llamado a la API de TFHKA

#### Scenario: Un modelo con error no bloquea a los demás

- **WHEN** `account.move` tiene un documento en `error` y `account.retention` tiene documentos `queued` sin errores propios
- **THEN** el cron sigue digitalizando la cola de `account.retention` en esa misma corrida, mientras la de ese diario de `account.move` permanece detenida

#### Scenario: Documento cancelado en error

- **WHEN** un documento del diario quedó en `error` y luego se canceló, y otro del mismo diario está en cola
- **THEN** el cron emite el documento en cola en esa corrida
- **AND** el banner de documentos bloqueados no lista el cancelado

#### Scenario: Documento activo en error de datos

- **WHEN** la factura A está en `data_error` y la factura B, del mismo diario, está en cola
- **THEN** B sigue en cola sin enviarse y muestra, una sola vez, que espera a A y que A está en error de datos
- **AND** al corregir A y reintentarla, A sale y B sale después

#### Scenario: Documento devuelto a borrador en error

- **WHEN** un documento en `data_error` se devuelve a borrador para corregirlo
- **THEN** sigue deteniendo la cola de su diario

#### Scenario: Reintento por límite de tasa

- **WHEN** TFHKA responde con su error de negocio de límite de tasa al digitalizar un documento
- **THEN** el sistema espera y reintenta una vez esa misma llamada antes de decidir éxito o error
