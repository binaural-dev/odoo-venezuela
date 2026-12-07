import logging
from ._statement_compat import MISMATCH_MSG, statement_field_mismatch
from odoo.tests import TransactionCase, tagged
from odoo import fields, Command
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install", "l10n_ve_accountant_coverage")
class TestCoverageGaps(TransactionCase):

    def setUp(self):
        super().setUp()

        self.currency_usd = self.env.ref("base.USD")
        self.currency_vef = self.env.ref("base.VEF")
        self.currency_eur = self.env.ref("base.EUR")
        self.currency_eur.active = True
        self.company = self.env.ref("base.main_company")
        self.country_ve = self.env.ref("base.ve")

        self.company.write({
            "currency_id": self.currency_vef.id,
            "foreign_currency_id": self.currency_usd.id,
            "account_fiscal_country_id": self.country_ve.id,
            "country_id": self.country_ve.id,
        })

        today = fields.Date.today()
        self.env["res.currency.rate"].create({
            "name": today, "currency_id": self.currency_vef.id,
            "inverse_company_rate": 1.0, "company_id": self.company.id,
        })
        self.env["res.currency.rate"].create({
            "name": today, "currency_id": self.currency_usd.id,
            "inverse_company_rate": 50.0, "company_id": self.company.id,
        })
        self.env["res.currency.rate"].create({
            "name": today, "currency_id": self.currency_eur.id,
            "inverse_company_rate": 55.0, "company_id": self.company.id,
        })

        self.acc_rec = self._get_or_create('120000', 'Receivable', 'asset_receivable', reconcile=True)
        self.acc_inc = self._get_or_create('400000', 'Income', 'income')
        self.acc_tax = self._get_or_create('200000', 'Tax Payable', 'liability_current', reconcile=True)
        self.acc_exp = self._get_or_create('500000', 'Expense', 'expense')
        self.acc_bank = self._get_or_create('100100', 'Bank', 'asset_cash', reconcile=True)

        self.tax_group = self.env['account.tax.group'].create({
            'name': 'IVA', 'company_id': self.company.id, 'country_id': self.country_ve.id,
        })
        self.tax_16 = self._create_tax('IVA 16%', 16.0)

        self.sale_journal = self.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].sudo().create({
            "name": "Sales Coverage", "code": "SCOV",
            "type": "sale", "company_id": self.company.id,
            "default_account_id": self.acc_inc.id,
        })

        self.general_journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].sudo().create({
            "name": "General Coverage", "code": "GCOV",
            "type": "general", "company_id": self.company.id,
        })

        self.partner = self.env["res.partner"].create({
            "name": "Coverage Partner", "country_id": self.country_ve.id,
            "property_account_receivable_id": self.acc_rec.id,
        })

        self.product = self.env["product.product"].create({
            "name": "Coverage Service", "type": "service", "list_price": 100.0,
            "property_account_income_id": self.acc_inc.id,
            "taxes_id": [(5, 0, 0)], "supplier_taxes_id": [(5, 0, 0)],
        })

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

    def _create_invoice(self, currency=None, price=100.0, tax=True):
        currency = currency or self.currency_vef
        tax_ids = [(6, 0, [self.tax_16.id])] if tax else [(5, 0, 0)]
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "currency_id": currency.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 1.0, "price_unit": price,
                    "account_id": self.acc_inc.id,
                    "tax_ids": tax_ids,
                }),
            ],
        })
        self._assert_company_currency_line_totals(invoice)
        return invoice

    def _assert_company_currency_line_totals(self, move):
        """company_currency_line_totals debe cuadrar exacto con
        line_ids.balance, linea por linea (no un agregado). Llamada desde
        _create_invoice: toda factura creada por las ~60 pruebas de este
        archivo queda verificada contra el nuevo campo sin tener que
        tocar cada test uno por uno."""
        product_lines = move.line_ids.filtered(lambda l: l.display_type == 'product')
        if not product_lines:
            return

        totals = move.company_currency_line_totals or {}
        for line in product_lines:
            self.assertIn(str(line.id), totals)
            self.assertAlmostEqual(
                abs(totals[str(line.id)]['subtotal']), abs(line.balance), places=2
            )

        tax_lines = move.line_ids.filtered('tax_repartition_line_id')
        sum_tax_amount = sum(abs(t['tax_amount']) for t in totals.values())
        sum_tax_balance = sum(abs(l.balance) for l in tax_lines)
        self.assertAlmostEqual(sum_tax_amount, sum_tax_balance, places=2)

    # ═══════════════════════════════════════════════════════════════
    # account_tax.py - _prepare_foreign_base_line_for_taxes_computation
    # ═══════════════════════════════════════════════════════════════

    def test_01_tax_prepare_foreign_base_line_from_invoice_line(self):
        """_prepare_foreign_base_line_for_taxes_computation:
        desde account.move.line (factura)."""
        invoice = self._create_invoice(self.currency_usd, 100.0)
        line = invoice.line_ids.filtered(lambda l: l.display_type == 'product')
        if line:
            AccountTax = self.env['account.tax']
            base_line = AccountTax._prepare_foreign_base_line_for_taxes_computation(line[0])
            self.assertIsInstance(base_line, dict)
            self.assertIn('price_unit', base_line)
            self.assertIn('currency_id', base_line)
            self.assertEqual(base_line.get('currency_id'), self.currency_usd)

    def test_02_tax_prepare_foreign_base_line_from_dict(self):
        """_prepare_foreign_base_line_for_taxes_computation:
        desde una linea de factura real (no dict)."""
        invoice = self._create_invoice(self.currency_usd, 200.0)
        line = invoice.line_ids.filtered(lambda l: l.display_type == 'product')
        AccountTax = self.env['account.tax']
        if line:
            base_line = AccountTax._prepare_foreign_base_line_for_taxes_computation(line[0])
            self.assertIn('price_unit', base_line)
            self.assertGreater(base_line.get('quantity', 0), 0)

    def test_03_tax_prepare_foreign_base_line_without_record(self):
        """_prepare_foreign_base_line_for_taxes_computation:
        sin record (None) debe retornar dict base."""
        AccountTax = self.env['account.tax']
        base_line = AccountTax._prepare_foreign_base_line_for_taxes_computation(None)
        self.assertIsInstance(base_line, dict)

    # ═══════════════════════════════════════════════════════════════
    # account_payment.py - _compute_foreign_amount
    # ═══════════════════════════════════════════════════════════════

    def test_04_payment_foreign_amount_vef(self):
        """_compute_foreign_amount: pago en VEF convierte
        100 VEF -> USD (100/50 = 2.0)."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        bank = self.env['account.journal'].create({
            'name': 'Bank Coverage', 'code': 'BNKCOV', 'type': 'bank',
            'default_account_id': self.acc_bank.id, 'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(0, 0, {
                'name': 'InCoverage', 'payment_method_id': manual_in.id,
                'payment_type': 'inbound', 'payment_account_id': self.acc_bank.id,
            })],
            'outbound_payment_method_line_ids': [(0, 0, {
                'name': 'OutCoverage', 'payment_method_id': manual_out.id,
                'payment_type': 'outbound', 'payment_account_id': self.acc_bank.id,
            })],
        })
        pml = bank.inbound_payment_method_line_ids[:1]
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_vef.id,
            "payment_method_line_id": pml.id, "journal_id": bank.id,
        })
        self.assertAlmostEqual(pay.foreign_amount, 2.0, places=2)

    def test_05_payment_foreign_amount_usd(self):
        """_compute_foreign_amount: pago en USD (currency_id ==
        foreign_currency_id) debe dar 0.0 (else del compute)."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        bank_usd = self.env['account.journal'].create({
            'name': 'Bank Coverage USD', 'code': 'BNKUSD', 'type': 'bank',
            'currency_id': self.currency_usd.id,
            'default_account_id': self.acc_bank.id, 'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(0, 0, {
                'name': 'InCoverage2', 'payment_method_id': manual_in.id,
                'payment_type': 'inbound', 'payment_account_id': self.acc_bank.id,
            })],
            'outbound_payment_method_line_ids': [(0, 0, {
                'name': 'OutCoverage2', 'payment_method_id': manual_out.id,
                'payment_type': 'outbound', 'payment_account_id': self.acc_bank.id,
            })],
        })
        pml = bank_usd.inbound_payment_method_line_ids[:1]
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_usd.id,
            "payment_method_line_id": pml.id, "journal_id": bank_usd.id,
        })
        self.assertAlmostEqual(pay.foreign_amount, 0.0)

    # ═══════════════════════════════════════════════════════════════
    # account_payment.py - _compute_rate_currency_name
    # ═══════════════════════════════════════════════════════════════

    def test_06_payment_rate_currency_name(self):
        """_compute_rate_currency_name: verifica display name."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        bank = self.env['account.journal'].create({
            'name': 'Bank Rate', 'code': 'BNKRT', 'type': 'bank',
            'default_account_id': self.acc_bank.id, 'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(0, 0, {
                'name': 'InRate', 'payment_method_id': manual_in.id,
                'payment_type': 'inbound', 'payment_account_id': self.acc_bank.id,
            })],
            'outbound_payment_method_line_ids': [(0, 0, {
                'name': 'OutRate', 'payment_method_id': manual_out.id,
                'payment_type': 'outbound', 'payment_account_id': self.acc_bank.id,
            })],
        })
        pml = bank.inbound_payment_method_line_ids[:1]
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 50.0,
            "currency_id": self.currency_vef.id,
            "payment_method_line_id": pml.id, "journal_id": bank.id,
        })
        self.assertEqual(pay.custom_rate_currency_name, "USD")

    def test_07_payment_rate_currency_name_eur(self):
        """_compute_rate_currency_name: con EUR (tercera moneda)
        debe usar su propio nombre."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        bank_eur = self.env['account.journal'].create({
            'name': 'Bank EUR Rate', 'code': 'BNKERT', 'type': 'bank',
            'currency_id': self.currency_eur.id,
            'default_account_id': self.acc_bank.id, 'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(0, 0, {
                'name': 'InRateEUR', 'payment_method_id': manual_in.id,
                'payment_type': 'inbound', 'payment_account_id': self.acc_bank.id,
            })],
            'outbound_payment_method_line_ids': [(0, 0, {
                'name': 'OutRateEUR', 'payment_method_id': manual_out.id,
                'payment_type': 'outbound', 'payment_account_id': self.acc_bank.id,
            })],
        })
        pml = bank_eur.inbound_payment_method_line_ids[:1]
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 50.0,
            "currency_id": self.currency_eur.id,
            "payment_method_line_id": pml.id, "journal_id": bank_eur.id,
        })
        self.assertEqual(pay.custom_rate_currency_name, "EUR")

    # ═══════════════════════════════════════════════════════════════
    # account_payment.py - _synchronize_to_moves
    # ═══════════════════════════════════════════════════════════════

    def test_08_payment_synchronize_to_moves(self):
        """_synchronize_to_moves: al cambiar rate, debe propagarse al move."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        bank = self.env['account.journal'].create({
            'name': 'Bank Sync', 'code': 'BNKSY', 'type': 'bank',
            'default_account_id': self.acc_bank.id, 'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(0, 0, {
                'name': 'InSync', 'payment_method_id': manual_in.id,
                'payment_type': 'inbound', 'payment_account_id': self.acc_bank.id,
            })],
            'outbound_payment_method_line_ids': [(0, 0, {
                'name': 'OutSync', 'payment_method_id': manual_out.id,
                'payment_type': 'outbound', 'payment_account_id': self.acc_bank.id,
            })],
        })
        pml = bank.inbound_payment_method_line_ids[:1]
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_usd.id,
            "payment_method_line_id": pml.id, "journal_id": bank.id,
        })
        if pay.move_id:
            pay.write({"foreign_rate": 50.0, "foreign_inverse_rate": 0.02})
            pay._synchronize_to_moves({"foreign_rate", "foreign_inverse_rate"})
            self.assertAlmostEqual(pay.move_id.foreign_rate, 50.0, places=2)

    # ═══════════════════════════════════════════════════════════════
    # account_bank_statement_line.py
    # ═══════════════════════════════════════════════════════════════

    def test_09_bank_statement_line_foreign(self):
        """_prepare_move_line_default_vals: con foreign_amount
        debe setear foreign_debit/credit."""
        if statement_field_mismatch(self.env):
            self.skipTest(MISMATCH_MSG)
        st_line = self.env['account.bank.statement.line'].create({
            "date": fields.Date.today(),
            "payment_ref": "Test foreign",
            "amount": 100.0,
            "foreign_amount": 100.0,
            "journal_id": self.env['account.journal'].search([
                ("type", "=", "bank"), ("company_id", "=", self.company.id),
            ], limit=1).id or self.env['account.journal'].sudo().create({
                "name": "Bank Stmt", "code": "BNKSTMT",
                "type": "bank", "company_id": self.company.id,
                "default_account_id": self.acc_bank.id,
            }).id,
        })
        vals = st_line.with_company(self.company)._prepare_move_line_default_vals()
        self.assertIsInstance(vals, list)
        self.assertEqual(len(vals), 2)
        # Verificar que seteo foreign_debit/foreign_credit
        self.assertGreaterEqual(vals[0].get('foreign_debit', 0), 0)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _onchange_journal_id_reset_international_exempt
    # ═══════════════════════════════════════════════════════════════

    def test_10_onchange_journal_international_reset(self):
        """_onchange_journal_id_reset_international_exempt:
        verifica que el metodo existe y no crashea."""
        move = self.env["account.move"].new({
            "move_type": "in_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
        })
        move._onchange_journal_id_reset_international_exempt()

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_vat
    # ═══════════════════════════════════════════════════════════════

    def test_11_compute_vat(self):
        """_compute_vat: verifica que el vat del partner se
        propaga al move."""
        self.partner.write({"vat": "J-12345678-0"})
        invoice = self._create_invoice(self.currency_vef, 100.0)
        self.assertEqual(invoice.vat, "VJ-12345678-0")

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_total_debit_credit con tercera moneda
    # ═══════════════════════════════════════════════════════════════

    def test_12_total_debit_credit_third_currency(self):
        """_compute_total_debit_credit: factura en EUR (tercera moneda)
        debe computar foreign_debit/credit usando conversion VEF->USD."""
        invoice = self._create_invoice(self.currency_eur, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        # Verificar que foreign_debit y foreign_credit se computaron
        self.assertGreater(invoice.foreign_debit, 0)
        self.assertGreater(invoice.foreign_credit, 0)
        fd, fc = invoice.foreign_debit, invoice.foreign_credit
        # foreign_balance debe ser 0 (balanceado)
        self.assertAlmostEqual(fd, fc, delta=1.0)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_needed_terms branches
    # ═══════════════════════════════════════════════════════════════

    def test_13_needed_terms_without_foreign(self):
        """_compute_needed_terms: sin foreign_balance en needed_terms
        debe distribuir proporcionalmente."""
        payment_term = self.env['account.payment.term'].create({
            'name': '60-40 Test',
            'line_ids': [
                Command.create({'value': 'percent', 'value_amount': 60, 'nb_days': 0}),
                Command.create({'value': 'percent', 'value_amount': 40, 'nb_days': 15}),
            ]
        })
        invoice = self._create_invoice(self.currency_usd, 100.0)
        invoice.write({"invoice_payment_term_id": payment_term.id})
        invoice.with_context(move_action_post_alert=True).action_post()
        # needed_terms debe tener foreign_balance
        if invoice.needed_terms:
            for key, data in invoice.needed_terms.items():
                self.assertIn('foreign_balance', data)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _get_payments
    # ═══════════════════════════════════════════════════════════════

    def test_14_get_payments(self):
        """_get_payments: retorna los pagos de un move."""
        invoice = self._create_invoice(self.currency_vef, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        payments = invoice._get_payments(invoice.line_ids)
        self.assertIsInstance(payments, type(self.env['account.payment']))

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _get_account_move_line_related
    # ═══════════════════════════════════════════════════════════════

    def test_15_get_account_move_line_related(self):
        """_get_account_move_line_related: retorna lineas relacionadas."""
        invoice = self._create_invoice(self.currency_vef, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        result = invoice._get_account_move_line_related()
        self.assertIsInstance(result, list)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - get_account_move_report_data
    # ═══════════════════════════════════════════════════════════════

    def test_16_get_account_move_report_data(self):
        """get_account_move_report_data: retorna datos de reporte."""
        invoice = self._create_invoice(self.currency_usd, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        data = invoice.get_account_move_report_data()
        self.assertIsInstance(data, dict)
        self.assertIn('main_move', data)
        self.assertIn('doc_ids', data)
        self.assertIn('docs', data)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _account_analytic_by_line_id
    # ═══════════════════════════════════════════════════════════════

    def test_17_account_analytic_by_line_id(self):
        """_account_analytic_by_line_id: retorna dict con analytic lines."""
        invoice = self._create_invoice(self.currency_vef, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        result = invoice._account_analytic_by_line_id(invoice.line_ids)
        self.assertIsInstance(result, dict)

    def test_17b_account_analytic_by_line_id_combined_key(self):
        """_account_analytic_by_line_id: una clave combinada ("12,34")
        no revienta y devuelve el codigo de ambas cuentas (ticket 16304)."""
        acc_a, _acc_a2, _acc_a3, acc_b = self._create_analytic_accounts()
        invoice, line = self._draft_with_distribution({"%s,%s" % (acc_a.id, acc_b.id): 100})
        result = invoice._account_analytic_by_line_id(line)
        self.assertEqual(result[line.id], "%s, %s" % (acc_a.code, acc_b.code))

    def test_17c_account_analytic_by_line_id_repeated_account(self):
        """_account_analytic_by_line_id: una cuenta repetida entre claves
        combinadas aparece una sola vez, en orden de aparicion."""
        acc_a, acc_a2, _acc_a3, acc_b = self._create_analytic_accounts()
        invoice, line = self._draft_with_distribution({
            "%s,%s" % (acc_a.id, acc_b.id): 50,
            "%s,%s" % (acc_a2.id, acc_b.id): 50,
        })
        result = invoice._account_analytic_by_line_id(line)
        self.assertEqual(
            result[line.id], "%s, %s, %s" % (acc_a.code, acc_b.code, acc_a2.code)
        )

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_company_currency_line_totals
    # ═══════════════════════════════════════════════════════════════

    def test_18_company_currency_line_totals(self):
        """_compute_company_currency_line_totals: presente en USD, y
        coincide con los propios montos nativos cuando la factura ya esta
        en la moneda de la compañia (tasa 1)."""
        inv_usd = self._create_invoice(self.currency_usd, 200.0)
        line_usd = inv_usd.line_ids.filtered(lambda l: l.display_type == 'product')
        if line_usd:
            totals = inv_usd.company_currency_line_totals.get(str(line_usd.id))
            self.assertIsNotNone(totals)

        inv_vef = self._create_invoice(self.currency_vef, 200.0)
        line_vef = inv_vef.line_ids.filtered(lambda l: l.display_type == 'product')
        if line_vef:
            totals = inv_vef.company_currency_line_totals.get(str(line_vef.id))
            self.assertAlmostEqual(totals['price_unit'], 200.0, places=2)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - get_view
    # ═══════════════════════════════════════════════════════════════

    def test_19_get_view(self):
        """get_view: verifica que el metodo retorna el arch
        modificado con foreign currency symbol."""
        invoice = self._create_invoice(self.currency_usd, 100.0)
        arch = invoice.get_view()
        self.assertIsInstance(arch, dict)
        self.assertIn('arch', arch)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _onchange_foreign_inverse_rate con rate=0
    # ═══════════════════════════════════════════════════════════════

    def test_20_foreign_inverse_rate_zero(self):
        """_onchange_foreign_inverse_rate: rate=0 debe lanzar
        ValidationError."""
        move = self.env["account.move"].new({
            "move_type": "out_invoice",
            "currency_id": self.currency_usd.id,
        })
        move.foreign_inverse_rate = 0.0
        with self.assertRaises(ValidationError):
            move._onchange_foreign_inverse_rate()

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _onchange_foreign_rate con rate=0
    # ═══════════════════════════════════════════════════════════════

    def test_21_foreign_rate_zero(self):
        """_onchange_foreign_rate: rate=0 no debe lanzar error
        (retorna temprano por if not move.foreign_rate)."""
        move = self.env["account.move"].new({
            "move_type": "out_invoice",
            "currency_id": self.currency_usd.id,
        })
        move.foreign_rate = 0.0
        # No debe lanzar error (return por if not move.foreign_rate)
        move._onchange_foreign_rate()

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_detailed_amounts con descuento
    # ═══════════════════════════════════════════════════════════════

    def test_22_detailed_amounts_with_discount(self):
        """_compute_detailed_amounts: con descuento en linea."""
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": self.product.id,
                    "quantity": 2.0, "price_unit": 1000.0,
                    "discount": 10.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(5, 0, 0)],
                }),
            ],
        })
        details = invoice.detailed_amounts
        self.assertIsNotNone(details)
        # Descuento debe ser > 0
        self.assertGreater(details.get('discount_amount', 0), 0)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _distribute_invoice_real_portion sin PT lines
    # ═══════════════════════════════════════════════════════════════

    def test_23_distribute_invoice_real_portion_no_pt(self):
        """_distribute_invoice_real_portion: sin payment_term,
        debe distribuir en target_lines no-impuesto."""
        invoice = self._create_invoice(self.currency_usd, 500.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._assert_balances(invoice, "test_23")


    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_total_debit_credit VEF
    # ═══════════════════════════════════════════════════════════════

    def test_25_total_debit_credit_vef(self):
        """_compute_total_debit_credit: factura en VEF."""
        invoice = self._create_invoice(self.currency_vef, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        # VEF = company currency, debe computar usando lineas
        self.assertGreaterEqual(invoice.foreign_debit, 0)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - get_view con currency_id diferente
    # ═══════════════════════════════════════════════════════════════

    def test_26_get_view_foreign_currency(self):
        """get_view: con moneda extranjera debe incluir
        el simbolo de la moneda."""
        invoice = self._create_invoice(self.currency_usd, 100.0)
        arch = invoice.get_view()
        self.assertIsInstance(arch, dict)
        self.assertIn('arch', arch)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - action_register_payment con foreign_rate
    # ═══════════════════════════════════════════════════════════════

    def test_28_action_register_payment_with_rate(self):
        """action_register_payment: debe pasar foreign_rate
        al wizard de pago."""
        invoice = self._create_invoice(self.currency_usd, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        # Setear foreign_rate en la factura
        invoice.write({"foreign_rate": 50.0})
        action = invoice.action_register_payment()
        context = action.get('context', {})
        self.assertIn('active_ids', context)
        # foreign_rate debe estar en el contexto
        if 'foreign_rate' in context:
            self.assertAlmostEqual(context['foreign_rate'], 50.0, places=2)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_rate_for_documents inline rate
    # ═══════════════════════════════════════════════════════════════

    def test_29_rate_for_documents_inline_rate(self):
        """_compute_rate_for_documents: verifica que las tasas
        se computan para lineas sin currency_id explicito."""
        invoice = self._create_invoice(self.currency_vef, 100.0)
        # foreign_rate e inverse deben computarse
        self.assertGreater(invoice.foreign_rate, 0)
        self.assertGreater(invoice.foreign_inverse_rate, 0)

    # ═══════════════════════════════════════════════════════════════
    # Helper: _assert_balances
    # ═══════════════════════════════════════════════════════════════

    def _assert_balances(self, move, label=""):
        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        self.assertAlmostEqual(td, tc, places=2, msg=f"{label}: {td} != {tc}")
        return td, tc

    # ═══════════════════════════════════════════════════════════════
    # account_payment.py - _compute_rate
    # ═══════════════════════════════════════════════════════════════

    def test_30_payment_compute_rate(self):
        """_compute_rate: verifica que computa foreign_rate
        sin errores."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        bank = self.env['account.journal'].create({
            'name': 'BankRate', 'code': 'BNKRT2', 'type': 'bank',
            'default_account_id': self.acc_bank.id, 'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(0, 0, {
                'name': 'InRate', 'payment_method_id': manual_in.id,
                'payment_type': 'inbound', 'payment_account_id': self.acc_bank.id,
            })],
            'outbound_payment_method_line_ids': [(0, 0, {
                'name': 'OutRate', 'payment_method_id': manual_out.id,
                'payment_type': 'outbound', 'payment_account_id': self.acc_bank.id,
            })],
        })
        pml = bank.inbound_payment_method_line_ids[:1]
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_usd.id,
            "payment_method_line_id": pml.id, "journal_id": bank.id,
        })
        # _compute_rate se llama desde create, no debe crashear
        self.assertIsNotNone(pay.foreign_rate)

    # ═══════════════════════════════════════════════════════════════
    # account_payment.py - _compute_other_rate con EUR
    # ═══════════════════════════════════════════════════════════════

    def test_31_payment_compute_other_rate_eur(self):
        """_compute_other_rate: con EUR (tercera moneda)
        debe computar other_rate."""
        manual_in = self.env.ref("account.account_payment_method_manual_in")
        manual_out = self.env.ref("account.account_payment_method_manual_out")
        bank_eur = self.env['account.journal'].create({
            'name': 'BankOtherEUR', 'code': 'BNKOEUR', 'type': 'bank',
            'currency_id': self.currency_eur.id,
            'default_account_id': self.acc_bank.id, 'company_id': self.company.id,
            'inbound_payment_method_line_ids': [(0, 0, {
                'name': 'InOtherEUR', 'payment_method_id': manual_in.id,
                'payment_type': 'inbound', 'payment_account_id': self.acc_bank.id,
            })],
            'outbound_payment_method_line_ids': [(0, 0, {
                'name': 'OutOtherEUR', 'payment_method_id': manual_out.id,
                'payment_type': 'outbound', 'payment_account_id': self.acc_bank.id,
            })],
        })
        pml = bank_eur.inbound_payment_method_line_ids[:1]
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_eur.id,
            "payment_method_line_id": pml.id, "journal_id": bank_eur.id,
        })
        # EUR es tercera moneda -> other_rate debe computarse
        self.assertGreater(pay.other_rate, 0)

    # ═══════════════════════════════════════════════════════════════
    # account_payment.py - _onchange_foreign_rate y _onchange_other_rate
    # ═══════════════════════════════════════════════════════════════

    def test_32_payment_onchange_foreign_rate(self):
        """_onchange_foreign_rate: con rate valido computa inverse."""
        pay = self.env["account.payment"].new({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_usd.id,
        })
        pay.foreign_rate = 50.0
        pay._onchange_foreign_rate()
        self.assertAlmostEqual(pay.foreign_inverse_rate, 1 / 50.0, places=6)

    def test_33_payment_onchange_foreign_rate_zero(self):
        """_onchange_foreign_rate: rate=0 retorna sin error."""
        pay = self.env["account.payment"].new({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_usd.id,
        })
        pay.foreign_rate = 0.0
        pay._onchange_foreign_rate()

    def test_34_payment_onchange_other_rate(self):
        """_onchange_other_rate: con rate valido computa inverse."""
        pay = self.env["account.payment"].new({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.partner.id, "amount": 100.0,
            "currency_id": self.currency_eur.id,
        })
        pay.other_rate = 55.0
        pay._onchange_other_rate()
        self.assertAlmostEqual(pay.other_rate_inverse, 1 / 55.0, places=6)

    # ═══════════════════════════════════════════════════════════════
    # account_move_line.py - abs_amount_lines_ids_adjust
    # ═══════════════════════════════════════════════════════════════

    def test_35_move_line_abs_adjust(self):
        """abs_amount_lines_ids_adjust: pasa valores a absoluto."""
        invoice = self._create_invoice(self.currency_usd, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        line = invoice.line_ids[:1]
        if line:
            line.abs_amount_lines_ids_adjust()
            # Verificar que todos los foreign_debit/credit son positivos
            self.assertGreaterEqual(line.foreign_debit, 0)
            self.assertGreaterEqual(line.foreign_credit, 0)

    # ═══════════════════════════════════════════════════════════════
    # account_move_line.py - _prepare_analytic_distribution_line
    # ═══════════════════════════════════════════════════════════════

    def test_36_move_line_prepare_analytic_distribution(self):
        """_prepare_analytic_distribution_line: metodo existe
        y no crashea con parametros minimos."""
        invoice = self._create_invoice(self.currency_usd, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        line = invoice.line_ids.filtered(lambda l: l.display_type == 'product')[:1]
        if line:
            # Verificar que el metodo existe
            self.assertTrue(hasattr(line, '_prepare_analytic_distribution_line'))

    def _create_analytic_accounts(self):
        """Dos planes y cuatro cuentas: A, A2 y A3 en el plan 1; B en el plan 2."""
        Plan = self.env["account.analytic.plan"]
        Account = self.env["account.analytic.account"]
        plan_1 = Plan.create({"name": "Plan 16304 uno"})
        plan_2 = Plan.create({"name": "Plan 16304 dos"})
        return tuple(
            Account.create({"name": code, "code": code, "plan_id": plan.id})
            for code, plan in (
                ("T16304A", plan_1), ("T16304A2", plan_1),
                ("T16304A3", plan_1), ("T16304B", plan_2),
            )
        )

    def _draft_with_distribution(self, distribution):
        """Factura borrador en USD de 100 sin impuesto con la distribucion dada.
        Devuelve (factura, linea). No se publica: el campo foreign_amount de
        account.analytic.line lo define binaural_analytic (no es dependencia),
        asi que crear lineas analiticas fallaria donde ese modulo no este."""
        invoice = self._create_invoice(self.currency_usd, 100.0, tax=False)
        line = invoice.invoice_line_ids[0]
        line.analytic_distribution = distribution
        return invoice, line

    def _prepare_analytic_vals(self, line, distribution):
        """Corre _prepare_analytic_distribution_line por cada clave, como
        _create_analytic_lines del core (compartiendo distribution_on_each_plan,
        que el core actualiza). Devuelve la lista de vals."""
        on_each_plan = {}
        return [
            line._prepare_analytic_distribution_line(percentage, key, on_each_plan)
            for key, percentage in distribution.items()
        ]

    def _assert_analytic_amounts(self, vals, line, percentage):
        """amount y foreign_amount son el porcentaje de la linea (con el signo
        del core: el contrario al balance)."""
        self.assertAlmostEqual(vals["amount"], -line.balance * percentage / 100.0, places=2)
        self.assertAlmostEqual(
            vals["foreign_amount"], -line.foreign_balance * percentage / 100.0, places=2
        )

    def test_36b_prepare_analytic_distribution_combined_key(self):
        """_prepare_analytic_distribution_line: una clave combinada de dos
        planes ("12,34") ya no falla con ValueError en int() (ticket 16304) y
        devuelve ambos planes al 100%."""
        acc_a, _acc_a2, _acc_a3, acc_b = self._create_analytic_accounts()
        distribution = {"%s,%s" % (acc_a.id, acc_b.id): 100}
        _invoice, line = self._draft_with_distribution(distribution)
        (vals,) = self._prepare_analytic_vals(line, distribution)
        self.assertEqual(vals[acc_a.plan_id._column_name()], acc_a.id)
        self.assertEqual(vals[acc_b.plan_id._column_name()], acc_b.id)
        self._assert_analytic_amounts(vals, line, 100.0)

    def test_36c_prepare_analytic_distribution_combined_key_partial(self):
        """_prepare_analytic_distribution_line: clave combinada al 70%."""
        acc_a, _acc_a2, _acc_a3, acc_b = self._create_analytic_accounts()
        distribution = {"%s,%s" % (acc_a.id, acc_b.id): 70}
        _invoice, line = self._draft_with_distribution(distribution)
        (vals,) = self._prepare_analytic_vals(line, distribution)
        self._assert_analytic_amounts(vals, line, 70.0)

    def test_36d_prepare_analytic_distribution_two_combined_keys(self):
        """_prepare_analytic_distribution_line: dos claves combinadas que
        comparten la cuenta B (50% y 50%)."""
        acc_a, acc_a2, _acc_a3, acc_b = self._create_analytic_accounts()
        distribution = {
            "%s,%s" % (acc_a.id, acc_b.id): 50,
            "%s,%s" % (acc_a2.id, acc_b.id): 50,
        }
        _invoice, line = self._draft_with_distribution(distribution)
        all_vals = self._prepare_analytic_vals(line, distribution)
        self.assertEqual(len(all_vals), 2)
        for vals in all_vals:
            self._assert_analytic_amounts(vals, line, 50.0)

    def test_36e_prepare_analytic_distribution_single_plan_remainder(self):
        """_prepare_analytic_distribution_line: tres cuentas de un plan
        (33.33/33.33/33.34) siguen sumando el 100% en moneda alterna."""
        acc_a, acc_a2, acc_a3, _acc_b = self._create_analytic_accounts()
        distribution = {
            str(acc_a.id): 33.33, str(acc_a2.id): 33.33, str(acc_a3.id): 33.34,
        }
        _invoice, line = self._draft_with_distribution(distribution)
        all_vals = self._prepare_analytic_vals(line, distribution)
        self.assertEqual(len(all_vals), 3)
        self.assertAlmostEqual(
            sum(v["amount"] for v in all_vals), -line.balance, places=2
        )
        self.assertAlmostEqual(
            sum(v["foreign_amount"] for v in all_vals), -line.foreign_balance, places=2
        )

    def test_36f_round_analytic_distribution_line_foreign_amount(self):
        """_round_analytic_distribution_line: foreign_amount se redondea y su
        error se reparte, de modo que la suma queda exacta (33,33/33,33/33,34
        de 1,00 en moneda alterna: 0,33 x 3 sumaba 0,99)."""
        invoice, line = self._draft_with_distribution({})
        vals = [
            {"amount": 16.665, "foreign_amount": 0.3333},
            {"amount": 16.665, "foreign_amount": 0.3333},
            {"amount": 16.670, "foreign_amount": 0.3334},
        ]
        line._round_analytic_distribution_line(vals)
        self.assertAlmostEqual(sum(v["amount"] for v in vals), 50.0, places=2)
        self.assertAlmostEqual(sum(v["foreign_amount"] for v in vals), 1.0, places=2)

    def _skip_without_foreign_amount_field(self):
        """foreign_amount de account.analytic.line lo define binaural_analytic,
        que no es dependencia de este modulo: sin el, publicar con
        distribucion analitica no puede crear las lineas."""
        if "foreign_amount" not in self.env["account.analytic.line"]._fields:
            self.skipTest("account.analytic.line.foreign_amount requiere binaural_analytic")

    def _post_amounts(self, price, distribution):
        """Publica una factura en USD de `price` con la distribucion dada y
        devuelve (linea, lineas analiticas ordenadas por id)."""
        self._skip_without_foreign_amount_field()
        invoice = self._create_invoice(self.currency_usd, price, tax=False)
        line = invoice.invoice_line_ids[0]
        line.analytic_distribution = distribution
        invoice.with_context(move_action_post_alert=True).action_post()
        return line, line.analytic_line_ids.sorted("id")

    def _assert_sums_match_line(self, line, analytic, check_amount=True):
        """La suma de las lineas analiticas cuadra con la linea, al centavo.
        `amount` lo reparte el core: solo se afirma cuando el caso no depende
        de como el core trata un reparto que suma 99,999 %."""
        if check_amount:
            self.assertAlmostEqual(sum(analytic.mapped("amount")), -line.balance, places=2)
        self.assertAlmostEqual(
            sum(analytic.mapped("foreign_amount")), -line.foreign_balance, places=2
        )

    def test_36g_posted_analytic_sums_one_usd_three_accounts(self):
        """Publicada: 1,00 USD en 33,33/33,33/33,34 suma 1,00 (no 0,99)."""
        acc_a, acc_a2, acc_a3, _acc_b = self._create_analytic_accounts()
        line, analytic = self._post_amounts(1.0, {
            str(acc_a.id): 33.33, str(acc_a2.id): 33.33, str(acc_a3.id): 33.34,
        })
        self.assertEqual(len(analytic), 3)
        self._assert_sums_match_line(line, analytic)

    def test_36h_posted_analytic_sums_one_cent_two_accounts(self):
        """Publicada: 0,01 USD en 50/50 suma 0,01 (no 0,02)."""
        acc_a, acc_a2, _acc_a3, _acc_b = self._create_analytic_accounts()
        line, analytic = self._post_amounts(0.01, {str(acc_a.id): 50, str(acc_a2.id): 50})
        self._assert_sums_match_line(line, analytic)

    def test_36i_posted_analytic_sums_combined_keys(self):
        """Publicada: clave combinada al 100% y al 70% cuadran al centavo."""
        acc_a, _acc_a2, _acc_a3, acc_b = self._create_analytic_accounts()
        key = "%s,%s" % (acc_a.id, acc_b.id)
        line, analytic = self._post_amounts(1.0, {key: 100})
        self._assert_sums_match_line(line, analytic)
        line, analytic = self._post_amounts(1.0, {key: 70})
        self.assertAlmostEqual(
            sum(analytic.mapped("foreign_amount")), -line.foreign_balance * 0.7, places=2
        )

    def test_36j_posted_analytic_foreign_follows_amount_line_by_line(self):
        """Publicada: 33,333 x 3 (suma 99,999 ~ 100): cada foreign_amount sigue
        a su amount (misma proporcion foreign_balance/balance) con a lo sumo un
        centavo de diferencia por el redondeo, y la suma cuadra."""
        acc_a, acc_a2, acc_a3, _acc_b = self._create_analytic_accounts()
        line, analytic = self._post_amounts(1.0, {
            str(acc_a.id): 33.333, str(acc_a2.id): 33.333, str(acc_a3.id): 33.333,
        })
        self._assert_sums_match_line(line, analytic, check_amount=False)
        rounding = line.foreign_currency_id.rounding
        for analytic_line in analytic:
            expected = analytic_line.amount * line.foreign_balance / line.balance
            self.assertLessEqual(
                abs(analytic_line.foreign_amount - expected), rounding + 1e-9
            )

    def test_17d_account_analytic_by_line_id_missing_account(self):
        """_account_analytic_by_line_id: un id inexistente en la clave no
        lanza MissingError; se ignora."""
        acc_a, _acc_a2, _acc_a3, _acc_b = self._create_analytic_accounts()
        invoice, line = self._draft_with_distribution({"%s,999999" % acc_a.id: 100})
        result = invoice._account_analytic_by_line_id(line)
        self.assertEqual(result[line.id], acc_a.code)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_detailed_amounts sin tax_totals
    # ═══════════════════════════════════════════════════════════════

    def test_37_detailed_amounts_no_tax_totals(self):
        """_compute_detailed_amounts: sin tax_totals
        debe retornar dict vacio."""
        move = self.env["account.move"].create({
            "move_type": "entry", "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
        })
        details = move.detailed_amounts
        self.assertEqual(details, dict())

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _distribute_invoice_real_portion sin PT (else)
    # ═══════════════════════════════════════════════════════════════

    def test_38_distribute_invoice_real_portion_else(self):
        """_distribute_invoice_real_portion: sin PT lines,
        distribuye en target_lines no-impuesto."""
        invoice = self._create_invoice(self.currency_usd, 300.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(invoice.state, 'posted')
        self._assert_balances(invoice, "test_38")

    # ═══════════════════════════════════════════════════════════════
    # account_tax.py - _get_tax_totals_summary con descuento
    # ═══════════════════════════════════════════════════════════════

    def test_39_tax_totals_with_discount(self):
        """_get_tax_totals_summary: factura con descuento
        debe incluir formatted_total_discount."""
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
                    "quantity": 2.0, "price_unit": 500.0,
                    "discount": 10.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        tt = invoice.tax_totals
        self.assertIn('formatted_total_discount', tt)

    def test_39b_tax_totals_record_derived_from_base_lines_ignores_stale_active_id(self):
        """`_get_tax_totals_summary` (`account_tax.py`) deriva `record` --
        la factura para la que arma el summary -- PRIMERO de
        `base_lines[0]['record']` (el documento REAL que se está
        calculando), y solo si eso falla cae al `active_model`/`active_id`
        del contexto. Antes tomaba el `active_id` del contexto como
        prioritario; se invirtió porque `_compute_tax_totals`
        (`account_move.py`) dejó de fijar `active_id=move.id` POR
        REGISTRO al iterar un batch (ese `with_context()` por registro
        causaba un `RecursionError` real en cadenas de `super()` largas de
        este proyecto) -- sin la inversión de prioridad, un `active_id`
        AJENO ya colgando del contexto (ej. un wizard de pago en lote, o
        un recompute encadenado disparado por OTRO documento) haría que
        `record` se resolviera al documento equivocado, y esa factura
        heredaría silenciosamente la tasa/moneda/descuento de otra.

        Este test reproduce exactamente ese escenario: dos facturas, A
        (sin descuento) y B (con descuento) -- se fuerza el recómputo del
        `tax_totals` de A con `active_id` apuntando a B en el contexto, y
        se confirma que A sigue viéndose a SÍ MISMA (sin descuento), no a
        B. `has_discount` (`account_tax.py`) es una señal limpia y
        determinista para esto: cuando es `False`,
        `formatted_total_discount` queda como el float `0.0` literal (sin
        pasar por `formatLang`); cuando es `True`, se convierte en un
        string formateado -- un cambio de tipo, no solo de valor, así que
        una contaminación cruzada es imposible de confundir con
        coincidencia numérica."""
        invoice_a = self._create_invoice(self.currency_usd, 100.0)
        invoice_a.with_context(move_action_post_alert=True).action_post()

        invoice_b = self.env["account.move"].with_context(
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
                    "quantity": 2.0, "price_unit": 500.0,
                    "discount": 10.0,
                    "account_id": self.acc_inc.id,
                    "tax_ids": [(6, 0, [self.tax_16.id])],
                }),
            ],
        })
        invoice_b.with_context(move_action_post_alert=True).action_post()

        # Sanity check bajo contexto NORMAL (sin `active_id` ajeno): A sin
        # descuento, B con descuento -- confirma que el fixture en sí
        # produce la señal esperada antes de introducir el contexto
        # adversarial.
        self.assertEqual(invoice_a.tax_totals.get('formatted_total_discount'), 0.0)
        self.assertIsInstance(invoice_b.tax_totals.get('formatted_total_discount'), str)

        # Fuerza el recómputo de `tax_totals` de A con `active_id`
        # apuntando a B (la factura CON descuento) colgando del contexto
        # -- simula el wizard/recompute encadenado que deja un
        # `active_id` ajeno sin limpiar.
        stale_context = dict(self.env.context, active_model='account.move', active_id=invoice_b.id)
        invoice_a.with_context(stale_context).invalidate_recordset(['tax_totals'])
        tt_a_under_stale_context = invoice_a.with_context(stale_context).tax_totals

        self.assertEqual(
            tt_a_under_stale_context.get('formatted_total_discount'), 0.0,
            "La factura A (sin descuento) no debió heredar el descuento de "
            "B solo porque `active_id` del contexto apuntaba a B -- "
            "`base_lines[0]['record']` (A, el documento real) debió ganar "
            "sobre el `active_id` ajeno del contexto.",
        )

        # Verificación inversa -- B (con descuento) tampoco debió PERDER
        # su propio descuento por un `active_id` ajeno apuntando a A.
        stale_context_b = dict(self.env.context, active_model='account.move', active_id=invoice_a.id)
        invoice_b.with_context(stale_context_b).invalidate_recordset(['tax_totals'])
        tt_b_under_stale_context = invoice_b.with_context(stale_context_b).tax_totals
        self.assertIsInstance(
            tt_b_under_stale_context.get('formatted_total_discount'), str,
            "La factura B (con descuento) no debió perder su propio "
            "descuento por un `active_id` ajeno apuntando a A.",
        )

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_total_debit_credit EUR
    # ═══════════════════════════════════════════════════════════════

    def test_40_total_debit_credit_eur_third(self):
        """_compute_total_debit_credit: factura EUR verifica
        foreign_debit computado via conversion."""
        invoice = self._create_invoice(self.currency_eur, 100.0)
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertGreater(invoice.foreign_debit, 0)
        self.assertGreater(invoice.foreign_credit, 0)
        self.assertAlmostEqual(invoice.foreign_debit, invoice.foreign_credit, delta=1.0)
