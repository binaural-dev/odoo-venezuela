## MODIFIED Requirements

### Requirement: Unicidad y vigencia de la unidad tributaria

El modelo `tax.unit` (extendido con `available_date` obligatoria) DEBE (MUST): impedir dos unidades tributarias con la misma fecha de publicación (fecha de gaceta), sin distinguir compañía, porque la unidad tributaria es global; mantener activa (`status`) únicamente la de fecha de publicación más reciente, desactivando las demás automáticamente; impedir editar una unidad tributaria inactiva (salvo su propio `status`); y, al cambiar el valor o la vigencia, reasignar la UT y recalcular el sustraendo de las tarifas activas con `apply_subtracting`, dejando constancia en el chatter.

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

#### Scenario: Edición de unidad inactiva

- **WHEN** se intenta modificar un campo distinto de `status` en una unidad tributaria inactiva
- **THEN** se lanza un error indicando que no se puede editar una unidad tributaria inactiva
