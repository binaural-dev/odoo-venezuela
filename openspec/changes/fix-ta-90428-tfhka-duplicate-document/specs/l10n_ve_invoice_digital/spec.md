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

El tipo y el número de identificación que viajan a TFHKA (comprador, sujeto retenido y el bloque `Tercero` de facturación a terceros) DEBEN (MUST) salir de `prefix_vat` y de los dígitos de `vat`. Si `vat` empieza con una letra igual a `prefix_vat`, la letra DEBE (MUST) quitarse del número. Si empieza con una letra distinta de `prefix_vat`, la digitalización DEBE (MUST) detenerse con un error que nombre el contacto, la letra y el prefijo, sin adivinar cuál es el correcto. Salvo para el pasaporte (P), el número DEBE (MUST) quedar solo con dígitos; si no, la digitalización DEBE (MUST) detenerse con un error que nombre el contacto.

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

- **WHEN** el contacto tiene `prefix_vat` P y `vat` «AB123456»
- **THEN** viaja tipo P y número «AB123456»
