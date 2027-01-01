## ADDED Requirements

### Requirement: Unidad tributaria indexada desde las tasas

**Por qué.** La reforma del Código Orgánico Tributario (Gaceta Oficial Extraordinaria 7.120 del 28/12/2026, vigente desde el 31/12/2026) fija, en un período transitorio hasta el 31/12/2028, que la unidad tributaria vale el tipo de cambio oficial de la moneda de mayor valor publicado por el BCV. El valor deja de publicarse en Gaceta cada cierto tiempo y pasa a moverse con las tasas, así que cargarlo a mano ya no es viable: hacerlo dejaría retenciones calculadas con un sustraendo atrasado. Desde 2029 la ley prevé reajustarla cada mes según el INPC.

Lo anterior se tomó de reseñas de prensa y de consultores que coinciden entre sí; el texto literal de la Gaceta no se ha verificado.

Desde el 31/12/2026, sin fecha final, el sistema DEBE (MUST) fijar la unidad tributaria con la mayor tasa oficial vigente entre USD y EUR de las compañías en bolívares, al crear, corregir o borrar una de esas tasas, guardando la moneda y la fecha de la tasa. La unidad de un día DEBE crearse solo cuando ambas monedas tienen tasa de ese día; mientras falte una sigue vigente la anterior, y no se crea una unidad si el valor no cambia. Si una de las dos se borra, la unidad de ese día que nadie use se elimina. El 31/12/2026 DEBE abrirse con las tasas vigentes de ambas aunque no se publiquen ese día.

Las unidades con fecha desde el 31/12/2026 solo salen de las tasas: NO DEBE (MUST NOT) poder crearse, editarse ni borrarse a mano. Una cargada a mano en esas fechas antes de instalar pasa a tomar la tasa de su día, si la hay y nadie la usa. Una usada por una retención emitida NO DEBE (MUST NOT) modificarse.

**Decisiones de producto, no de la ley:** solo se comparan USD y EUR; no hay fecha final, así que desde 2029 las tasas siguen fijando la unidad hasta que se implemente el ajuste por INPC; y se bloquea la carga manual para que el valor no pueda apartarse de la tasa.

Al instalar y al actualizar (`_auto_init`) se DEBEN (MUST) crear o corregir las unidades de las tasas ya cargadas desde el 31/12/2026. NO hay tarea programada: después de eso las unidades solo cambian cuando se crean, modifican o borran tasas. Una unidad cargada por adelantado pasa a verse como activa con la siguiente carga de tasas; el cálculo de una retención no depende de esa marca.

#### Scenario: Falta una de las dos monedas

- **WHEN** solo se ha cargado la tasa USD de una fecha
- **THEN** no se crea la unidad de esa fecha hasta que se cargue la tasa EUR

#### Scenario: La mayor de las dos monedas

- **WHEN** se cargan para una fecha las tasas USD 1.000 y EUR 1.100
- **THEN** la unidad tributaria de esa fecha vale 1.100 y registra EUR como moneda de la tasa

#### Scenario: Tasa de una compañía que no es en bolívares

- **WHEN** se carga una tasa en una compañía cuya moneda no es el bolívar
- **THEN** no se crea ni cambia la unidad tributaria

#### Scenario: Carga manual dentro del período

- **WHEN** un usuario intenta crear, editar o borrar a mano una unidad fechada desde el 31/12/2026
- **THEN** el sistema lo rechaza e indica que se cree o modifique la tasa de esa fecha

#### Scenario: Tasa corregida

- **GIVEN** una unidad generada que ninguna retención emitida usa
- **WHEN** se corrige la tasa de su fecha
- **THEN** cambian la unidad y el sustraendo de las tarifas, y las filas del historial desde esa fecha toman el valor nuevo

### Requirement: La retención ISLR sigue su fecha contable

**Por qué.** Con una unidad que cambia casi a diario, el sustraendo depende del día de la retención y no del día en que se registra. Antes la línea usaba la unidad que tuviera puesta la tarifa, sin mirar la fecha: una retención atrasada tomaba el valor de hoy.

Cada línea ISLR no emitida DEBE (MUST) calcularse con la unidad tributaria y el porcentaje de tarifa que corresponden a la fecha contable de la retención, aunque se registre con retraso, y recalcularse al cambiar esa fecha. Desde el 31/12/2026 es la unidad publicada más reciente hasta esa fecha. Una retención anterior al 31/12/2026 DEBE (MUST) usar la última unidad publicada antes del 31/12/2026, sea cual sea su fecha, y NO DEBE (MUST NOT) usar una unidad indexada. Para fechas anteriores al primer registro del historial de la tarifa se usa el primer porcentaje guardado. Al aprobar, un borrador de proveedor toma la tasa corregida de su fecha; el de cliente conserva los montos del comprobante recibido. Una línea emitida no se recalcula.

