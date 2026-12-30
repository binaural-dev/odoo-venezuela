## ADDED Requirements

### Requirement: Cruces opcionales por compañía

La compañía DEBE (MUST) tener la opción "Usar los cruces del PdV" (`res.company.pos_use_cross_moves`), marcada por defecto, que aplica a todos sus puntos de venta. Desmarcada, ningún método de esa compañía DEBE (MUST) pasar `_is_cross_move_eligible`: no se cruzan ventas ni entradas/salidas, abrir la sesión no exige las cuentas del cruce y los métodos de pago no exigen los diarios de cruce, su moneda ni transitorias distintas. Las demás reglas de moneda de los métodos se mantienen. "Publicar los cruces del PdV" solo se muestra en Ajustes con la opción marcada.

#### Scenario: Compañía existente o nueva

- **WHEN** se actualiza el módulo o se crea una compañía
- **THEN** la opción queda marcada y los cruces siguen igual que antes

#### Scenario: Sesión de una compañía sin cruces

- **WHEN** se cierra una sesión con pagos en moneda alterna o en una tercera moneda y la compañía tiene la opción desmarcada
- **THEN** no se crea ningún cruce ni línea en el diario real, y el dinero queda en el diario de cada método

#### Scenario: Otra compañía activa

- **WHEN** quien opera tiene activa otra compañía con la opción distinta
- **THEN** decide la de la compañía de la sesión

#### Scenario: Método sin diarios de cruce

- **WHEN** la opción está desmarcada y se guarda un método en moneda alterna o con moneda de cobro sin diarios de cruce
- **THEN** se guarda, y el formulario no marca esos campos como obligatorios

#### Scenario: Se marca la opción con métodos incompletos

- **WHEN** se marca la opción y un método activo de la compañía no cumple lo que exigen los cruces
- **THEN** se rechaza con el error de ese método, en vez de dejarlo sin cruzar en silencio

#### Scenario: Borrador anterior a desmarcar la opción

- **WHEN** contabilidad publica un cruce que quedó en borrador antes de desmarcar la opción
- **THEN** se crea su línea en el diario real, como cualquier otro

### Requirement: Ajustes del PdV separados por compañía y por caja

En Ajustes, el sistema DEBE (MUST) mostrar los ajustes del PdV de la localización en dos bloques: los de la compañía (`l10n_ve_pos_block`, campos `related` de `company_id`) y los de la caja (`l10n_ve_pos_config_block`, campos `related` de `pos_config_id`), con el selector de caja al inicio del segundo. Un módulo que agregue un ajuste lo DEBE (MUST) poner en el bloque de su dueño.

#### Scenario: Cruces y selector de caja

- **WHEN** se abre Ajustes con varias cajas en la compañía
- **THEN** "Usar los cruces del PdV" está en el bloque de toda la compañía y el selector solo encabeza los ajustes de la caja elegida
