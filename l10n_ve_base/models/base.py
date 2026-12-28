"""Recalcula campos store=True en bloques mientras se cargan los módulos.

Qué: mientras el registro se está cargando (`registry._init`, durante un upgrade o una instalación
de módulos), cuando un campo calculado y almacenado tiene más de THRESHOLD registros pendientes, el
ORM los calcula en bloques de BLOCK_SIZE. Entre bloques se escribe en la base lo que quedó sucio y
se vacía el caché, sin hacer `cr.commit()`: la transacción del upgrade sigue siendo una sola unidad
atómica, igual que sin este mecanismo. Fuera de la carga del registro, `_recompute_field` se
comporta exactamente como el original.

Por qué: cargar las vistas propias de un módulo, o crear una columna nueva store=True, puede marcar
para recalcular prácticamente toda una tabla de una sola vez. Con bases grandes (cientos de miles de
registros) eso hace crecer el caché de Python con la tabla completa y el proceso muere por memoria
("odoo-bin process got killed, most likely hit a memory limit"); visto primero con los 13 campos
pesados de l10n_ve_stock_account (migraciones de Bambary/ACOMVE y Zmart, tarea 87317) y confirmado
en otros módulos/clientes (Textura, tarea 90226) con el mismo síntoma en account.move/account.move.line.
Generaliza ese mecanismo para que cualquier campo pesado, de cualquier módulo, quede cubierto sin
tener que declararlo a mano módulo por módulo.

Cómo funciona: entre bloques solo se escribe lo sucio (`_flush`), sin recalcular ningún otro campo:
lo que sigue pendiente se calcula después con el ORM normal y con este campo ya completo. El caché
solo se vacía si no queda nada sucio por escribir. Los casos que no son un recálculo de primer nivel
(dentro de otro cálculo, o un campo que ya se está procesando en bloques) usan el ORM original.

Si no corre: el upgrade vuelve a calcular las tablas completas de una vez, con el riesgo de quedarse
sin memoria.

Cómo desactivarlo: variable de entorno L10N_VE_BASE_CHUNKED_RECOMPUTE=0.

Qué NO hace: esto solo evita que el cálculo se caiga por memoria; no reduce cuánto tiempo toma
calcular cada registro (sigue siendo el mismo `compute()` de siempre, solo que por partes). Un
mecanismo más agresivo (rellenar por SQL directo, sin pasar por el compute de Python) existe de
forma puntual en el módulo propio de Textura (`textura_pos_fix`, tarea 90226) pero no se generalizó
aquí: cada fórmula ahí es una traducción manual del `compute()` real, verificada contra una sola
base, sin garantía de mantenerse sincronizada si el `compute()` cambia más adelante. Portar eso
necesita una revisión campo por campo que no es parte de este cambio.
"""

import gc
import itertools
import logging
import os

from odoo import models
from odoo.orm.environments import MAX_FIXPOINT_ITERATIONS
from odoo.tools import OrderedSet

_logger = logging.getLogger(__name__)

ENV_FLAG = "L10N_VE_BASE_CHUNKED_RECOMPUTE"
# Un campo con más pendientes que THRESHOLD se calcula en bloques de BLOCK_SIZE registros.
# (El ORM adelanta hasta PREFETCH_MAX pendientes por registro: un bloque real puede pasar de BLOCK_SIZE.)
BLOCK_SIZE = 5000
THRESHOLD = 20000
_LOG_EVERY = 10  # bloques entre mensajes de avance
_CHUNKING_ATTR = "_l10n_ve_base_chunking"


def _pending(env, field):
    return env.transaction.tocompute.get(field) or ()


def _applies(model, field):
    if os.environ.get(ENV_FLAG) == "0":
        return False
    if not getattr(model.pool, "_init", False):
        return False  # uso normal: el ORM original
    if model.env.transaction.protected:
        return False  # dentro de otro cálculo (por ejemplo, otro mecanismo que ya protege este campo)
    if field in model.pool.__dict__.get(_CHUNKING_ATTR, ()):
        return False  # ya se está procesando en bloques más arriba
    return len(_pending(model.env, field)) > THRESHOLD


def _write_dirty_and_invalidate(env):
    """Escribe en la base lo sucio, sin recalcular nada, y vacía el caché si todo quedó escrito."""
    for _ in range(MAX_FIXPOINT_ITERATIONS):
        model_names = OrderedSet(field.model_name for field in env._field_dirty)
        if not model_names:
            break
        for model_name in model_names:
            env[model_name]._flush()
    if env._field_dirty:
        _logger.warning("Quedaron cambios sin escribir; no se vacía el caché")
        return False
    env.transaction.invalidate_field_data()
    return True


class Base(models.AbstractModel):
    _inherit = "base"

    def _recompute_field(self, field, ids=None):
        if ids is not None or not _applies(self, field):
            return super()._recompute_field(field, ids)

        env = self.env
        chunking = self.pool.__dict__.setdefault(_CHUNKING_ATTR, set())
        total = len(_pending(env, field))
        done = blocks = 0
        _logger.info("%s.%s: %d registros pendientes, se calculan en bloques de %d",
                      field.model_name, field.name, total, BLOCK_SIZE)
        chunking.add(field)
        try:
            while True:
                pending = _pending(env, field)
                before = len(pending)
                block = list(itertools.islice((id_ for id_ in pending if id_), BLOCK_SIZE))
                if not block:
                    break
                super()._recompute_field(field, block)
                _write_dirty_and_invalidate(env)
                gc.collect()
                after = len(_pending(env, field))
                if after >= before:
                    # El bloque no avanzó (no debería pasar): el ORM original termina el resto.
                    _logger.warning("%s.%s: un bloque no avanzó; se calcula el resto de una vez",
                                    field.model_name, field.name)
                    super()._recompute_field(field)
                    break
                done += before - after
                blocks += 1
                if blocks % _LOG_EVERY == 0:
                    _logger.info("%s.%s: %d de %d", field.model_name, field.name, done, total)
        finally:
            chunking.discard(field)
        _logger.info("%s.%s: listo (%d bloques)", field.model_name, field.name, blocks)
