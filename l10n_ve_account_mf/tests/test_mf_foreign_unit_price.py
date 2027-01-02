from odoo import Command
from odoo.tests import TransactionCase, freeze_time, tagged
from odoo.tools import float_round

RATE = 849.564  # Bs per USD


@tagged("post_install", "-at_install", "l10n_ve_account_mf")
@freeze_time("2026-12-29 12:00:00")
class TestMfForeignUnitPrice(TransactionCase):
    """Company in USD that prints on a fiscal machine (ticket 16962): its
    entry in Bs is valued from the unit price the machine prints."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usd = cls.env.ref("base.USD")
        cls.vef = cls.env.ref("base.VEF")
        (cls.usd | cls.vef).active = True
        cls.ve = cls.env.ref("base.ve")
        cls.env["decimal.precision"].search(
            [("name", "=", "Foreign Product Price")]
        ).digits = 2
        cls.company = cls._new_company("MF USD")
        cls.partner = cls.env["res.partner"].create({"name": "MF customer", "company_id": False})
        cls.product = cls.env["product.product"].create({
            "name": "MF product", "type": "service", "company_id": False,
        })
        cls._setup_company(cls.company)

    @classmethod
    def _new_company(cls, name, parent=False):
        vals = {"name": name, "country_id": cls.ve.id}
        if parent:
            vals["parent_id"] = parent.id
        else:
            vals["currency_id"] = cls.usd.id
        company = cls.env["res.company"].create(vals)
        company.write({
            "foreign_currency_id": cls.vef.id,
            "account_fiscal_country_id": cls.ve.id,
            "tax_calculation_rounding_method": "round_globally",
            "invoice_print_type": "fiscal",
            "mf_flag_21": "00",
        })
        cls.env.user.company_ids |= company
        return company

    @classmethod
    def _setup_company(cls, company):
        """Rate, accounts, taxes and journals of a root company."""
        env = cls.env(context=dict(cls.env.context, allowed_company_ids=company.ids))
        env["res.currency.rate"].create({
            "name": "2026-12-29",
            "currency_id": cls.vef.id,
            "company_rate": RATE,
            "company_id": company.id,
        })

        def account(code, name, account_type, reconcile=False):
            return env["account.account"].create({
                "code": code, "name": name, "account_type": account_type,
                "reconcile": reconcile, "company_ids": [Command.set(company.ids)],
            })

        cls.receivable = account("129901", "MF receivable", "asset_receivable", True)
        cls.income = account("409901", "MF income", "income")
        cls.tax_account = account("209901", "MF tax", "liability_current")
        cls.bank_account = account("109901", "MF bank", "asset_cash")
        cls.partner.with_company(company).property_account_receivable_id = cls.receivable
        group = env["account.tax.group"].create({
            "name": "MF VAT", "company_id": company.id, "country_id": cls.ve.id,
        })

        def tax(name, amount, include, code):
            lines = [
                Command.create({"repartition_type": "base"}),
                Command.create({"repartition_type": "tax", "account_id": cls.tax_account.id}),
            ]
            return env["account.tax"].create({
                "name": name, "amount": amount, "type_tax_use": "sale",
                "company_id": company.id, "country_id": cls.ve.id, "tax_group_id": group.id,
                "price_include_override": include, "fiscal_code": code,
                "invoice_repartition_line_ids": lines, "refund_repartition_line_ids": lines,
            })

        cls.included = tax("MF 16 included", 16, "tax_included", 1)
        cls.excluded = tax("MF 16 excluded", 16, "tax_excluded", 1)
        cls.journal = env["account.journal"].create({
            "name": "MF sales", "code": "MFSAL", "type": "sale",
            "company_id": company.id, "default_account_id": cls.income.id,
        })
        cls.bank = env["account.journal"].create({
            "name": "MF bank", "code": "MFBNK", "type": "bank", "company_id": company.id,
            "currency_id": cls.vef.id, "default_account_id": cls.bank_account.id,
        })
        company.write({
            "currency_exchange_journal_id": env["account.journal"].create({
                "name": "MF exchange", "code": "MFEXC", "type": "general",
                "company_id": company.id,
            }).id,
            "income_currency_exchange_account_id": account(
                "409902", "MF exchange gain", "income_other").id,
            "expense_currency_exchange_account_id": account(
                "509902", "MF exchange loss", "expense").id,
        })
        (cls.bank.inbound_payment_method_line_ids
         | cls.bank.outbound_payment_method_line_ids).payment_account_id = cls.bank_account

    def _invoice(self, tax, quantity=1000.0, price=11.21, discount=0.0, company=None, currency=None):
        company = company or self.company
        currency = currency or self.usd
        env = self.env(context=dict(
            self.env.context, allowed_company_ids=(company | self.company).ids,
        ))
        vals = {
            "move_type": "out_invoice",
            "company_id": company.id,
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": currency.id,
            "invoice_date": "2026-12-29",
            "date": "2026-12-29",
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": quantity,
                "price_unit": price,
                "discount": discount,
                "account_id": self.income.id,
                "tax_ids": [Command.set(tax.ids)],
            })],
        }
        return self._post(env["account.move"].create(vals))

    def _post(self, move):
        move.with_context(move_action_post_alert=True).action_post()
        return move

    def _bs(self, move):
        """(base, tax, total) in Bs of the posted entry."""
        def amount(display_type):
            lines = move.line_ids.filtered(lambda line: line.display_type == display_type)
            return sum(lines.mapped("foreign_balance")) * move.direction_sign

        return tuple(
            float_round(value, precision_digits=2)
            for value in (amount("product"), amount("tax"), -amount("payment_term"))
        )

    def _assert_bs(self, move, expected):
        for value, wanted in zip(self._bs(move), expected):
            self.assertAlmostEqual(value, wanted, places=2)
        self.assertAlmostEqual(sum(move.line_ids.mapped("foreign_balance")), 0.0, places=2)
        totals = move.tax_totals
        self.assertAlmostEqual(totals["base_amount_foreign_currency"], expected[0], places=2)
        self.assertAlmostEqual(totals["tax_amount_foreign_currency"], expected[1], places=2)
        self.assertAlmostEqual(totals["total_amount_foreign_currency"], expected[2], places=2)

    def test_01_entry_matches_the_machine(self):
        """1,000 x 11.21 USD, VAT included: 9,523.61 x 1,000, not 9,523,612.44."""
        move = self._invoice(self.included)
        self.assertAlmostEqual(move.invoice_line_ids.foreign_price, 11.21 * RATE, places=6)
        self._assert_bs(move, (8210008.62, 1313601.38, 9523610.00))
        self.assertEqual(move._mf_build_invoice_lines()[0]["price_unit"], 9523.61)
        self.assertAlmostEqual(move.amount_total, 11210.00, places=2)

    def test_02_tax_excluded(self):
        self._assert_bs(self._invoice(self.excluded), (9523610.00, 1523777.60, 11047387.60))

    def test_03_discount_is_applied_before_rounding(self):
        """The machine receives the net price: 8,571.25, not 9,523.61 x 0.9."""
        move = self._invoice(self.included, discount=10.0)
        self.assertEqual(move._mf_build_invoice_lines()[0]["price_unit"], 8571.25)
        self._assert_bs(move, (7389008.62, 1182241.38, 8571250.00))

    def test_04_decimals_follow_flag_21(self):
        self.company.mf_flag_21 = "02"
        move = self._invoice(self.included)
        self.assertEqual(move._mf_build_invoice_lines()[0]["price_unit"], 9523.6124)
        self._assert_bs(move, (8210010.69, 1313601.71, 9523612.40))

    def test_05_credit_note_cancels_the_invoice(self):
        move = self._invoice(self.included)
        credit_note = self._post(move._reverse_moves([{"invoice_date": "2026-12-29"}]))
        self._assert_bs(credit_note, (8210008.62, 1313601.38, 9523610.00))
        lines = (move | credit_note).line_ids.filtered(
            lambda line: line.display_type == "payment_term"
        )
        self.assertTrue(all(lines.mapped("reconciled")))
        self.assertAlmostEqual(sum(lines.mapped("foreign_balance")), 0.0, places=2)

    def _pay_in_bs(self, move, amount):
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=move.ids,
            allowed_company_ids=self.company.ids,
        ).create({
            "journal_id": self.bank.id,
            "currency_id": self.vef.id,
            "payment_date": "2026-12-29",
            "amount": amount,
        })
        wizard._create_payments()

    def _assert_closed(self, move):
        """Nothing is left open in USD or in Bs, exchange entries included."""
        self.assertEqual(move.payment_state, "paid")
        self.assertAlmostEqual(move.amount_residual, 0.0, places=2)
        lines = move.line_ids.filtered(lambda line: line.display_type == "payment_term")
        partials = lines.matched_credit_ids
        lines |= partials.credit_move_id | partials.exchange_move_id.line_ids.filtered(
            lambda line: line.account_id == self.receivable
        )
        self.assertTrue(all(lines.mapped("reconciled")))
        self.assertAlmostEqual(sum(lines.mapped("balance")), 0.0, places=2)
        self.assertAlmostEqual(sum(lines.mapped("foreign_balance")), 0.0, places=2)

    def test_06_paying_the_printed_total_closes_the_invoice(self):
        move = self._invoice(self.included)
        self._pay_in_bs(move, 9523610.00)
        self._assert_closed(move)

    def test_06b_paying_the_usd_total_at_the_rate_closes_the_invoice(self):
        """The payment wizard proposes 11,210.00 USD x the rate, 2.44 Bs more:
        the exchange difference entry takes them."""
        move = self._invoice(self.included)
        self._pay_in_bs(move, 9523612.44)
        self._assert_closed(move)

    def test_07_free_form_keeps_the_exact_price(self):
        self.company.invoice_print_type = "free"
        self._assert_bs(self._invoice(self.included), (8210010.72, 1313601.72, 9523612.44))

    def test_08_invoice_in_bs_is_not_converted(self):
        move = self._invoice(self.included, price=9523.61, currency=self.vef)
        self.assertFalse(move._mf_foreign_unit_valued())
        self._assert_bs(move, (8210008.62, 1313601.38, 9523610.00))

    def test_09_branch_and_independent_company(self):
        """Each company follows its own print type."""
        branch = self._new_company("MF USD branch", parent=self.company)
        self.partner.with_company(branch).property_account_receivable_id = self.receivable
        self.company.invoice_print_type = "free"
        self._assert_bs(
            self._invoice(self.included, company=branch), (8210008.62, 1313601.38, 9523610.00)
        )
        self._assert_bs(self._invoice(self.included), (8210010.72, 1313601.72, 9523612.44))
        other = self._new_company("MF USD independent")
        self._setup_company(other)
        self._assert_bs(
            self._invoice(self.included, company=other), (8210008.62, 1313601.38, 9523610.00)
        )
