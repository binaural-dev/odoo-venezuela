from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestDebitNoteButton(TransactionCase):
    """The "Debit note" button works for billing users without Settings access."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.accountant = new_test_user(
            cls.env,
            login="ve_debit_note_accountant",
            groups="base.group_user,account.group_account_invoice,account.group_account_user",
        )
        partner = cls.env["res.partner"].create({"name": "Vendor Debit Note"})
        cls.bill = cls.env["account.move"].create(
            {"move_type": "in_invoice", "partner_id": partner.id}
        )

    def test_debit_note_button_without_settings_access(self):
        self.assertFalse(self.accountant.has_group("base.group_system"))
        action = self.bill.with_user(self.accountant).action_debit_note_button()
        expected = self.env.ref("account_debit_note.action_view_account_move_debit")
        self.assertEqual(action["id"], expected.id)
        self.assertEqual(action["res_model"], "account.debit.note")
