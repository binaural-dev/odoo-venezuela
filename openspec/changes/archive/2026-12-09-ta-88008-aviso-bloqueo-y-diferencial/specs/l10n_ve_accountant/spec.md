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

### Requirement: Módulos que envían a otro sistema durante el ensayo

El ensayo y la vista previa DEBEN (MUST) dejar una marca en el cursor que cualquier módulo consulta con `account.move._l10n_ve_skip_external()` antes de enviar algo a otro sistema (pagos, números fiscales, documentos digitales). Si la marca está, el módulo NO DEBE enviar. Si el ensayo se iba a conservar y algún módulo omitió un envío, se DEBE deshacer y ejecutar de verdad sin la marca. Los documentos del cruce DEBEN (MUST) bloquearse antes del savepoint para que nadie los cambie entre el ensayo y la ejecución real.

#### Scenario: Pago sin nada que avisar con un módulo que envía

- **WHEN** el ensayo no trae revisión y un módulo omitió su envío
- **THEN** se deshace, se ejecuta de verdad y el módulo envía una sola vez, solo lo que queda guardado

#### Scenario: Revisión y confirmación con un módulo que envía

- **WHEN** el pago, «Agregar» o la conciliación bancaria muestran la revisión y luego se confirma
- **THEN** ninguno de los ensayos envía y solo la ejecución real envía

#### Scenario: Vista previa de anticipos en Mixto

- **WHEN** se abre el wizard de cruce de anticipos
- **THEN** la vista previa de las dos opciones no envía nada

#### Scenario: Sin módulos que envían

- **WHEN** ningún módulo consulta la marca
- **THEN** el ensayo conservado es la ejecución real y no se repite

#### Scenario: Otro usuario cambia los documentos entre el ensayo y la ejecución real

- **WHEN** otro usuario intenta escribir en los mismos documentos mientras se repite el ensayo
- **THEN** espera hasta el commit; los demás documentos no se bloquean

### Requirement: Fechas que Odoo mueve en los asientos de un pago o un cruce

Las revisiones del pago (wizard de la factura y pago múltiple), de «Agregar», de la conciliación bancaria y del wizard de anticipos DEBEN (MUST) avisar, antes de guardar, cada asiento cuya fecha mueve Odoo (`_get_accounting_date`), con el diario, la fecha original, la fecha en que se publicará y el motivo: el período bloqueado (con sus fechas de bloqueo) o la secuencia del diario: un asiento de un mes o año anterior al actual va al último día de ese período, y en un diario que no es de ventas un asiento con fecha anterior dentro del período en curso va a hoy (el asiento de diferencial toma siempre la fecha que calcula Odoo estándar). Solo se avisan las fechas que quedan en un asiento creado de verdad; si ninguna se mueve, no hay aviso de fecha.

#### Scenario: Pago en un período bloqueado

- **WHEN** se crea desde la factura un pago con fecha en un período bloqueado
- **THEN** la revisión nombra el diario del banco, la fecha del pago y la fecha en que se publicará

#### Scenario: Cruce de anticipo con el período de la factura bloqueado

- **WHEN** se aplica un anticipo en Bs a una factura cuyo período se bloqueó después de publicarla
- **THEN** cada asiento del cruce cuya fecha se mueve aparece en el aviso con su fecha real, y es la fecha con la que queda

#### Scenario: Nada se mueve

- **WHEN** «Agregar» cruza con un asiento de hoy, aunque los documentos sean de un período bloqueado
- **THEN** no hay aviso de fecha y el diferencial queda con la fecha mostrada

#### Scenario: Fecha anterior dentro del período en curso

- **WHEN** un asiento de un diario que no es de ventas, con secuencia mensual o anual, tiene una fecha anterior a hoy dentro del período en curso
- **THEN** el aviso dice que se publicará hoy, con la fecha original y la de hoy

### Requirement: Ubicación de la revisión en el wizard de pago

En el wizard de pago los avisos (período bloqueado, diferencial y fechas movidas) DEBEN (MUST) ir arriba, y la sección «Revisar antes de crear el pago» DEBE (MUST) ir debajo de los campos nativos, justo antes de los botones. La casilla de confirmación («Revisé la fecha de publicación y el diferencial cambiario») DEBE (MUST) quedar en la misma línea que su texto, fuera de la grilla del grupo; lo mismo en la revisión de «Agregar» y de la conciliación bancaria y en el wizard de anticipos. La sección va dentro de un `div`, no como `<group>` suelto bajo `<form>`, para no correr los xpath posicionales de otros módulos (`//form/group/group[1]` de `l10n_ve_igtf`).

#### Scenario: Pago con revisión

- **WHEN** al pulsar «Crear pago» el wizard vuelve con la revisión
- **THEN** los avisos están arriba, los campos nativos en medio y la revisión con la casilla al final, antes de «Crear pago»

### Requirement: Traducciones es_VE de los textos del cambio

Todo texto que agrega este cambio frente a su base (mensajes, campos, ayudas, vistas y JS) DEBE (MUST) tener traducción en el `es_VE.po` de su módulo. Se verifica exportando la plantilla de cada módulo con el código del cambio y con el de la base y comparando los `msgid` que solo existen en el cambio.

#### Scenario: Texto nuevo sin traducción

- **WHEN** la plantilla del cambio tiene un `msgid` que no está en la de la base
- **THEN** el `es_VE.po` del módulo lo traduce, y con `-u <módulo> --load-language=es_VE --i18n-overwrite` el texto sale en español
