from datetime import date

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "l10n_ve_account_fiscalyear_closing")
class TestAutoWizard(TransactionCase):
    """Automatic fiscal year closing wizard (task 88318, part B).

    It checks the period, builds one mapping per income or expense account
    with a balance, calculates the closing against the chosen result account
    and, if asked, posts it and locks the period.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.ref("base.VEF").active = True
        cls.company = cls.env.ref("base.main_company")
        cls.company.fiscalyear_lock_date = False
        cls.company.fiscalyear_last_month = "12"
        cls.company.fiscalyear_last_day = 31
        Account = cls.env["account.account"]

        def account(code, account_type):
            return Account.create(
                {
                    "name": f"Auto {code}",
                    "code": code,
                    "account_type": account_type,
                    "company_ids": [(6, 0, cls.company.ids)],
                }
            )

        cls.income = account("AWINC", "income")
        cls.expense = account("AWEXP", "expense")
        cls.asset = account("AWAST", "asset_current")
        cls.equity = account("AWEQ", "equity_unaffected")
        cls.company.closing_result_account_id = cls.equity
        cls.misc = cls.env["account.journal"].create(
            {
                "name": "Diario auto",
                "code": "AWJ",
                "type": "general",
                "company_id": cls.company.id,
            }
        )
        cls._post_move("2025-03-01", cls.income, cls.asset, 300.0)
        cls._post_move("2025-09-01", cls.asset, cls.expense, 100.0)

    @classmethod
    def _move(cls, move_date, credit_account, debit_account, amount):
        return cls.env["account.move"].create(
            {
                "company_id": cls.company.id,
                "journal_id": cls.misc.id,
                "date": move_date,
                "line_ids": [
                    (0, 0, {"account_id": credit_account.id, "credit": amount}),
                    (0, 0, {"account_id": debit_account.id, "debit": amount}),
                ],
            }
        )

    @classmethod
    def _post_move(cls, move_date, credit_account, debit_account, amount):
        move = cls._move(move_date, credit_account, debit_account, amount)
        move.action_post()
        return move

    def _wizard(self, **vals):
        values = {
            "company_id": self.company.id,
            "date_start": "2025-01-01",
            "date_end": "2025-12-31",
        }
        values.update(vals)
        return self.env["account.fiscalyear.closing.auto.wizard"].create(values)

    def _closing(self, date_start, date_end, state="draft"):
        closing = self.env["account.fiscalyear.closing"].create(
            {
                "name": "Existing closing",
                "company_id": self.company.id,
                "date_start": date_start,
                "date_end": date_end,
                "date_opening": "2026-01-01",
                "check_draft_moves": False,
            }
        )
        closing.state = state
        return closing

    def _assert_blocked(self, wizard, text):
        self.assertFalse(wizard.can_generate)
        self.assertIn(text, wizard.check_html)
        with self.assertRaisesRegex(UserError, text):
            wizard.action_generate()

    # Defaults

    @freeze_time("2026-03-15")
    def test_default_period_is_last_finished_fiscal_year(self):
        wizard = Form(self.env["account.fiscalyear.closing.auto.wizard"])
        self.assertEqual(wizard.date_start, date(2025, 1, 1))
        self.assertEqual(wizard.date_end, date(2025, 12, 31))
        self.assertEqual(wizard.result_account_id, self.equity)

    @freeze_time("2026-03-15")
    def test_default_period_starts_after_previous_closing(self):
        self._closing("2025-01-01", "2025-06-30", state="posted")
        wizard = Form(self.env["account.fiscalyear.closing.auto.wizard"])
        self.assertEqual(wizard.date_start, date(2025, 7, 1))
        self.assertEqual(wizard.date_end, date(2025, 12, 31))

    def test_preview_and_result(self):
        wizard = self._wizard()

        self.assertEqual(wizard.line_ids.account_id, self.income | self.expense)
        income_line = wizard.line_ids.filtered(lambda l: l.account_id == self.income)
        self.assertAlmostEqual(income_line.balance, -300.0)
        self.assertAlmostEqual(income_line.closing_debit, 300.0)
        self.assertAlmostEqual(wizard.result_amount, 200.0)
        self.assertTrue(wizard.can_generate)

    # Generation

    def test_generate_creates_calculated_closing(self):
        wizard = self._wizard()

        action = wizard.action_generate()

        closing = self.env["account.fiscalyear.closing"].browse(action["res_id"])
        self.assertEqual(closing.state, "calculated")
        self.assertEqual(closing.result_account_id, self.equity)
        config = closing.move_config_ids
        self.assertEqual(config.code, "CF2025")
        self.assertEqual(config.journal_id.code, "CF25")
        self.assertEqual(config.mapping_ids.src_account_id, self.income | self.expense)
        self.assertEqual(config.mapping_ids.dest_account_id, self.equity)
        result_lines = closing.active_move_ids.line_ids.filtered(
            lambda line: line.account_id == self.equity
        )
        self.assertAlmostEqual(sum(result_lines.mapped("balance")), -200.0)
        remaining, remaining_foreign = closing._get_remaining_balance()
        self.assertAlmostEqual(remaining, 0.0)
        self.assertAlmostEqual(remaining_foreign, 0.0)
        summary = closing.message_ids.filtered(
            lambda m: "Remaining balance" in (m.body or "")
        )
        self.assertTrue(summary)
        self.assertIn("Profit of the period", summary.body)

    def test_generate_reuses_existing_closing_journal(self):
        journal = self.env["account.journal"].create(
            {
                "name": "Cierre 2025",
                "code": "CF25",
                "type": "general",
                "company_id": self.company.id,
            }
        )
        action = self._wizard().action_generate()

        closing = self.env["account.fiscalyear.closing"].browse(action["res_id"])
        self.assertEqual(closing.move_config_ids.journal_id, journal)

    def test_generate_uses_chosen_journal(self):
        action = self._wizard(journal_id=self.misc.id).action_generate()

        closing = self.env["account.fiscalyear.closing"].browse(action["res_id"])
        self.assertEqual(closing.move_config_ids.journal_id, self.misc)

    def test_generate_post_and_lock(self):
        action = self._wizard(post=True, lock_on_post=True).action_generate()

        closing = self.env["account.fiscalyear.closing"].browse(action["res_id"])
        self.assertEqual(closing.state, "posted")
        self.assertEqual(self.company.fiscalyear_lock_date, date(2025, 12, 31))
        self.assertEqual(closing.lock_date_set, date(2025, 12, 31))

    def test_generate_post_without_lock(self):
        action = self._wizard(post=True).action_generate()

        closing = self.env["account.fiscalyear.closing"].browse(action["res_id"])
        self.assertEqual(closing.state, "posted")
        self.assertFalse(self.company.fiscalyear_lock_date)

    def test_shorter_period_is_allowed(self):
        wizard = self._wizard(date_start="2025-07-01")

        self.assertTrue(wizard.can_generate)
        self.assertEqual(wizard.line_ids.account_id, self.expense)

    # Blocking checks

    def test_blocked_without_result_account(self):
        self.company.closing_result_account_id = False
        self._assert_blocked(self._wizard(), "result account")

    def test_blocked_by_overlapping_closing(self):
        self._closing("2025-06-01", "2025-12-31")
        self._assert_blocked(self._wizard(), "already covers part of this period")

    def test_blocked_by_lock_date(self):
        self.company.fiscalyear_lock_date = date(2025, 12, 31)
        self._assert_blocked(self._wizard(), "already locked")

    def test_blocked_by_draft_entries(self):
        self._move("2025-10-01", self.income, self.asset, 10.0)
        self._assert_blocked(self._wizard(), "draft entries")

    def test_blocked_when_period_longer_than_12_months(self):
        self._assert_blocked(
            self._wizard(date_start="2024-12-01"), "longer than 12 months"
        )

    def test_blocked_when_end_before_start(self):
        self._assert_blocked(
            self._wizard(date_start="2025-12-31", date_end="2025-01-01"),
            "end date must be after",
        )

    def test_blocked_when_nothing_to_close(self):
        self._assert_blocked(
            self._wizard(date_start="2024-01-01", date_end="2024-12-31"),
            "No income or expense account",
        )

    def test_blocked_without_foreign_rate_on_end_date(self):
        currency = self.env["res.currency"].create(
            {"name": "AWX", "symbol": "X", "rounding": 0.01}
        )
        self.company.foreign_currency_id = currency
        self._assert_blocked(self._wizard(), "There is no AWX rate")

    # Views

    def test_result_account_in_settings(self):
        # The "Fiscal Periods" block is only shown with full accounting
        # features, so read the combined arch instead of the user's view.
        arch = self.env.ref("account.res_config_settings_view_form").get_combined_arch()
        self.assertIn('name="closing_result_account_id"', arch)

    def test_wizard_menu(self):
        menu = self.env.ref(
            "l10n_ve_account_fiscalyear_closing.menu_account_fiscalyear_closing_auto"
        )
        self.assertEqual(menu.parent_id, self.env.ref("account.menu_finance_entries"))
