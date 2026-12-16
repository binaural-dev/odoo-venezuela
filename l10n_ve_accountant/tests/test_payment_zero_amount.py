from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_accountant_payment_zero")
class TestPaymentZeroAmount(TransactionCase):

    def _create_payment(self, amount):
        partner = self.env["res.partner"].create({"name": "Partner Zero Amount"})
        journal = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.env.company.id)],
            limit=1,
        )
        return self.env["account.payment"].create(
            {
                "payment_type": "inbound",
                "partner_type": "customer",
                "partner_id": partner.id,
                "journal_id": journal.id,
                "amount": amount,
            }
        )

    def test_post_zero_amount_raises(self):
        payment = self._create_payment(0.0)
        with self.assertRaises(UserError):
            payment.action_post()
        self.assertEqual(payment.state, "draft")

    def test_post_positive_amount_ok(self):
        payment = self._create_payment(100.0)
        payment.action_post()
        self.assertNotEqual(payment.state, "draft")

    def test_post_zero_amount_from_pos_is_exempt(self):
        """El cierre de sesión POS agrupa pagos por neto y puede netear 0."""
        payment = self._create_payment(0.0)
        payment.with_context(from_pos=True).action_post()
        self.assertNotEqual(payment.state, "draft")


@tagged("post_install", "-at_install", "l10n_ve_accountant_payment_zero")
class TestPaymentRegisterZeroAmountWriteoff(TransactionCase):
    """Wizard de registro de pago con importe 0.0: solo se admite cuando salda
    todo el residual como diferencia ("Marcar como pagado en su totalidad"),
    p. ej. el centimo que deja el redondeo de una retencion."""

    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.partner = self.env["res.partner"].create({"name": "Partner Zero Writeoff"})
        self.account_bank = self.env["account.account"].create({
            "name": "Bank PZW",
            "code": "100902",
            "account_type": "asset_cash",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.account_income = self.env["account.account"].create({
            "name": "Income PZW",
            "code": "400902",
            "account_type": "income",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.account_writeoff = self.env["account.account"].create({
            "name": "Writeoff PZW",
            "code": "700902",
            "account_type": "expense",
            "company_ids": [(6, 0, [self.company.id])],
        })
        self.bank_journal = self.env["account.journal"].with_context(chart_template_load=True).create({
            "name": "Bank PZW",
            "code": "BPZW",
            "type": "bank",
            "company_id": self.company.id,
            "default_account_id": self.account_bank.id,
        })
        for line in (
            self.bank_journal.inbound_payment_method_line_ids
            | self.bank_journal.outbound_payment_method_line_ids
        ).filtered(lambda l: not l.payment_account_id):
            line.payment_account_id = self.account_bank
        self.sale_journal = self.env["account.journal"].create({
            "name": "Sale PZW",
            "code": "SPZW",
            "type": "sale",
            "company_id": self.company.id,
            "default_account_id": self.account_income.id,
        })
        self.product = self.env["product.product"].create({
            "name": "Product PZW",
            "type": "service",
            "list_price": 100,
            "taxes_id": [(5, 0, 0)],
        })
        self.today = fields.Date.context_today(self.env["account.payment"])
        self.invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "invoice_date": self.today,
            "invoice_date_display": self.today,
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 100.0,
                "account_id": self.account_income.id,
                "tax_ids": [(5, 0, 0)],
            })],
        })
        self.invoice.with_context(move_action_post_alert=True).action_post()
        # Pago parcial que deja un centimo pendiente.
        self._wizard(amount=99.99, payment_difference_handling="open").action_create_payments()
        self.assertTrue(self.invoice.currency_id.compare_amounts(self.invoice.amount_residual, 0.01) == 0)

    def _wizard(self, **vals):
        return self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=self.invoice.ids,
        ).create({"journal_id": self.bank_journal.id, "payment_date": self.today, **vals})

    def test_zero_amount_full_writeoff_settles_the_invoice(self):
        wizard = self._wizard(
            amount=0.0,
            payment_difference_handling="reconcile",
            writeoff_account_id=self.account_writeoff.id,
        )
        self.assertTrue(wizard.currency_id.compare_amounts(wizard.payment_difference, 0.01) == 0)
        wizard.action_create_payments()
        self.assertIn(self.invoice.payment_state, ("paid", "in_payment"))
        self.assertTrue(self.invoice.currency_id.is_zero(self.invoice.amount_residual))
        payment = self.invoice.matched_payment_ids.filtered(lambda p: p.currency_id.is_zero(p.amount))
        self.assertEqual(len(payment), 1)
        self.assertNotEqual(payment.state, "draft")
        writeoff = payment.move_id.line_ids.filtered(lambda l: l.account_id == self.account_writeoff)
        self.assertTrue(writeoff.currency_id.compare_amounts(writeoff.amount_currency, 0.01) == 0)

    def test_zero_amount_keep_open_is_rejected(self):
        wizard = self._wizard(amount=0.0, payment_difference_handling="open")
        with self.assertRaisesRegex(UserError, "amount to pay cannot be 0.0"):
            wizard.action_create_payments()
        self.assertTrue(self.invoice.currency_id.compare_amounts(self.invoice.amount_residual, 0.01) == 0)
