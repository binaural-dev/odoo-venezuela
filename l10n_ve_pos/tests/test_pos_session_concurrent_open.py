"""Ticket 16394: abrir la caja dos veces no crea dos sesiones abiertas.

La carrera real (dos transacciones) no se reproduce en una prueba unitaria;
aqui se cubre el contrato: sin sesion se crea una, con sesion se reutiliza.
"""

from odoo.addons.l10n_ve_accountant.tests.common_tz_boundary import TzBoundaryMixin
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos")
class TestPosSessionConcurrentOpen(TzBoundaryMixin, TransactionCase):
    def setUp(self):
        super().setUp()
        self._setup_tz_boundary()
        self.config = self.env["pos.config"].create({"name": "Caja 16394"})

    def _open_sessions(self):
        return self.env["pos.session"].search(
            [("config_id", "=", self.config.id), ("state", "!=", "closed")]
        )

    def test_open_ui_creates_exactly_one_session(self):
        self.assertFalse(self._open_sessions())
        self.config.open_ui()
        self.assertEqual(len(self._open_sessions()), 1)

    def test_second_open_ui_reuses_session(self):
        self.config.open_ui()
        first = self._open_sessions()
        self.config.open_ui()
        self.assertEqual(self._open_sessions(), first)
