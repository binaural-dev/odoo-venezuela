# l10n_ve_base

## Purpose

Módulo base técnico de la localización venezolana. No implementa lógica de negocio: provee los puntos de anclaje que el resto de la localización extiende — la app "Binaural Settings" en los ajustes generales, la marca `binaural` en los módulos, la etiqueta de migración de cada módulo en Aplicaciones, y ajustes de seguridad/depuración del entorno. Depende solo de `base` y `web`; prácticamente todos los módulos `l10n_ve_*` dependen de él directa o indirectamente.

## Requirements

### Requirement: Marca de módulos Binaural

El modelo `ir.module.module` DEBE (MUST) exponer el campo booleano `binaural` con valor por defecto `False`, para poder distinguir los módulos de Binaural del resto de los módulos instalados.

#### Scenario: Módulo sin marcar

- **WHEN** se consulta un módulo cualquiera que no ha sido marcado
- **THEN** su campo `binaural` es `False`

### Requirement: App de ajustes "Binaural Settings"

La vista de ajustes generales (`res.config.settings`) DEBE (MUST) incluir una app llamada "Binaural Settings" con `name="l10n_ve_base"`, que contiene el bloque `l10n_ve_base_block`. Esta app es el punto de anclaje donde los demás módulos de la localización (por ejemplo `l10n_ve_rate`) insertan sus propios bloques de configuración vía herencia de vista.

#### Scenario: App visible en ajustes

- **WHEN** un usuario administrador abre Ajustes generales con el módulo instalado
- **THEN** aparece la sección "Binaural Settings" en el panel de configuración

### Requirement: Eliminación de "Become Superuser" del menú de depuración

El cliente web DEBE (MUST) eliminar la opción "Become Superuser" del menú de depuración (registro `debug.default`), impidiendo el acceso a esa acción incluso con el modo desarrollador activo.

#### Scenario: Menú debug sin superusuario

- **WHEN** un usuario con modo desarrollador activo abre el menú de depuración
- **THEN** la opción "Become Superuser" no está disponible

### Requirement: Etiqueta de migración de los módulos en Aplicaciones

El modelo `ir.module.module` DEBE (MUST) exponer el campo `migration_state`, calculado y no almacenado, con tres valores posibles:

- **Migrado** (`migrated`): el manifiesto del módulo trae la clave `binaural_migrated` en verdadero, es decir el módulo ya está migrado a esta versión de Odoo;
- **Pendiente de migrar** (`pending`): el módulo no es de Odoo, no trae la clave y no se puede instalar en esta versión (estado `uninstallable`);
- vacío: cualquier otro módulo. Los módulos de Odoo (autor que empieza por «Odoo S», community y enterprise) nunca llevan etiqueta.

El manifiesto se lee cuando la pantalla lo pide, no al actualizar la lista de aplicaciones: marcar un módulo como migrado se ve sin actualizar nada. En Aplicaciones, la tarjeta y la lista DEBEN (MUST) mostrar la insignia solo cuando el módulo está pendiente de migrar (en la lista, como columna opcional visible), y la búsqueda DEBE (MUST) ofrecer los filtros «Migrado» y «Pendiente de migrar». Buscar por el campo DEBE (MUST) dar lo mismo que el cálculo, también para los módulos sin etiqueta, y solo lee los manifiestos de los módulos que no son de Odoo.

#### Scenario: Módulo migrado

- **WHEN** el manifiesto de un módulo de Binaural trae `"binaural_migrated": True`
- **THEN** el módulo aparece con el filtro «Migrado»

#### Scenario: Módulo pendiente de migrar

- **WHEN** un módulo que no es de Odoo sigue con `"installable": False` y sin la clave
- **THEN** su tarjeta en Aplicaciones muestra la insignia «Pendiente de migrar» y aparece con el filtro del mismo nombre

#### Scenario: Módulo de Odoo que no se puede instalar

- **WHEN** un módulo de Odoo no se puede instalar en esta versión
- **THEN** no lleva etiqueta, no aparece con ninguno de los dos filtros y sí aparece al buscar los módulos sin etiqueta

### Requirement: Actualizar módulos no rompe la ciudad de los contactos

Mientras una base de 20 conserva las ciudades viejas de la localización (la tabla `res_country_city`, que `l10n_ve_location` borra al actualizarse a 20.0.1.0.1, ver su spec), actualizar `l10n_ve_base` o cualquier módulo que cargue entre `base_address_extended` y `l10n_ve_location` y toque `res.partner` (`mail`, `contacts`…) NO DEBE (MUST NOT) fallar por la ciudad de los contactos: la clave foránea de `res_partner.city_id` DEBE (MUST) quedarse apuntando a las ciudades viejas hasta que `l10n_ve_location` mueva las ciudades. En una base donde la clave ya apunta a `res.city`, o sin la tabla vieja, el módulo no hace nada.

Esto es un paliativo de la migración (R-49): Odoo 20 instala `base_address_extended` con `account`, y ese módulo define `city_id` hacia `res.city`; sin el paliativo, el registro a medio cargar pide la clave hacia `res_city` y la actualización se detiene con un error de clave foránea. Se puede quitar cuando ninguna base conserve la tabla `res_country_city`.

#### Scenario: Actualizar antes de mover las ciudades

