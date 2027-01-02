## Why

Tarea https://binaural.odoo.com/odoo/action-341/90061 (migración técnica de ACOMVE/Bambary a Odoo
19 Operativa) y ticket https://binaural.odoo.com/odoo/action-341/87317, que este cambio cierra: un
`-u`/`-i` de `l10n_ve_stock_account` sobre una base con muchos `stock.picking`/`stock.move` muere
por memoria ("odoo-bin process got killed, most likely hit a memory limit"). Cargar las vistas
propias del módulo retrigera el grafo de dependencias de Odoo y marca para recalcular, de una sola
vez, 13 campos `store=True` sobre prácticamente toda la tabla; el mismo síntoma apareció después en
otro cliente/módulo (Textura, tarea 90226) sobre `account.move`/`account.move.line`, confirmando que
no es un problema solo de `l10n_ve_stock_account`.

De paso, el PR que cierra ambas tareas también resuelve otro bloqueo de la misma migración: el
`pre_init_hook` que convierte una base de la línea operativa v17 (módulos `binaural_*`) a sus
sucesores homologados (`l10n_ve_*`) paraba el proceso pidiendo correr el `-u` una segunda vez a
mano; el servicio "Test the upgrade" de Odoo.sh reinicia cada intento desde el dump original y
nunca deja correr ese segundo `-u`, así que ese pedido nunca se resolvía solo ahí.

## What Changes

- **`l10n_ve_base` — recálculo en bloques, genérico (`models/base.py`, nuevo).** Parcha
  `BaseModel._recompute_field`: mientras el registro está cargando (`pool._init`, un `-u`/`-i`), si
  un campo `store=True` de cualquier módulo tiene más de `THRESHOLD` (20.000) ids pendientes, se
  calcula en bloques de `BLOCK_SIZE` (5.000), escribiendo lo sucio y vaciando el caché entre
  bloques (`_flush` + invalidar, sin `cr.commit()`), para no perder la atomicidad del upgrade. Se
  desactiva con la variable de entorno `L10N_VE_BASE_CHUNKED_RECOMPUTE=0`. Una guarda por campo
  (`_l10n_ve_base_chunking` en el pool) evita que un campo ya en proceso de troceo entre dos veces,
  y el mecanismo se aparta solo (usa el ORM original) cuando ya hay una protección activa
  (`env.transaction.protected`), para no interferir con un cálculo anidado como el catch-up de
  `l10n_ve_stock_account` (ver abajo). Fuera de la carga del registro, el comportamiento es
  exactamente el original.
- **`l10n_ve_base` — reejecución del proceso tras convertir la línea operativa (`hooks.py`,
  modificado).** El `pre_init_hook` seguía convirtiendo y commiteando igual que antes; lo que
  cambia es qué pasa después: en vez de solo lanzar el `UserError` pidiendo correr el `-u` una
  segunda vez, ahora primero reejecuta el propio proceso de `odoo-bin` en el lugar (`os.execv`,
  mismo PID, mismo argv) una vez, marcando el reintento con la variable de entorno
  `L10N_VE_BASE_OPERATIVE_REEXEC`; si esa variable ya estaba puesta (la conversión no se sostuvo, o
  algo la revierte), sí lanza el `UserError` como antes, para no entrar en un bucle infinito.
- **`l10n_ve_stock_account` — protección de los 13 campos pesados durante la carga
  (`models/stock_picking.py`, `migrations/19.0.2.1.14/`, nuevo).** Antes de que
  `super()._auto_init()` pueda ver una columna nueva y encolar toda la tabla para recalcular,
  `_l10n_ve_stock_account_create_missing_columns` la crea por SQL (vacía para los 13 campos
  pesados, que se recalculan justo después; con su propio `DEFAULT` + backfill para 2 columnas de
  otro modelo que esos cómputos leen directo y que nada más recalcula). Luego,
  `_l10n_ve_stock_account_protect_heavy_fields` hace, una sola vez por base (bandera en
  `ir.config_parameter`), un catch-up de los 13 campos antes de proteger nada —así el mecanismo
  genérico de arriba lo trocea—, y recién después empuja la protección
  (`env.transaction.protected`) para el resto de la carga de este módulo. La migración
  `post-10-release_heavy_fields_protection.py` la libera al terminar un upgrade; el
  `post_init_hook` existente la libera en una instalación nueva (los migration scripts de Odoo
  nunca corren en ese caso).

## Non-goals

- Rellenar por SQL directo (sin pasar por el `compute()` del ORM): existe puntual en
  `textura_pos_fix` (tarea 90226) pero no se generaliza aquí — cada fórmula ahí es una traducción
  manual del `compute()` real, sin garantía de mantenerse sincronizada si el `compute()` cambia.
- Reducir cuánto tarda calcular cada registro: el mecanismo solo evita la caída por memoria: sigue
  siendo el mismo `compute()` de siempre, por partes.
- Columnas de `l10n_ve_stock_account` con `DEFAULT`/backfill fuera de las 2 que los cómputos
  pesados leen directo: el resto las sigue creando el ORM, como siempre.

## Impact

- **Módulos:** `l10n_ve_base` (nuevo mecanismo genérico + cambio de comportamiento del
  `pre_init_hook`), `l10n_ve_stock_account` 19.0.2.1.14 (memory limit resuelto).
- **Todo upgrade de todo módulo, de cualquier cliente:** un campo `store=True` con más de 20.000
  pendientes durante un `-u`/`-i` ahora se calcula en bloques por defecto; se puede apagar por
  variable de entorno si algo lo requiere.
- **Builds de Odoo.sh ("Test the upgrade"):** una base de la línea operativa v17 ya no se queda
  pidiendo un segundo `-u` que ese servicio no puede correr; el proceso se reejecuta solo.
