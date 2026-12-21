## ADDED Requirements

### Requirement: El diario declara su imprenta digital

`account.journal` DEBE (MUST) tener el campo `digital_invoice_provider` (Selection extensible por cada módulo de imprenta); si hay exactamente una opción disponible DEBE (MUST) ser el valor por defecto. Un diario de venta, compra, caja o banco con `digital_invoice` activo DEBE (MUST) tener imprenta; en caso contrario el sistema DEBE (MUST) impedir guardarlo.

#### Scenario: Diario digital sin imprenta

- **WHEN** se guarda un diario de venta con facturación digital y sin imprenta
- **THEN** el sistema lo impide con un error que pide elegirla

#### Scenario: Una sola imprenta instalada

- **WHEN** solo TFHKA está instalada y se crea un diario
- **THEN** su imprenta es `tfhka`

### Requirement: TFHKA solo procesa los diarios de TFHKA

TFHKA DEBE (MUST) tratar como suyo únicamente un diario con `digital_invoice` y `digital_invoice_provider == 'tfhka'` (`_is_tfhka_journal()`), y solo si la compañía de la factura (no la activa del usuario) tiene TFHKA activo. Una factura de un diario de otra imprenta NO DEBE (MUST NOT) entrar a la cola, DEBE (MUST) quedar «No aplica», no se valida su fecha contra las digitalizadas, sus botones TFHKA quedan ocultos y la generación manual y los lotes DEBEN (MUST) rechazarla. La facturación mixta estricta sigue bloqueando solo los diarios sin facturación digital.

#### Scenario: Factura de un diario de otra imprenta

- **WHEN** se postea una factura de un diario digital de otra imprenta en una compañía con TFHKA activo
- **THEN** su estado TFHKA es «No aplica» y no se encola

#### Scenario: Compañía activa distinta de la de la factura

- **WHEN** la compañía activa del usuario no tiene TFHKA pero la factura es de una compañía que sí lo tiene (o al revés)
- **THEN** la decisión de encolar usa la compañía de la factura

### Requirement: Migración de los diarios existentes

La migración DEBE (MUST) asignar `tfhka` a los diarios con `digital_invoice` y sin imprenta de compañías con TFHKA activo, omitiendo los que tengan `unidigital_serie_id` cuando esa columna exista.

#### Scenario: Diario de Unidigital

- **WHEN** existe la columna `unidigital_serie_id` y el diario la tiene asignada
- **THEN** la migración no le asigna imprenta
