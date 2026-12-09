from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase, new_test_user


@tagged("post_install", "-at_install", "l10n_ve_account_fiscalyear_closing")
class TestResetToDraft(TransactionCase):
    """Reset a posted closing to draft with permission (task 88318, part D).

    Only members of the reset group can do it, the reason is mandatory and
    logged, the moves are cancelled, and the lock date the closing set on
    post is restored. A hard lock date, a lock date set by hand or a later
    posted closing block it.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.ref("base.VEF").active = True
        cls.company = cls.env.ref("base.main_company")
        cls.company.fiscalyear_lock_date = False
        Account = cls.env["account.account"]
        cls.journal = cls.env["account.journal"].create(
            {
                "name": "Diario reset",
                "code": "RSTJ",
                "type": "general",
                "company_id": cls.company.id,
            }
        )
        cls.income = Account.create(
            {
                "name": "Income reset",
                "code": "RSTINC",
                "account_type": "income",
                "company_ids": [(6, 0, cls.company.ids)],
            }
        )
        cls.asset = Account.create(
            {
                "name": "Asset reset",
                "code": "RSTAST",
                "account_type": "asset_current",
                "company_ids": [(6, 0, cls.company.ids)],
            }
        )
        cls.equity = Account.create(
            {
                "name": "Current year earnings reset",
                "code": "RSTEQ",
                "account_type": "equity_unaffected",
                "company_ids": [(6, 0, cls.company.ids)],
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
        cls.manager = new_test_user(
            cls.env,
            login="fyc_reset_manager",
            email="fyc.reset.manager@example.com",
            groups="account.group_account_manager",
            company_id=cls.company.id,
        )
        cls.billing = new_test_user(
            cls.env,
            login="fyc_reset_billing",
            email="fyc.reset.billing@example.com",
            groups="account.group_account_invoice",
            company_id=cls.company.id,
        )

    def _posted_closing(self, lock_on_post=False):
        closing = self._calculated_closing(lock_on_post=lock_on_post)
        closing.button_post()
        self.assertEqual(closing.state, "posted")
        return closing

    def _calculated_closing(self, lock_on_post=False):
        closing = self.env["account.fiscalyear.closing"].create(
            {
                "name": "FY reset",
                "company_id": self.company.id,
                "date_start": "2025-01-01",
                "date_end": "2025-12-31",
                "date_opening": "2026-01-01",
                "check_draft_moves": False,
                "result_account_id": self.equity.id,
                "lock_on_post": lock_on_post,
            }
        )
        config = self.env["account.fiscalyear.closing.config"].create(
            {
                "name": "Config reset",
                "code": "RSTCFG",
                "fyc_id": closing.id,
                "journal_id": self.journal.id,
                "date": "2025-12-31",
                "move_type": "loss_profit",
                "enabled": True,
            }
        )
        self.env["account.fiscalyear.closing.mapping"].create(
            {
                "name": "Map reset",
                "src_accounts": self.income.code,
                "src_account_id": self.income.id,
                "dest_account_id": self.equity.id,
                "fyc_config_id": config.id,
            }
        )
        closing.button_calculate()
        self.assertEqual(closing.state, "calculated")
        return closing

    def _reset(self, closing, reason="Ajuste de inventario olvidado"):
        action = closing.action_open_reset_to_draft()
        wizard = Form(
            self.env[action["res_model"]].with_context(action["context"])
        )
        wizard.reason = reason
        return wizard.save().action_confirm()

    def test_post_with_lock_sets_lock_date_and_keeps_previous(self):
        self.company.fiscalyear_lock_date = date(2024, 12, 31)

        closing = self._posted_closing(lock_on_post=True)

        self.assertEqual(self.company.fiscalyear_lock_date, date(2025, 12, 31))
        self.assertEqual(closing.lock_date_set, date(2025, 12, 31))
        self.assertEqual(closing.lock_date_before_post, date(2024, 12, 31))

    def test_post_without_lock_keeps_lock_date(self):
        closing = self._posted_closing()

        self.assertFalse(self.company.fiscalyear_lock_date)
        self.assertFalse(closing.lock_date_set)

    def test_reset_cancels_moves_restores_lock_and_logs_reason(self):
        self.company.fiscalyear_lock_date = date(2024, 12, 31)
        closing = self._posted_closing(lock_on_post=True)
        moves = closing.active_move_ids

        self._reset(closing)

        self.assertEqual(closing.state, "draft")
        self.assertFalse(closing.calculation_date)
        self.assertEqual(set(moves.mapped("state")), {"cancel"})
        self.assertFalse(closing.active_move_ids)
        self.assertEqual(self.company.fiscalyear_lock_date, date(2024, 12, 31))
        self.assertFalse(closing.lock_date_set)
        self.assertIn("Ajuste de inventario olvidado", closing.message_ids[0].body)

    def test_reset_removes_lock_when_there_was_none(self):
        closing = self._posted_closing(lock_on_post=True)

        self._reset(closing)

        self.assertFalse(self.company.fiscalyear_lock_date)

    def test_closing_can_be_posted_again_after_reset(self):
        closing = self._posted_closing(lock_on_post=True)
        self._reset(closing)

        closing.button_calculate()
        closing.button_post()

        self.assertEqual(closing.state, "posted")
        self.assertEqual(self.company.fiscalyear_lock_date, date(2025, 12, 31))

    def test_reset_requires_reason(self):
        closing = self._posted_closing()
        with self.assertRaises(UserError):
            closing.action_reset_to_draft("   ")
        self.assertEqual(closing.state, "posted")

    def test_reset_requires_group(self):
        closing = self._posted_closing()
        with self.assertRaises(AccessError):
            closing.with_user(self.billing).action_open_reset_to_draft()
        with self.assertRaises(AccessError):
            closing.with_user(self.billing).action_reset_to_draft("Motivo")
        self.assertEqual(closing.state, "posted")

    def test_accounting_admin_can_reset(self):
        group = self.env.ref(
            "l10n_ve_account_fiscalyear_closing.group_fiscalyear_closing_reset"
        )
        self.assertIn(group, self.manager.all_group_ids)
        closing = self._posted_closing()

        closing.with_user(self.manager).action_reset_to_draft("Motivo")

        self.assertEqual(closing.state, "draft")

    def test_cancel_and_recover_require_group(self):
        closing = self._calculated_closing()
        with self.assertRaises(AccessError):
            closing.with_user(self.billing).button_cancel()
        closing.button_cancel()
        self.assertEqual(closing.state, "cancelled")
        with self.assertRaises(AccessError):
            closing.with_user(self.billing).button_recover()
        closing.button_recover()
        self.assertEqual(closing.state, "draft")

    def test_cancel_hidden_in_form(self):
        arch = self.env["account.fiscalyear.closing"].get_view(view_type="form")["arch"]
        self.assertRegex(arch, r'name="button_cancel"[^>]*invisible="(1|True)"')

    def test_reset_from_calculated(self):
        closing = self._calculated_closing()
        moves = closing.move_ids

        self._reset(closing)

        self.assertEqual(closing.state, "draft")
        self.assertFalse(moves.exists())
        self.assertIn("Ajuste de inventario olvidado", closing.message_ids[0].body)

    def test_reset_rejects_draft_closing(self):
        closing = self._calculated_closing()
        self._reset(closing)
        with self.assertRaises(UserError):
            closing.action_reset_to_draft("Motivo")

    def test_posted_closing_cannot_be_cancelled(self):
        closing = self._posted_closing()
        with self.assertRaises(UserError):
            closing.button_cancel()
        self.assertEqual(closing.state, "posted")

    def test_reset_blocked_by_later_posted_closing(self):
        closing = self._posted_closing()
        later = self.env["account.fiscalyear.closing"].create(
            {
                "name": "FY reset later",
                "company_id": self.company.id,
                "date_start": "2026-01-01",
                "date_end": "2026-12-31",
                "date_opening": "2027-01-01",
                "check_draft_moves": False,
            }
        )
        later.state = "posted"

        with self.assertRaisesRegex(UserError, "FY reset later"):
            closing.action_reset_to_draft("Motivo")
        self.assertEqual(closing.state, "posted")

    def test_reset_blocked_by_manual_lock_date(self):
        closing = self._posted_closing()
        self.company.fiscalyear_lock_date = date(2025, 12, 31)

        with self.assertRaises(UserError):
            closing.action_reset_to_draft("Motivo")
        self.assertEqual(closing.state, "posted")
        self.assertEqual(self.company.fiscalyear_lock_date, date(2025, 12, 31))

    def test_reset_blocked_when_lock_date_moved_after_post(self):
        closing = self._posted_closing(lock_on_post=True)
        self.company.fiscalyear_lock_date = date(2026, 3, 31)

        with self.assertRaises(UserError):
            closing.action_reset_to_draft("Motivo")
        self.assertEqual(self.company.fiscalyear_lock_date, date(2026, 3, 31))

    def test_reset_blocked_by_hard_lock_date(self):
        closing = self._posted_closing()
        self.company.hard_lock_date = date(2025, 12, 31)

        with self.assertRaisesRegex(UserError, "hard lock"):
            closing.action_reset_to_draft("Motivo")
        self.assertEqual(closing.state, "posted")

    def test_reset_button_in_closing_form(self):
        arch = self.env["account.fiscalyear.closing"].get_view(view_type="form")["arch"]
        self.assertIn('name="action_open_reset_to_draft"', arch)
        self.assertIn('name="lock_on_post"', arch)
