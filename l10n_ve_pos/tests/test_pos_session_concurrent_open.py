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
        """Regresion del contrato: sin sesion, una sola abierta."""
        self.assertFalse(self._open_sessions())
        self.config.open_ui()
        self.assertEqual(len(self._open_sessions()), 1)

    def test_second_open_ui_reuses_session(self):
        """Regresion del contrato: con sesion, se reutiliza."""
        self.config.open_ui()
        first = self._open_sessions()
        self.config.open_ui()
        self.assertEqual(self._open_sessions(), first)

    def _config_ctid(self):
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT ctid::text FROM pos_config WHERE id = %s", [self.config.id]
        )
        return self.env.cr.fetchone()[0]

    def test_session_create_updates_config_row(self):
        """El guard: crear la sesion modifica la fila de la caja (UPDATE real),
        lo que serializa las aperturas concurrentes."""
        before = self._config_ctid()
        self.env["pos.session"].create(
            {"config_id": self.config.id, "user_id": self.env.uid}
        )
        self.assertNotEqual(before, self._config_ctid())