- **WHEN** se actualiza `l10n_ve_base` (o `mail`) en una base de 20 cuyos contactos tienen ciudades de `res_country_city`
- **THEN** la actualización termina sin errores, los contactos conservan su ciudad y la clave de `city_id` sigue apuntando a `res_country_city`

#### Scenario: Base con las ciudades ya movidas

- **WHEN** se actualiza `l10n_ve_base` en una base donde la clave de `city_id` ya apunta a `res_city`
- **THEN** Odoo maneja la clave como siempre y el módulo no la toca

### Requirement: Los módulos retirados sin sucesor se desinstalan al actualizar

Cuando la localización retira un módulo sin un sucesor que lo absorba, actualizar `l10n_ve_base` DEBE (MUST) desinstalar ese módulo en las bases que lo tengan instalado, junto con los módulos instalados que dependan de él, aunque su código ya no esté en el disco. La actualización que lo retira NO DEBE (MUST NOT) registrar errores por el módulo sin código. En 20 el módulo retirado es `l10n_ve_stock_reports` (migración 20.0.1.0.6): dependía de `stock.valuation.layer` y duplicaba el asistente `wizard.stock.book.report` de `l10n_ve_inventory_book`, que es el libro de inventario vigente.

La desinstalación borra solo lo que declara el módulo retirado: un registro que otro módulo también declara, como el modelo del asistente que comparte con `l10n_ve_inventory_book`, se conserva.

#### Scenario: Base con el módulo retirado instalado

- **WHEN** se actualiza `l10n_ve_base` en una base donde `l10n_ve_stock_reports` sigue instalado sin su código
- **THEN** la actualización termina sin errores, `l10n_ve_stock_reports` queda desinstalado y `l10n_ve_inventory_book` sigue funcionando con su asistente

#### Scenario: Base sin el módulo retirado

- **WHEN** se actualiza `l10n_ve_base` en una base que nunca instaló `l10n_ve_stock_reports`
- **THEN** la migración no hace nada

### Requirement: Recálculo en bloques de campos pesados durante la carga del registro

Mientras el registro está cargando (`-u`/`-i`), el sistema DEBE (MUST) calcular en bloques de 5.000
ids cualquier campo `store=True`, de cualquier módulo, que tenga más de 20.000 ids pendientes de
recalcular, escribiendo en la base lo que quedó sucio y vaciando el caché entre bloques, sin hacer
`cr.commit()` en ningún momento. Fuera de la carga del registro, o con la variable de entorno
`L10N_VE_BASE_CHUNKED_RECOMPUTE=0`, el campo se calcula de una sola vez, como el ORM original. Un
campo que ya se esté calculando en bloques, o que esté siendo calculado dentro de otro cómputo
protegido (`env.transaction.protected` no vacío), NO DEBE (MUST NOT) trocearse una segunda vez: se
calcula con el mecanismo original, para no interferir con quien ya lo está protegiendo.

#### Scenario: Campo con más de 20.000 pendientes durante un upgrade

- **WHEN** un `-u`/`-i` deja un campo `store=True` con más de 20.000 ids pendientes de recalcular
- **THEN** el campo se calcula en bloques de 5.000, sin ningún `cr.commit()` entre bloques

#### Scenario: Mecanismo desactivado por variable de entorno

- **WHEN** `L10N_VE_BASE_CHUNKED_RECOMPUTE=0` está presente en el entorno
- **THEN** el campo se calcula de una sola vez, igual que sin este mecanismo

#### Scenario: Campo ya protegido por otro mecanismo

- **WHEN** un módulo ya empujó su propia protección (`env.transaction.protected`) antes de disparar
  el recálculo de un campo pesado
- **THEN** el troceador genérico se aparta y deja que ese cálculo ocurra con el ORM original, en
  bloques acotados por quien lo esté protegiendo

### Requirement: Reejecución del proceso tras convertir una base de la línea operativa v17

Al convertir una base de la línea operativa v17 (módulos `binaural_*`) a sus sucesores homologados
(`l10n_ve_*`) y commitear el cambio, el `pre_init_hook` DEBE (MUST) reejecutar el proceso de
`odoo-bin` en el lugar (mismo PID, mismo argv) exactamente una vez, marcando el intento con la
variable de entorno `L10N_VE_BASE_OPERATIVE_REEXEC`, en vez de detenerse pidiendo una segunda
corrida manual. Si esa variable ya está presente cuando el hook detecta módulos legacy de nuevo —la
conversión no se sostuvo, o algo la reintrodujo—, el hook DEBE (MUST) lanzar un `UserError` pidiendo
correr `-u all` a mano, para no reejecutar en bucle.

#### Scenario: Primera conversión en el proceso

- **WHEN** el `pre_init_hook` encuentra y convierte módulos legacy, sin la variable de reejecución
  puesta
- **THEN** convierte, commitea, pone la variable de reejecución y reejecuta el mismo proceso con el
  mismo argv

#### Scenario: Segunda vez en el mismo proceso reejecutado

- **WHEN** el proceso ya se reejecutó una vez (variable de reejecución puesta) y el hook vuelve a
  encontrar módulos legacy
- **THEN** se lanza un `UserError` pidiendo correr `-u all` a mano, sin reejecutar de nuevo
