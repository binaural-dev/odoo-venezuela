## ADDED Requirements

### Requirement: Envío manual de la nota de crédito de una factura no digitalizada

El formulario de `account.move` DEBE (MUST) mostrar el botón de nota de crédito digital en toda nota de crédito de cliente publicada, sin digitalizar, con factura original y en un diario con `digital_invoice`, cuando la compañía tiene `invoice_digital_tfhka` activo. No DEBE (MUST NOT) depender de que la factura original esté digitalizada: en modo «digitalización con pago» ese botón es la única entrada de la nota a la cola. El documento enviado DEBE (MUST) informar el número y la fecha de la factura original.

#### Scenario: Factura original en un diario no digital

- **WHEN** se publica en un diario digital la nota de crédito de una factura de un diario no digital, con «digitalización con pago» y facturación mixta activas, y se pulsa el botón
- **THEN** la nota entra en la cola y se emite como tipo `02` con el número y la fecha de la factura original, y la factura original sigue sin digitalizar

#### Scenario: Factura original en un diario digital, sin enviar

- **WHEN** se publica la nota de crédito de una factura de un diario digital que todavía no se ha enviado
- **THEN** la nota muestra su botón de envío

#### Scenario: Nota de crédito sin factura original

- **WHEN** se publica en un diario digital una nota de crédito que no revierte ninguna factura
- **THEN** no aparece ningún botón de envío, porque no hay documento afectado que informar

#### Scenario: Factura que revierte una nota de crédito

- **WHEN** se publica en un diario digital una factura que revierte una nota de crédito
- **THEN** no aparece el botón de nota de crédito
