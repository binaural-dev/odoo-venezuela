from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.l10n_ve_stock_account.tests.common import StockAccountTestCommon


@tagged("post_install", "-at_install", "l10n_ve_donation")
class TestDonationCreditNoteRegression(StockAccountTestCommon):
    """Ticket #13965: `l10n_ve_invoice` validates, when a credit note
    (out_refund) is posted, that it doesn't use a product absent on the
    invoice it reverses nor credit more than it. `l10n_ve_donation.
    _reverse_moves()` builds exactly that kind of credit note, but always
    with a dedicated donation product, never the product of the original
    invoice -- so it is exempted through `is_donation` (see
    `_l10n_ve_skip_refund_origin_validation()`). This is the regression
    Manuel Guerrero's review (16 ago 2026) flagged as missing.

    Covers: REQ-DON-012, REQ-DON-013, REQ-DON-033.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.expense_account = cls.env["account.account"].search(
            [("account_type", "=", "expense"), ("company_ids", "in", cls.company.ids)],
            limit=1,
        ) or cls.env["account.account"].create({
            "name": "Donation Expense Test",
            "code": "DONTEST01",
            "account_type": "expense",
        })
        cls.company.donation_account_id = cls.expense_account.id

        # An income account is required on the invoice-line's product so
        # the generated `account.move.line` has a non-null `account_id`
        # (a minimal database has no default income account to fall back
        # on via the product category).
        cls.income_account = cls.env["account.account"].search(
            [("account_type", "=", "income"), ("company_ids", "in", cls.company.ids)],
            limit=1,
        ) or cls.env["account.account"].create({
            "name": "Donation Credit Note Test Income",
            "code": "DONCNINC01",
            "account_type": "income",
            "company_ids": [Command.set([cls.company.id])],
        })

        cls.donation_product = cls.env["product.template"].create({
            "name": "Producto de Donación",
            "type": "service",
            "is_donation_product": True,
            "property_account_income_id": cls.income_account.id,
        })

        cls.regular_product = cls.env["product.product"].create({
            "name": "Producto Regular",
            "type": "service",
            "property_account_income_id": cls.income_account.id,
        })

        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.company.id)], limit=1
        ) or cls.env["account.journal"].create({
            "name": "Donation Credit Note Test Journal",
            "type": "sale",
            "code": "DONCNJ",
            "company_id": cls.company.id,
        })

    def _create_donation_invoice(self):
        company_partner = self.company.partner_id
        return self.env["account.move"].create({
            "move_type": "out_invoice",
            "is_donation": True,
            "partner_id": company_partner.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "invoice_date_display": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.regular_product.id,
                    "quantity": 1,
                    "price_unit": 100.0,
                })
            ],
        })

    def _create_donation_credit_note(self, invoice, is_donation, price_unit):
        return self.env["account.move"].create({
            "move_type": "out_refund",
            "is_donation": is_donation,
            "partner_id": self.company.partner_id.id,
            "journal_id": self.journal.id,
            "reversed_entry_id": invoice.id,
            "invoice_date": fields.Date.today(),
            "invoice_date_display": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.donation_product.product_variant_ids[:1].id,
                    "quantity": 1,
                    "price_unit": price_unit,
                })
            ],
        })

    def _post_donation_invoice(self, invoice):
        """Posting a donation invoice: the first `action_post()` stops at
        the `l10n_ve_accountant` alert wizard (it returns an action and
        posts nothing); the wizard calls it again with the context key."""
        result = invoice.action_post()
        self.assertIsInstance(result, dict)
        self.assertEqual(invoice.state, "draft")
        invoice.with_context(move_action_post_alert=True).action_post()

    def test_donation_reversal_creates_credit_note_with_donation_product(self):
        """Fix: the automatic reversal must succeed even though the credit
        note's product (donation product) differs from the invoice's
        product (regular product). The credit note is posted in the same
        call, with no `l10n_ve_skip_refund_origin_validation` key in the
        context: only `is_donation` keeps it exempt."""
        invoice = self._create_donation_invoice()
        self._post_donation_invoice(invoice)

        credit_note = self.env["account.move"].search([
            ("reversed_entry_id", "=", invoice.id),
            ("move_type", "=", "out_refund"),
        ], limit=1)

        self.assertTrue(credit_note, "The donation invoice was not auto-reversed into a credit note.")
        self.assertEqual(
            credit_note.invoice_line_ids.mapped("product_id"),
            self.donation_product.product_variant_ids,
        )
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(credit_note.state, "posted")

    def test_donation_credit_note_mirrors_the_invoice_amounts(self):
        """The automatic credit note must carry the amounts of the invoice:
        the same total, a tax line and a receivable line. Created with
        `skip_invoice_sync` the core generated neither the tax nor the
        payment term line and the credit note stayed at zero."""
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "is_donation": True,
            "partner_id": self.company.partner_id.id,
            "journal_id": self.journal.id,
            "invoice_date": fields.Date.today(),
            "invoice_date_display": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.regular_product.id,
                    "quantity": 2,
                    "price_unit": 100.0,
                    "tax_ids": [Command.set(self.sale_tax.ids)],
                })
            ],
        })
        self._post_donation_invoice(invoice)
        credit_note = self.env["account.move"].search([
            ("reversed_entry_id", "=", invoice.id),
            ("move_type", "=", "out_refund"),
        ], limit=1)

        self.assertTrue(invoice.amount_total)
        self.assertEqual(credit_note.amount_untaxed, invoice.amount_untaxed)
        self.assertEqual(credit_note.amount_tax, invoice.amount_tax)
        self.assertEqual(credit_note.amount_total, invoice.amount_total)
        self.assertEqual(
            sorted(credit_note.line_ids.mapped("display_type")),
            ["payment_term", "product", "tax"],
        )
        receivable = credit_note.line_ids.filtered(lambda l: l.display_type == "payment_term")
        invoice_receivable = invoice.line_ids.filtered(lambda l: l.display_type == "payment_term")
        # `balance` is in the company currency, `amount_total` in the one of
        # the document: the receivable lines are compared with each other.
        self.assertEqual(receivable.balance, -invoice_receivable.balance)
        self.assertEqual(sum(credit_note.line_ids.mapped("balance")), 0.0)

    def test_donation_credit_note_of_a_foreign_currency_invoice(self):
        # REQ-DON-033
        """The invoice of a donation in dollars is reversed by a credit note
        in dollars: the note takes the currency of the invoice. The core takes
        the currency of a new note from the pricelist of the customer (here in
        bolivars), not from the invoice it reverses: the note credited 100 Bs
        for a 100 USD invoice and left the invoice unpaid."""
        pricelist_vef = self.env["product.pricelist"].create(
            {"name": "Bolivars pricelist", "currency_id": self.currency_vef.id}
        )
        self.company.partner_id.property_product_pricelist = pricelist_vef
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "is_donation": True,
            "partner_id": self.company.partner_id.id,
            "journal_id": self.journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_date": fields.Date.today(),
            "invoice_date_display": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.regular_product.id,
                    "quantity": 1,
                    "price_unit": 100.0,
                })
            ],
        })
        self._post_donation_invoice(invoice)
        credit_note = self.env["account.move"].search([
            ("reversed_entry_id", "=", invoice.id),
            ("move_type", "=", "out_refund"),
        ], limit=1)

        # Control: a note created without telling its currency takes the one
        # of the pricelist, which is what the donation reversal must prevent.
        control = self.env["account.move"].with_context(check_move_validity=False).create({
            "move_type": "out_refund",
            "journal_id": invoice.journal_id.id,
            "partner_id": invoice.partner_id.id,
            "reversed_entry_id": invoice.id,
            "is_donation": True,
            "invoice_date": invoice.invoice_date,
            "invoice_line_ids": invoice.product_line_donation(),
        })
        self.assertEqual(control.currency_id, self.currency_vef)

        self.assertEqual(credit_note.currency_id, self.currency_usd)
        # The amounts are the ones of the invoice (with its taxes), in dollars.
        self.assertEqual(invoice.amount_untaxed, 100.0)
        self.assertEqual(credit_note.amount_total, invoice.amount_total)
        self.assertEqual(credit_note.state, "posted")
        # The balances (in bolivars) of both documents offset each other and
        # the invoice is left with nothing to collect.
        self.assertAlmostEqual(
            credit_note.amount_total_signed, -invoice.amount_total_signed, places=2
        )
        self.assertEqual(invoice.amount_residual, 0.0)
        self.assertEqual(invoice.payment_state, "reversed")

    def test_donation_credit_note_keeps_the_pricelist_of_the_invoice(self):
        # REQ-DON-033
        """The invoice of a donation and its automatic credit note have the
        same pricelist and currency, whatever the pricelist of the customer:
        `account_invoice_pricelist` asks a sales document to have the currency
        of its pricelist, and the note took the pricelist of the customer while
        it took the currency of the invoice. The module skips that check in
        the tests (`config["test_enable"]`): `force_check_currecy` turns it on."""
        partner = self.company.partner_id
        pricelists = {
            currency: self.env["product.pricelist"].create(
                {"name": f"Pricelist {currency.name}", "currency_id": currency.id}
            )
            for currency in (self.currency_vef, self.currency_usd)
        }
        for customer_currency, invoice_currency in (
            (self.currency_vef, self.currency_usd),
            (self.currency_usd, self.currency_vef),
            (self.currency_usd, self.currency_usd),
            (self.currency_vef, self.currency_vef),
        ):
            with self.subTest(customer=customer_currency.name, invoice=invoice_currency.name):
                partner.property_product_pricelist = pricelists[customer_currency]
                invoice = self.env["account.move"].create({
                    "move_type": "out_invoice",
                    "is_donation": True,
                    "partner_id": partner.id,
                    "journal_id": self.journal.id,
                    "currency_id": invoice_currency.id,
                    "pricelist_id": pricelists[invoice_currency].id,
                    "invoice_date": fields.Date.today(),
                    "invoice_date_display": fields.Date.today(),
                    "invoice_line_ids": [
                        Command.create({
                            "product_id": self.regular_product.id,
                            "quantity": 1,
                            "price_unit": 100.0,
                        })
                    ],
                })
                self.assertIsInstance(
                    invoice.with_context(force_check_currecy=True).action_post(), dict
                )
                invoice.with_context(move_action_post_alert=True, force_check_currecy=True).action_post()
                credit_note = self.env["account.move"].search([
                    ("reversed_entry_id", "=", invoice.id),
                    ("move_type", "=", "out_refund"),
                ], limit=1)
                self.assertEqual(credit_note.state, "posted")
                self.assertEqual(credit_note.currency_id, invoice_currency)
                self.assertEqual(credit_note.pricelist_id, invoice.pricelist_id)
                self.assertEqual(invoice.payment_state, "reversed")

    def test_donation_credit_note_keeps_the_subsidiary_of_the_invoice(self):
        """The automatic credit note of a donation invoice keeps the subsidiary
        and journal of the invoice even when the user has a different default
        subsidiary, and its journal items carry that same subsidiary analytic
        account. Skipped when `binaural_subsidiary` is not installed."""
        if "account_analytic_id" not in self.env["account.move"]._fields:
            self.skipTest("binaural_subsidiary is not installed.")

        plan = self.env["account.analytic.plan"].create({"name": "Donation Subsidiaries Test"})
        sub_vals = {
            "is_subsidiary": True,
            "plan_id": plan.id,
            "company_id": self.company.id,
        }
        caracas = self.env["account.analytic.account"].create({"name": "Caracas Test", **sub_vals})
        valencia = self.env["account.analytic.account"].create({"name": "Valencia Test", **sub_vals})

        if "subsidiary_id" in self.env["stock.warehouse"]._fields:
            self.env["stock.warehouse"].search([
                ("company_id", "=", self.company.id),
                ("subsidiary_id", "=", False),
            ]).write({"subsidiary_id": caracas.id})
        self.company.subsidiary = True

        self.env.user.group_ids |= self.env.ref("analytic.group_analytic_accounting")
        journal_model = self.env["account.journal"].with_company(self.company)
        journal_caracas = journal_model.create({
            "name": "Venta Caracas Test",
            "type": "sale",
            "code": "DVCS",
            "company_id": self.company.id,
            "subsidiary_id": caracas.id,
            "default_account_id": self.income_account.id,
        })
        journal_valencia = journal_model.create({
            "name": "Venta Valencia Test",
            "type": "sale",
            "code": "DVVL",
            "company_id": self.company.id,
            "subsidiary_id": valencia.id,
            "default_account_id": self.income_account.id,
        })

        operator = self.env["res.users"].create({
            "name": "Donation Subsidiary Operator",
            "login": "donation_subsidiary_operator_90095",
            "company_id": self.company.id,
            "company_ids": [Command.set(self.company.ids)],
            "subsidiary_id": caracas.id,
            "group_ids": [
                Command.set([
                    self.env.ref("account.group_account_user").id,
                    self.env.ref("analytic.group_analytic_accounting").id,
                ])
            ],
        })
        for subsidiary in caracas | valencia:
            self.env["res.users.subsidiary"].create({
                "user_id": operator.id,
                "company_id": self.company.id,
                "subsidiary_id": subsidiary.id,
            })

        operator_env = self.env(
            user=operator,
            context=dict(self.env.context, allowed_company_ids=self.company.ids),
        )

        # Control: a Valencia-journal credit note with the default subsidiary of
        # a Caracas user fails the subsidiary constraint. The default is passed:
        # `binaural_subsidiary_pos` replaces a missing one with the journal's.
        self.assertEqual(operator_env["account.move"]._default_subsidiary_id(), caracas.id)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            operator_env["account.move"].with_context(check_move_validity=False).create({
                "move_type": "out_refund",
                "journal_id": journal_valencia.id,
                "account_analytic_id": caracas.id,
                "partner_id": self.company.partner_id.id,
                "is_donation": True,
                "invoice_date": fields.Date.today(),
                "invoice_date_display": fields.Date.today(),
            })

        for subsidiary, journal in ((valencia, journal_valencia), (caracas, journal_caracas)):
            with self.subTest(subsidiary=subsidiary.name):
                invoice = operator_env["account.move"].create({
                    "move_type": "out_invoice",
                    "is_donation": True,
                    "partner_id": self.company.partner_id.id,
                    "journal_id": journal.id,
                    "account_analytic_id": subsidiary.id,
                    "invoice_date": fields.Date.today(),
                    "invoice_date_display": fields.Date.today(),
                    "invoice_line_ids": [
                        Command.create({
                            "product_id": self.regular_product.id,
                            "quantity": 1,
                            "price_unit": 100.0,
                            "tax_ids": [Command.set(self.sale_tax.ids)],
                        })
                    ],
                })
                self._post_donation_invoice(invoice)
                credit_note = operator_env["account.move"].search([
                    ("reversed_entry_id", "=", invoice.id),
                    ("move_type", "=", "out_refund"),
                ], limit=1)

                self.assertEqual(invoice.state, "posted")
                self.assertTrue(credit_note)
                self.assertEqual(credit_note.state, "posted")
                self.assertEqual(credit_note.account_analytic_id, subsidiary)
                self.assertEqual(credit_note.journal_id, journal)
                self.assertEqual(invoice.payment_state, "reversed")

                other = caracas if subsidiary == valencia else valencia
                analytic_lines = credit_note.line_ids.filtered(
                    lambda line: line.display_type not in ("line_section", "line_note", "line_subsection")
                )
                self.assertTrue(analytic_lines)
                for line in analytic_lines:
                    distribution = line.analytic_distribution or {}
                    account_keys = {
                        part.strip()
                        for key in distribution
                        for part in key.split(",")
                    }
                    self.assertIn(str(subsidiary.id), account_keys)
                    self.assertNotIn(str(other.id), account_keys)

    def test_donation_credit_note_posted_later_without_context_key(self):
        """A donation credit note left in draft (e.g. created by
        `_reverse_moves`) is posted later, in a separate call that no
        longer carries any context key. `is_donation` alone must keep it
        exempt from the origin validation, which runs at posting time."""
        invoice = self._create_donation_invoice()
        self._post_donation_invoice(invoice)
        credit_note = self.env["account.move"].search([
            ("reversed_entry_id", "=", invoice.id),
            ("move_type", "=", "out_refund"),
        ], limit=1)
        credit_note.button_draft()
        self.assertEqual(credit_note.state, "draft")

        credit_note._post(soft=False)
        self.assertEqual(credit_note.state, "posted")

    def test_reverse_moves_without_default_values(self):
        """`_reverse_moves()` builds the credit note even when the caller
        passes no `default_values_list`."""
        invoice = self._create_donation_invoice()
        self._post_donation_invoice(invoice)
        credit_note = invoice._reverse_moves()
        self.assertEqual(credit_note.move_type, "out_refund")
        self.assertTrue(credit_note.is_donation)
        self.assertEqual(credit_note.reversed_entry_id, invoice)

    def test_reverse_moves_of_a_mixed_batch_reverses_every_invoice(self):
        """A batch with a donation invoice and a regular one: the donation
        invoice gets its donation credit note and the regular one is
        reversed by the standard flow (it used to be skipped silently)."""
        donation_invoice = self._create_donation_invoice()
        self._post_donation_invoice(donation_invoice)
        regular_invoice = self._create_donation_invoice()
        regular_invoice.is_donation = False
        regular_invoice.action_post()
        regular_invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(regular_invoice.state, "posted")

        reversed_moves = (donation_invoice | regular_invoice)._reverse_moves(
            [{"ref": "Donation reversal"}, {"ref": "Regular reversal"}]
        )

        self.assertEqual(len(reversed_moves), 2)
        donation_note = reversed_moves.filtered(lambda m: m.reversed_entry_id == donation_invoice)
        regular_note = reversed_moves.filtered(lambda m: m.reversed_entry_id == regular_invoice)
        self.assertEqual(len(donation_note), 1)
        self.assertTrue(donation_note.is_donation)
        self.assertEqual(
            donation_note.invoice_line_ids.mapped("product_id"),
            self.donation_product.product_variant_ids,
        )
        self.assertEqual(len(regular_note), 1)
        self.assertFalse(regular_note.is_donation)
        self.assertEqual(regular_note.move_type, "out_refund")
        self.assertEqual(regular_note.ref, "Regular reversal")
        self.assertEqual(
            regular_note.invoice_line_ids.mapped("product_id"), self.regular_product
        )

    def test_is_donation_exempts_credit_note_from_origin_validation(self):
        """Guard: proves *why* the `is_donation` exemption is necessary.
        The same credit note, crediting more than the origin invoice with
        a product the invoice never had, is rejected at posting time when
        it is not a donation, and accepted when it is."""
        invoice = self._create_donation_invoice()
        self._post_donation_invoice(invoice)

        regular_credit_note = self._create_donation_credit_note(
            invoice, is_donation=False, price_unit=150.0
        )
        with self.assertRaises(ValidationError):
            regular_credit_note._post(soft=False)

        donation_credit_note = self._create_donation_credit_note(
            invoice, is_donation=True, price_unit=150.0
        )
        donation_credit_note._post(soft=False)
        self.assertEqual(donation_credit_note.state, "posted")

    def _credit_notes_of(self, invoice):
        return self.env["account.move"].search([
            ("reversed_entry_id", "=", invoice.id),
            ("move_type", "=", "out_refund"),
        ])

    def test_setting_is_active_by_default(self):
        """Ticket #90705: existing and new companies keep today's flow."""
        self.assertTrue(self.company.donation_auto_credit_note)
        self.assertTrue(self.env["res.company"].create({"name": "New Co"}).donation_auto_credit_note)

    def test_setting_active_creates_paid_credit_note(self):
        """Ticket #90705 (regression): with the setting on, the credit note is
        created and reverses the invoice."""
        self.company.donation_auto_credit_note = True
        invoice = self._create_donation_invoice()
        self._post_donation_invoice(invoice)
        self.assertEqual(len(self._credit_notes_of(invoice)), 1)
        self.assertEqual(invoice.payment_state, "reversed")
        self.assertEqual(invoice.amount_residual, 0.0)

    def test_setting_off_keeps_only_the_open_invoice(self):
        """Ticket #90705: with the setting off there is no credit note and the
        receivable stays open."""
        self.company.donation_auto_credit_note = False
        invoice = self._create_donation_invoice()
        self._post_donation_invoice(invoice)
        self.assertEqual(invoice.state, "posted")
        self.assertFalse(self._credit_notes_of(invoice))
        self.assertEqual(invoice.payment_state, "not_paid")
        self.assertEqual(invoice.amount_residual, invoice.amount_total)
