## ADDED Requirements

### Requirement: Los comprobantes de retención imprimen la fecha y hora de confirmación en la zona de la compañía

Al pasar una retención a Emitido (`action_post`), el sistema DEBE (MUST) guardar en `confirmation_datetime` el momento de la confirmación. Al volver a borrador (`action_draft`) DEBE (MUST) limpiarlo, y al duplicar la retención NO DEBE (MUST NOT) copiarlo.

Los comprobantes de IVA, ISLR y municipal DEBEN (MUST) imprimir una línea aparte, «Fecha y hora de confirmación», con ese momento en formato DD/MM/AAAA HH:MM:SS. NO DEBEN (MUST NOT) mezclarlo con la fecha del comprobante (`date` / `date_accounting`), que puede ser de otro día. La línea solo se imprime con la retención emitida y con hora guardada: las retenciones emitidas antes de este cambio salen sin ella.

La hora DEBE (MUST) mostrarse en la zona horaria de la compañía de la retención (`company_id.partner_id.tz`) y, si no tiene, en `America/Caracas`. NO DEBE (MUST NOT) depender de la zona horaria del usuario que imprime.

#### Scenario: Retención con fecha de un día y confirmada otro (ticket 17117)

- **GIVEN** una retención con fecha del comprobante 15/12 que se confirma el 21/12 a las 11:30:05 hora de Caracas
- **WHEN** se imprime el comprobante
- **THEN** muestra la fecha del comprobante 15/12 y, aparte, «Fecha y hora de confirmación: 21/12/2026 11:30:05»; nunca «15/12/2026 11:30:05»

#### Scenario: Otro usuario imprime desde otra zona horaria

- **GIVEN** una retención emitida cuya compañía no tiene zona horaria
- **WHEN** la imprime un usuario con zona Europe/Madrid o Asia/Tokyo
- **THEN** la hora impresa es la de Caracas, igual que si la imprimiera un usuario de Caracas

#### Scenario: Retención emitida antes del cambio

- **GIVEN** una retención emitida sin `confirmation_datetime`
- **WHEN** se imprime el comprobante
- **THEN** el comprobante sale sin la línea «Fecha y hora de confirmación»

#### Scenario: Volver a borrador y confirmar de nuevo

- **GIVEN** una retención emitida, cancelada y pasada a borrador
- **WHEN** se confirma otra vez
- **THEN** `confirmation_datetime` queda con el momento de la nueva confirmación
