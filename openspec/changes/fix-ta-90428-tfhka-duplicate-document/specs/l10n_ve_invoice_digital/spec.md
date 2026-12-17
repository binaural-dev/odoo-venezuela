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
