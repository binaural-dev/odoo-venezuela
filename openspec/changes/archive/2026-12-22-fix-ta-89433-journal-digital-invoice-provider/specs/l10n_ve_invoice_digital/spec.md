## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: Estado `not_applicable` para facturas fuera de alcance de digitalización

Al encolar tras publicar (`_tfhka_enqueue_eligible_for_digitalization`), una factura de cliente (`out_invoice`/`out_refund`) en una compañía con `invoice_digital_tfhka` activo cuyo diario NO sea de TFHKA (sin `digital_invoice`, o digital pero de otra imprenta) DEBE (MUST) marcarse `not_applicable` en vez de quedar en `none` indefinidamente (indistinguible de "todavía no publicada"). Una factura ya digitalizada NUNCA DEBE (MUST NOT) marcarse `not_applicable`, y este marcado NO DEBE (MUST NOT) depender de si la compañía usa el modo "digitalización con pago" (`digitalization_with_payment_tfhka`) -- ese modo solo cambia cómo se encola una factura elegible, no si un diario que no es de TFHKA sigue siendo un caso sin salida.

#### Scenario: Factura en diario no digital

- **WHEN** se publica una factura de cliente en una compañía con TFHKA activo, cuyo diario no tiene facturación digital habilitada
- **THEN** la factura queda en `tfhka_digitalization_state = 'not_applicable'`, no en `'none'` ni en la cola
