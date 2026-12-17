from odoo.tests import TransactionCase, tagged

OUTSTANDING_ALERT_MOVE_TYPES = {
    "out_invoice": "move_type not in ('out_invoice', 'out_receipt')",
    "in_invoice": "move_type not in ('in_invoice', 'in_receipt')",
    "out_refund": "move_type != 'out_refund'",
    "in_refund": "move_type != 'in_refund'",
}


@tagged("l10n_ve_igtf", "-at_install", "post_install")
class TestMoveFormOutstandingAlerts(TransactionCase):
    """The invoice form shows one outstanding alert per document type, the
    IGTF one (credits/debits and advances), even when other modules add
    ``alert-info`` alerts before them. With the replacements by position the
    repeated ``[3]`` left the customer credit note without alert and the
    vendor credit note with two (tickets #16372 and #16602 of 19)."""

    def _outstanding_alerts(self):
        arch = self.env.ref("account.view_move_form")._get_combined_arch()
        alerts = {move_type: [] for move_type in OUTSTANDING_ALERT_MOVE_TYPES}
        for div in arch.xpath(
            "//div[hasclass('alert', 'alert-info') and contains(@invisible, 'invoice_has_outstanding')]"
        ):
            for move_type, fragment in OUTSTANDING_ALERT_MOVE_TYPES.items():
                if fragment in div.get("invisible"):
                    alerts[move_type].append(div)
        return arch, alerts

    def _assert_one_igtf_alert_per_move_type(self, alerts):
        for move_type, divs in alerts.items():
            with self.subTest(move_type=move_type):
                self.assertEqual(len(divs), 1, "One outstanding alert per document type.")
                advance_links = divs[0].xpath(
                    ".//a[contains(@invisible, 'invoice_outstanding_credits_debits_widget_advance_payment')]"
                )
                self.assertTrue(advance_links, "The alert is the IGTF one, with the advances link.")

    def test_one_igtf_alert_per_move_type(self):
        _arch, alerts = self._outstanding_alerts()
        self._assert_one_igtf_alert_per_move_type(alerts)

    def test_alerts_survive_shifted_positions(self):
        """An ``alert-info`` added after the header by a view applied before
        IGTF does not change which alert IGTF replaces, and stays in the form."""
        self.env["ir.ui.view"].create(
            {
                "name": "test.account.move.shifted.alert",
                "model": "account.move",
                "inherit_id": self.env.ref("account.view_move_form").id,
                "priority": 1,
                "arch": """
                    <xpath expr="//header" position="after">
                        <div class="alert alert-info mb-0" role="alert" name="test_shifted_alert"
                             invisible="move_type != 'in_invoice'">Shifted alert</div>
                    </xpath>
                """,
            }
        )
        arch, alerts = self._outstanding_alerts()
        self._assert_one_igtf_alert_per_move_type(alerts)
        self.assertTrue(arch.xpath("//div[@name='test_shifted_alert']"))
