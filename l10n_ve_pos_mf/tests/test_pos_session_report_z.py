from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos_mf")
class TestPosSessionReportZ(TransactionCase):
    """Marca de Reporte Z pedido en la sesión (ticket 16972)."""

    def setUp(self):
        super().setUp()
        config = self.env["pos.config"].create({"name": "Test POS Reporte Z"})
        self.session = self.env["pos.session"].create({"config_id": config.id})

    def _s1_value(self, counter):
        return {
            "valid": True,
            "data": {"_registeredMachineNumber": "Z1F0000000", "_dailyClosureCounter": counter},
        }

    def test_01_new_session_has_no_pending_z(self):
        state = self.session.mf_get_report_z_state()
        self.assertFalse(state["report_z"])
        self.assertFalse(state["requested"])

    def test_02_mark_requested_keeps_counter_before(self):
        self.session.mf_mark_report_z_requested(484)
        state = self.session.mf_get_report_z_state()
        self.assertTrue(state["requested"])
        self.assertEqual(state["counter_before"], 484)
        self.assertFalse(state["report_z"])

    def test_03_set_report_z_clears_pending_mark(self):
        self.session.mf_mark_report_z_requested(484)
        self.session.set_report_z(self._s1_value(485))
        state = self.session.mf_get_report_z_state()
        self.assertEqual(state["report_z"], "486")
        self.assertFalse(state["requested"])
