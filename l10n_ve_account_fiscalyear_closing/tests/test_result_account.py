from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "l10n_ve_account_fiscalyear_closing")
class TestResultAccount(TransactionCase):
    """Selectable result account of the closing (task 88318, part A).

    calculate() used to send the profit or loss to the first
    'Current Year Earnings' account it found. Now it uses the one chosen in
    the closing and, if empty, keeps the previous behaviour.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.ref("base.VEF").active = True
        cls.company = cls.env.ref("base.main_company")
        cls.company_b = cls.env["res.company"].create({"name": "Company B result"})
        cls.env.user.company_ids = [(4, cls.company_b.id)]
        Account = cls.env["account.account"]
        cls.journal = cls.env["account.journal"].create(
            {
                "name": "Diario resultado",
                "code": "RESJ",
                "type": "general",
                "company_id": cls.company.id,
            }
        )
        cls.income = Account.create(
            {
                "name": "Income result",
                "code": "RESINC",
                "account_type": "income",
                "company_ids": [(6, 0, cls.company.ids)],
            }
        )
        cls.asset = Account.create(
            {
                "name": "Asset result",
                "code": "RESAST",
                "account_type": "asset_current",
                "company_ids": [(6, 0, cls.company.ids)],
            }
        )
        cls.equity_first = Account.create(
            {
                "name": "Current year earnings 1",
                "code": "RESEQ1",
                "account_type": "equity_unaffected",
                "company_ids": [(6, 0, cls.company.ids)],
            }
        )
        cls.equity_chosen = Account.create(
            {
                "name": "Current year earnings 2",
                "code": "RESEQ2",
                "account_type": "equity_unaffected",
                "company_ids": [(6, 0, cls.company.ids)],
            }
        )
        cls.equity_b = Account.create(
            {
                "name": "Current year earnings B",
                "code": "RESEQB",
                "account_type": "equity_unaffected",
                "company_ids": [(6, 0, cls.company_b.ids)],
            }
        )
        move = cls.env["account.move"].create(
            {
                "company_id": cls.company.id,
                "journal_id": cls.journal.id,
                "date": "2025-06-01",
                "line_ids": [
                    (0, 0, {"account_id": cls.income.id, "credit": 100.0, "debit": 0.0}),
                    (0, 0, {"account_id": cls.asset.id, "debit": 100.0, "credit": 0.0}),
                ],
            }
        )
        move.action_post()

    def _create_closing(self, result_account=None):
        closing = self.env["account.fiscalyear.closing"].create(
            {
                "name": "FY result account",
                "company_id": self.company.id,
                "date_start": "2025-01-01",
                "date_end": "2025-12-31",
                "date_opening": "2026-01-01",
                "check_draft_moves": False,
                "result_account_id": result_account.id if result_account else False,
            }
        )
        config = self.env["account.fiscalyear.closing.config"].create(
            {
                "name": "Config result account",
                "code": "RESCFG",
                "fyc_id": closing.id,
                "journal_id": self.journal.id,
                "date": "2025-12-31",
                "move_type": "loss_profit",
                "enabled": True,
            }
        )
        self.env["account.fiscalyear.closing.mapping"].create(
            {
                "name": "Map result account",
                "src_accounts": self.income.code,
                "src_account_id": self.income.id,
                # calculate() ignores the mapping destination: it must not
                # win over the closing's result account.
                "dest_account_id": self.equity_first.id,
                "fyc_config_id": config.id,
            }
        )
        return closing

    def _result_lines(self, closing):
        return closing.active_move_ids.line_ids.filtered(
            lambda line: line.account_id.account_type == "equity_unaffected"
        )

    def test_calculate_uses_chosen_result_account(self):
        closing = self._create_closing(result_account=self.equity_chosen)

        closing.button_calculate()

        lines = self._result_lines(closing)
        self.assertEqual(lines.account_id, self.equity_chosen)
        # Income had a credit balance of 100: the profit goes as a credit
        # to the result account.
        self.assertAlmostEqual(sum(lines.mapped("balance")), -100.0)

    def test_calculate_without_result_account_keeps_previous_behaviour(self):
        closing = self._create_closing()
        previous = self.env["account.account"].search(
            [
                ("account_type", "=", "equity_unaffected"),
                ("company_ids", "in", [self.company.id, False]),
            ],
            limit=1,
        )

        closing.button_calculate()

        self.assertEqual(self._result_lines(closing).account_id, previous)

    def test_result_account_must_be_current_year_earnings(self):
        closing = self._create_closing()
        with self.assertRaises(ValidationError):
            closing.result_account_id = self.income

    def test_result_account_must_belong_to_closing_company(self):
        closing = self._create_closing()
        with self.assertRaises(ValidationError):
            closing.result_account_id = self.equity_b

    def test_load_accounts_maps_to_chosen_result_account(self):
        closing = self._create_closing(result_account=self.equity_chosen)
        config = closing.move_config_ids
        config.l_map = True

        result = config.onchange_l_map()

        dest_ids = {cmd[2]["dest_account_id"] for cmd in result["value"]["mapping_ids"]}
        self.assertEqual(dest_ids, {self.equity_chosen.id})

    def test_result_account_in_closing_form(self):
        arch = self.env["account.fiscalyear.closing"].get_view(view_type="form")["arch"]
        self.assertIn('name="result_account_id"', arch)
