## ADDED Requirements

### Requirement: Aviso de periodo bloqueado al crear un pago

Antes de publicar un pago cuya fecha viola un bloqueo contable, el sistema DEBE (MUST) mostrar la fecha de bloqueo, la fecha en que se publicará y el monto, usando el mismo cálculo de Odoo (`_get_accounting_date`) y respetando las excepciones de bloqueo del usuario.

#### Scenario: Pago en borrador con la fecha en un periodo bloqueado

- **WHEN** el usuario confirma desde el botón un pago cuya fecha está bloqueada
- **THEN** se abre un diálogo con la fecha real de publicación; al confirmar se publica en esa fecha y queda una nota en el chatter; al volver no se publica

#### Scenario: Usuario con excepción de bloqueo

- **WHEN** el usuario tiene una excepción vigente para ese bloqueo
- **THEN** no hay aviso y el pago se publica en su fecha

#### Scenario: Publicación desde código

- **WHEN** el pago se publica sin el contexto del botón
- **THEN** no se abre el diálogo; si la fecha cambia, queda la nota en el chatter

### Requirement: Diferencial cambiario visible antes de guardar

Los cruces iniciados desde el wizard de pago, el pago múltiple, «Agregar» en la factura y la conciliación bancaria DEBEN (MUST) mostrar el diferencial exacto (nativo y alterno), su documento, diario y fecha antes de guardarlo, y solo guardarlo si al aplicar sale idéntico a lo mostrado.

#### Scenario: Cruce sin diferencial

- **WHEN** el cruce no crea diferencial ni cambia la fecha
- **THEN** se guarda directo, sin wizard

#### Scenario: Cruce con diferencial

- **WHEN** el cruce crea un diferencial
- **THEN** no se guarda nada y se muestra el monto; con la casilla marcada se aplica y el asiento creado es el mostrado

#### Scenario: Cambió desde que se mostró

- **WHEN** al aplicar el diferencial ya no es el mostrado
- **THEN** no se guarda y se vuelve a mostrar el nuevo resultado

### Requirement: Fechas que Odoo mueve en los asientos de un pago o un cruce

Las revisiones del pago (wizard de la factura y pago múltiple), de «Agregar», de la conciliación bancaria y del wizard de anticipos DEBEN (MUST) avisar, antes de guardar, cada asiento cuya fecha mueve Odoo (`_get_accounting_date`), con el diario, la fecha original, la fecha en que se publicará y el motivo: el período bloqueado (con sus fechas de bloqueo) o la secuencia del diario que reinicia cada período (el asiento va al último día de ese período). Solo se avisan las fechas que quedan en un asiento creado de verdad; si ninguna se mueve, no hay aviso de fecha.

#### Scenario: Pago en un período bloqueado

- **WHEN** se crea desde la factura un pago con fecha en un período bloqueado
- **THEN** la revisión nombra el diario del banco, la fecha del pago y la fecha en que se publicará

#### Scenario: Cruce de anticipo con el período de la factura bloqueado

- **WHEN** se aplica un anticipo en Bs a una factura cuyo período se bloqueó después de publicarla
- **THEN** cada asiento del cruce cuya fecha se mueve aparece en el aviso con su fecha real, y es la fecha con la que queda

#### Scenario: Nada se mueve

- **WHEN** «Agregar» cruza con un asiento de hoy, aunque los documentos sean de un período bloqueado
- **THEN** no hay aviso de fecha y el diferencial queda con la fecha mostrada
