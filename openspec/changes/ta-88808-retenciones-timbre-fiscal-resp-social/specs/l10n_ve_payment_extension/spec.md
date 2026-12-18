## ADDED Requirements

### Requirement: Configuración de las retenciones de entes públicos

La compañía DEBE (MUST) tener diarios de retención de Timbre Fiscal 1x1000 y de Responsabilidad Social para clientes y para proveedores (`stamp_customer_retention_journal_id`, `stamp_supplier_retention_journal_id`, `social_resp_customer_retention_journal_id`, `social_resp_supplier_retention_journal_id`), editables en Ajustes como los de IVA, ISLR y municipal. Estos diarios DEBEN (MUST) ser de tipo banco y estar marcados como diario de retención de entes públicos (`is_public_entity_retention`, visible solo en diarios de tipo banco): los campos de diario de clientes de ambos tipos solo ofrecen esos diarios, y solo en ellos la cuenta del diario puede ser de gasto, porque lo retenido es un costo para la compañía. La cuenta que recibe el gasto es la del método de pago entrante del diario, que toma la cuenta del diario. Emitir una retención con un diario sin métodos de pago del sentido del pago (por ejemplo, uno de tipo varios) DEBE (MUST) lanzar un `UserError` que indique que el diario debe ser de tipo banco. La compañía DEBE (MUST) tener además los valores por defecto `stamp_default_rate` (tasa por mil, 1,00 por defecto), `stamp_default_base` (base del timbre: `base_minus_advance` por defecto, `advance`, `base` o `total`) y `social_resp_default_rate` (3,00 % por defecto). La tasa del timbre DEBE (MUST) ser mayor que 0 y como máximo 1 por mil, y el porcentaje de Responsabilidad Social DEBE (MUST) estar entre 1 % y 5 %. Emitir o crear desde la factura una retención de estos tipos sin el diario del lado correspondiente DEBE (MUST) lanzar un `UserError`.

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

Una factura de cliente (`out_invoice`) de un ente público DEBE (MUST) copiar del contacto comercial, al elegirlo, la tasa y la base del timbre y el porcentaje de Responsabilidad Social (`stamp_rate`, `stamp_base`, `social_resp_rate`), y DEBE (MUST) proponer mientras está en borrador el anticipo amortizado (`advance_amortized_amount`) como base imponible × porcentaje de anticipo del contrato, redondeado a la moneda. La base imponible es el subtotal de las líneas con un impuesto mayor que cero: el monto exento no forma parte de ella. Los cuatro valores DEBEN (MUST) poder editarse en la factura mientras está en borrador y NO DEBEN (MUST NOT) poder editarse una vez publicada; el anticipo amortizado solo DEBE (MUST) mostrarse cuando el timbre aplica y su base usa el anticipo (anticipo amortizado o base imponible menos anticipo); cambiar después el contacto NO DEBE (MUST NOT) cambiar las facturas ya hechas. En la factura una tasa en cero significa usar la del contacto (y si no, la de la compañía); una tasa distinta de cero DEBE (MUST) respetar los mismos límites, y el anticipo amortizado DEBE (MUST) estar entre 0 y la base imponible.

#### Scenario: Factura con anticipo y monto exento

- **WHEN** se factura a un ente con anticipo del 50 % una base imponible de 34.948.774,76 más 0,01 exento
- **THEN** el anticipo amortizado propuesto es 17.474.387,38

#### Scenario: Anticipo mayor que la base

- **WHEN** se escribe un anticipo amortizado mayor que la base imponible de la factura
- **THEN** se lanza un `ValidationError`

### Requirement: Cálculo por factura de las retenciones de entes públicos

Cada línea de retención de Timbre Fiscal o de Responsabilidad Social DEBE (MUST) calcularse por factura y redondearse a la moneda: el timbre como `round(base × tasa / 1000, 2)`, donde la base es, según `stamp_base`, la base imponible menos el anticipo amortizado, el anticipo amortizado, la base imponible o el total de la factura; la Responsabilidad Social como `round(base imponible × porcentaje / 100, 2)`. La línea DEBE (MUST) guardar además la base imponible (`taxable_base_amount`) y el anticipo (`advance_amount`) de la factura. Al elegir la factura en la línea los montos se cargan solos, y al editar la base o la tasa de la línea el monto retenido se recalcula.

#### Scenario: Orden de pago de un ente con cuatro facturas

- **WHEN** un ente con anticipo del 50 %, tasa de 1 por mil y Responsabilidad Social del 3 % retiene en un mismo comprobante cuatro facturas con bases imponibles 34.948.774,76, 35.328.356,78, 38.400.356,45 y 94.324.959,86
- **THEN** el timbre da 17.474,39, 17.664,18, 19.200,18 y 47.162,48 (101.501,23 en total) y la Responsabilidad Social 1.048.463,24, 1.059.850,70, 1.152.010,69 y 2.829.748,80 (6.090.073,43 en total)

