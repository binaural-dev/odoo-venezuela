import logging

from freezegun import freeze_time

from odoo import Command
from odoo.tests import tagged

from .test_multi_currency_rounding import TestMultiCurrencyRounding

_logger = logging.getLogger(__name__)

RATE = 950.0484
ROUNDING_METHODS = ("round_per_line", "round_globally")


@freeze_time("2026-12-29 12:00:00")
@tagged("post_install", "-at_install", "l10n_ve_payment_residual")
class TestCompanyCurrencyPaymentResidual(TestMultiCurrencyRounding):
    """Ticket 17315: paying in the company currency what a foreign currency
    invoice owes in that currency must settle it in both currencies."""

    def setUp(self):
        super().setUp()
        self._set_rate(RATE)

    def _set_rate(self, rate, date="2026-12-29"):
        rates = self.env["res.currency.rate"].search([
            ("currency_id", "=", self.currency_usd.id),
            ("company_id", "=", self.company.id),
            ("name", "=", date),
        ])
        if rates:
            rates.write({"inverse_company_rate": rate})
        else:
            self.env["res.currency.rate"].create({
                "name": date, "currency_id": self.currency_usd.id,
                "company_id": self.company.id, "inverse_company_rate": rate,
            })

    # ── Helpers ──────────────────────────────────────────────────

    def _term_lines(self, moves):
        return moves.line_ids.filtered(lambda l: l.display_type == "payment_term")

    def _register(self, moves, journal=None, amount=None, date="2026-12-29", **values):
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=moves.ids,
        ).create({"journal_id": (journal or self.bank_vef).id, "payment_date": date, **values})
        if amount is not None:
            wizard.amount = amount
        proposed = wizard.amount
        return proposed, wizard._create_payments()

    def _state(self, moves, payments):
        """Everything that may be left open once the documents are paid."""
        term = self._term_lines(moves)
        pay_lines = payments.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable"))
        partials = term.matched_debit_ids | term.matched_credit_ids
        all_lines = term | pay_lines | partials.exchange_move_id.line_ids.filtered(
            lambda l: l.account_id == term.account_id)
        return {
            "state": moves.mapped("payment_state"),
            "doc": round(sum(moves.mapped("amount_residual")), 2),
            "vef": round(sum(term.mapped("amount_residual")), 2),
            "pay_vef": round(sum(pay_lines.mapped("amount_residual")), 2),
            "net_vef": round(sum(all_lines.mapped("balance")), 2),
            "net_alt": round(sum(all_lines.mapped("foreign_balance")), 2),
            # An exchange entry may only move the alternate currency: the
            # debt was paid at its own rate.
            "exchange": len(partials.exchange_move_id.filtered(
                lambda m: any(line.balance or line.amount_currency for line in m.line_ids))),
        }

    def _assert_settled(self, name, moves, payments, states=("paid", "in_payment")):
        state = self._state(moves, payments)
        _logger.info("CASE %s: %s", name, state)
        self.assertTrue(set(state.pop("state")) <= set(states), f"{name}: not paid {state}")
        self.assertEqual(state, dict.fromkeys(state, 0), f"{name}: something left open")

    def _taxes(self):
        exempt = self._create_tax("Exempt", 0.0)
        included = self._create_tax("IVA 16% incl", 16.0)
        included.price_include_override = "tax_included"
        return exempt, included

    def _scenarios(self):
        """Documents whose company currency residual and foreign residual may
        not convert into each other."""
        exempt, included = self._taxes()
        t16, t8, t31 = self.tax_16, self.tax_8, self.tax_31
        return {
            "two_lines_1_72": [(1, 1.72, [t16])] * 2,
            "foreign_rounds_down": [(1, 1.70, [t16])] * 3,
            "twenty_lines": [(1, 1.72, [t16])] * 20,
            "exempt_and_vat": [(1, 1.72, [t16]), (1, 1.72, [t16]), (3, 0.33, [exempt])],
            "three_rates": [(1, 1.72, [t16]), (1, 1.72, [t16]), (1, 2.19, [t8]), (1, 2.19, [t8]),
                            (1, 1.13, [t31]), (1, 1.13, [t31])],
            "price_included": [(1, 1.99, [included])] * 3,
            "single_line": [(1, 100.00, [t16])],
            "large_amounts": [(7, 1234.57, [t16]), (3, 0.97, [t16]), (1, 99999.99, [t8])],
        }

    def _each_method(self):
        for method in ROUNDING_METHODS:
            self.company.tax_calculation_rounding_method = method
            yield method

    # ── Tests ────────────────────────────────────────────────────

    def test_full_payment_customer_invoice(self):
        scenarios = self._scenarios()
        for method in self._each_method():
            for name, lines in scenarios.items():
                with self.subTest(method=method, case=name):
                    inv = self._create_invoice(self.currency_usd, None, lines)
                    owed = -0 + sum(self._term_lines(inv).mapped("amount_residual"))
                    proposed, payments = self._register(inv)
                    self.assertAlmostEqual(proposed, owed, 2)
                    self._assert_settled(f"{method}/{name} total={inv.amount_total} bs={owed}", inv, payments)

    def test_full_payment_vendor_bill_and_refunds(self):
        lines = [(1, 1.72, [])] * 2
        purchase_tax = self._create_tax("IVA 16% purchase", 16.0)
        purchase_tax.type_tax_use = "purchase"
        for method in self._each_method():
            for move_type in ("in_invoice", "in_refund", "out_refund"):
                with self.subTest(method=method, case=move_type):
                    tax = purchase_tax if move_type.startswith("in") else self.tax_16
                    move = self._create_invoice(
                        self.currency_usd, None, [(q, p, [tax]) for q, p, _t in lines],
                        move_type=move_type)
                    _proposed, payments = self._register(move)
                    self._assert_settled(f"{method}/{move_type} total={move.amount_total}", move, payments)

    def test_alternate_only_exchange_entry(self):
        """Spec scenario: the 0.01 left between the alternate amounts of the
        invoice and of the payment is closed by an alternate only entry."""
        self.company.tax_calculation_rounding_method = "round_per_line"
        inv = self._create_invoice(self.currency_usd, None, [(1, 1.72, [self.tax_16])] * 2)
        term = self._term_lines(inv)
        self.assertEqual((inv.amount_total, term.balance), (4.00, 3791.06))
        _proposed, payments = self._register(inv)
        self._assert_settled("alternate_only_entry", inv, payments)

        pay_line = payments.move_id.line_ids.filtered(lambda l: l.account_id == term.account_id)
        self.assertAlmostEqual(abs(term.foreign_balance), 4.00, 2)
        self.assertAlmostEqual(abs(pay_line.foreign_balance), 3.99, 2)
        exchange = (term.matched_credit_ids.exchange_move_id)
        self.assertEqual(exchange.mapped("state"), ["posted"])
        self.assertFalse(any(exchange.line_ids.mapped("balance")))
        self.assertFalse(any(exchange.line_ids.mapped("amount_currency")))
        adjusted = exchange.line_ids.filtered(lambda l: l.account_id == term.account_id)
        self.assertAlmostEqual(abs(sum(adjusted.mapped("foreign_balance"))), 0.01, 2)

    def test_two_partial_payments(self):
        for method in self._each_method():
            with self.subTest(method=method):
                inv = self._create_invoice(self.currency_usd, None, [(1, 1.72, [self.tax_16])] * 2)
                term = self._term_lines(inv)
                _proposed, first = self._register(inv, amount=1000.0)
                self.assertEqual(inv.payment_state, "partial")
                applied = sum(term.matched_credit_ids.mapped("amount"))
                _logger.info("CASE %s/partial: applied=%s doc_left=%s vef_left=%s",
                             method, applied, inv.amount_residual, term.amount_residual)
                _proposed, second = self._register(inv)
                self._assert_settled(f"{method}/two_partials", inv, first | second)

    def test_one_payment_for_two_invoices(self):
        for method in self._each_method():
            with self.subTest(method=method):
                invoices = self._create_invoice(
                    self.currency_usd, None, [(1, 1.72, [self.tax_16])] * 2, post=False)
                second = self._create_invoice(
                    self.currency_usd, None, [(1, 1.70, [self.tax_16])] * 3, post=False)
                second.partner_id = invoices.partner_id
                invoices |= second
                invoices.with_context(move_action_post_alert=True).action_post()
                self.assertEqual(invoices.mapped("state"), ["posted", "posted"])
                _proposed, payments = self._register(invoices, group_payment=True)
                self.assertEqual(len(payments), 1)
                self._assert_settled(f"{method}/grouped", invoices, payments)

    def test_payment_assigned_afterwards(self):
        for method in self._each_method():
            with self.subTest(method=method):
                inv = self._create_invoice(self.currency_usd, None, [(1, 1.72, [self.tax_16])] * 2)
                payment = self._create_payment(
                    inv, self.currency_vef, self.bank_vef, self._term_lines(inv).amount_residual)
                line = payment.move_id.line_ids.filtered(
                    lambda l: l.account_id == self._term_lines(inv).account_id)
                inv.js_assign_outstanding_line(line.id)
                self._assert_settled(f"{method}/assigned", inv, payment)

    def test_control_short_payment_stays_open(self):
        for method in self._each_method():
            with self.subTest(method=method):
                inv = self._create_invoice(self.currency_usd, None, [(1, 1.72, [self.tax_16])] * 2)
                owed = self._term_lines(inv).amount_residual
                self._register(inv, amount=owed - 100.0)
                self.assertEqual(inv.payment_state, "partial")
                self.assertGreater(inv.amount_residual, 0.09)

    def test_control_payment_in_foreign_currency(self):
        for method in self._each_method():
            with self.subTest(method=method):
                inv = self._create_invoice(self.currency_usd, None, [(1, 1.72, [self.tax_16])] * 2)
                _proposed, payments = self._register(inv, journal=self.bank_usd)
                state = self._state(inv, payments)
                _logger.info("CASE %s/usd_payment: %s", method, state)
                self.assertEqual(state["doc"], 0)
                self.assertEqual(state["vef"], 0)

    def test_control_rate_changed_on_payment_date(self):
        """A different rate is a real exchange difference: core behaviour."""
        self._set_rate(980.0, date="2026-12-30")
        for method in self._each_method():
            with self.subTest(method=method):
                inv = self._create_invoice(self.currency_usd, None, [(1, 1.72, [self.tax_16])] * 2)
                with freeze_time("2026-12-30 12:00:00"):
                    proposed, payments = self._register(inv, date="2026-12-30")
                    state = self._state(inv, payments)
                partials = self._term_lines(inv).matched_credit_ids
                _logger.info("CASE %s/new_rate: proposed=%s %s partials=%s", method, proposed, state,
                             [(p.amount, p.debit_amount_currency) for p in partials])
