# Ticket #15971: migration 17.0.0.0.68 zeroes the stored foreign residual of lines that
# were already fully reconciled before `_compute_foreign_amount_residual` changed.

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged

from .migration_helpers import load_migration

STALE_RESIDUAL = 7.0


@tagged("post_install", "-at_install", "l10n_ve_migration_foreign_residual_paid")
class TestMigrationForeignResidualPaid(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mig68 = load_migration("17.0.0.0.68", "l10n_ve_accountant_mig_68")
        cls.vef = cls.env.ref("base.VEF")
        cls.usd = cls.env.ref("base.USD")
        cls.company = cls.env.ref("base.main_company")
        cls.company.write({"currency_id": cls.vef.id, "currency_foreign_id": cls.usd.id})
        cls.env["res.currency.rate"].create({
            "name": fields.Date.today(), "currency_id": cls.usd.id,
            "inverse_company_rate": 50.0, "company_id": cls.company.id,
        })
        cls.acc_rec = cls._acc("2995", "Residual Receivable", "asset_receivable", True)
        cls.acc_other = cls._acc("2996", "Residual Other", "income", False)
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", cls.company.id)], limit=1
        ) or cls.env["account.journal"].create({
            "name": "General Mig68", "code": "GM68", "type": "general", "company_id": cls.company.id,
        })
        cls.partner = cls.env["res.partner"].create({"name": "Mig68 Partner"})

    @classmethod
    def _acc(cls, code, name, atype, reconcile):
        return cls.env["account.account"].search([
            ("code", "=", code), ("company_id", "=", cls.company.id)], limit=1
        ) or cls.env["account.account"].create({
            "code": code, "name": name, "account_type": atype,
            "company_id": cls.company.id, "reconcile": reconcile,
        })

    def _entry(self, receivable_debit, amount=100.0):
        rec = {"account_id": self.acc_rec.id, "partner_id": self.partner.id}
        oth = {"account_id": self.acc_other.id}
        if receivable_debit:
            rec.update(debit=amount, credit=0.0)
            oth.update(debit=0.0, credit=amount)
        else:
            rec.update(debit=0.0, credit=amount)
            oth.update(debit=amount, credit=0.0)
        move = self.env["account.move"].create({
            "move_type": "entry", "journal_id": self.journal.id,
            "date": fields.Date.today(),
            "line_ids": [Command.create(rec), Command.create(oth)],
        })
        move.action_post()
        return move.line_ids.filtered(lambda l: l.account_id == self.acc_rec)

    def _force_residual(self, line, value=STALE_RESIDUAL):
        """Raw write: flush pending ORM values first and drop the cache afterwards."""
        self.env.flush_all()
        self.env.cr.execute(
            """UPDATE account_move_line
                  SET foreign_amount_residual = %s, foreign_amount_residual_currency = %s
                WHERE id = %s""", [value, value, line.id])
        self.env.invalidate_all()

    def _residual(self, line):
        self.env.flush_all()
        self.env.cr.execute(
            """SELECT foreign_amount_residual, foreign_amount_residual_currency
                 FROM account_move_line WHERE id = %s""", [line.id])
        return self.env.cr.fetchone()

    def _paid_pair(self):
        debit_line = self._entry(True)
        credit_line = self._entry(False)
        (debit_line + credit_line).reconcile()
        self.assertTrue(debit_line.reconciled)
        return debit_line, credit_line

    def test_reconciled_line_with_stale_residual_is_zeroed(self):
        debit_line, credit_line = self._paid_pair()
        self._force_residual(debit_line)
        self._force_residual(credit_line)
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.assertEqual(self._residual(debit_line), (0.0, 0.0))
        self.assertEqual(self._residual(credit_line), (0.0, 0.0))

    def test_null_residual_of_reconciled_line_is_zeroed(self):
        debit_line, _credit_line = self._paid_pair()
        self.env.flush_all()
        self.env.cr.execute(
            """UPDATE account_move_line
                  SET foreign_amount_residual = NULL, foreign_amount_residual_currency = NULL
                WHERE id = %s""", [debit_line.id])
        self.env.invalidate_all()
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.assertEqual(self._residual(debit_line), (0.0, 0.0))

    def test_unreconciled_line_is_not_touched(self):
        open_line = self._entry(True)
        self.assertFalse(open_line.reconciled)
        self._force_residual(open_line)
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.assertEqual(self._residual(open_line), (STALE_RESIDUAL, STALE_RESIDUAL))

    def test_partially_reconciled_line_keeps_its_residual(self):
        debit_line = self._entry(True, amount=300.0)
        credit_line = self._entry(False, amount=100.0)
        (debit_line + credit_line).reconcile()
        self.assertFalse(debit_line.reconciled)
        self._force_residual(debit_line)
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.assertEqual(self._residual(debit_line), (STALE_RESIDUAL, STALE_RESIDUAL))

    def test_locked_period_is_not_touched(self):
        debit_line, credit_line = self._paid_pair()
        self._force_residual(debit_line)
        self.company.tax_lock_date = fields.Date.today()
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.assertEqual(self._residual(debit_line), (STALE_RESIDUAL, STALE_RESIDUAL))

    def test_fiscalyear_locked_period_is_not_touched(self):
        debit_line, credit_line = self._paid_pair()
        self._force_residual(debit_line)
        self.company.fiscalyear_lock_date = fields.Date.today()
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.assertEqual(self._residual(debit_line), (STALE_RESIDUAL, STALE_RESIDUAL))

    def test_is_idempotent(self):
        debit_line, _credit_line = self._paid_pair()
        self._force_residual(debit_line)
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.mig68.migrate(self.env.cr, "17.0.0.0.67")
        self.assertEqual(self._residual(debit_line), (0.0, 0.0))
