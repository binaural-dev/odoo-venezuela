# Ticket #16187: migration 17.0.0.0.69 forces debit/credit_amount_currency = amount on
# account_partial_reconcile when the reconciliation currency is the company currency,
# then recomputes residual / reconciled / payment_state.

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged

from .migration_helpers import load_migration

DIVERGENT_AMOUNT = 0.99


@tagged("post_install", "-at_install", "l10n_ve_migration_partial_currency")
class TestMigrationPartialReconcileAmountCurrency(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mig69 = load_migration("17.0.0.0.69", "l10n_ve_accountant_mig_69")
        cls.vef = cls.env.ref("base.VEF")
        cls.usd = cls.env.ref("base.USD")
        cls.company = cls.env.ref("base.main_company")
        cls.company.write({"currency_id": cls.vef.id, "currency_foreign_id": cls.usd.id})
        cls.other_company = cls.env["res.company"].create({
            "name": "Mig69 Other Company",
            "currency_id": cls.vef.id,
            "currency_foreign_id": cls.usd.id,
        })
        for company in (cls.company, cls.other_company):
            cls.env["res.currency.rate"].create({
                "name": fields.Date.today(), "currency_id": cls.usd.id,
                "inverse_company_rate": 50.0, "company_id": company.id,
            })
        cls.partner = cls.env["res.partner"].create({"name": "Mig69 Partner"})
        cls.data = {c: cls._company_data(c) for c in (cls.company, cls.other_company)}

    @classmethod
    def _company_data(cls, company):
        Account = cls.env["account.account"].with_company(company)
        receivable = Account.search([
            ("code", "=", "2997"), ("company_id", "=", company.id)], limit=1
        ) or Account.create({
            "code": "2997", "name": "Mig69 Receivable", "account_type": "asset_receivable",
            "company_id": company.id, "reconcile": True,
        })
        other = Account.search([
            ("code", "=", "2998"), ("company_id", "=", company.id)], limit=1
        ) or Account.create({
            "code": "2998", "name": "Mig69 Other", "account_type": "income",
            "company_id": company.id,
        })
        journal = cls.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", company.id)], limit=1
        ) or cls.env["account.journal"].with_company(company).create({
            "name": "General Mig69", "code": "GM69", "type": "general",
            "company_id": company.id,
        })
        return {"receivable": receivable, "other": other, "journal": journal}

    def _entry(self, company, receivable_debit, amount=100.0, currency=None, amount_currency=None):
        data = self.data[company]
        sign = 1 if receivable_debit else -1
        rec = {"account_id": data["receivable"].id, "partner_id": self.partner.id}
        oth = {"account_id": data["other"].id}
        if receivable_debit:
            rec.update(debit=amount, credit=0.0)
            oth.update(debit=0.0, credit=amount)
        else:
            rec.update(debit=0.0, credit=amount)
            oth.update(debit=amount, credit=0.0)
        if currency:
            rec.update(currency_id=currency.id, amount_currency=sign * amount_currency)
            oth.update(currency_id=currency.id, amount_currency=-sign * amount_currency)
        move = self.env["account.move"].with_company(company).create({
            "move_type": "entry", "journal_id": data["journal"].id,
            "company_id": company.id, "date": fields.Date.today(),
            "line_ids": [Command.create(rec), Command.create(oth)],
        })
        move.action_post()
        return move.line_ids.filtered(lambda l: l.account_id == data["receivable"])

    def _paid_pair(self, company, **kwargs):
        debit_line = self._entry(company, True, **kwargs)
        credit_line = self._entry(company, False, **kwargs)
        (debit_line + credit_line).reconcile()
        partial = self.env["account.partial.reconcile"].search(
            [("debit_move_id", "=", debit_line.id), ("credit_move_id", "=", credit_line.id)])
        self.assertEqual(len(partial), 1)
        return debit_line, credit_line, partial

    def _diverge(self, partial, lines):
        """Leave the partial the way the old _convert() did: `amount` fine, the
        amount_currency columns off by a cent, and the lines' stored residuals
        recomputed from them (a phantom residual, `reconciled` False)."""
        self.env.flush_all()
        self.env.cr.execute(
            """UPDATE account_partial_reconcile
                  SET debit_amount_currency = amount - %(delta)s,
                      credit_amount_currency = amount - %(delta)s
                WHERE id = %(id)s""", {"delta": 0.01, "id": partial.id})
        self.env.invalidate_all()
        lines._compute_amount_residual()
        lines.flush_recordset(["amount_residual", "amount_residual_currency", "reconciled"])
        for line in lines:
            self.assertFalse(line.reconciled, "setUp: the divergence must leave a phantom residual")

    def _partial_values(self, partial):
        self.env.flush_all()
        self.env.cr.execute(
            """SELECT amount, debit_amount_currency, credit_amount_currency
                 FROM account_partial_reconcile WHERE id = %s""", [partial.id])
        return self.env.cr.fetchone()

    def _run(self):
        self.mig69.migrate(self.env.cr, "17.0.0.0.68")
        self.env.invalidate_all()

    def test_divergent_partial_is_equalised_and_lines_reconcile(self):
        debit_line, credit_line, partial = self._paid_pair(self.company)
        self._diverge(partial, debit_line + credit_line)
        self._run()
        amount, debit_currency, credit_currency = self._partial_values(partial)
        self.assertEqual(debit_currency, amount)
        self.assertEqual(credit_currency, amount)
        for line in (debit_line + credit_line):
            line = line.browse(line.id)
            self.assertTrue(line.reconciled)
            self.assertEqual(line.amount_residual_currency, 0.0)

    def test_invoice_becomes_paid(self):
        data = self.data[self.company]
        self.partner.with_company(self.company).property_account_receivable_id = data["receivable"]
        product = self.env["product.product"].create({"name": "Mig69 product", "type": "service"})
        invoice = self.env["account.move"].with_company(self.company).create({
            "move_type": "out_invoice", "partner_id": self.partner.id,
            "company_id": self.company.id, "currency_id": self.vef.id,
            "invoice_date": fields.Date.today(), "date": fields.Date.today(),
            "invoice_line_ids": [Command.create({
                "name": "Mig69 line", "product_id": product.id,
                "quantity": 1.0, "price_unit": 100.0,
                "account_id": data["other"].id, "tax_ids": [Command.clear()],
            })],
        })
        # Without this context key action_post only opens the confirmation wizard.
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")
        invoice_line = invoice.line_ids.filtered(lambda l: l.account_id == data["receivable"])
        self.assertTrue(invoice_line)
        payment_line = self._entry(self.company, False, amount=invoice.amount_total)
        (invoice_line + payment_line).reconcile()
        partial = self.env["account.partial.reconcile"].search(
            [("debit_move_id", "=", invoice_line.id)])
        self.assertEqual(len(partial), 1)
        self._diverge(partial, invoice_line + payment_line)
        self._run()
        invoice = invoice.browse(invoice.id)
        self.assertTrue(invoice.line_ids.filtered(lambda l: l.id == invoice_line.id).reconciled)
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def test_tax_locked_period_is_not_touched(self):
        debit_line, credit_line, partial = self._paid_pair(self.company)
        self._diverge(partial, debit_line + credit_line)
        before = self._partial_values(partial)
        self.company.tax_lock_date = fields.Date.today()
        self._run()
        self.assertEqual(self._partial_values(partial), before)
        self.assertFalse(debit_line.browse(debit_line.id).reconciled)

    def test_fiscalyear_locked_period_is_not_touched(self):
        debit_line, credit_line, partial = self._paid_pair(self.company)
        self._diverge(partial, debit_line + credit_line)
        before = self._partial_values(partial)
        self.company.fiscalyear_lock_date = fields.Date.today()
        self._run()
        self.assertEqual(self._partial_values(partial), before)
        self.assertFalse(debit_line.browse(debit_line.id).reconciled)

    def test_lock_date_of_one_company_does_not_block_the_other(self):
        locked = self._paid_pair(self.company)
        unlocked = self._paid_pair(self.other_company)
        self._diverge(locked[2], locked[0] + locked[1])
        self._diverge(unlocked[2], unlocked[0] + unlocked[1])
        locked_before = self._partial_values(locked[2])
        self.company.tax_lock_date = fields.Date.today()
        self._run()
        self.assertEqual(self._partial_values(locked[2]), locked_before)
        amount, debit_currency, credit_currency = self._partial_values(unlocked[2])
        self.assertEqual(debit_currency, amount)
        self.assertEqual(credit_currency, amount)

    def test_partial_in_other_currency_is_not_touched(self):
        debit_line, credit_line, partial = self._paid_pair(
            self.company, currency=self.usd, amount_currency=2.0)
        self.assertEqual(partial.debit_currency_id, self.usd)
        self.env.flush_all()
        self.env.cr.execute(
            """UPDATE account_partial_reconcile
                  SET debit_amount_currency = %(value)s, credit_amount_currency = %(value)s
                WHERE id = %(id)s""", {"value": DIVERGENT_AMOUNT, "id": partial.id})
        self.env.invalidate_all()
        before = self._partial_values(partial)
        self._run()
        self.assertEqual(self._partial_values(partial), before)

    def test_is_idempotent(self):
        debit_line, credit_line, partial = self._paid_pair(self.company)
        self._diverge(partial, debit_line + credit_line)
        self._run()
        first = self._partial_values(partial)
        self._run()
        self.assertEqual(self._partial_values(partial), first)
