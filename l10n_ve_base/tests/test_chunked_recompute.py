import os
from unittest.mock import patch

from odoo.addons.l10n_ve_base.models import base as chunked
from odoo.models import BaseModel
from odoo.orm import fields as orm_fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "l10n_ve_base")
class TestChunkedRecompute(TransactionCase):
    """El recálculo de campos store=True pesados se hace en bloques mientras se carga el registro."""

    def _queue(self, count, second_count=0):
        """Deja `count` contactos con `complete_name` dañado, pendiente de recalcular (campo A).

        Si `second_count`, deja también esos contactos con `commercial_partner_id` pendiente (campo B),
        agregado después de A.
        """
        partners = self.env["res.partner"].create([{"name": "bloque %02d" % i} for i in range(count)])
        self.env.flush_all()
        self.env.cr.execute("UPDATE res_partner SET complete_name = 'x' WHERE id IN %s", (tuple(partners.ids),))
        partners.invalidate_recordset(["complete_name"])
        field_a = self.env["res.partner"]._fields["complete_name"]
        self.env.add_to_compute(field_a, partners)
        if second_count:
            field_b = self.env["res.partner"]._fields["commercial_partner_id"]
            self.env.add_to_compute(field_b, partners[:second_count])
        return partners, field_a

    def _flush_recording(self, loading=True, fail_on_call=None):
        """flush_all() y las llamadas a `_recompute_field` de res.partner: [(campo, tamaño del bloque)]."""
        calls = []
        original = BaseModel._recompute_field

        def spy(model, field, ids=None):
            pending = model.env.transaction.tocompute.get(field)
            if model._name == "res.partner" and field.name in ("complete_name", "commercial_partner_id") and pending:
                calls.append((field.name, None if ids is None else len(ids)))
                if fail_on_call and len(calls) == fail_on_call:
                    raise RuntimeError("fallo de prueba")
            return original(model, field, ids)

        # El ORM adelanta hasta PREFETCH_MAX pendientes por registro; con 1 cada bloque es exacto.
        with patch.object(BaseModel, "_recompute_field", spy), \
                patch.object(orm_fields, "PREFETCH_MAX", 1), \
                patch.object(chunked, "BLOCK_SIZE", 3), patch.object(chunked, "THRESHOLD", 6), \
                patch.object(self.env.registry, "_init", loading):
            self.env.flush_all()
        return calls

    def _names(self, partners):
        self.env.cr.execute("SELECT complete_name FROM res_partner WHERE id IN %s ORDER BY id",
                             (tuple(partners.ids),))
        return [row[0] for row in self.env.cr.fetchall()]

    def _expected(self, count):
        return ["bloque %02d" % i for i in range(count)]

    def test_model_extends_base(self):
        """El parche es un modelo que hereda de `base`, no una modificación de clases del ORM."""
        mro_modules = {cls.__module__ for cls in type(self.env["res.partner"]).__mro__}
        self.assertIn(chunked.__name__, mro_modules)

    def test_big_queue_is_computed_in_blocks_while_loading(self):
        partners, field = self._queue(7)
        calls = self._flush_recording(loading=True)
        self.assertEqual(calls, [("complete_name", 3), ("complete_name", 3), ("complete_name", 1)])
        self.assertFalse(self.env.transaction.tocompute.get(field))
        self.assertEqual(self._names(partners), self._expected(7))
        self.assertFalse(self.env._field_dirty)

    def test_small_queue_is_not_split_while_loading(self):
        partners, field = self._queue(5)
        calls = self._flush_recording(loading=True)
        self.assertEqual(calls, [("complete_name", None)])
        self.assertEqual(self._names(partners), self._expected(5))

    def test_normal_use_is_not_split(self):
        """Fuera de la carga del registro se comporta como el ORM original."""
        partners, field = self._queue(7)
        calls = self._flush_recording(loading=False)
        self.assertEqual(calls, [("complete_name", None)])
        self.assertEqual(self._names(partners), self._expected(7))

    def test_kill_switch_disables_the_blocks(self):
        partners, field = self._queue(7)
        with patch.dict(os.environ, {chunked.ENV_FLAG: "0"}):
            calls = self._flush_recording(loading=True)
        self.assertEqual(calls, [("complete_name", None)])
        self.assertEqual(self._names(partners), self._expected(7))

    def test_other_fields_are_not_computed_between_blocks(self):
        """Entre bloque y bloque no se calcula ningún otro campo pendiente."""
        partners, field = self._queue(7, second_count=5)
        calls = self._flush_recording(loading=True)
        names = [name for name, _size in calls]
        first = names.index("complete_name")
        last = len(names) - 1 - names[::-1].index("complete_name")
        self.assertEqual(names[first:last + 1], ["complete_name"] * 3)
        self.assertIn("commercial_partner_id", names)
        self.assertEqual(self._names(partners), self._expected(7))

    def test_state_is_clean_after_an_exception(self):
        """Si un bloque falla, el campo queda sin marcar como en curso y con lo restante pendiente."""
        partners, field = self._queue(7)
        # No se usa assertRaises: el de Odoo abre un savepoint que hace flush_all() al entrar y
        # calcularía la cola pendiente antes de la prueba.
        try:
            self._flush_recording(loading=True, fail_on_call=2)
        except RuntimeError:
            pass
        else:
            self.fail("El fallo del segundo bloque debía propagarse")
        self.assertFalse(self.env.registry.__dict__.get(chunked._CHUNKING_ATTR))
        self.assertTrue(self.env.transaction.tocompute.get(field))
        # Una vez corregido el fallo, el ORM termina de calcular lo pendiente.
        self.env.flush_all()
        self.assertEqual(self._names(partners), self._expected(7))