**Decisión de producto, no de la ley:** para las retenciones anteriores al 31/12/2026 se toma el último valor del modelo anterior, no el que estaba vigente en su fecha, porque ese valor cambiaba cada varios años.

#### Scenario: Retención atrasada

- **GIVEN** una unidad de 1.000 el 01/02/2027 y de 2.000 el 15/02/2027
- **WHEN** hoy, 15/02, se registra una retención al 3 % con fecha contable 01/02
- **THEN** el sustraendo es 1.000 × 83,3334 × 3 %

#### Scenario: Retención anterior al modelo indexado

- **GIVEN** unidades de 43 (junio 2025) y 60 (01/12/2026)
- **WHEN** se registra una retención con fecha contable 15/11/2026
- **THEN** usa la de 60

#### Scenario: Porcentaje cambiado después

- **GIVEN** una tarifa al 3 % que hoy pasa a 5 %
- **WHEN** se registra una retención con fecha contable anterior al cambio
- **THEN** la línea usa 3 %

### Requirement: Historial de sustraendos por tarifa

Cada tarifa DEBE (MUST) conservar un historial (fecha desde la que aplica, unidad, moneda, tramo, porcentaje y sustraendo). Una tasa cargada tarde agrega la fila con la fecha de su unidad.

Las filas DEBEN (MUST) corresponder siempre con su unidad tributaria: al crear, corregir, mover o borrar una unidad se reescriben las filas desde su fecha con la unidad vigente en la fecha de cada una.\n\nLa línea de retención NO DEBE (MUST NOT) guardar la unidad: su sustraendo se lee de este historial según la fecha contable y NO DEBE (MUST NOT) recalcularse allí: se calcula al crear o corregir la unidad, que a su vez nace de las tasas. El historial guarda el monto aunque la tarifa no aplique sustraendo. Los usuarios internos tienen permisos completos sobre el historial, aunque la pantalla de la tarifa lo muestra en solo lectura, así que una fila cambiada a mano afecta lo que se calcule después.

Una unidad cuenta como usada cuando hay una retención ISLR emitida con fecha contable dentro de su vigencia; solo se protegen las unidades desde el 31/12/2026.

#### Scenario: Tasa cargada tarde

- **WHEN** se carga hoy la tasa de una fecha pasada del período indexado
- **THEN** el historial gana una fila con esa fecha y la tarifa sigue mostrando la unidad vigente hoy

## MODIFIED Requirements

### Requirement: Unicidad y vigencia de la unidad tributaria

El modelo `tax.unit` (extendido con `available_date` obligatoria) DEBE (MUST): impedir dos unidades tributarias con la misma fecha de publicación (fecha de gaceta), sin distinguir compañía, porque la unidad tributaria es global; mantener activa (`status`) únicamente la de fecha de publicación más reciente, desactivando las demás automáticamente; impedir cambiar el valor o la fecha, o borrar, una unidad usada por una retención emitida (la marca `status` no se muestra ni restringe la edición); y, al cambiar el valor o la vigencia, reasignar la UT y recalcular el sustraendo de las tarifas activas con `apply_subtracting`, dejando constancia en el chatter.

#### Scenario: Dos unidades con la misma fecha

- **WHEN** se crea una unidad tributaria con la misma `available_date` que otra existente
- **THEN** se lanza un error indicando que no puede haber dos unidades tributarias con la misma fecha

#### Scenario: Misma fecha de gaceta desde otra compañía

- **GIVEN** una unidad tributaria creada con la compañía A activa
- **WHEN** se crea, con la compañía B activa, otra unidad tributaria con la misma `available_date`
- **THEN** se lanza el mismo error de fecha duplicada

#### Scenario: Nueva unidad más reciente

- **WHEN** se crea una unidad tributaria con fecha posterior a las existentes
- **THEN** la nueva queda activa, las anteriores se desactivan y las tarifas con sustraendo se recalculan con el nuevo valor

#### Scenario: Edición de una unidad anterior sin uso

- **WHEN** se cambia el valor de una unidad tributaria anterior que ninguna retención emitida usa
- **THEN** el cambio se guarda

#### Scenario: Unidad usada por una retención emitida

- **WHEN** se intenta cambiar el valor o la fecha, o borrar, una unidad usada por una retención emitida
- **THEN** se lanza un error
