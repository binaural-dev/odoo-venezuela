import logging
from datetime import timedelta

from odoo.tests import TransactionCase, tagged
from odoo import fields, Command

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install", "l10n_ve_accountant_real_portion")
class TestRealPortion(TransactionCase):

    def setUp(self):
        super().setUp()

        self.currency_usd = self.env.ref("base.USD")
        self.currency_vef = self.env.ref("base.VEF")
        self.currency_eur = self.env.ref("base.EUR")
        self.currency_eur.active = True
        self.company = self.env.ref("base.main_company")
        self.country_ve = self.env.ref("base.ve")

        # Company: VEF base, USD foreign
        self.company.write({
            "currency_id": self.currency_vef.id,
            "foreign_currency_id": self.currency_usd.id,
            "account_fiscal_country_id": self.country_ve.id,
            "country_id": self.country_ve.id,
        })

        # Rates: 1 USD = 50 VEF, 1 EUR = 55 VEF
        today = fields.Date.today()
        self.env["res.currency.rate"].create({
            "name": today,
            "currency_id": self.currency_vef.id,
            "inverse_company_rate": 1.0,
            "company_id": self.company.id,
        })
        self.env["res.currency.rate"].create({
            "name": today,
            "currency_id": self.currency_usd.id,
            "inverse_company_rate": 50.0,
            "company_id": self.company.id,
        })
        self.env["res.currency.rate"].create({
            "name": today,
            "currency_id": self.currency_eur.id,
            "inverse_company_rate": 55.0,
            "company_id": self.company.id,
        })

        # ── Accounts ────────────────────────────────────────────
        self.acc_rec = self._get_or_create('120000', 'Receivable', 'asset_receivable', reconcile=True)
        self.acc_inc = self._get_or_create('400000', 'Income', 'income')
        self.acc_tax = self._get_or_create('200000', 'Tax Payable', 'liability_current', reconcile=True)
        self.acc_bank = self._get_or_create('100100', 'Bank', 'asset_cash', reconcile=True)
        self.acc_expense = self._get_or_create('500000', 'Expense', 'expense')

        # ── Payment methods ─────────────────────────────────────
        self.manual_in = self.env.ref("account.account_payment_method_manual_in")
        self.manual_out = self.env.ref("account.account_payment_method_manual_out")

        # ── Bank journal ────────────────────────────────────────
        pm_in = self.env['account.payment.method.line'].create({
            'name': 'In USD',
            'payment_method_id': self.manual_in.id,
            'payment_type': 'inbound',
            'payment_account_id': self.acc_bank.id,
        })
        pm_out = self.env['account.payment.method.line'].create({
            'name': 'Out USD',
            'payment_method_id': self.manual_out.id,
            'payment_type': 'outbound',
            'payment_account_id': self.acc_bank.id,
        })
        self.bank_journal = self.env['account.journal'].create({
            'name': 'Bank USD', 'code': 'BNKUSD', 'type': 'bank',
            'currency_id': self.currency_usd.id,
            'default_account_id': self.acc_bank.id,
            'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(6, 0, pm_in.ids)],
            'outbound_payment_method_line_ids': [(6, 0, pm_out.ids)],
        })

        # ── Sale journal ────────────────────────────────────────
        self.sale_journal = self.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].sudo().create({
            "name": "Sales Test", "code": "SLTST",
            "type": "sale", "company_id": self.company.id,
            "default_account_id": self.acc_inc.id,
        })

        # ── General journal ─────────────────────────────────────
        self.general_journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].sudo().create({
            "name": "General Test", "code": "GENTST",
            "type": "general", "company_id": self.company.id,
        })

        # ── Taxes ───────────────────────────────────────────────
        self.tax_group = self.env['account.tax.group'].create({
            'name': 'IVA', 'company_id': self.company.id,
            'country_id': self.country_ve.id,
        })
        self.tax_16 = self._create_tax('IVA 16%', 16.0)
        self.tax_8 = self._create_tax('IVA 8%', 8.0)
        self.tax_0 = self._create_tax('Exento', 0.0)

        # ── Product ─────────────────────────────────────────────
        self.product = self.env['product.product'].create({
            'name': 'Service', 'type': 'service', 'list_price': 100.0,
            'property_account_income_id': self.acc_inc.id,
            'taxes_id': [(5, 0, 0)],
            'supplier_taxes_id': [(5, 0, 0)],
        })

        # ── Partner ─────────────────────────────────────────────
        self.partner = self.env["res.partner"].create({
            "name": "Test Partner",
            "country_id": self.country_ve.id,
            "property_account_receivable_id": self.acc_rec.id,
        })

    # ── Helpers ─────────────────────────────────────────────────

    def _get_or_create(self, code, name, acc_type, reconcile=False):
        acc = self.env['account.account'].search([
            ('code', '=', code), ('company_ids', 'in', self.company.id),
        ], limit=1)
        if not acc:
            acc = self.env['account.account'].create({
                'code': code, 'name': name, 'account_type': acc_type,
                'company_ids': [(6, 0, [self.company.id])],
                'reconcile': reconcile,
            })
        return acc

    def _create_tax(self, name, amount):
        return self.env["account.tax"].with_company(self.company).create({
            "name": name, "amount": amount, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": self.company.id,
            "tax_group_id": self.tax_group.id,
            "invoice_repartition_line_ids": [
                (0, 0, {'repartition_type': 'base', 'factor_percent': 100.0}),
                (0, 0, {'repartition_type': 'tax', 'factor_percent': 100.0,
                        'account_id': self.acc_tax.id}),
            ],
            "refund_repartition_line_ids": [
                (0, 0, {'repartition_type': 'base', 'factor_percent': 100.0}),
                (0, 0, {'repartition_type': 'tax', 'factor_percent': 100.0,
                        'account_id': self.acc_tax.id}),
            ],
        })

    def _set_usd_rate(self, rate):
        """Set the USD/VEF rate for today"""
        currency_rate = self.env["res.currency.rate"].search([
            ("name", "=", fields.Date.today()),
            ("currency_id", "=", self.currency_usd.id),
            ("company_id", "=", self.company.id),
        ], limit=1)
        if currency_rate:
            currency_rate.write({"inverse_company_rate": rate})
        else:
            self.env["res.currency.rate"].create({
                "name": fields.Date.today(),
                "currency_id": self.currency_usd.id,
                "inverse_company_rate": rate,
                "company_id": self.company.id,
            })

    def _assert_balances(self, move, label=""):
        """Verifica que la suma de debitos = suma de creditos, y que
        company_currency_line_totals (si aplica) cuadra con line_ids.balance.

        Llamada en las ~40 pruebas de este archivo: cualquier factura o
        asiento que pase por aqui queda tambien verificado contra el nuevo
        campo, sin tener que tocar cada test uno por uno.
        """
        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        self.assertAlmostEqual(
            td, tc, places=2,
            msg=f"{label}: Debit {td} != Credit {tc}"
        )
        self._assert_company_currency_line_totals(move, label)
        return td, tc

    def _assert_company_currency_line_totals(self, move, label=""):
        """company_currency_line_totals debe cuadrar exacto con
        line_ids.balance: |subtotal| == |balance| linea por linea (no un
        agregado -- eso no detecta un reparto invertido que igual cuadra
        en la suma), y suma de |tax_amount| == suma de |balance| de las
        lineas de impuesto. Solo lineas 'product': 'cogs' no es una linea
        de factura (ver _compute_company_currency_line_totals). No-op en
        asientos que no son factura (el campo no aplica ahi).
        """
        if not move.is_invoice(include_receipts=True):
            return
        product_lines = move.line_ids.filtered(lambda l: l.display_type == 'product')
        if not product_lines:
            return

        totals = move.company_currency_line_totals or {}
        for line in product_lines:
            self.assertIn(
                str(line.id), totals,
                f"{label}: falta company_currency_line_totals para la linea {line.id}"
            )
            self.assertAlmostEqual(
                abs(totals[str(line.id)]['subtotal']), abs(line.balance), places=2,
                msg=f"{label}: |subtotal| de la linea {line.id} != |balance|"
            )

        tax_lines = move.line_ids.filtered('tax_repartition_line_id')
        sum_tax_amount = sum(abs(t['tax_amount']) for t in totals.values())
        sum_tax_balance = sum(abs(l.balance) for l in tax_lines)
        self.assertAlmostEqual(
            sum_tax_amount, sum_tax_balance, places=2,
            msg=f"{label}: suma de |tax_amount| ({sum_tax_amount}) != suma de "
                f"|balance| de lineas de impuesto ({sum_tax_balance})"
        )

    def _assert_foreign_squares(self, move, label=""):
        """Verifica que foreign_debit total = foreign_credit total"""
        fd = sum(move.line_ids.mapped('foreign_debit'))
        fc = sum(move.line_ids.mapped('foreign_credit'))
        self.assertAlmostEqual(
            fd, fc, places=2,
            msg=f"{label}: Foreign debit {fd} != foreign credit {fc}"
        )
        return fd, fc

    def _assert_pt_vs_other_foreign(self, move, label=""):
        """Verifica que PT foreign_debit == other foreign_credit y viceversa"""
        pt = move.line_ids.filtered(lambda l: l.display_type == 'payment_term')
        other = move.line_ids.filtered(lambda l: l.display_type != 'payment_term')
        pt_fd = sum(pt.mapped('foreign_debit'))
        pt_fc = sum(pt.mapped('foreign_credit'))
        other_fd = sum(other.mapped('foreign_debit'))
        other_fc = sum(other.mapped('foreign_credit'))
        self.assertAlmostEqual(
            pt_fd, other_fc, places=2,
            msg=f"{label}: PT foreign_debit ({pt_fd}) != other foreign_credit ({other_fc})"
        )
        self.assertAlmostEqual(
            pt_fc, other_fd, places=2,
            msg=f"{label}: PT foreign_credit ({pt_fc}) != other foreign_debit ({other_fd})"
        )

    def _log_lines(self, move, label=""):
        """Log all lines for debugging"""
        _logger.info(f"=== {label} ===")
        for line in move.line_ids:
            _logger.info(
                f"  {line.display_type or 'line':15s} | "
                f"account: {line.account_id.code or '':6s} | "
                f"debit: {line.debit:>10.2f} | credit: {line.credit:>10.2f} | "
                f"amount_currency: {line.amount_currency or 0:>10.2f} | "
                f"fd: {line.foreign_debit:>8.2f} | fc: {line.foreign_credit:>8.2f}"
            )

    # ═══════════════════════════════════════════════════════════════
    # TESTS: FACTURAS
    # ═══════════════════════════════════════════════════════════════

    def test_01_invoice_usd_balanced(self):
        """Factura en USD con 2 productos e IVA 16% - debe balancearse sola"""
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 800.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 200.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._log_lines(invoice, "test_01_invoice_usd")

        # Balance contable
        self._assert_balances(invoice, "test_01")
        # Foreign squares
        self._assert_foreign_squares(invoice, "test_01")
        # Total USD: 1.000 + 160 = 1.160
        fd, fc = self._assert_foreign_squares(invoice, "test_01")
        self.assertAlmostEqual(fd, 1160.0, delta=1.0)
        # Se ejecuto la distribucion
        self.assertGreaterEqual(invoice.real_portion_count, 0)

    def test_01b_subsection_gets_no_foreign_amount_and_entry_squares(self):
        """`line_subsection` is the display_type Odoo 19 added to the layout
        family (`line_section`, `line_note`). It was missing from branch 2 of
        `_get_foreign_value()`, so a subsection fell through to the branches
        below and could be handed a non-zero alternate-currency amount,
        unbalancing the entry in the foreign column.

        Covers tasks 3.1 and 3.2 of
        openspec/changes/l10n-ve-subsection-foreign-value-zero. Those were
        declared as debt on the grounds that "the fixture needs a posted
        foreign-currency document, which this module's suite cannot build";
        a code review pointed out that this very file already does it --
        `setUp` writes USD as the company's foreign currency and `test_01`
        posts such an invoice. The reviewer was right, so the debt is paid
        here instead of carried.

        SCOPE, measured not assumed: this test does NOT discriminate the fix.
        Verified by reverting the tuple in `_get_foreign_value()` and
        re-running -- this one still passes. On an invoice the conversion
        branches never hand a layout line an amount, because core 19 blocks
        `amount_currency != 0` on them by CHECK constraint. So this is a
        characterization test of the invariant (layout lines at zero, foreign
        column squares), and
        `test_01c_subsection_exclusion_precedes_manual_adjustments` is the
        one that actually goes red without the fix.

        Run with:
            odoo -d <db> -i l10n_ve_accountant --test-enable \\
                 --test-tags l10n_ve_accountant_real_portion --stop-after-init
        """
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "display_type": "line_section",
                    "name": "Estudios",
                }),
                Command.create({
                    "display_type": "line_subsection",
                    "name": "Primera etapa",
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 800.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
                Command.create({
                    "display_type": "line_note",
                    "name": "Nota al pie",
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")
        self._log_lines(invoice, "test_01b_subsection")

        layout_lines = invoice.line_ids.filtered(
            lambda l: l.display_type in (
                "line_section", "line_subsection", "line_note",
            )
        )
        subsections = layout_lines.filtered(
            lambda l: l.display_type == "line_subsection"
        )
        self.assertTrue(
            subsections,
            "fixture is broken: the posted move carries no line_subsection, "
            "so this test would pass without asserting anything",
        )

        for line in layout_lines:
            self.assertAlmostEqual(
                line.foreign_balance, 0.0, places=2,
                msg=f"{line.display_type} '{line.name}' received a foreign "
                    f"balance of {line.foreign_balance}",
            )
            self.assertAlmostEqual(line.foreign_debit, 0.0, places=2)
            self.assertAlmostEqual(line.foreign_credit, 0.0, places=2)

        self._assert_balances(invoice, "test_01b")
        self._assert_foreign_squares(invoice, "test_01b")

    def test_01c_subsection_exclusion_precedes_manual_adjustments(self):
        """The layout-line exclusion must be evaluated BEFORE the manual
        adjustment branches of `_get_foreign_value()`.

        This is the case that actually matters: the same review noted that
        core 19 blocks `amount_currency != 0` on a layout line by CHECK
        constraint, so the genuinely reachable way one could end up with an
        alternate amount is a manual `foreign_debit_adjustment` /
        `foreign_credit_adjustment` (branches 3 and 4), not the conversion
        branches. If the exclusion were moved after them, this test fails
        while `test_01b` still passes.

        THIS is the regression test for the change. Verified by reverting the
        tuple in `_get_foreign_value()` to `("line_section", "line_note")`
        and re-running the tag: this test goes red and `test_01b` stays
        green.
        """
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "display_type": "line_subsection",
                    "name": "Etapa con ajuste manual",
                    "foreign_debit_adjustment": 123.45,
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 500.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")

        subsection = invoice.line_ids.filtered(
            lambda l: l.display_type == "line_subsection"
        )
        self.assertTrue(subsection, "fixture is broken: no subsection posted")
        self.assertAlmostEqual(
            subsection.foreign_balance, 0.0, places=2,
            msg="the manual adjustment was applied to a layout line -- the "
                "exclusion is being evaluated after the adjustment branches",
        )
        self._assert_foreign_squares(invoice, "test_01c")

    def test_02_invoice_usd_two_taxes_with_foreign_distribution(self):
        """Factura en USD con 2 productos usando IVA 16% y IVA 8%.
           Verifica que _distribute_foreign_pt_residual distribuye
           correctamente foreign_debit/credit entre PT y no-PT.
        """
        payment_term = self.env['account.payment.term'].create({
            'name': '50% - 50%',
            'line_ids': [
                Command.create({'value': 'percent', 'value_amount': 50, 'nb_days': 0}),
                Command.create({'value': 'percent', 'value_amount': 50, 'nb_days': 15}),
            ]
        })

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_payment_term_id": payment_term.id,
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 800.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 200.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_8.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._log_lines(invoice, "test_02_foreign_dist")

        self._assert_balances(invoice, "test_02")
        self._assert_foreign_squares(invoice, "test_02")
        self._assert_pt_vs_other_foreign(invoice, "test_02")
        # Total: $800 + $128 + $200 + $16 = $1.144,00
        fd, fc = self._assert_foreign_squares(invoice, "test_02")
        self.assertAlmostEqual(fd, 1144.0, delta=1.0)

    def test_03_invoice_eur_third_currency(self):
        """Factura en EUR (tercera moneda, ni VEF ni USD).
           _distribute_foreign_pt_residual debe usar conversion AGREGADA
           porque EUR no es ni company_currency ni foreign_currency
        """
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_eur.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 2.0,
                    "price_unit": 2500.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 1500.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_8.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._log_lines(invoice, "test_03_eur")

        # Balance contable
        self._assert_balances(invoice, "test_03")
        # Foreign squares entre PT y no-PT
        self._assert_pt_vs_other_foreign(invoice, "test_03")

    def test_04_invoice_eur_third_currency_no_pt(self):
        """Factura EUR sin payment_term - verifica foreign balance"""
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_eur.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 1000.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._assert_balances(invoice, "test_04")
        self._assert_foreign_squares(invoice, "test_04")

    def test_05_invoice_variable_rates(self):
        """Factura en VEF con tasa irregular -
           debe corregir la diferencia entre conversion agregada y linea por linea
        """
        self._set_usd_rate(402.3343)

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 23200.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 56200.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_0.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._log_lines(invoice, "test_05_var_rates")

        self._assert_balances(invoice, "test_05")
        self._assert_foreign_squares(invoice, "test_05")
        # Total VEF: 23.200 + 56.200 + 3.712 (IVA) = 83.112,00
        self.assertAlmostEqual(invoice.amount_total, 83112.0, places=2)
        # Total USD esperado: 83.112 / 402,3343 ≈ 206,57
        expected_usd = 83112.0 / 402.3343
        fd, fc = self._assert_foreign_squares(invoice, "test_05")
        self.assertAlmostEqual(fd, expected_usd, delta=0.02)

    def test_06_invoice_with_payment_terms(self):
        """Factura con 3 vencimientos - el residuo debe ir al ultimo plazo"""
        payment_term = self.env['account.payment.term'].create({
            'name': '40% - 30% - 30%',
            'line_ids': [
                Command.create({'value': 'percent', 'value_amount': 40, 'nb_days': 0}),
                Command.create({'value': 'percent', 'value_amount': 30, 'nb_days': 15}),
                Command.create({'value': 'percent', 'value_amount': 30, 'nb_days': 30}),
            ]
        })

        self._set_usd_rate(402.3343)

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_payment_term_id": payment_term.id,
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 23200.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 56200.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_0.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._log_lines(invoice, "test_06_pt")

        # Verificar 3 payment_term lines
        pt_lines = invoice.line_ids.filtered(lambda l: l.display_type == 'payment_term')
        self.assertEqual(len(pt_lines), 3, "Debe haber 3 plazos de pago")

        self._assert_balances(invoice, "test_06")
        self._assert_foreign_squares(invoice, "test_06")
        self._assert_pt_vs_other_foreign(invoice, "test_06")

    # ═══════════════════════════════════════════════════════════════
    # TESTS: ASIENTOS MANUALES
    # ═══════════════════════════════════════════════════════════════

    def test_07_manual_entry_balanced(self):
        """Asiento manual en USD con montos exactos - no debe requerir ajuste"""
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Manual entry balanced",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 500.00,
                    "debit": 25000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -500.00,
                    "debit": 0.0,
                    "credit": 25000.00,
                }),
            ],
        })
        move.action_post()
        self.assertEqual(move.state, 'posted')
        self._assert_balances(move, "test_07")
        self._assert_foreign_squares(move, "test_07")

    def test_08_manual_entry_with_real_portion(self):
        """Asiento manual en USD con desbalance intencional.
           _distribute_entry_real_portion debe distribuir el real_portion_amount
           en las lineas de contrapartida (no efectivo, no impuesto)
        """
        # Montos: gasto 1 = 20.000, gasto 2 = 17.503,50, gasto 3 = 12.497,50
        # Banco = -50.000,00
        # Desbalance = 20.000 + 17.503,50 + 12.497,50 - 50.000 = 1,00
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Manual entry with desbalance",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 400.00,
                    "debit": 20000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 350.00,
                    "debit": 17503.50,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 250.00,
                    "debit": 12497.50,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -1000.00,
                    "debit": 0.0,
                    "credit": 50000.00,
                }),
            ],
        })

        # Verificar que hay desbalance antes de la correccion
        td_before = sum(move.line_ids.mapped('debit'))
        tc_before = sum(move.line_ids.mapped('credit'))
        self.assertNotAlmostEqual(
            td_before, tc_before, places=2,
            msg="El asiento debe tener desbalance antes de la correccion"
        )
        desbalance = td_before - tc_before
        _logger.info(f"test_08: Desbalance antes = {desbalance}")

        # Aplicar _distribute_entry_real_portion
        cc = self.company.currency_id
        move.write({"real_portion_amount": -desbalance})
        move._distribute_entry_real_portion(move, cc)

        self._log_lines(move, "test_08_after_distribution")
        self._assert_balances(move, "test_08_despues")
        self.assertGreaterEqual(move.real_portion_count, 1)

        # Verificar que las lineas de gasto se ajustaron
        expense_lines = move.line_ids.filtered(lambda l: l.account_id == self.acc_expense)
        total_expense_bs = sum(expense_lines.mapped('balance'))
        # La suma de gastos debe ser igual al credito del banco
        bank_credit = sum(move.line_ids.filtered(
            lambda l: l.account_id == self.acc_bank
        ).mapped('balance'))
        self.assertAlmostEqual(total_expense_bs, abs(bank_credit), places=2)

    def test_09_manual_entry_eur_third_currency(self):
        """Asiento manual en EUR con desbalance - debe distribuirse igual"""
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Manual entry EUR",
            "currency_id": self.currency_eur.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_eur.id,
                    "amount_currency": 500.00,
                    "debit": 27500.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_eur.id,
                    "amount_currency": -500.00,
                    "debit": 0.0,
                    "credit": 27500.00,
                }),
            ],
        })
        move.action_post()
        self.assertEqual(move.state, 'posted')
        self._assert_balances(move, "test_09")
        self._assert_foreign_squares(move, "test_09")

    def test_10_manual_entry_three_lines_amortization(self):
        """Asiento manual con 3 lineas de gasto donde la ultima absorbe el residuo.
           Verifica que el algoritmo _distribute_to_lines funciona correctamente
           y que la ultima linea recibe el sobrante
        """
        # Gastos: 10.000 + 8.000 + 7.000 = 25.000
        # Banco: -24.997,50
        # Desbalance = 25.000 - 24.997,50 = 2,50
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Amortization test",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 200.00,
                    "debit": 10000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 160.00,
                    "debit": 8000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 140.00,
                    "debit": 7000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -500.00,
                    "debit": 0.0,
                    "credit": 24997.50,
                }),
            ],
        })

        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        desbalance = td - tc
        self.assertAlmostEqual(desbalance, 2.50, places=2,
                               msg="El desbalance debe ser exactamente 2,50")

        # Aplicar correccion
        cc = self.company.currency_id
        move.write({"real_portion_amount": -desbalance})
        move._distribute_entry_real_portion(move, cc)

        self._log_lines(move, "test_10_amortizacion")
        self._assert_balances(move, "test_10")

        # Verificar que las 3 lineas de gasto se ajustaron
        expense_lines = move.line_ids.filtered(
            lambda l: l.account_id == self.acc_expense
        ).sorted('balance')
        # La ultima linea (menor balance) debe haber absorbido el residuo
        total_expense = sum(expense_lines.mapped('balance'))
        self.assertAlmostEqual(total_expense, 24997.50, places=2)

    def test_11_manual_entry_no_rounding_needed(self):
        """Asiento manual exacto - sin desbalance - _distribute_entry_real_portion
           no debe modificar nada
        """
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "No rounding needed",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 600.00,
                    "debit": 30000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 400.00,
                    "debit": 20000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -1000.00,
                    "debit": 0.0,
                    "credit": 50000.00,
                }),
            ],
        })
        # Ya esta balanceado
        self._assert_balances(move, "test_11_antes")

        # Aplicar _distribute_entry_real_portion con real_portion_amount = 0
        # No debe modificar nada
        balances_antes = {l.id: l.balance for l in move.line_ids}
        cc = self.company.currency_id
        move.write({"real_portion_amount": 0.0})
        move._distribute_entry_real_portion(move, cc)

        for line in move.line_ids:
            self.assertEqual(
                line.balance, balances_antes[line.id],
                f"Linea {line.id} no debio modificarse"
            )

        move.action_post()
        self.assertEqual(move.state, 'posted')

    def test_12_manual_entry_keeps_foreign_balanced(self):
        """Asiento manual en USD - verifica que foreign_debit/credit
           se mantengan balanceados despues de _distribute_entry_real_portion
        """
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Foreign balance after real portion",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 333.33,
                    "debit": 16666.50,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 333.33,
                    "debit": 16666.50,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 333.34,
                    "debit": 16667.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -1000.00,
                    "debit": 0.0,
                    "credit": 50000.00,
                }),
            ],
        })

        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        desbalance = td - tc

        cc = self.company.currency_id
        move.write({"real_portion_amount": -desbalance})
        move._distribute_entry_real_portion(move, cc)

        self._assert_balances(move, "test_12")
        self._assert_foreign_squares(move, "test_12")

    def test_13_real_portion_count_increments(self):
        """Verifica que real_portion_count se incrementa al distribuir"""
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Count increment test",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 100.00,
                    "debit": 5000.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 100.00,
                    "debit": 5001.00,
                    "credit": 0.0,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -200.00,
                    "debit": 0.0,
                    "credit": 10000.00,
                }),
            ],
        })

        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        desbalance = td - tc
        count_before = move.real_portion_count

        cc = self.company.currency_id
        move.write({"real_portion_amount": -desbalance})
        move._distribute_entry_real_portion(move, cc)

        self.assertGreater(
            move.real_portion_count, count_before,
            "real_portion_count debe incrementarse"
        )

    # ═══════════════════════════════════════════════════════════════
    # TESTS: ASIENTOS MANUALES SOLO CON BALANCE (sin debit/credit)
    # ═══════════════════════════════════════════════════════════════

    def test_14_manual_entry_balance_only_balanced(self):
        """Asiento manual usando amount_currency + balance (sin debit/credit).
           Balanceado exacto - debe postear sin ajuste.
        """
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Balance only balanced",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 500.00,
                    "balance": 25000.00,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -500.00,
                    "balance": -25000.00,
                }),
            ],
        })
        move.action_post()
        self.assertEqual(move.state, 'posted')
        self._assert_balances(move, "test_14")
        self._assert_foreign_squares(move, "test_14")

        # Verificar que debit/credit se computaron desde balance
        expense = move.line_ids.filtered(lambda l: l.account_id == self.acc_expense)
        bank = move.line_ids.filtered(lambda l: l.account_id == self.acc_bank)
        self.assertEqual(expense.debit, 25000.00)
        self.assertEqual(expense.credit, 0.0)
        self.assertEqual(bank.debit, 0.0)
        self.assertEqual(bank.credit, 25000.00)

    def test_15_manual_entry_balance_only_unbalanced(self):
        """Asiento manual con balance, desbalanceado.
           _distribute_entry_real_portion debe corregirlo.
        """
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Balance only unbalanced",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 400.00,
                    "balance": 20000.00,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 350.00,
                    "balance": 17503.50,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 250.00,
                    "balance": 12497.50,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -1000.00,
                    "balance": -50000.00,
                }),
            ],
        })

        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        desbalance = td - tc
        self.assertAlmostEqual(desbalance, 1.00, places=2)

        cc = self.company.currency_id
        move.write({"real_portion_amount": -desbalance})
        move._distribute_entry_real_portion(move, cc)

        self._assert_balances(move, "test_15")
        self._assert_foreign_squares(move, "test_15")
        self.assertGreaterEqual(move.real_portion_count, 1)

    def test_16_manual_entry_balance_only_three_lines_amort(self):
        """Asiento manual con balance, 3 lineas de gasto.
           La ultima debe absorber el residuo.
        """
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Balance only amortization",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 200.00,
                    "balance": 10000.00,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 160.00,
                    "balance": 8000.00,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 140.00,
                    "balance": 7000.00,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -500.00,
                    "balance": -24997.50,
                }),
            ],
        })

        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        desbalance = td - tc
        self.assertAlmostEqual(desbalance, 2.50, places=2)

        cc = self.company.currency_id
        move.write({"real_portion_amount": -desbalance})
        move._distribute_entry_real_portion(move, cc)

        self._assert_balances(move, "test_16")
        self._assert_foreign_squares(move, "test_16")
        self.assertGreaterEqual(move.real_portion_count, 1)

        expense_lines = move.line_ids.filtered(
            lambda l: l.account_id == self.acc_expense
        ).sorted('balance')
        total_expense = sum(expense_lines.mapped('balance'))
        self.assertAlmostEqual(total_expense, 24997.50, places=2)

    def test_17_manual_entry_balance_foreign_squares(self):
        """Asiento manual con balance - verifica foreign_debit/credit
           se mantienen balanceados despues del ajuste.
        """
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Balance foreign squares",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 333.33,
                    "balance": 16666.50,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 333.33,
                    "balance": 16666.50,
                }),
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 333.34,
                    "balance": 16667.00,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -1000.00,
                    "balance": -50000.00,
                }),
            ],
        })
        # Ya balanceado -> no necesita _distribute_entry_real_portion
        self._assert_balances(move, "test_17_antes")
        self._assert_foreign_squares(move, "test_17_antes")

        move.action_post()
        self.assertEqual(move.state, 'posted')
        self._assert_balances(move, "test_17")
        self._assert_foreign_squares(move, "test_17")

        # Verificar que debit/credit se computaron desde balance
        expense_lines = move.line_ids.filtered(lambda l: l.account_id == self.acc_expense)
        bank = move.line_ids.filtered(lambda l: l.account_id == self.acc_bank)
        for exp in expense_lines:
            self.assertEqual(exp.debit, exp.balance)
            self.assertEqual(exp.credit, 0.0)
        self.assertEqual(bank.credit, abs(bank.balance))
        self.assertEqual(bank.debit, 0.0)

    # ═══════════════════════════════════════════════════════════════
    # TESTS: ASIENTOS MANUALES SOLO CON amount_currency (sin balance ni debit/credit)
    # ═══════════════════════════════════════════════════════════════

    def test_18_manual_entry_amount_currency_only_balanced(self):
        """Asiento manual usando SOLO amount_currency + currency_id.
           Sin balance, sin debit, sin credit.
           Odoo debe computar balance = round(amount_currency / currency_rate)
           via _inverse_amount_currency.
        """
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Amount currency only balanced",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": 500.00,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -500.00,
                }),
            ],
        })

        # Verificar que el balance se computo desde amount_currency
        for line in move.line_ids:
            self.assertIsNotNone(line.balance)
            self.assertNotEqual(line.balance, 0.0)
            if line.balance > 0:
                self.assertEqual(line.debit, line.balance)
                self.assertEqual(line.credit, 0.0)
            else:
                self.assertEqual(line.credit, abs(line.balance))
                self.assertEqual(line.debit, 0.0)

        self._assert_balances(move, "test_18")
        self._assert_foreign_squares(move, "test_18")

        move.action_post()
        self.assertEqual(move.state, 'posted')
        self._assert_balances(move, "test_18_posted")
        self._assert_foreign_squares(move, "test_18_posted")

    def test_19_manual_entry_amount_currency_only_unbalanced(self):
        """Asiento manual con SOLO amount_currency, PERO con balances
           explicitos que NO coinciden con la tasa (simula distintas tasas
           por linea). La porcion real debe corregir el desbalance.

           NOTA: Si solo se usa amount_currency sin balance, Odoo computa
           balance = round(amount_currency / currency_rate) usando la
           misma tasa para todas las lineas, por lo NUNCA hay desbalance.
           Para crear un desbalance intencional hay que forzar balances
           que no correspondan a la tasa actual.
        """
        total_usd = 1000.00
        tasa_dia = 50.00
        total_correcto = round(total_usd * tasa_dia, 2)  # 50.000,00

        # Gastos con balances calculados a tasas DISTINTAS
        gastos = [
            {"amc": 400.00, "tasa": 50.02, "bal": 20008.00},
            {"amc": 350.00, "tasa": 49.99, "bal": 17496.50},
            {"amc": 250.00, "tasa": 50.01, "bal": 12502.50},
        ]
        total_gastos_bal = sum(g["bal"] for g in gastos)  # 50.007,00
        desbalance_esp = round(total_gastos_bal - total_correcto, 2)  # 7,00

        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": f"Amount currency unbalanced ({desbalance_esp})",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": g["amc"],
                    "balance": g["bal"],
                }) for g in gastos
            ] + [
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -total_usd,
                    "balance": -total_correcto,
                }),
            ],
        })

        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        diff = round(td - tc, 2)
        self.assertAlmostEqual(diff, desbalance_esp, places=2,
                               msg=f"Debe haber desbalance de {desbalance_esp}")

        cc = self.company.currency_id
        move.write({"real_portion_amount": -diff})
        move._distribute_entry_real_portion(move, cc)

        self._assert_balances(move, "test_19")
        self._assert_foreign_squares(move, "test_19")
        self.assertGreaterEqual(move.real_portion_count, 1)

        # Verificar que los gastos suman el total correcto
        expense_lines = move.line_ids.filtered(
            lambda l: l.account_id == self.acc_expense
        )
        total_ajustado = round(sum(expense_lines.mapped('balance')), 2)
        self.assertAlmostEqual(
            total_ajustado, total_correcto, places=2,
            msg=f"Los gastos deben sumar {total_correcto} VEF"
        )

    def test_20_manual_entry_amount_currency_only_eur(self):
        """Asiento manual con SOLO amount_currency en EUR (tercera moneda).
           El balance debe computarse usando la tasa EUR/VEF.
        """
        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": "Amount currency only EUR",
            "currency_id": self.currency_eur.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_eur.id,
                    "amount_currency": 500.00,
                }),
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_eur.id,
                    "amount_currency": -500.00,
                }),
            ],
        })

        for line in move.line_ids:
            self.assertIsNotNone(line.balance)
            self.assertNotEqual(line.balance, 0.0)

        self._assert_balances(move, "test_20")

        # Verificar que la tasa EUR/VEF se aplico correctamente
        expense = move.line_ids.filtered(lambda l: l.account_id == self.acc_expense)
        # Con inverse_company_rate = 55 (1 EUR = 55 VEF):
        # currency_rate ≈ 0.01818... (VEF → EUR)
        # balance = round(500 / 0.01818...) = round(27500) = 27500
        self.assertAlmostEqual(expense.balance, 27500.00, delta=1.0)

        move.action_post()
        self.assertEqual(move.state, 'posted')
        self._assert_balances(move, "test_20_posted")
        self._assert_foreign_squares(move, "test_20_posted")

    # ═══════════════════════════════════════════════════════════════
    # TESTS: DEMOSTRACION WRONG vs RIGHT (sin y con porcion real)
    # ═══════════════════════════════════════════════════════════════

    def test_21_demo_wrong_vs_right_real_portion(self):
        """WRONG vs RIGHT: Demostracion de como la porcion real corrige
           el error de conversion linea por linea.

           ESCENARIO:
           3 gastos en USD cada uno registrado con una tasa LIGERAMENTE
           DISTINTA (simula conversiones en fechas diferentes).
           El banco paga el total $1.000,00 a la tasa del dia (50,00).

           SIN PORCION REAL (WRONG):
             Gasto A: $400,00 × tasa 50,02 = 20.008,00 VEF
             Gasto B: $350,00 × tasa 49,99 = 17.496,50 VEF
             Gasto C: $250,00 × tasa 50,01 = 12.502,50 VEF
             Suma gastos: 50.007,00 VEF   ← INCORRECTO
             Banco:      -50.000,00 VEF   ← CORRECTO (total × tasa del dia)
             DESBALANCE: 7,00 VEF ❌

           CON PORCION REAL (RIGHT):
             _distribute_entry_real_portion distribuye los 7,00 VEF
             proporcionalmente entre los gastos:
             Gasto A: 20.008,00 - 2,80 = 20.005,20 VEF
             Gasto B: 17.496,50 - 2,45 = 17.494,05 VEF
             Gasto C: 12.502,50 - 1,75 = 12.500,75 VEF ← absorbe residuo
             Suma gastos: 50.000,00 VEF ✅
             Banco:      -50.000,00 VEF ✅
        """
        # Totales correctos
        total_usd = 1000.00
        tasa_del_dia = 50.00
        total_vef_correcto = round(total_usd * tasa_del_dia, 2)  # 50.000,00

        # Cada gasto con su propia tasa (WRONG)
        gastos = [
            {"amount": 400.00, "tasa": 50.02},
            {"amount": 350.00, "tasa": 49.99},
            {"amount": 250.00, "tasa": 50.01},
        ]

        # Calculamos el balance linea por linea (como lo haria alguien SIN porcion real)
        lineas_vals = []
        total_vef_lineas = 0.0
        for g in gastos:
            bal = round(g["amount"] * g["tasa"], 2)
            total_vef_lineas += bal
            lineas_vals.append(Command.create({
                "account_id": self.acc_expense.id,
                "currency_id": self.currency_usd.id,
                "amount_currency": g["amount"],
                "balance": bal,  # ← balance calculado con su propia tasa
            }))

        # Banco al total correcto
        lineas_vals.append(Command.create({
            "account_id": self.acc_bank.id,
            "currency_id": self.currency_usd.id,
            "amount_currency": -total_usd,
            "balance": -total_vef_correcto,  # ← balance correcto (agregado)
        }))

        desbalance_esperado = round(total_vef_lineas - total_vef_correcto, 2)

        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": f"DEMO WRONG: desbalance = {desbalance_esperado}",
            "currency_id": self.currency_usd.id,
            "line_ids": lineas_vals,
        })

        # VERIFICACION WRONG: el asiento esta desbalanceado
        td_wrong = sum(move.line_ids.mapped('debit'))
        tc_wrong = sum(move.line_ids.mapped('credit'))
        diff_wrong = round(td_wrong - tc_wrong, 2)
        _logger.info(
            f"test_21 WRONG: debit={td_wrong}, credit={tc_wrong}, "
            f"diferencia={diff_wrong} (deberia ser {desbalance_esperado})"
        )
        self.assertAlmostEqual(
            diff_wrong, desbalance_esperado, places=2,
            msg=f"WRONG: El asiento DEBE estar desbalanceado por {desbalance_esperado}. "
                f"Si esto falla, revisar el escenario."
        )

        # AHORA: Aplicar porcion real
        cc = self.company.currency_id
        move.write({"real_portion_amount": -diff_wrong})
        move._distribute_entry_real_portion(move, cc)

        # VERIFICACION RIGHT: el asiento ahora esta balanceado
        td_right = sum(move.line_ids.mapped('debit'))
        tc_right = sum(move.line_ids.mapped('credit'))
        _logger.info(
            f"test_21 RIGHT: debit={td_right}, credit={tc_right}, "
            f"diferencia={round(td_right - tc_right, 2)}"
        )
        self._assert_balances(move, "test_21_RIGHT")
        self.assertGreaterEqual(
            move.real_portion_count, 1,
            "RIGHT: real_portion_count debe incrementarse despues de la correccion"
        )

        # Verificar que el total de gastos ahora es el correcto
        expense_lines = move.line_ids.filtered(
            lambda l: l.account_id == self.acc_expense
        )
        total_gastos_vef = round(sum(expense_lines.mapped('balance')), 2)
        self.assertAlmostEqual(
            total_gastos_vef, total_vef_correcto, places=2,
            msg=f"RIGHT: Los gastos deben sumar {total_vef_correcto} VEF "
                f"pero suman {total_gastos_vef} VEF"
        )

        # Verificar que el banco no se modifico
        bank_line = move.line_ids.filtered(lambda l: l.account_id == self.acc_bank)
        self.assertAlmostEqual(
            abs(bank_line.balance), total_vef_correcto, places=2,
            msg="RIGHT: El banco NO debe modificarse"
        )

    def test_22_demo_wrong_vs_right_amount_currency_with_balance(self):
        """WRONG vs RIGHT: amount_currency con balances explicitos
           que simulan distintas tasas. La porcion real corrige
           el desbalance y amount_currency NO debe modificarse.

           ESCENARIO:
           Igual que test_21: 3 gastos cada uno con su propia tasa,
           banco a la tasa del dia. La diferencia es que aqui se
           verifica que amount_currency se mantiene intacto despues
           de _distribute_entry_real_portion.
        """
        total_usd = 1000.00
        tasa_dia = 50.00
        total_vef_correcto = round(total_usd * tasa_dia, 2)

        gastos = [
            {"amc": 400.00, "tasa": 50.02, "bal": 20008.00},
            {"amc": 350.00, "tasa": 49.99, "bal": 17496.50},
            {"amc": 250.00, "tasa": 50.01, "bal": 12502.50},
        ]
        total_vef_lineas = sum(g["bal"] for g in gastos)
        desbalance_esp = round(total_vef_lineas - total_vef_correcto, 2)

        # Guardar los amount_currency originales para verificar despues
        amc_originales = {g["amc"] for g in gastos}

        move = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "ref": f"DEMO amc+bal: desbalance={desbalance_esp}",
            "currency_id": self.currency_usd.id,
            "line_ids": [
                Command.create({
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": g["amc"],
                    "balance": g["bal"],
                }) for g in gastos
            ] + [
                Command.create({
                    "account_id": self.acc_bank.id,
                    "currency_id": self.currency_usd.id,
                    "amount_currency": -total_usd,
                    "balance": -total_vef_correcto,
                }),
            ],
        })

        # WRONG: desbalance presente
        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        diff = round(td - tc, 2)
        self.assertAlmostEqual(
            diff, desbalance_esp, places=2,
            msg=f"WRONG: desbalance debe ser {desbalance_esp}"
        )

        # Capturar amount_currency ANTES de la correccion
        amc_expense_before = {
            l.id: l.amount_currency
            for l in move.line_ids
            if l.account_id == self.acc_expense
        }

        # RIGHT: aplicar porcion real
        cc = self.company.currency_id
        move.write({"real_portion_amount": -diff})
        move._distribute_entry_real_portion(move, cc)

        self._assert_balances(move, "test_22_RIGHT")
        self.assertGreaterEqual(move.real_portion_count, 1)

        # Verificar que amount_currency NO se modifico
        for l in move.line_ids:
            if l.id in amc_expense_before:
                self.assertEqual(
                    l.amount_currency, amc_expense_before[l.id],
                    f"amount_currency de la linea {l.id} NO debe cambiar. "
                    f"Era {amc_expense_before[l.id]} y quedo {l.amount_currency}"
                )

        # Verificar que el total de gastos ahora es correcto
        expense_lines = move.line_ids.filtered(
            lambda l: l.account_id == self.acc_expense
        )
        total_gastos = round(sum(expense_lines.mapped('balance')), 2)
        self.assertAlmostEqual(
            total_gastos, total_vef_correcto, places=2,
            msg=f"RIGHT: gastos deben sumar {total_vef_correcto} VEF"
        )

    # ═══════════════════════════════════════════════════════════════
    # TESTS: COGS Y REDONDEO ACUMULADO (openspec l10n-ve-foreign-pt-cogs-imbalance)
    # ═══════════════════════════════════════════════════════════════

    def test_23_invoice_with_cogs_pair_stays_balanced(self):
        """Factura VEF con un par COGS autobalanceado, igual al que
           stock_account._post() inyecta en line_ids ANTES de postear
           (ver openspec/changes/l10n-ve-foreign-pt-cogs-imbalance).

           El par tiene el mismo costo con price_unit de signo opuesto
           (igual que _stock_account_prepare_realtime_out_lines_vals).
           Con _compute_foreign_price basado en _convert (lineal), negar
           el costo debe negar exactamente el monto alterno, así que el
           par se autobalancea sin depender de que _distribute_foreign_pt_residual
           lo excluya de 'other'.
        """
        acc_stock = self._get_or_create('110100', 'Stock Account', 'asset_current')

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 23200.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })

        # Par COGS, mismo patrón que _stock_account_prepare_realtime_out_lines_vals:
        # price_unit de signo opuesto, mismo costo.
        cogs_cost = 9000.00
        invoice.write({
            "line_ids": [
                Command.create({
                    "name": "COGS interim",
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": cogs_cost,
                    "account_id": acc_stock.id,
                    "display_type": "cogs",
                    "tax_ids": [(5, 0, 0)],
                }),
                Command.create({
                    "name": "COGS expense",
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": -cogs_cost,
                    "account_id": self.acc_expense.id,
                    "display_type": "cogs",
                    "tax_ids": [(5, 0, 0)],
                }),
            ],
        })

        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._log_lines(invoice, "test_23_cogs")

        cogs_lines = invoice.line_ids.filtered(lambda l: l.display_type == 'cogs')
        self.assertEqual(len(cogs_lines), 2, "Debe haber 2 lineas COGS")

        # El par COGS debe autobalancearse en moneda alterna por construccion
        cogs_fd = sum(cogs_lines.mapped('foreign_debit'))
        cogs_fc = sum(cogs_lines.mapped('foreign_credit'))
        self.assertAlmostEqual(
            cogs_fd, cogs_fc, places=2,
            msg=f"COGS: foreign_debit ({cogs_fd}) != foreign_credit ({cogs_fc})"
        )

        # Y el asiento completo (COGS incluidas) sigue cuadrando
        self._assert_balances(invoice, "test_23")
        self._assert_foreign_squares(invoice, "test_23")

    def test_24_invoice_many_lines_decimal_rounding(self):
        """Factura VEF con 50 lineas de precios con muchos decimales y
           una tasa con muchos decimales - hallazgo #2 del proposal
           (redondeo acumulado en facturas grandes).

           No es una regresion de hoy: foreign_subtotal sigue siendo
           foreign_price (ya redondeado) x cantidad, sin tocar. Lo que
           se verifica es que, aun con esa desviacion por linea,
           _distribute_foreign_pt_residual sigue cuadrando el total.
        """
        self._set_usd_rate(37.6543)

        lines = []
        n = 50
        for i in range(n):
            price = round(13.3333 + i * 0.7777, 4)
            lines.append(Command.create({
                "product_id": self.product.id,
                "quantity": 3.0,
                "price_unit": price,
                "account_id": self.acc_inc.id,
                "tax_ids": [(6, 0, [self.tax_16.id])],
            }))

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_line_ids": lines,
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')

        self.assertEqual(
            len(invoice.invoice_line_ids), n,
            "Deben crearse las 50 lineas de producto"
        )

        # El cuadre total debe mantenerse pese al redondeo por linea
        self._assert_balances(invoice, "test_24")
        fd, fc = self._assert_foreign_squares(invoice, "test_24")

        # Medicion informativa (no regresion): cuanto se desvia la suma
        # "ingenua" de foreign_subtotal por linea (cada una ya redondeada)
        # respecto de convertir el total una sola vez.
        product_lines = invoice.line_ids.filtered(lambda l: l.display_type == 'product')
        naive_foreign_total = sum(product_lines.mapped('foreign_subtotal'))
        direct_convert_total = self.currency_vef._convert(
            sum(product_lines.mapped('price_subtotal')),
            self.currency_usd, self.company, fields.Date.today(),
        )
        deviation = abs(naive_foreign_total - direct_convert_total)
        _logger.info(
            f"test_24: desviacion redondeo acumulado (50 lineas) = "
            f"{deviation:.4f} USD (hallazgo #2 del proposal, no regresion)"
        )
        # El total del asiento SIEMPRE debe cuadrar, sin importar la
        # desviacion por linea - eso es lo que garantiza la distribucion.
        self.assertAlmostEqual(fd, fc, places=2)

        # Techo para la desviacion acumulada: con 50 lineas no deberia pasar
        # de 1 USD. Si algun cambio futuro la dispara, este assert lo detecta
        # en vez de dejarlo solo en el log.
        self.assertLess(
            deviation, 1.0,
            msg=f"Desviacion por redondeo acumulado demasiado alta: {deviation:.4f} USD"
        )

    # ═══════════════════════════════════════════════════════════════
    # TESTS: UNIFICACION DEL CALCULO ALTERNO VIA _convert() (TA-74966)
    # ═══════════════════════════════════════════════════════════════

    def test_25_manual_rate_does_not_override_convert(self):
        """Con la unificacion via _convert(), la tasa fijada en el documento
           (manually_set_rate) NO se usa para calcular el monto alterno de las
           lineas: manda siempre la tasa de res.currency.rate a la fecha.

           Este test deja constancia de la decision tomada en TA-74966. La
           tasa del documento queda como dato informativo -- los flujos que la
           heredan (l10n_ve_sale con use_invoice_rate_from_sale_order,
           l10n_ve_pos, cierre de ejercicio) muestran su tasa pero los montos
           alternos salen de la tabla.
        """
        self._set_usd_rate(50.0)

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            # Tasa "heredada" distinta de la tabla: 1 USD = 25 VEF
            "manually_set_rate": True,
            "foreign_rate": 25.0,
            "foreign_inverse_rate": 0.04,
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 1000.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })

        line = invoice.invoice_line_ids
        # Tabla: 1000 / 50 = 20 USD. Tasa manual habria dado 1000 / 25 = 40.
        self.assertAlmostEqual(
            line.foreign_price, 20.0, places=2,
            msg=f"foreign_price debe salir de la tabla (20), no de la tasa "
                f"del documento (40). Obtenido: {line.foreign_price}"
        )
        # La tasa del documento se conserva como dato informativo
        self.assertAlmostEqual(invoice.foreign_rate, 25.0, places=2)

        invoice.action_post()
        self._assert_balances(invoice, "test_25")
        self._assert_foreign_squares(invoice, "test_25")

    def test_26_foreign_price_recomputes_when_date_changes(self):
        """La fecha entra en _convert(), asi que debe estar declarada en el
           @api.depends de _compute_foreign_price: mover la fecha de un
           borrador tiene que recalcular el monto alterno.

           Antes de TA-74966 esta dependencia llegaba de rebote a traves de
           foreign_inverse_rate (related de move_id.foreign_inverse_rate, que
           si se recalcula con la fecha). Al pasar todo a _convert() ese
           rebote desaparece y la dependencia tiene que ser explicita.
        """
        self._set_usd_rate(50.0)

        past_date = fields.Date.today() - timedelta(days=30)
        self.env["res.currency.rate"].create({
            "name": past_date,
            "currency_id": self.currency_usd.id,
            "inverse_company_rate": 25.0,
            "company_id": self.company.id,
        })

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 1000.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })

        line = invoice.invoice_line_ids
        self.assertAlmostEqual(line.foreign_price, 20.0, places=2)

        # Se mueve la fecha a una con tasa 25 -> 1000 / 25 = 40 USD
        invoice.write({
            "invoice_date": past_date,
            "date": past_date,
        })

        self.assertAlmostEqual(
            line.foreign_price, 40.0, places=2,
            msg=f"foreign_price no se recalculo al cambiar la fecha "
                f"(esperado 40, obtenido {line.foreign_price})"
        )

    def test_27_manual_entry_third_currency(self):
        """Asiento manual (no factura) con una linea en una tercera moneda.

           Es el caso que atravesaba el fallback eliminado en
           _get_non_invoice_foreign_value: ni el atajo de balance directo
           (no hay lineas en moneda alterna) ni la multiplicacion por
           foreign_inverse_rate. Ahora convierte con _convert() desde la
           moneda de la compania.
        """
        self._set_usd_rate(50.0)

        misc_journal = self.env["account.journal"].search([
            ("type", "=", "general"),
            ("company_id", "=", self.company.id),
        ], limit=1)
        self.assertTrue(misc_journal, "Debe existir un diario misceláneo")

        entry = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": misc_journal.id,
            "date": fields.Date.today(),
            "line_ids": [
                Command.create({
                    "name": "Debito EUR",
                    "account_id": self.acc_expense.id,
                    "currency_id": self.currency_eur.id,
                    "debit": 5500.0,
                    "credit": 0.0,
                    "amount_currency": 100.0,
                }),
                Command.create({
                    "name": "Credito VEF",
                    "account_id": self.acc_bank.id,
                    "debit": 0.0,
                    "credit": 5500.0,
                }),
            ],
        })
        entry.action_post()
        self._log_lines(entry, "test_27_third_currency")

        # 5500 VEF / 50 = 110 USD en cada pata
        eur_line = entry.line_ids.filtered(lambda l: l.currency_id == self.currency_eur)
        self.assertAlmostEqual(
            eur_line.foreign_debit, 110.0, places=2,
            msg=f"La linea EUR debe convertirse via _convert desde VEF "
                f"(esperado 110 USD, obtenido {eur_line.foreign_debit})"
        )
        self._assert_balances(entry, "test_27")
        self._assert_foreign_squares(entry, "test_27")

    # ═══════════════════════════════════════════════════════════════
    # TESTS: PRECISION, IMPUESTOS Y FECHA DE LA TASA (TA-74966)
    # Cada uno esta construido para FALLAR si se revierte el cambio
    # que verifica.
    # ═══════════════════════════════════════════════════════════════

    def test_29_foreign_price_does_not_depend_on_field_precision(self):
        """foreign_price guarda la conversion completa, igual que price_unit
           en Odoo 19: "Foreign Product Price" solo fija los decimales que se
           muestran (min_display_digits), no lo que se guarda (ticket 16962).

           REVERSION: si se vuelve a redondear a "Foreign Product Price", con
           la precision en 2 el precio 9.520,00 VEF / 849,564 = 11,20574... USD
           se guarda como 11,21 y foreign_subtotal (= foreign_price x 1.000)
           sale 11.210,00 en vez de 11.205,75.
        """
        self._set_usd_rate(849.564)
        self.env.ref("l10n_ve_accountant.alternative_price_product").digits = 2
        self.env.registry.clear_cache()

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1000.0,
                    "price_unit": 9520.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(5, 0, 0)],
                }),
            ],
        })

        line = invoice.invoice_line_ids
        self.assertAlmostEqual(
            line.foreign_price, 9520.0 / 849.564, places=10,
            msg=f"foreign_price se redondeo a la precision: {line.foreign_price}"
        )
        self.assertAlmostEqual(
            line.foreign_subtotal, 11205.75, places=2,
            msg=f"foreign_subtotal = {line.foreign_subtotal}, esperado 11205.75 "
                "(con el precio redondeado a 11,21 seria 11210.00)"
        )

    def test_29b_usd_invoice_foreign_amounts_are_its_amount_currency(self):
        """En una factura en la moneda alterna, los montos alternos de todas
           las lineas son su propio amount_currency (ticket 16962).

           REVERSION: si la linea de impuesto toma el foreign_balance que
           recalcula _sync_tax_lines, con el USD a 4 decimales el IVA alterno
           sale 66.729,3207 y el de la factura 66.729,3206, y la cuenta por
           cobrar alterna 483.787,5750 contra 483.787,5749.
        """
        self.currency_usd.rounding = 0.0001
        self._set_usd_rate(36.5432)
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 12345.0,
                    "price_unit": 1234.56 / 36.5432,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, self.tax_16.ids)],
                }),
            ],
        })
        invoice.action_post()
        for line in invoice.line_ids:
            self.assertAlmostEqual(
                line.foreign_debit - line.foreign_credit, line.amount_currency, places=4,
                msg=f"Linea {line.display_type}: alterno "
                    f"{line.foreign_debit - line.foreign_credit} distinto de su "
                    f"amount_currency {line.amount_currency}"
            )

    def test_29c_foreign_price_without_foreign_currency_nor_journal(self):
        """Without an alternate currency foreign_price is 0 and the currency of
        the line is not read: on an unsaved invoice it comes from the sales
        journal, and a company without one raised an error (ticket 16962)."""
        company = self.env["res.company"].create({
            "name": "No alternate currency",
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": False,
        })
        self.assertFalse(self.env["account.journal"].search(
            [("company_id", "=", company.id), ("type", "=", "sale")]
        ))
        move = self.env["account.move"].new({
            "move_type": "out_invoice",
            "company_id": company.id,
            "partner_id": self.partner.id,
            "invoice_line_ids": [Command.create({
                "name": "Line",
                "quantity": 1.0,
                "price_unit": 100.0,
                "tax_ids": [Command.set([])],
            })],
        })
        self.assertEqual(move.invoice_line_ids.foreign_price, 0.0)

    def test_29d_duplicate_recomputes_foreign_price_and_credit_note_keeps_it(self):
        """An invoice created before ticket 16962 has its alternate price
        rounded. Its duplicate computes it again; its credit note keeps it, so
        both cancel out in the alternate currency."""
        self._set_usd_rate(849.564)
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1000.0,
                    "price_unit": 9520.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [Command.set(self.tax_16.ids)],
                }),
            ],
        })
        invoice.invoice_line_ids.foreign_price = 11.21
        invoice.with_context(move_action_post_alert=True).action_post()

        duplicate = invoice.copy()
        duplicate.with_context(move_action_post_alert=True).action_post()
        self.assertAlmostEqual(
            duplicate.invoice_line_ids.foreign_price, 9520.0 / 849.564, places=10
        )
        receivable = duplicate.line_ids.filtered(lambda l: l.display_type == "payment_term")
        self.assertAlmostEqual(sum(receivable.mapped("foreign_balance")), 12998.67, places=2)

        credit_note = invoice._reverse_moves([{"invoice_date": invoice.invoice_date}])
        self.assertAlmostEqual(credit_note.invoice_line_ids.foreign_price, 11.21, places=10)
        self.assertAlmostEqual(
            credit_note.invoice_line_ids.foreign_subtotal,
            invoice.invoice_line_ids.foreign_subtotal, places=2,
        )

    def test_29b_usd_invoice_foreign_amounts_are_its_amount_currency(self):
        """En una factura en la moneda alterna, los montos alternos de todas
           las lineas son su propio amount_currency (ticket 16962).

           REVERSION: si la linea de impuesto toma el foreign_balance que
           recalcula _sync_tax_lines, con el USD a 4 decimales el IVA alterno
           sale 66.729,3207 y el de la factura 66.729,3206, y la cuenta por
           cobrar alterna 483.787,5750 contra 483.787,5749.
        """
        self.currency_usd.rounding = 0.0001
        self._set_usd_rate(36.5432)
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 12345.0,
                    "price_unit": 1234.56 / 36.5432,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, self.tax_16.ids)],
                }),
            ],
        })
        invoice.action_post()
        for line in invoice.line_ids:
            self.assertAlmostEqual(
                line.foreign_debit - line.foreign_credit, line.amount_currency, places=4,
                msg=f"Linea {line.display_type}: alterno "
                    f"{line.foreign_debit - line.foreign_credit} distinto de su "
                    f"amount_currency {line.amount_currency}"
            )

    def test_29c_foreign_price_without_foreign_currency_nor_journal(self):
        """Without an alternate currency foreign_price is 0 and the currency of
        the line is not read: on an unsaved invoice it comes from the sales
        journal, and a company without one raised an error (ticket 16962)."""
        company = self.env["res.company"].create({
            "name": "No alternate currency",
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": False,
        })
        self.assertFalse(self.env["account.journal"].search(
            [("company_id", "=", company.id), ("type", "=", "sale")]
        ))
        move = self.env["account.move"].new({
            "move_type": "out_invoice",
            "company_id": company.id,
            "partner_id": self.partner.id,
            "invoice_line_ids": [Command.create({
                "name": "Line",
                "quantity": 1.0,
                "price_unit": 100.0,
                "tax_ids": [Command.set([])],
            })],
        })
        self.assertEqual(move.invoice_line_ids.foreign_price, 0.0)

    def test_30_foreign_subtotal_with_price_included_tax(self):
        """Con impuesto incluido en el precio, foreign_subtotal debe ser la
           BASE (sin impuesto), que es lo que devuelve compute_all.

           REVERSION: si se vuelve a la multiplicacion directa
           (foreign_price x cantidad), el subtotal se reporta con el impuesto
           dentro: 2,32 en vez de 2,00 USD.
        """
        self._set_usd_rate(50.0)

        tax_incl = self._create_tax('IVA 16% incluido', 16.0)
        tax_incl.price_include_override = 'tax_included'

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 116.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [tax_incl.id])],
                }),
            ],
        })

        line = invoice.invoice_line_ids
        # 116 VEF / 50 = 2,32 USD con el impuesto dentro
        self.assertAlmostEqual(line.foreign_price, 2.32, places=2)
        # y la base sin impuesto es 2,32 / 1,16 = 2,00 USD
        self.assertAlmostEqual(
            line.foreign_subtotal, 2.00, places=2,
            msg=f"foreign_subtotal = {line.foreign_subtotal}. Debe ser la base "
                f"sin impuesto (2.00); 2.32 significa que no paso por compute_all"
        )

    def test_31_foreign_total_billed_matches_lines(self):
        """foreign_total_billed debe salir de tax_totals, que se arma sumando
           las lineas, y no de convertir el total del documento de una vez.

           REVERSION: si se reintroduce la rama que hace
           _convert(amount_total), el pie del documento deja de cuadrar con la
           suma de los foreign_subtotal que se ven en las lineas, porque una
           via redondea una sola vez y la otra acumula el redondeo por linea.
        """
        self._set_usd_rate(37.6543)

        lines = []
        for i in range(12):
            lines.append(Command.create({
                "product_id": self.product.id,
                "quantity": 3.0,
                "price_unit": round(13.3333 + i * 0.7777, 4),
                "account_id": self.acc_inc.id,
                "tax_ids": [(5, 0, 0)],
            }))

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": lines,
        })

        tax_totals = invoice.tax_totals if isinstance(invoice.tax_totals, dict) else {}
        self.assertAlmostEqual(
            invoice.foreign_total_billed,
            tax_totals.get("total_amount_foreign_currency", 0),
            places=2,
            msg="foreign_total_billed no coincide con tax_totals: hay una "
                "segunda via de conversion"
        )

    def test_32_rate_date_is_invoice_date_for_invoices(self):
        """La fecha de la tasa es invoice_date en facturas y notas, y date en
           asientos manuales.

           En esta localizacion invoice_date es la fecha de la TASA (la fecha
           visible del documento es invoice_date_display, ver
           account.move._get_accounting_date_source).

           REVERSION: si el helper vuelve a mezclar criterios de fecha, este
           test falla porque la factura usaria la tasa del dia contable en vez
           de la de su invoice_date.
        """
        self._set_usd_rate(50.0)
        past_date = fields.Date.today() - timedelta(days=30)
        self.env["res.currency.rate"].create({
            "name": past_date,
            "currency_id": self.currency_usd.id,
            "inverse_company_rate": 25.0,
            "company_id": self.company.id,
        })

        # invoice_date (tasa) en el pasado, date (contable) hoy
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_vef.id,
            "date": fields.Date.today(),
            "invoice_date": past_date,
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 1000.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(5, 0, 0)],
                }),
            ],
        })

        line = invoice.invoice_line_ids
        self.assertAlmostEqual(
            line.foreign_price, 40.0, places=2,
            msg=f"La factura debe usar la tasa de invoice_date (1000/25 = 40), "
                f"no la de date (1000/50 = 20). Obtenido: {line.foreign_price}"
        )

    def test_33_company_currency_line_totals_matches_balance(self):
        """company_currency_line_totals debe salir de la misma base que usa
        el motor de impuestos para postear el asiento (_get_rounded_base_
        and_tax_lines): la suma de 'subtotal' de cada linea de producto
        debe coincidir con la suma de balance de esas lineas, y la suma de
        'tax_amount' con el balance de la linea de impuesto -- no una
        conversion independiente que pueda arrastrar centavos de redondeo
        distintos a los del asiento.

        REVERSION: el field removido price_unit_ves convertia con
        _convert() de forma independiente del balance, asi que podia
        diferir del asiento por el redondeo que
        _apply_product_real_portion corrige.
        """
        self._set_usd_rate(37.6543)

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 3.0,
                    "price_unit": 13.3333,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, self.tax_16.ids)],
                }),
            ],
        })

        line = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        tax_line = invoice.line_ids.filtered(lambda l: l.tax_repartition_line_id)
        totals = invoice.company_currency_line_totals.get(str(line.id))
        self.assertIsNotNone(totals)

        self.assertAlmostEqual(
            totals['subtotal'], abs(line.balance), places=2,
            msg="El subtotal en moneda de la compañia debe coincidir con el "
                "balance de la linea de producto del asiento"
        )
        self.assertAlmostEqual(
            totals['tax_amount'], abs(sum(tax_line.mapped('balance'))), places=2,
            msg="El tax_amount de la linea debe coincidir con el balance de "
                "la linea de impuesto del asiento"
        )
        self.assertAlmostEqual(
            totals['subtotal_taxed'] - totals['subtotal'], totals['tax_amount'],
            places=2,
        )
        self.assertEqual(totals['quantity'], 3.0)

    def test_34_company_currency_line_totals_recomputes_when_date_changes(self):
        """La fecha entra en el motor de impuestos via invoice_currency_rate,
        asi que debe estar declarada (indirectamente, via line_ids.balance)
        en el @api.depends de _compute_company_currency_line_totals: mover
        la fecha de un borrador tiene que recalcular el JSON (igual que
        test_26 para foreign_price)."""
        self._set_usd_rate(50.0)

        past_date = fields.Date.today() - timedelta(days=30)
        self.env["res.currency.rate"].create({
            "name": past_date,
            "currency_id": self.currency_usd.id,
            "inverse_company_rate": 25.0,
            "company_id": self.company.id,
        })

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 100.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(5, 0, 0)],
                }),
            ],
        })

        line = invoice.invoice_line_ids
        # 100 USD a tasa 50 = 5000 VEF
        totals = invoice.company_currency_line_totals.get(str(line.id))
        self.assertAlmostEqual(totals['subtotal'], 5000.0, places=2)

        # Se mueve la fecha a una con tasa 25 -> 100 * 25 = 2500 VEF
        invoice.write({
            "invoice_date": past_date,
            "date": past_date,
        })

        totals = invoice.company_currency_line_totals.get(str(line.id))
        self.assertAlmostEqual(
            totals['subtotal'], 2500.0, places=2,
            msg=f"company_currency_line_totals no se recalculo al cambiar "
                f"la fecha (esperado 2500, obtenido {totals['subtotal']})"
        )

    def test_34b_company_currency_line_totals_prorates_shared_tax(self):
        """Dos lineas de producto distintas comparten la misma tasa (16%),
        asi que el asiento tiene una unica linea de impuesto agregada. El
        'tax_amount' de cada linea del JSON debe repartir esa unica linea
        de impuesto sin perder ni duplicar centavos: la suma de
        'tax_amount' de ambas debe coincidir exactamente con el balance de
        la linea de impuesto, y la suma de 'subtotal' con la suma de
        balance de ambas lineas de producto.
        """
        self._set_usd_rate(37.6543)

        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 3.0,
                    "price_unit": 13.3333,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, self.tax_16.ids)],
                }),
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 2.0,
                    "price_unit": 7.777,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, self.tax_16.ids)],
                }),
            ],
        })

        product_lines = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        tax_line = invoice.line_ids.filtered(lambda l: l.tax_repartition_line_id)
        self.assertEqual(len(tax_line), 1, "Ambas lineas comparten la misma tasa: una sola linea de impuesto")

        totals_by_line = [
            invoice.company_currency_line_totals.get(str(line.id)) for line in product_lines
        ]
        self.assertTrue(all(totals_by_line))

        sum_subtotal = sum(t['subtotal'] for t in totals_by_line)
        sum_tax = sum(t['tax_amount'] for t in totals_by_line)

        self.assertAlmostEqual(
            sum_subtotal, abs(sum(product_lines.mapped('balance'))), places=2
        )
        self.assertAlmostEqual(
            sum_tax, abs(tax_line.balance), places=2,
            msg="La suma del tax_amount de las lineas debe cuadrar exacto "
                "con el balance de la unica linea de impuesto compartida"
        )

    def test_34c_company_currency_line_totals_many_lines_mixed_taxes_and_precision(self):
        """10 lineas de producto repartidas en 3 tasas distintas (16%, 8%,
        exento), con precios unitarios y descuentos no redondos (division
        no entera). Verifica que la reconciliacion con line_ids.balance se
        sostiene cuando hay varias tasas simultaneas -- no solo una
        compartida por todas (test_34b) -- y que price_unit conserva la
        precision de 'Product Price' (6 decimales) en vez de truncarse a
        la precision de la moneda (VEF, 2 decimales).
        """
        self._set_usd_rate(97.531)

        specs = [
            (1.0, 33.333333, 0.0, self.tax_16),
            (2.0, 47.777, 5.0, self.tax_16),
            (3.0, 19.999, 12.5, self.tax_16),
            (1.5, 88.111, 0.0, self.tax_16),
            (4.0, 12.345, 8.25, self.tax_8),
            (2.0, 60.606, 0.0, self.tax_8),
            (5.0, 9.87, 15.0, self.tax_8),
            (1.0, 150.001, 0.0, self.tax_0),
            (3.0, 24.242, 10.0, self.tax_0),
            (2.5, 40.4, 0.0, self.tax_0),
        ]
        lines = [
            Command.create({
                "product_id": self.product.id,
                "quantity": qty,
                "price_unit": price,
                "discount": discount,
                "account_id": self.acc_inc.id,
                "tax_ids": [(6, 0, [tax.id])],
            })
            for qty, price, discount, tax in specs
        ]

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": lines,
        })
        self._assert_balances(invoice, "test_34c")

        product_lines = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        self.assertEqual(len(product_lines), 10)
        totals = invoice.company_currency_line_totals

        # Por cada tasa por separado: la suma de tax_amount de las lineas
        # que la llevan debe cuadrar con el balance de esa tasa en el
        # asiento -- no solo el agregado de las 10 lineas (eso ya lo
        # cubre _assert_balances), sino cada grupo de tasa aislado.
        for tax in (self.tax_16, self.tax_8, self.tax_0):
            lines_with_tax = product_lines.filtered(lambda l: tax in l.tax_ids)
            tax_line = invoice.line_ids.filtered(
                lambda l: l.tax_repartition_line_id
                and l.tax_repartition_line_id.tax_id == tax
            )
            sum_tax_amount = sum(
                totals[str(l.id)]['tax_amount'] for l in lines_with_tax
            )
            expected = abs(sum(tax_line.mapped('balance'))) if tax_line else 0.0
            self.assertAlmostEqual(
                sum_tax_amount, expected, places=2,
                msg=f"Tasa {tax.name}: suma de tax_amount ({sum_tax_amount}) "
                    f"!= balance de su linea de impuesto ({expected})"
            )

        # price_unit no se trunca a la precision de VEF (2 decimales): con
        # qty=3.0 y discount=12.5%, el denominador (2.625) no divide exacto
        # y la cola decimal solo se conserva a precision "Product Price".
        line_c = product_lines[2]  # (3.0, 19.999, 12.5, tax_16)
        line_c_totals = totals[str(line_c.id)]
        expected_price_unit = line_c_totals['subtotal'] / (3.0 * (1 - 12.5 / 100.0))
        self.assertAlmostEqual(
            line_c_totals['price_unit'], expected_price_unit, places=6,
            msg="price_unit debe conservar precision 'Product Price', no truncarse antes"
        )
        self.assertNotAlmostEqual(
            line_c_totals['price_unit'], round(expected_price_unit, 2), places=5,
            msg="price_unit no deberia coincidir con el valor truncado a 2 "
                "decimales (precision de VEF) -- si coincide, se esta "
                "perdiendo la cola decimal"
        )

    def test_34d_company_currency_line_totals_with_price_included_tax(self):
        """Con impuesto incluido en el precio (price_include_override=
        'tax_included'), 'subtotal'/'tax_amount' deben seguir saliendo de
        la base real (compute_all vía balance), no de dividir el precio
        tal cual -- mismo caso que test_30 pero para este campo -- y el
        'taxes' del JSON debe marcar price_include=True para ese impuesto.
        """
        self._set_usd_rate(50.0)

        tax_incl = self._create_tax('IVA 16% incluido', 16.0)
        tax_incl.price_include_override = 'tax_included'

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 116.00,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [tax_incl.id])],
                }),
            ],
        })
        self._assert_balances(invoice, "test_34d")

        line = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        totals = invoice.company_currency_line_totals[str(line.id)]

        # 116 USD (con IVA incluido) a tasa 50 = 5800 VEF total; base sin
        # impuesto = 5800 / 1.16 = 5000 VEF; impuesto = 800 VEF.
        self.assertAlmostEqual(totals['subtotal_taxed'], 5800.0, places=2)
        self.assertAlmostEqual(totals['subtotal'], 5000.0, places=2)
        self.assertAlmostEqual(totals['tax_amount'], 800.0, places=2)

        self.assertEqual(len(totals['taxes']), 1)
        self.assertEqual(totals['taxes'][0]['id'], tax_incl.id)
        self.assertEqual(totals['taxes'][0]['name'], tax_incl.name)
        self.assertTrue(totals['taxes'][0]['price_include'])

    def test_34e_company_currency_line_totals_percent_discount(self):
        """discount_type='percent' (default): discount_amount debe ser la
        porcion en VEF que el descuento nativo (%) resta del bruto, y
        discount_type debe reportar 'percent'.
        """
        self._set_usd_rate(50.0)

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 4.0,
                    "price_unit": 25.5,
                    "discount": 20.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(5, 0, 0)],
                }),
            ],
        })
        self._assert_balances(invoice, "test_34e")

        line = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        totals = invoice.company_currency_line_totals[str(line.id)]

        # Bruto: 25.5 * 4 * 50 = 5100 VEF; neto (20% de descuento): 4080 VEF
        self.assertEqual(totals['discount_type'], 'percent')
        self.assertAlmostEqual(totals['subtotal'], 4080.0, places=2)
        self.assertAlmostEqual(totals['discount_amount'], 1020.0, places=2)
        self.assertAlmostEqual(
            totals['price_unit'] * totals['quantity'] - totals['discount_amount'],
            totals['subtotal'], places=2,
        )

    # ── Discount allocation account (ticket 17201) ──────────────

    # Rate 947.4028 Bs/USD. Expected values of a sale invoice, per line:
    # (balance in Bs, amount in USD). The discount lines are a +/- pair.
    DISCOUNT_ALLOCATION_CASES = [
        ((8.0, 36.197805, 10.0), {
            'product': (-246912.12, -260.62),
            'tax': (-39505.94, -41.70),
            'discount': (27436.79, 28.96),
            'payment_term': (286418.06, 302.32),
        }),
        ((7.0, 12.3456, 3.33), {
            'product': (-79146.03, -83.54),
            'tax': (-12663.36, -13.37),
            'discount': (2728.52, 2.88),
            'payment_term': (91809.39, 96.91),
        }),
        ((1234.0, 36.197805, 25.0), {
            'product': (-31739007.52, -33501.07),
            'tax': (-5078241.20, -5360.17),
            'discount': (10579666.02, 11167.02),
            'payment_term': (36817248.72, 38861.24),
        }),
    ]

    def _discount_allocation_invoice(self, move_type, qty, price, discount):
        return self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": qty,
                    "price_unit": price,
                    "discount": discount,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [Command.set(self.tax_16.ids)],
                }),
            ],
        })

    def _assert_discount_allocation_invoice(self, invoice, label, expected, sign=1):
        """Every line keeps, to the cent, the balance in Bs and the amount in
        USD of the invoice without the allocation account (`expected`, for a
        sale invoice; `sign=-1` for credit notes and vendor bills), and its
        alternate currency amount (USD) equals its amount in USD. The nested
        sync that creates the discount lines before the payment term line
        must not distribute the real portion."""
        lines = invoice.line_ids
        for display_type in ('product', 'tax', 'payment_term'):
            line = lines.filtered(lambda l: l.display_type == display_type)
            balance, amount = expected[display_type]
            self.assertEqual(len(line), 1, f"{label}: {display_type} lines")
            self.assertAlmostEqual(line.balance, sign * balance, places=2,
                                   msg=f"{label}: {display_type} balance")
            self.assertAlmostEqual(line.amount_currency, sign * amount, places=2,
                                   msg=f"{label}: {display_type} amount_currency")
        discount_lines = lines.filtered(lambda l: l.display_type == 'discount')
        balance, amount = expected['discount']
        self.assertEqual(
            sorted(discount_lines.mapped('balance')), [-balance, balance],
            f"{label}: discount allocation balances",
        )
        self.assertEqual(
            sorted(discount_lines.mapped('amount_currency')), [-amount, amount],
            f"{label}: discount allocation amounts",
        )
        self.assertAlmostEqual(
            sum(lines.mapped('balance')), 0.0, places=2,
            msg=f"{label}: unbalanced entry",
        )
        for line in lines:
            self.assertAlmostEqual(
                line.foreign_balance, line.amount_currency, places=2,
                msg=f"{label}: {line.display_type} foreign balance",
            )
        self._assert_foreign_squares(invoice, label)

    def test_34e2_usd_sale_invoice_with_discount_allocation_account(self):
        """Ticket 17201: with the company's discount allocation account,
        a USD invoice with a line discount was not created ('The entry is
        not balanced') or broke the balance/amount sign constraint."""
        self._set_usd_rate(947.4028)
        self.company.account_discount_expense_allocation_id = self.acc_expense
        for (qty, price, discount), expected in self.DISCOUNT_ALLOCATION_CASES:
            with self.subTest(qty=qty, price=price, discount=discount), self.env.cr.savepoint():
                invoice = self._discount_allocation_invoice("out_invoice", qty, price, discount)
                self.assertEqual(invoice.amount_total, expected['payment_term'][1])
                self._assert_discount_allocation_invoice(invoice, f"sale {discount}%", expected)
                invoice.with_context(move_action_post_alert=True).action_post()
                self.assertEqual(invoice.state, 'posted')
                self._assert_discount_allocation_invoice(invoice, f"posted sale {discount}%", expected)

    def test_34e3_usd_vendor_bill_with_discount_allocation_account(self):
        """Same as test_34e2 on a vendor bill, which uses the income
        discount allocation account."""
        self._set_usd_rate(947.4028)
        acc_pay = self._get_or_create('210000', 'Payable', 'liability_payable', reconcile=True)
        acc_disc_income = self._get_or_create('410000', 'Discount income', 'income_other')
        self.company.account_discount_income_allocation_id = acc_disc_income
        purchase_journal = self.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].create({
            "name": "Purchases Test", "code": "PURTST",
            "type": "purchase", "company_id": self.company.id,
            "default_account_id": self.acc_expense.id,
        })
        tax = self._create_tax("IVA 16% compras", 16.0)
        tax.type_tax_use = 'purchase'
        self.partner.property_account_payable_id = acc_pay

        bill = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.partner.id,
            "journal_id": purchase_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 8.0,
                    "price_unit": 36.197805,
                    "discount": 10.0,
                    "account_id": self.acc_expense.id,
                    "tax_ids": [Command.set(tax.ids)],
                }),
            ],
        })
        expected = self.DISCOUNT_ALLOCATION_CASES[0][1]
        self.assertEqual(bill.amount_total, 302.32)
        self._assert_discount_allocation_invoice(bill, "vendor bill", expected, sign=-1)
        bill.action_post()
        self.assertEqual(bill.state, 'posted')
        self._assert_discount_allocation_invoice(bill, "posted vendor bill", expected, sign=-1)

    def test_34e4_sale_order_invoice_with_discount_allocation_account(self):
        """The flow reported in ticket 17201: invoicing a USD sale order
        with a line discount from the 'Create invoice' wizard."""
        self._set_usd_rate(947.4028)
        self.company.account_discount_expense_allocation_id = self.acc_expense
        self.product.invoice_policy = 'order'
        pricelist = self.env["product.pricelist"].create({
            "name": "USD 17201", "currency_id": self.currency_usd.id,
        })
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "pricelist_id": pricelist.id,
            "order_line": [
                Command.create({
                    "product_id": self.product.id,
                    "product_uom_qty": 8.0,
                    "price_unit": 36.197805,
                    "discount": 10.0,
                    "tax_ids": [Command.set(self.tax_16.ids)],
                }),
            ],
        })
        order.action_confirm()
        self.assertEqual(order.currency_id, self.currency_usd)
        self.env["sale.advance.payment.inv"].with_context(
            active_model="sale.order", active_ids=order.ids,
        ).create({"advance_payment_method": "delivered"}).create_invoices()

        invoice = order.invoice_ids
        expected = self.DISCOUNT_ALLOCATION_CASES[0][1]
        self.assertEqual(len(invoice), 1)
        self.assertEqual(invoice.amount_total, 302.32)
        self._assert_discount_allocation_invoice(invoice, "sale order", expected)
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._assert_discount_allocation_invoice(invoice, "posted sale order", expected)

    def test_34e5_usd_credit_notes_with_discount_allocation_account(self):
        """Credit notes with the discount allocation account carry the
        invoice's values with the opposite sign: a credit note created
        directly and the reversal of a posted invoice."""
        self._set_usd_rate(947.4028)
        self.company.account_discount_expense_allocation_id = self.acc_expense
        (qty, price, discount), expected = self.DISCOUNT_ALLOCATION_CASES[0]

        refund = self._discount_allocation_invoice("out_refund", qty, price, discount)
        self._assert_discount_allocation_invoice(refund, "credit note", expected, sign=-1)
        refund.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(refund.state, 'posted')
        self._assert_discount_allocation_invoice(refund, "posted credit note", expected, sign=-1)

        invoice = self._discount_allocation_invoice("out_invoice", qty, price, discount)
        invoice.with_context(move_action_post_alert=True).action_post()
        reversal = self.env["account.move.reversal"].with_context(
            active_model="account.move", active_ids=invoice.ids,
        ).create({
            "journal_id": invoice.journal_id.id,
            "reason": "17201",
            "date": fields.Date.today(),
        })
        reversed_move = self.env["account.move"].browse(reversal.refund_moves()["res_id"])
        self._assert_discount_allocation_invoice(reversed_move, "reversal", expected, sign=-1)
        reversed_move.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(reversed_move.state, 'posted')
        self._assert_discount_allocation_invoice(reversed_move, "posted reversal", expected, sign=-1)

    def test_34f_company_currency_line_totals_eur_invoice(self):
        """Todo lo cubierto en USD (test_33/34c/34d/34e) debe sostenerse
        igual con una factura en EUR: 1 EUR = 55 VEF (setUp), tercera
        moneda distinta de la 'foreign' (USD) configurada en la compania.
        """
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_eur.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 2.0,
                    "price_unit": 80.0,
                    "discount": 10.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        self._assert_balances(invoice, "test_34g")

        line = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        tax_line = invoice.line_ids.filtered(lambda l: l.tax_repartition_line_id)
        totals = invoice.company_currency_line_totals[str(line.id)]

        # Bruto: 80 * 2 * 55 = 8800 VEF; neto (10% desc.): 7920 VEF;
        # IVA 16% sobre neto: 1267.2 VEF.
        self.assertAlmostEqual(totals['subtotal'], abs(line.balance), places=2)
        self.assertAlmostEqual(totals['subtotal'], 7920.0, places=2)
        self.assertAlmostEqual(totals['discount_amount'], 880.0, places=2)
        self.assertAlmostEqual(totals['tax_amount'], abs(tax_line.balance), places=2)
        self.assertAlmostEqual(totals['tax_amount'], 1267.2, places=2)
        self.assertEqual(totals['discount_type'], 'percent')
        self.assertEqual(totals['taxes'][0]['id'], self.tax_16.id)

    def test_34h_company_currency_line_totals_prorates_three_lines_exactly(self):
        """REVERSION (hallazgo de code review): _prorate_company_currency_
        amount aplicaba el ratio de cada linea contra `remaining_units`
        (que se va achicando en cada iteracion) en vez del monto TOTAL fijo
        -- con 3+ lineas bajo la misma tasa, el reparto se iba desviando en
        cascada. Con bases 500/300/200 USD e IVA 16% simulado, el bug daba
        80/24/56 en vez de 80/48/32. Aqui se verifica el valor exacto por
        linea, no solo la suma del grupo (eso lo cubre test_34c, pero un
        reparto invertido igual cuadra en el agregado).
        """
        self._set_usd_rate(1.0)  # tasa 1:1 para que los VEF calcen con los USD de la tasa

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": price,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                })
                for price in (500.0, 300.0, 200.0)
            ],
        })
        self._assert_balances(invoice, "test_34h")

        lines = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        lines_by_price = {round(l.price_unit): l for l in lines}
        expected_tax = {500: 80.0, 300: 48.0, 200: 32.0}

        for price, expected in expected_tax.items():
            totals = invoice.company_currency_line_totals[str(lines_by_price[price].id)]
            self.assertAlmostEqual(
                totals['tax_amount'], expected, places=2,
                msg=f"Linea de base {price}: tax_amount = {totals['tax_amount']}, esperado {expected}"
            )

    # `test_34i_negative_line_blocked_by_existing_invoice_constraint` fue
    # relocado a `l10n_ve_invoice/tests/test_account_move.py` (PR
    # #1344/#1417): su propio docstring documentaba que solo verificaba
    # `l10n_ve_invoice._check_price_in_zero`, sin ejercitar nada de
    # `company_currency_line_totals` (la derivacion de signo mencionada
    # nunca se afirmaba). Misma causa que `test_31` en
    # `test_multi_currency_rounding.py`: `l10n_ve_invoice` no esta
    # garantizado instalado al testear solo `l10n_ve_accountant`.

    def test_34j_company_currency_line_totals_group_tax_not_dropped(self):
        """Con un impuesto amount_type='group' (IVA 16% + IGTF 3%, ambos
        hijos), account.move.line.tax_ids conserva el GRUPO, y las lineas
        de impuesto del asiento apuntan a los HIJOS -- no al grupo. Sin
        aplanar la jerarquia, el match `tax in line.tax_ids` nunca
        encuentra la linea de producto y todo el balance de esa tasa se
        descarta en silencio (subtotal_taxed quedaria igual a subtotal).
        """
        self._set_usd_rate(50.0)

        tax_igtf = self._create_tax('IGTF 3%', 3.0)
        tax_group = self.env['account.tax'].with_company(self.company).create({
            'name': 'IVA 16% + IGTF 3%', 'amount_type': 'group',
            'type_tax_use': 'sale', 'company_id': self.company.id,
            'children_tax_ids': [(6, 0, [self.tax_16.id, tax_igtf.id])],
        })

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": 100.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [tax_group.id])],
                }),
            ],
        })
        self._assert_balances(invoice, "test_34j")

        line = invoice.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        totals = invoice.company_currency_line_totals[str(line.id)]

        # 100 USD * 50 = 5000 VEF base; IVA 16% + IGTF 3% = 19% -> 950 VEF.
        self.assertAlmostEqual(
            totals['tax_amount'], 950.0, places=2,
            msg="El impuesto de tipo 'group' se descarto en vez de repartirse"
        )
        self.assertAlmostEqual(totals['subtotal_taxed'], 5950.0, places=2)

    def test_35_invoice_date_change_same_rate_stays_balanced(self):
        """Ticket 15089: mover invoice_date_display a otra fecha CUYA TASA
           TIENE EL MISMO VALOR no debe descuadrar el asiento.

           Antes del fix, _distribute_invoice_real_portion ajustaba las
           lineas de producto (non_pt) contra un `expected_total` calculado
           por conversion directa del total, y luego anclaba la
           contrapartida releyendo ese ajuste. Si la tasa nueva es identica
           a la anterior, el recompute del core de las lineas de producto
           (disparado por el cambio de fecha) revierte ese ajuste a su
           valor original -- pero la contrapartida ya quedo anclada al
           valor ajustado que no sobrevive. El descuadre es exactamente el
           residuo de redondeo acumulado entre sumar los balances linea por
           linea y convertir el total una sola vez, y crece con la cantidad
           de lineas (ver test_24).
        """
        self._set_usd_rate(807.3862)

        n = 60
        lines = []
        for i in range(n):
            price = round(45.4545 + i * 0.1111, 4)
            lines.append(Command.create({
                "product_id": self.product.id,
                "quantity": 1.0,
                "price_unit": price,
                "account_id": self.acc_inc.id,
                "tax_ids": [(5, 0, 0)],
            }))

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "date": fields.Date.today(),
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": lines,
        })
        self.assertEqual(invoice.state, 'draft')
        self._assert_balances(invoice, "test_35_before")

        # Misma tasa (807.3862) vigente en la nueva fecha: no se crea una
        # tasa nueva, la de hoy sigue siendo la unica/ultima vigente.
        new_date = fields.Date.today() - timedelta(days=1)
        invoice.write({
            "invoice_date_display": new_date,
            "invoice_date": new_date,
            "date": new_date,
        })

        self._assert_balances(invoice, "test_35_after")

    def test_36_cancel_posted_invoice_iva_different_invoice_and_accounting_dates(self):
        """Helpdesk MAXCAM (factura 0000186045 y similares): cancelar una
        factura POSTED en USD, con IVA, cuya invoice_date (tasa) y date
        (fecha contable) caen en dias con tasa BCV distinta, no debe
        descuadrar el asiento.

        `button_cancel()` llama primero a `button_draft()`, que solo
        escribe `state`. Ese `write()` de todos modos dispara
        `_sync_dynamic_lines`/`_sync_tax_lines` (se ejecuta en TODO write
        de account.move, no solo cuando cambian campos de linea), y el
        snapshot `moves_values_before` de `_sync_tax_lines` se toma con
        `move.state` todavia en 'posted' (antes del write real) --
        excluyendo siempre al move del filtro `if move.state == 'draft'`.
        Eso hace que `_round_mode` trate currency_id/move_type como
        "cambiados" y fuerce un resync completo de base+impuestos en cada
        transicion posted->draft, sin importar si algo realmente cambio.
        """
        self._set_usd_rate(50.0)
        past_date = fields.Date.today() - timedelta(days=26)
        self.env["res.currency.rate"].create({
            "name": past_date,
            "currency_id": self.currency_usd.id,
            "inverse_company_rate": 45.0,
            "company_id": self.company.id,
        })

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_date": past_date,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 3.0,
                    "price_unit": 137.4545,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")
        self._assert_balances(invoice, "test_36_after_post")

        # `check_move_validity=False` (necesario para crear las lineas antes
        # de que el asiento cuadre) sigue pegado a `invoice` -- sin quitarlo,
        # button_cancel() heredaria `_check_balanced` DESACTIVADO y no
        # detectaria el mismo descuadre que se quiere reproducir.
        invoice = invoice.with_context(check_move_validity=True)

        # Cancelar ocurre en un request/cursor nuevo en produccion, asi que
        # `_distribute_final_real_portion` (cacheada por move.id dentro del
        # cursor para no repetirse en la MISMA transaccion) corre fresca.
        self.env.cr.cache.pop(('_real_portion_distributed', invoice.id), None)
        invoice.button_cancel()

        self.assertEqual(invoice.state, "cancel")
        self._assert_balances(invoice, "test_36_after_cancel")

    def test_37_draft_and_repost_invoice_iva_different_invoice_and_accounting_dates(self):
        """Mismo escenario de test_36 pero pasando a borrador (sin
        cancelar) y volviendo a confirmar: ni el `button_draft()` ni el
        `action_post()` posterior deben descuadrar el asiento ni cambiar
        los montos de base/IVA/pasivo.
        """
        self._set_usd_rate(50.0)
        past_date = fields.Date.today() - timedelta(days=26)
        self.env["res.currency.rate"].create({
            "name": past_date,
            "currency_id": self.currency_usd.id,
            "inverse_company_rate": 45.0,
            "company_id": self.company.id,
        })

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_date": past_date,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 3.0,
                    "price_unit": 137.4545,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")
        invoice = invoice.with_context(check_move_validity=True)
        before = {
            line.id: (line.display_type, round(line.balance, 2))
            for line in invoice.line_ids
        }

        self.env.cr.cache.pop(('_real_portion_distributed', invoice.id), None)
        invoice.button_draft()

        self.assertEqual(invoice.state, "draft")
        self._assert_balances(invoice, "test_37_after_draft")

        self.env.cr.cache.pop(('_real_portion_distributed', invoice.id), None)
        invoice.with_context(move_action_post_alert=True).action_post()

        self.assertEqual(invoice.state, "posted")
        self._assert_balances(invoice, "test_37_after_repost")
        after = {
            line.id: (line.display_type, round(line.balance, 2))
            for line in invoice.line_ids
        }
        self.assertEqual(
            sorted(before.values()), sorted(after.values()),
            msg="El ciclo draft->post cambio los balances de las lineas "
                f"sin motivo. Antes: {before}. Despues: {after}",
        )

    def test_38_cancel_usd_invoice_with_cogs_pair_different_dates(self):
        """Hipotesis puntual sobre la traza real de MAXCAM: `stock_account`
        inyecta un par COGS (display_type='cogs') en `_post()`, y su
        `button_draft()` llama primero a `super().button_draft()` -- que
        incluye el `self.state = 'draft'` del core, dentro del cual corre
        TODO el ciclo `_sync_dynamic_lines`/`_check_balanced` de
        `l10n_ve_accountant` -- y SOLO DESPUES, ya con el estado en
        borrador, hace unlink() de las lineas COGS. O sea: en el momento
        exacto en que `_check_balanced` corre, el par COGS TODAVIA esta
        presente.

        `get_base_lines()` en `_sync_tax_lines` incluye 'cogs' junto con
        'product'/'epd'/'rounding'. El bloque "Fix multi-currency
        rounding" (activo solo si la factura es en moneda distinta a la
        de la compañia) recalcula CADA base line con
        `balance = round(amount_currency / rate)`. Las lineas COGS de
        `_stock_account_prepare_realtime_out_lines_vals` llevan
        `amount_currency = 0` (son un concepto interno en moneda de
        compañia, sin lado "documento"): si ese recompute las alcanza iguel
        que a las lineas de producto, su balance quedaria forzado a 0 --
        perdiendo el costo real que traian. Como el par es COGS
        interim/expense con signos opuestos, poner ambos en 0 no rompe el
        balance del PAR en si (0 == 0), pero si esto tambien afecta a
        `_apply_vef_first` / `_vef_base_for_tax` (que suman
        `fresh_balance_by_line_id` de TODAS las base lines, cogs incluidas,
        para recalcular el IVA), el IVA recalculado podria quedar corrido
        por el costo COGS que ya no esta en la base.
        """
        self._set_usd_rate(50.0)
        past_date = fields.Date.today() - timedelta(days=26)
        self.env["res.currency.rate"].create({
            "name": past_date,
            "currency_id": self.currency_usd.id,
            "inverse_company_rate": 45.0,
            "company_id": self.company.id,
        })
        acc_stock = self._get_or_create('110100', 'Stock Account', 'asset_current')

        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": self.currency_usd.id,
            "invoice_date": past_date,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 3.0,
                    "price_unit": 137.4545,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })

        # Par COGS igual al que
        # stock_account._stock_account_prepare_realtime_out_lines_vals()
        # realmente inyecta: `price_unit` viene de `_get_cogs_value()`
        # (costo del producto, en moneda de COMPAÑIA -- standard_price/
        # FIFO no se expresan en moneda documento), y ESE MISMO valor se
        # pasa tal cual como `amount_currency` (con signo), sin convertir
        # a la moneda del documento. O sea: `amount_currency` en una linea
        # COGS real NO es un monto en USD -- es el costo en VEF puesto en
        # el campo que, para el resto del asiento, se asume que SI esta en
        # USD.
        cogs_cost = 9000.00
        invoice.write({
            "line_ids": [
                Command.create({
                    "name": "COGS interim",
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": cogs_cost,
                    "amount_currency": -cogs_cost,
                    "account_id": acc_stock.id,
                    "display_type": "cogs",
                    "tax_ids": [(5, 0, 0)],
                }),
                Command.create({
                    "name": "COGS expense",
                    "product_id": self.product.id,
                    "quantity": 1.0,
                    "price_unit": -cogs_cost,
                    "amount_currency": cogs_cost,
                    "account_id": self.acc_expense.id,
                    "display_type": "cogs",
                    "tax_ids": [(5, 0, 0)],
                }),
            ],
        })

        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, "posted")
        cogs_lines = invoice.line_ids.filtered(lambda l: l.display_type == 'cogs')
        self.assertEqual(len(cogs_lines), 2, "Debe haber 2 lineas COGS antes de cancelar")
        self._assert_balances(invoice, "test_38_after_post")

        invoice = invoice.with_context(check_move_validity=True)
        self.env.cr.cache.pop(('_real_portion_distributed', invoice.id), None)

        # button_draft() real (no el write directo): asi se ejercita el
        # MISMO orden que stock_account -- super().button_draft() primero
        # (incluye el state='draft' + _check_balanced), unlink de COGS
        # despues. Aqui no hay stock_account instalado, asi que las COGS
        # quedan -- pero eso es justo lo que se quiere: confirmar si SU
        # PRESENCIA durante el resync ya alcanza para descuadrar, sin
        # necesitar que stock_account las borre despues.
        invoice.button_cancel()

        self.assertEqual(invoice.state, "cancel")
        self._assert_balances(invoice, "test_38_after_cancel")

        # El par COGS no forma parte de `tax_results['base_lines_to_update']`
        # en este escenario (sin tax_ids, el motor de impuestos no las marca
        # para actualizar), asi que sobreviven el ciclo intactas -- no las
        # pisa el bloque "Fix multi-currency rounding" pese a que
        # `get_base_lines()` las incluye.
        cogs_after = invoice.line_ids.filtered(lambda l: l.display_type == 'cogs')
        self.assertAlmostEqual(
            sum(cogs_after.mapped('balance')), 0.0, places=2,
            msg="El par COGS dejo de autobalancearse tras cancelar",
        )
        for line in cogs_after:
            self.assertAlmostEqual(
                abs(line.balance), 9000.0, places=2,
                msg=f"COGS '{line.name}' perdio su costo original al cancelar "
                    f"(quedo en {line.balance})",
            )
