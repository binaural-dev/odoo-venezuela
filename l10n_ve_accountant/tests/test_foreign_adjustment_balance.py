from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_accountant")
class TestForeignAdjustmentBalance(TransactionCase):
    """Typing the alterno adjustment of a non-invoice line rebuilds its
    company currency balance with the move's rate (ticket 14906).

    Country Club case: a payment of 18.270,00 Bs to an invoice of
    18.270,45 Bs at 787,5196 leaves a 0,45 Bs write-off line. The user
    removes it and types 18.270,45 Bs as the alterno debit adjustment of the
    bank line, whose company currency debit must follow (23,20 instead of
    23,199) so the entry stays balanced.
    """

    RATE = 787.5196

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.account = cls.env["account.account"].search(
            [("company_id", "=", cls.env.company.id), ("deprecated", "=", False)], limit=1
        )

    def _new_line(self, move_type="entry", **line_vals):
        move = self.env["account.move"].new(
            {"move_type": move_type, "journal_id": self.journal.id}
        )
        line = self.env["account.move.line"].new(
            {"move_id": move.id, "account_id": self.account.id, **line_vals}
        )
        line.foreign_inverse_rate = self.RATE
        return line

    def _expected(self, foreign_amount):
        return self.env.company.currency_id.round(foreign_amount / self.RATE)

    def test_debit_adjustment_rebuilds_balance(self):
        line = self._new_line(balance=self._expected(18270.00))
        line.foreign_debit_adjustment = 18270.45

        line._onchange_foreign_adjustment()

        self.assertEqual(line.balance, self._expected(18270.45))

    def test_credit_adjustment_rebuilds_balance(self):
        line = self._new_line(balance=-self._expected(18270.00))
        line.foreign_credit_adjustment = 18270.45

        line._onchange_foreign_adjustment()

        self.assertEqual(line.balance, -self._expected(18270.45))

    def test_debit_column_on_credit_line_stays_credit(self):
        """Vendor payment MERC/2026/12/0003: the bank line is a credit of
        347,999 (313.762,00 Bs) after removing the 0,89 Bs write-off line.
        Typing 313.762,89 Bs in the debit adjustment column must keep the
        line on the credit side, move the value to the credit adjustment
        and bring the credit to 348,00, so it balances the payable debit."""
        rate = 901.6175
        line = self._new_line(balance=-347.999)
        line.foreign_inverse_rate = rate
        line.foreign_debit_adjustment = 313762.89

        line._onchange_foreign_adjustment()

        self.assertEqual(line.foreign_debit_adjustment, 0.0)
        self.assertEqual(line.foreign_credit_adjustment, 313762.89)
        self.assertEqual(line.balance, -self.env.company.currency_id.round(313762.89 / rate))

    def test_credit_column_on_credit_line(self):
        rate = 901.6175
        line = self._new_line(balance=-347.999)
        line.foreign_inverse_rate = rate
        line.foreign_credit_adjustment = 313762.89

        line._onchange_foreign_adjustment()

        self.assertEqual(line.foreign_debit_adjustment, 0.0)
        self.assertEqual(line.balance, -self.env.company.currency_id.round(313762.89 / rate))

    def test_credit_column_on_debit_line_stays_debit(self):
        line = self._new_line(balance=self._expected(18270.00))
        line.foreign_credit_adjustment = 18270.45

        line._onchange_foreign_adjustment()

        self.assertEqual(line.foreign_credit_adjustment, 0.0)
        self.assertEqual(line.foreign_debit_adjustment, 18270.45)
        self.assertEqual(line.balance, self._expected(18270.45))

    def test_balance_kept_without_adjustment(self):
        line = self._new_line(balance=23.19)

        line._onchange_foreign_adjustment()

        self.assertEqual(line.balance, 23.19)

    def test_invoice_balance_kept(self):
        """On invoices the adjustment only corrects the alterno amount."""
        line = self._new_line(move_type="out_invoice", balance=23.19)
        line.foreign_debit_adjustment = 18270.45

        line._onchange_foreign_adjustment()

        self.assertEqual(line.balance, 23.19)
