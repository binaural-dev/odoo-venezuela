# l10n_ve_base

## Purpose

Módulo base técnico de la localización venezolana. No implementa lógica de negocio: provee los puntos de anclaje que el resto de la localización extiende — la app "Binaural Settings" en los ajustes generales, la marca `binaural` en los módulos, y ajustes de seguridad/depuración del entorno. Depende solo de `base` y `web`; prácticamente todos los módulos `l10n_ve_*` dependen de él directa o indirectamente.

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

### Requirement: Acceso de administración sobre vistas

El grupo `base.group_system` DEBE (MUST) tener permisos completos (leer, escribir, crear, eliminar) sobre `ir.ui.view` vía la ACL `base.access_ir_ui_view_group_system`.

#### Scenario: Administrador edita una vista

- **WHEN** un usuario del grupo `base.group_system` crea o modifica un registro de `ir.ui.view`
- **THEN** la operación es permitida por la ACL del módulo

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
