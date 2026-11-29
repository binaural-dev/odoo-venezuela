from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_accountant_reversal_pt_balance")
class TestReversalPaymentTermBalance(TransactionCase):
    """Ticket #16752: credit note of an invoice with a multi-installment payment
    term (e.g. 30% / 70%) failed with "the entry is not balanced".

    The reversal only copies balances that already add up, but the real-portion
    distribution ran twice over the half-built credit note and corrupted the
    receivable/payable term lines. `_reverse_moves` now skips that distribution.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("base.main_company")
        cls.country_ve = cls.env.ref("base.ve")
        cls.currency_vef = cls.env.ref("base.VEF")
        cls.currency_usd = cls.env.ref("base.USD")
        cls.company.write(
            {
                "account_fiscal_country_id": cls.country_ve.id,
                "country_id": cls.country_ve.id,
            }
        )
        # Solo se configuran las monedas si la compania aun no tiene moneda
        # alterna: cambiarlas con movimientos contables existentes esta
        # bloqueado, y en ese caso se usan las ya configuradas.
        if not cls.company.foreign_currency_id:
            cls.company.write(
                {
                    "currency_id": cls.currency_vef.id,
                    "foreign_currency_id": cls.currency_usd.id,
                }
            )
        cls.currency_vef = cls.company.currency_id
        cls.currency_usd = cls.company.foreign_currency_id
        cls.today = fields.Date.today()
        cls._set_usd_rate(881.8769)

        cls.acc_rec = cls._get_or_create(
            "120000", "Receivable", "asset_receivable", reconcile=True
        )
        cls.acc_inc = cls._get_or_create("400000", "Income", "income")
        cls.acc_exp = cls._get_or_create("500000", "Expense", "expense")
        cls.acc_pay = cls._get_or_create(
            "210000", "Payable", "liability_payable", reconcile=True
        )
        cls.acc_tax = cls._get_or_create(
            "200000", "Tax Payable", "liability_current", reconcile=True
        )

        cls.sale_journal = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.company.id)], limit=1
        ) or cls.env["account.journal"].sudo().create(
            {
                "name": "Sales Test",
                "code": "SLTST",
                "type": "sale",
                "company_id": cls.company.id,
                "default_account_id": cls.acc_inc.id,
            }
        )

        cls.purchase_journal = cls.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", cls.company.id)], limit=1
        ) or cls.env["account.journal"].sudo().create(
            {
                "name": "Purchases Test",
                "code": "PRTST",
                "type": "purchase",
                "company_id": cls.company.id,
                "default_account_id": cls.acc_exp.id,
            }
        )

        tax_group = cls.env["account.tax.group"].create(
            {
                "name": "IVA",
                "company_id": cls.company.id,
                "country_id": cls.country_ve.id,
            }
        )
        cls.tax_by_type = {
            "out_invoice": cls._create_tax(tax_group, "sale"),
            "in_invoice": cls._create_tax(tax_group, "purchase"),
        }
        cls.product = cls.env["product.product"].create(
            {
                "name": "Producto reverso",
                "type": "service",
                "list_price": 74.2,
                "property_account_income_id": cls.acc_inc.id,
                "property_account_expense_id": cls.acc_exp.id,
                "taxes_id": [(5, 0, 0)],
                "supplier_taxes_id": [(5, 0, 0)],
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Contacto reverso",
                "country_id": cls.country_ve.id,
                "property_account_receivable_id": cls.acc_rec.id,
                "property_account_payable_id": cls.acc_pay.id,
            }
        )
        cls.term_30_70 = cls.env["account.payment.term"].create(
            {
                "name": "30% ahora, el resto en 60 dias",
                "line_ids": [
                    Command.create({"value": "percent", "value_amount": 30, "nb_days": 0}),
                    Command.create({"value": "percent", "value_amount": 70, "nb_days": 60}),
                ],
            }
        )

        cls.currency_eur = cls.env.ref("base.EUR")
        cls.currency_eur.active = True
        cls._set_rate(cls.currency_eur, 1010.35)
        PT = cls.env["account.payment.term"]
        cls.terms = {
            "single": PT.create(
                {
                    "name": "Single 100%",
                    "line_ids": [
                        Command.create({"value": "percent", "value_amount": 100, "nb_days": 15}),
                    ],
                }
            ),
            "30_70": cls.term_30_70,
            "three": PT.create(
                {
                    "name": "20/30/50",
                    "line_ids": [
                        Command.create({"value": "percent", "value_amount": 20, "nb_days": 0}),
                        Command.create({"value": "percent", "value_amount": 30, "nb_days": 30}),
                        Command.create({"value": "percent", "value_amount": 50, "nb_days": 60}),
                    ],
                }
            ),
            "fixed_mixed": PT.create(
                {
                    "name": "Fixed + percent + balance",
                    "line_ids": [
                        Command.create({"value": "fixed", "value_amount": 100, "nb_days": 0}),
                        Command.create({"value": "percent", "value_amount": 33.33, "nb_days": 30}),
                        Command.create({"value": "percent", "value_amount": 66.67, "nb_days": 90}),
                    ],
                }
            ),
        }

    # -- helpers -----------------------------------------------------------

    @classmethod
    def _create_tax(cls, tax_group, type_tax_use):
        repartition = [
            (0, 0, {"repartition_type": "base", "factor_percent": 100.0}),
            (
                0,
                0,
                {
                    "repartition_type": "tax",
                    "factor_percent": 100.0,
                    "account_id": cls.acc_tax.id,
                },
            ),
        ]
        return (
            cls.env["account.tax"]
            .with_company(cls.company)
            .create(
                {
                    "name": f"IVA 16% reverso {type_tax_use}",
                    "amount": 16.0,
                    "amount_type": "percent",
                    "type_tax_use": type_tax_use,
                    "company_id": cls.company.id,
                    "tax_group_id": tax_group.id,
                    "invoice_repartition_line_ids": repartition,
                    "refund_repartition_line_ids": repartition,
                }
            )
        )

    @classmethod
    def _get_or_create(cls, code, name, acc_type, reconcile=False):
        acc = cls.env["account.account"].search(
            [("code", "=", code), ("company_ids", "in", cls.company.id)], limit=1
        )
        if not acc:
            acc = cls.env["account.account"].create(
                {
                    "code": code,
                    "name": name,
                    "account_type": acc_type,
                    "company_ids": [(6, 0, [cls.company.id])],
                    "reconcile": reconcile,
                }
            )
        return acc

    @classmethod
    def _set_usd_rate(cls, vef_per_usd, date=None):
        cls._set_rate(cls.currency_usd, vef_per_usd, date)

    @classmethod
    def _set_rate(cls, currency, vef_per_unit, date=None):
        date = date or cls.today
        Rate = cls.env["res.currency.rate"]
        rate = Rate.search(
            [
                ("name", "=", date),
                ("currency_id", "=", currency.id),
                ("company_id", "=", cls.company.id),
            ],
            limit=1,
        )
        if rate:
            rate.write({"inverse_company_rate": vef_per_unit})
        else:
            Rate.create(
                {
                    "name": date,
                    "currency_id": currency.id,
                    "inverse_company_rate": vef_per_unit,
                    "company_id": cls.company.id,
                }
            )

    def _create_invoice(
        self, move_type="out_invoice", post=True, invoice_date=None, currency=None, term=None
    ):
        is_sale = move_type == "out_invoice"
        lines = [
            (5.4, 74.2),
            (5.4, 74.2),
            (10.6, 74.2),
            (3.6, 74.2),
            (7.2, 74.2),
            (7.2, 61.0),
        ]
        invoice = self.env["account.move"].create(
            {
                "move_type": move_type,
                "partner_id": self.partner.id,
                "journal_id": (
                    self.sale_journal if is_sale else self.purchase_journal
                ).id,
                "currency_id": (currency or self.currency_usd).id,
                "invoice_date": invoice_date or self.today,
                "ref": "REV-16752",
                "invoice_payment_term_id": (term or self.term_30_70).id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "quantity": qty,
                            "price_unit": price,
                            "account_id": (self.acc_inc if is_sale else self.acc_exp).id,
                            "tax_ids": [(6, 0, self.tax_by_type[move_type].ids)],
                        }
                    )
                    for qty, price in lines
                ],
            }
        )
        if post:
            invoice.with_context(move_action_post_alert=True).action_post()
            self.assertEqual(invoice.state, "posted")
        return invoice

    def _pt_lines(self, move):
        return move.line_ids.filtered(
            lambda line: line.display_type == "payment_term"
        ).sorted("date_maturity")

    def _assert_reversal_matches(self, invoice, credit_note, same_term_lines=True):
        self.assertEqual(
            round(sum(credit_note.line_ids.mapped("debit")), 2),
            round(sum(credit_note.line_ids.mapped("credit")), 2),
            "La nota de credito debe quedar balanceada",
        )
        original_pt = self._pt_lines(invoice)
        reversed_pt = self._pt_lines(credit_note)
        self.assertGreaterEqual(len(original_pt), 1)
        self.assertAlmostEqual(
            sum(reversed_pt.mapped("balance")),
            -sum(original_pt.mapped("balance")),
            places=2,
            msg="Las cuentas por cobrar revertidas deben sumar el inverso",
        )
        if same_term_lines:
            self.assertEqual(len(reversed_pt), len(original_pt))
            for original, reversed_line in zip(original_pt, reversed_pt):
                self.assertAlmostEqual(
                    reversed_line.balance, -original.balance, places=2,
                    msg="La cuota revertida debe ser el inverso de la original",
                )
                self.assertAlmostEqual(
                    reversed_line.amount_currency, -original.amount_currency, places=2
                )
        self.assertAlmostEqual(credit_note.amount_total, invoice.amount_total, places=2)

    # -- tests -------------------------------------------------------------
    # Todas las pruebas corren para facturas de venta y de compra.

    MOVE_TYPES = {"out_invoice": "out_refund", "in_invoice": "in_refund"}

    def test_01_reverse_moves_two_term_lines_is_balanced(self):
        """Revertir una factura (venta/compra) con terminos 30/70 no desbalancea."""
        for move_type, refund_type in self.MOVE_TYPES.items():
            with self.subTest(move_type=move_type):
                invoice = self._create_invoice(move_type)
                credit_note = invoice._reverse_moves(
                    [{"date": self.today, "journal_id": invoice.journal_id.id}],
                    cancel=False,
                )
                self.assertEqual(credit_note.move_type, refund_type)
                self._assert_reversal_matches(invoice, credit_note)

    def test_02_reversal_wizard_is_balanced(self):
        """El mismo caso desde el asistente de reversion de la factura."""
        for move_type, refund_type in self.MOVE_TYPES.items():
            with self.subTest(move_type=move_type):
                invoice = self._create_invoice(move_type)
                wizard = (
                    self.env["account.move.reversal"]
                    .with_context(active_model="account.move", active_ids=invoice.ids)
                    .create(
                        {
                            "move_ids": [Command.set(invoice.ids)],
                            "date": self.today,
                            "journal_id": invoice.journal_id.id,
                        }
                    )
                )
                action = wizard.refund_moves()
                credit_note = self.env["account.move"].browse(action["res_id"])
                self.assertEqual(credit_note.move_type, refund_type)
                # El asistente genera la nota con una sola linea por cobrar/pagar.
                self._assert_reversal_matches(
                    invoice, credit_note, same_term_lines=False
                )

    def test_03_reversal_with_different_date_is_balanced(self):
        """La fecha de reversion distinta a la de la factura tampoco desbalancea."""
        for move_type in self.MOVE_TYPES:
            with self.subTest(move_type=move_type):
                invoice_date = self.today - timedelta(days=5)
                self._set_usd_rate(881.8769, invoice_date)
                invoice = self._create_invoice(move_type, invoice_date=invoice_date)
                credit_note = invoice._reverse_moves(
                    [{"date": self.today, "journal_id": invoice.journal_id.id}],
                    cancel=False,
                )
                self._assert_reversal_matches(invoice, credit_note)

    def test_04_reversal_skips_real_portion_distribution(self):
        """Reversing copies balances already distributed: no second distribution."""
        for move_type in self.MOVE_TYPES:
            with self.subTest(move_type=move_type):
                invoice = self._create_invoice(move_type)
                Move = type(invoice)
                calls = []
                original = Move._distribute_invoice_real_portion

                def spy(this, move, cc):
                    calls.append(move.id)
                    return original(this, move, cc)

                with patch.object(Move, "_distribute_invoice_real_portion", spy):
                    credit_note = invoice._reverse_moves(
                        [{"date": self.today, "journal_id": invoice.journal_id.id}],
                        cancel=False,
                    )
                self.assertNotIn(credit_note.id, calls)
                # The flag does not leak to the returned records.
                self.assertFalse(
                    credit_note.env.context.get("skip_real_portion_distribution")
                )

    def test_05_usd_rounding_difference_is_still_absorbed(self):
        """A USD cent (about 9 Bs at ~880 Bs/$) is still absorbed outside a reversal."""
        for move_type in self.MOVE_TYPES:
            with self.subTest(move_type=move_type):
                invoice = self._create_invoice(move_type, post=False)
                pt_lines = self._pt_lines(invoice)
                first = pt_lines[0].with_context(check_move_validity=False)
                first.balance = first.balance + 8.82
                self.assertNotAlmostEqual(
                    sum(invoice.line_ids.mapped("balance")), 0.0, places=2
                )

                no_check = invoice.with_context(check_move_validity=False)
                no_check._distribute_invoice_real_portion(
                    no_check, self.company.currency_id
                )

                self.assertAlmostEqual(
                    sum(invoice.line_ids.mapped("balance")), 0.0, places=2
                )

    def test_06_any_currency_and_any_payment_term_is_balanced(self):
        """Reversal balances for any currency and any combination of terms."""
        currencies = {
            "usd": self.currency_usd,
            "eur": self.currency_eur,
            "company": self.company.currency_id,
        }
        for move_type in self.MOVE_TYPES:
            for cur_key, currency in currencies.items():
                for term_key, term in self.terms.items():
                    with self.subTest(
                        move_type=move_type, currency=cur_key, term=term_key
                    ):
                        invoice = self._create_invoice(
                            move_type, currency=currency, term=term
                        )
                        credit_note = invoice._reverse_moves(
                            [{"date": self.today, "journal_id": invoice.journal_id.id}],
                            cancel=False,
                        )
                        self._assert_reversal_matches(invoice, credit_note)