#### Scenario: Factura sin anticipo

- **WHEN** el contacto no tiene anticipo de contrato
- **THEN** la base del timbre es la base imponible completa

### Requirement: Emisión de las retenciones de entes públicos

Una factura de cliente publicada a un ente que retiene el timbre o la Responsabilidad Social DEBE (MUST) ofrecer un botón por cada tipo que abre la retención en borrador de ese tipo, creándola con la línea de la factura si no existe, sin número: el número lo da el ente y el usuario lo escribe antes de emitir. La retención también puede crearse desde su menú en Clientes, agrupando varias facturas del mismo ente: el comprobante DEBE (MUST) ofrecer como cliente solo entes públicos que retienen ese tipo y como líneas solo facturas de cliente, no notas de crédito ni de débito. Al emitirlo DEBE (MUST) rechazar un cliente que no retiene ese tipo o un documento que no es factura, aunque el comprobante llegue por importación o por API. Al emitirla, el pago de cada factura DEBE (MUST) debitar la cuenta de gasto del diario del tipo y acreditar la cuenta por cobrar del cliente, conciliándose con la factura; la factura muestra la pestaña y el botón inteligente de cada tipo. Una factura NO DEBE (MUST NOT) estar dos veces en retenciones no canceladas del mismo tipo, ni repetirse dentro de una misma retención, y deja de ofrecerse para un nuevo comprobante de ese tipo una vez emitido. Cancelar la retención DEBE (MUST) revertir sus pagos y limpiar el número en la factura, que puede retenerse de nuevo. El comprobante emitido de estos tipos se puede descargar en PDF (ver «Comprobante PDF de las retenciones de entes públicos»).

#### Scenario: Retención emitida desde la factura

- **WHEN** se usa el botón de Timbre Fiscal de una factura publicada, se escribe el número del ente y se aprueba
- **THEN** la factura queda con `stamp_voucher_number`, el gasto del timbre debitado y la cuenta por cobrar acreditada por el monto retenido

#### Scenario: La factura queda pagada con el cobro del neto

- **WHEN** después de emitir el timbre y la Responsabilidad Social se registra el cobro del saldo de la factura
- **THEN** la factura queda pagada sin diferencias

#### Scenario: Pago completo del ente con IVA, anticipo y neto

- **WHEN** a una factura de 40.540.578,73 (base imponible 34.948.774,76) se le emiten la retención de IVA al 100 % (5.591.803,96), el timbre (17.474,39) y la Responsabilidad Social (1.048.463,24), y se concilia el anticipo del contrato (17.474.387,38)
- **THEN** el saldo es exactamente el neto pagado por el ente (16.408.449,76) y, al cobrarlo, la factura queda pagada sin diferencias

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

## MODIFIED Requirements

### Requirement: Comprobante de retención con tipos y ciclo de estados

El comprobante `account.retention` DEBE (MUST) tener un tipo de retención (`type_retention`: `iva`, `islr`, `municipal`, `stamp` —Timbre Fiscal 1x1000— y `social_resp` —Responsabilidad Social—), un tipo de documento origen (`type`: variantes in/out de factura, nota de crédito, débito y contingencia) y un estado (`state`) con ciclo `draft` → `emitted` → `cancel`: `action_post` lo emite, `action_cancel` lo cancela y `action_draft` lo devuelve a borrador. Un comprobante en estado `emitted` NO puede eliminarse: `unlink` DEBE (MUST) lanzar un error exigiendo cancelarlo primero.

#### Scenario: Eliminación de comprobante emitido

- **WHEN** se intenta eliminar un comprobante en estado `emitted`
- **THEN** se lanza un `ValidationError` indicando que debe cancelarse antes de eliminarse

#### Scenario: Emisión de un comprobante en borrador

- **WHEN** se ejecuta `action_post` sobre un comprobante válido en borrador
- **THEN** el comprobante pasa a estado `emitted`

### Requirement: Formato de 14 dígitos del número de comprobante IVA

El sistema DEBE (MUST) validar en `action_post` que el `number` de todo comprobante IVA sea exactamente 14 dígitos numéricos, y el constraint `_check_number` DEBE (MUST) aplicar el mismo formato a los comprobantes de cliente (`out_invoice`, `out_refund`) con número fuera del estado borrador, salvo los de Timbre Fiscal y Responsabilidad Social, cuyo número es el documento que identifica el ente público (por ejemplo, su orden de pago) y no tiene formato fijo.

#### Scenario: Número IVA con formato inválido

- **WHEN** se intenta emitir un comprobante IVA cuyo número no cumple 14 dígitos numéricos
- **THEN** se lanza un `ValidationError` indicando el formato requerido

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
