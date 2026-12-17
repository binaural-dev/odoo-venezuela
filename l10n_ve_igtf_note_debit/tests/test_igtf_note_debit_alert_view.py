from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("igtf_note_debit_alert_view", "-at_install", "post_install")
class TestIgtfNoteDebitAlertView(TransactionCase):
    """The pending IGTF debit notes warning goes right after the outstanding
    alerts of the core, after the vendor credit note one, even when another
    module adds an ``alert-info`` before them (it used the index ``[3]``)."""

    def setUp(self):
        super().setUp()
        self.env["ir.ui.view"].create({
            "name": "test.alert.before.core.alerts",
            "model": "account.move",
            "type": "form",
            "inherit_id": self.env.ref("account.view_move_form").id,
            "priority": 1,
            "arch": (
                "<data><xpath expr=\"//header\" position=\"after\">"
                "<div class=\"alert alert-info mb-0\" role=\"alert\" invisible=\"not id\">FOREIGN_MODULE_ALERT</div>"
                "</xpath></data>"
            ),
        })
        self.tree = etree.fromstring(self.env["account.move"].get_view(view_type="form")["arch"])

    def test_pending_igtf_alert_after_outstanding_alerts(self):
        warnings = self.tree.xpath("//div[contains(@invisible, 'has_pending_igtf_debit_note')]")
        self.assertEqual(len(warnings), 1)
        previous = warnings[0].getprevious()
        while previous is not None and previous.tag == "field":
            previous = previous.getprevious()
        self.assertIsNotNone(previous)
        self.assertIn("alert-info", previous.get("class", ""))
        self.assertIn("move_type != 'in_refund'", previous.get("invisible", ""))
        self.assertIn("invoice_has_outstanding", previous.get("invisible", ""))
        self.assertEqual(len(self.tree.xpath("//div[contains(text(), 'FOREIGN_MODULE_ALERT')]")), 1)
