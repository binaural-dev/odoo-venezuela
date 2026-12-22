"""TI-17130: "Is advance payment" can only be changed while the payment is a draft.

The view used to lock it only in some non-draft states, so a reconciled payment
still let the user mark it: nothing changed in its entries, and the next
reconciliation sent it through the advance flow without a way to undo it.
"""
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_igtf_advance_payment_readonly")
class TestAdvancePaymentReadonly(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "TI-17130 Cliente"})
        cls.journal = cls.env["account.journal"].search([
            ("company_id", "=", cls.env.company.id), ("type", "=", "bank"),
        ], limit=1)

    def _payment(self):
        return self.env["account.payment"].create({
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.env.company.currency_id.id,
            "amount": 100.0,
        })

    def _is_readonly(self, payment):
        return Form(payment)._get_modifier("is_advance_payment", "readonly")

    def test_draft_payment_is_editable(self):
        payment = self._payment()
        self.assertEqual(payment.state, "draft")
        self.assertFalse(self._is_readonly(payment))

    def test_posted_payment_is_readonly(self):
        payment = self._payment()
        payment.action_post()
        self.assertNotEqual(payment.state, "draft")
        self.assertTrue(self._is_readonly(payment))

    def test_non_draft_states_are_readonly(self):
        for state in ("paid", "reconciled", "canceled", "rejected"):
            with self.subTest(state=state):
                payment = self._payment()
                payment.action_post()
                payment.state = state
                self.assertTrue(self._is_readonly(payment))
