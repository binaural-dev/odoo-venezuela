## ADDED Requirements

### Requirement: Solo facturas publicadas entran a la cola de TFHKA

Una factura (`account.move`) DEBE (MUST) estar publicada (`state = 'posted'`) para entrar a la cola de digitalización, tanto desde el botón «Generar …» (`action_tfhka_generate_digital`) como desde cualquier otra vía que la encole (`_tfhka_enqueue_digitalization`). Si alguna factura del recordset está en borrador o cancelada, aunque ya tenga número, el sistema DEBE (MUST) mostrar un error que las nombre, NO DEBE (MUST NOT) encolar ninguna del recordset y NO DEBE (MUST NOT) llamar a TFHKA. En el botón, este error DEBE (MUST) salir antes que las validaciones de secuencia y de pago.

#### Scenario: Factura en borrador llamada por RPC

- **WHEN** se llama `action_tfhka_generate_digital` sobre una factura en borrador
- **THEN** el sistema muestra un error que la nombra y su estado de digitalización sigue en `none`

#### Scenario: Factura cancelada ya numerada

- **WHEN** una factura se publicó, recibió número y se canceló sin enviarse, y se llama `action_tfhka_generate_digital` sobre ella
- **THEN** el sistema muestra un error y la factura no entra a la cola

#### Scenario: Lote con una factura sin publicar

- **WHEN** se llama el botón sobre una factura publicada y otra en borrador a la vez
- **THEN** ninguna de las dos entra a la cola

#### Scenario: Encolado por otra vía

- **WHEN** se llama `_tfhka_enqueue_digitalization` directamente sobre una factura en borrador o cancelada
- **THEN** el sistema muestra un error y la factura no entra a la cola

#### Scenario: Factura publicada

- **WHEN** se llama el botón o se encola una factura publicada
- **THEN** la factura queda en estado `queued`, como antes

#### Scenario: Confirmación que no publica la factura

- **WHEN** se confirma una factura con hijas de terceros en borrador y se abre el asistente de facturas de terceros, con la factura aún en borrador
- **THEN** el sistema no muestra error ni la encola, y entra a la cola cuando ese asistente la publica
