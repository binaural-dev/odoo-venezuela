## ADDED Requirements

### Requirement: Unidad tributaria indexada desde las tasas

Desde el 31/12/2026, sin fecha final, el sistema DEBE (MUST) fijar la unidad tributaria con la mayor tasa oficial vigente entre USD y EUR de las compañías en bolívares, al crear, corregir o borrar una de esas tasas, guardando la moneda y la fecha de la tasa. El 31/12/2026 DEBE abrirse con las tasas vigentes aunque ninguna se publique ese día. Las unidades con fecha desde el 31/12/2026 solo salen de las tasas: NO DEBE (MUST NOT) poder crearse, editarse ni borrarse a mano, y una cargada a mano antes de instalar pasa a tomar la tasa si nadie la usa. Una usada por una retención emitida NO DEBE (MUST NOT) modificarse.

Al instalar, al actualizar y en la tarea diaria se DEBEN (MUST) crear las unidades que falten desde el 31/12/2026 para las tasas cargadas antes de instalar o actualizar el módulo.

#### Scenario: La mayor de las dos monedas

- **WHEN** se cargan para una fecha las tasas USD 1.000 y EUR 1.100
- **THEN** la unidad tributaria de esa fecha vale 1.100 y registra EUR como moneda de la tasa

#### Scenario: Tasa de una compañía que no es en bolívares

- **WHEN** se carga una tasa en una compañía cuya moneda no es el bolívar
- **THEN** no se crea ni cambia la unidad tributaria

### Requirement: La retención ISLR sigue su fecha contable

Cada línea ISLR no emitida DEBE (MUST) calcularse con la unidad tributaria y el porcentaje de tarifa vigentes en la fecha contable de la retención, aunque se registre con retraso, y recalcularse al cambiar esa fecha. Una retención anterior al 31/12/2026 DEBE (MUST) usar la última unidad publicada antes del 31/12/2026, sea cual sea su fecha, y NO DEBE (MUST NOT) usar una unidad indexada. Al aprobar, un borrador de proveedor toma la tasa corregida de su fecha; el de cliente conserva los montos del comprobante. Una línea emitida no se recalcula.

#### Scenario: Retención atrasada

- **GIVEN** una unidad de 1.000 el 01/02 y de 2.000 el 15/02
- **WHEN** hoy, 15/02, se registra una retención al 3 % con fecha contable 01/02
- **THEN** el sustraendo es 1.000 × 83,3334 × 3 %

#### Scenario: Porcentaje cambiado después

- **GIVEN** una tarifa al 3 % que hoy pasa a 5 %
- **WHEN** se registra una retención con fecha contable anterior al cambio
- **THEN** la línea usa 3 %

### Requirement: Historial de sustraendos por tarifa

Cada tarifa DEBE (MUST) conservar un historial de solo adición (fecha desde la que aplica, unidad, moneda, tramo, porcentaje y sustraendo). Una tasa cargada tarde agrega la fila con la fecha de su unidad.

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
