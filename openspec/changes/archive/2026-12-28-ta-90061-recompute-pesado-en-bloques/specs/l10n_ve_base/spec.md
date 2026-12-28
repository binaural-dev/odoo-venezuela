## ADDED Requirements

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
