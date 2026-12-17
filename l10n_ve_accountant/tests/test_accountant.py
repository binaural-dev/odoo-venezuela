from odoo.tests import TransactionCase, tagged
from odoo import fields, Command
from odoo.exceptions import ValidationError
from odoo.tools import float_compare, float_round
from lxml import etree
import ast

@tagged("post_install", "-at_install", "l10n_ve_accountant")
class TestAccountant(TransactionCase):
    """Tests for invoice posting behaviour regarding the invoice date."""

    def setUp(self):
        super().setUp()

        self.currency_usd = self.env.ref("base.USD")
        self.currency_vef = self.env.ref("base.VEF")
        self.country_ve = self.env.ref("base.ve")
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "currency_id": self.currency_usd.id,
            "currency_foreign_id": self.currency_vef.id,
            "account_fiscal_country_id": self.country_ve.id,
            "country_id": self.country_ve.id,
        })
        self.Journal = self.env['account.journal']
        self.Move = self.env['account.move']

        # Tipo de cambio de referencia
        self.env['res.currency.rate'].create({
            'name': fields.Date.from_string('2025-07-28'),
            'currency_id': self.currency_usd.id,
            'inverse_company_rate': 120.439,
            'company_id': self.company.id,
        })
        self.env['res.currency.rate'].create({
            'name': fields.Date.from_string('2025-07-28'),
            'currency_id': self.currency_vef.id,
            'inverse_company_rate': 1.0,
            'company_id': self.company.id,
        })

        # --- Journal bancario en USD (o se reutiliza uno existente) ---
        self.bank_journal_usd = (
            self.env['account.journal'].search(
                [("type", "=", "bank"), ("currency_id", "=", self.currency_usd.id), ("company_id", "=", self.company.id)],
                limit=1,
            )
            or self.env['account.journal'].create({
                "name": "Banco USD",
                "code": "BNKUS",
                "type": "bank",
                "currency_id": self.currency_usd.id,
                "company_id": self.company.id,
            })
        )

        # --- Payment Method Manual inbound (reusar, no crear) ---
        self.payment_method = (
            self.env['account.payment.method'].search([('code', '=', 'manual'), ('payment_type', '=', 'inbound')], limit=1)
            or self.env.ref('account.account_payment_method_manual_in')
        )

        # --- Payment Method Line en el journal de BANCO (no en ventas) ---
        self.pm_line_in_usd = (
            self.env["account.payment.method.line"].search(
                [
                    ("journal_id", "=", self.bank_journal_usd.id),
                    ("payment_method_id", "=", self.payment_method.id),
                ],
                limit=1,
            )
            or self.env["account.payment.method.line"].create({
                "journal_id": self.bank_journal_usd.id,
                "payment_method_id": self.payment_method.id,
            })
        )
        acc_outstanding = self.env['account.account'].create({
            'name': 'OUTSTANDING USD',
            'code': '110000',
            'account_type': 'asset_receivable',
        })
        self.company.account_journal_payment_debit_account_id = acc_outstanding.id

        self.acc_receivable = self.env['account.account'].create({
            'name': 'CUENTAS POR COBRAR', 'code': '119800',
            'account_type': 'asset_receivable', 'reconcile': True,
        })
        self.acc_tax = self.env['account.account'].create({
            'name': 'IVA POR PAGAR', 'code': '229900',
            'account_type': 'liability_current',
        })

        # --- Impuesto ---
        self.tax_group_iva = self.env['account.tax.group'].create({
            'name': 'IVA',
            'company_id': self.company.id,
            'country_id': self.country_ve.id,
        })
        self.tax_iva16 = self.env['account.tax'].create({
            'name': 'IVA 16%',
            'amount': 16,
            'amount_type': 'percent',
            'type_tax_use': 'sale',
            'company_id': self.company.id,
            'country_id': self.country_ve.id,
            'tax_group_id': self.tax_group_iva.id,
            'invoice_repartition_line_ids': [
                (0, 0, {'repartition_type': 'base', 'factor_percent': 100.0}),
                (0, 0, {'repartition_type': 'tax', 'factor_percent': 100.0,
                        'account_id': self.acc_tax.id}),
            ],
            'refund_repartition_line_ids': [
                (0, 0, {'repartition_type': 'base', 'factor_percent': 100.0}),
                (0, 0, {'repartition_type': 'tax', 'factor_percent': 100.0,
                        'account_id': self.acc_tax.id}),
            ],
        })

        # --- Producto / Partner ---
        self.product = self.env['product.product'].create({
            'name': 'Producto Prueba',
            'type': 'service',
            'list_price': 100,
            'barcode': '123456789',
            'taxes_id': [(6, 0, [self.tax_iva16.id])],
            'company_id': False,
        })

        self.partner_a = self.env['res.partner'].create({
            'name': 'Test Partner A',
            'customer_rank': 1,
            'company_id': False,
            'property_account_receivable_id': self.acc_receivable.id,
        })
        self.partner = self.partner_a  # usado por helpers

        # --- Journal de ventas (sin métodos de pago) ---
        self.sale_journal = (
            self.env['account.journal'].search([
                ('type', '=', 'sale'), ('company_id', '=', self.company.id)
            ], limit=1)
            or self.env['account.journal'].create({
                'name': 'Sales',
                'code': 'SAJT',  # evita colisiones con SAJ
                'type': 'sale',
                'company_id': self.company.id,
            })
        )

        self.general_journal = (
            self.env['account.journal'].search([
                ('type', '=', 'general'), ('company_id', '=', self.company.id)
            ], limit=1)
            or self.env['account.journal'].create({
                'name': 'General Acc',
                'code': 'GENACC',
                'type': 'general',
                'company_id': self.company.id,
            })
        )

        self.account_product = self.env['account.account'].create(
            {
                'name': 'VENTAS PRODUCTO',
                'code': '703000',
                'account_type': 'income',
            }
        )
        
        self.account_contado = self.env['account.account'].create(
            {
                'name': 'VENTAS AL CONTADO',
                'code': '701000',
                'account_type': 'income',
            }
        )
        self.journal_contado = self.env['account.journal'].create({
             'name': 'VENTAS CONTADO',
            'type': 'sale',
            'code': 'VCO',
            'default_account_id': self.account_contado.id
        })

        self.account_credito = self.env['account.account'].create(
            {
            'name': 'VENTAS A CREDITO',
            'code': '702000',
            'account_type': 'income',
            }
        )

        self.journal_credito = self.env['account.journal'].create({
            'name': 'VENTAS CREDITO',
            'type': 'sale',
            'code': 'VCR',
            'default_account_id': self.account_credito.id
        })

        self.Line = self.env['account.move.line']

        self.display_supports_product = 'product' in dict(self.Line._fields['display_type'].selection or [])

        # Nota: eliminamos la creación previa de self.account_payment_method_line en el journal de VENTAS
        # y también evitamos crear un payment anticipado aquí que dispare la constraint antes del test.

    def _create_invoice(self):
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner.id,
            'journal_id': self.sale_journal.id,
            'date': fields.Date.today(),
            'invoice_line_ids': [
                Command.create({
                    'product_id': self.product.id,
                    'quantity': 1.0,
                    'price_unit': 100.0,
                    'account_id': self.account_product.id,
                })
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _create_payment(
        self,
        amount,
        *,
        currency=None,
        journal=None,
        fx_rate=None,
        fx_rate_inv=None,
        pm_line=None,
    ):
        currency = currency or self.currency_usd
        journal = journal or self.bank_journal_usd
        pm_line = pm_line or self.pm_line_in_usd

        vals = {
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": self.partner.id,
            "amount": amount,
            "currency_id": currency.id,
            "journal_id": journal.id,
            "payment_method_line_id": pm_line.id,
            "date": fields.Date.today(),
        }
        if fx_rate:
            vals.update({"foreign_rate": fx_rate, "foreign_inverse_rate": fx_rate_inv})

        pay = self.env["account.payment"].create(vals)
        pay.action_post()
        return pay

    def _create_draft_invoice(self, journal, line_defs):
        move = self.Move.create({
            'move_type': 'out_invoice',
            'partner_id': self.partner.id,
            'invoice_date': fields.Date.today(),
            'journal_id': journal.id,
            'invoice_line_ids': [(0, 0, {
                'name': ld.get('name', 'Line'),
                'product_id': ld.get('product', False) and ld['product'].id or False,
                'quantity': ld.get('qty', 1.0),
                'price_unit': ld.get('price', 100.0),
                'account_id': ld.get('account', False) and ld['account'].id or False,
                'tax_ids': [(6, 0, ld.get('taxes', []))],
                **({'display_type': ld['display_type']} if ld.get('display_type') is not None else {}),
            }) for ld in line_defs]
        })
        self.assertEqual(move.state, 'draft')
        return move

    def _assert_balances(self, move, label=""):
        td = sum(move.line_ids.mapped('debit'))
        tc = sum(move.line_ids.mapped('credit'))
        self.assertAlmostEqual(td, tc, places=2, msg=f"{label}: {td} != {tc}")
        return td, tc

    def test_invoice_create_and_post(self):
        invoice = self._create_invoice()
        self.assertEqual(invoice.state, 'posted')

    def test_payment_create_and_post(self):
        pay = self._create_payment(100.0)
        self.assertEqual(pay.state, 'posted')
        self.assertIsNotNone(pay.foreign_rate)
        self.assertIsNotNone(pay.foreign_inverse_rate)

    def test_monetary_field_definition(self):
        # 1. Validación de foreign_inverse_rate en account.move
        f_inv_rate_info = self.env['account.move'].fields_get(['foreign_inverse_rate'])['foreign_inverse_rate']
        self.assertEqual(f_inv_rate_info.get('digits'), 0, "El campo foreign_inverse_rate debe tener digits=0")


    # ═══════════════════════════════════════════════════════════════
    # account_move.py - tax_totals ALL keys with foreign values
    # ═══════════════════════════════════════════════════════════════

    def test_tax_totals_all_keys_foreign(self):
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
                    "quantity": 2.0, "price_unit": 500.0,
                    "discount": 10.0,
                    "account_id": self.account_product.id,
                    "tax_ids": [(6, 0, [self.tax_iva16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        tt = invoice.tax_totals
        for key in ['amount_untaxed', 'amount_total',
                     'formatted_amount_total', 'formatted_amount_untaxed',
                     'groups_by_subtotal', 'subtotals',
                     'formatted_discount_amount']:
            self.assertIn(key, tt, f"Missing top key: {key}")
        for key in ['foreign_amount_untaxed', 'foreign_amount_total']:
            self.assertIn(key, tt, f"Missing foreign key: {key}")
        self.assertIsInstance(tt['groups_by_subtotal'], dict)
        for gd in tt['groups_by_subtotal'].values():
            self.assertIsInstance(gd, list)
            for g in gd:
                for k in ['tax_group_name', 'tax_group_amount',
                          'tax_group_base_amount',
                          'formatted_tax_group_amount', 'formatted_tax_group_base_amount']:
                    self.assertIn(k, g, f"Missing group key: {k}")
        self.assertIsInstance(tt['subtotals'], list)
        for st in tt['subtotals']:
            for k in ['name', 'amount', 'formatted_amount']:
                self.assertIn(k, st, f"Missing subtotal key: {k}")
        self.assertAlmostEqual(tt['amount_untaxed'], 900.0, places=2)
        self.assertAlmostEqual(tt['amount_total'], 1044.0, places=2)
        self.assertGreater(tt['foreign_amount_untaxed'], 0)
        self.assertGreater(tt['foreign_amount_total'], 0)
        self.assertIn('groups_by_foreign_subtotal', tt)
        self.assertIn('foreign_subtotals', tt)
        inv_rate = invoice.foreign_inverse_rate
        self.assertAlmostEqual(tt['foreign_amount_untaxed'],
                               tt['amount_untaxed'] * inv_rate, delta=1.0)
        self.assertAlmostEqual(tt['foreign_amount_total'],
                               tt['amount_total'] * inv_rate, delta=1.0)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_needed_terms with 3-line payment term
    # ═══════════════════════════════════════════════════════════════

    def test_needed_terms_multi_line_pt_foreign(self):
        payment_term = self.env['account.payment.term'].create({
            'name': '30-30-40 Test',
            'line_ids': [
                Command.create({'value': 'percent', 'value_amount': 30, 'nb_days': 0}),
                Command.create({'value': 'percent', 'value_amount': 30, 'nb_days': 15}),
                Command.create({'value': 'percent', 'value_amount': 40, 'nb_days': 30}),
            ]
        })
        invoice = self.env['account.move'].with_context(
            check_move_validity=False,
        ).create({
            'move_type': 'out_invoice',
            'partner_id': self.partner.id,
            'journal_id': self.sale_journal.id,
            'date': fields.Date.today(),
            'invoice_payment_term_id': payment_term.id,
            'invoice_line_ids': [
                Command.create({
                    'product_id': self.product.id,
                    'quantity': 1.0,
                    'price_unit': 1000.0,
                    'account_id': self.account_product.id,
                })
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        nt = invoice.needed_terms
        self.assertEqual(len(nt), 3)
        for key, data in nt.items():
            self.assertIn('foreign_balance', data)
            self.assertGreater(abs(data['foreign_balance']), 0)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _check_currency_id constraint
    # ═══════════════════════════════════════════════════════════════

    def test_constraint_currency_id(self):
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
                    "quantity": 1.0, "price_unit": 100.0,
                    "account_id": self.account_product.id,
                    "tax_ids": [(6, 0, [self.tax_iva16.id])],
                }),
            ],
        })
        with self.assertRaises(ValidationError):
            invoice.write({'currency_id': self.currency_vef.id})

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _compute_inverse_rate_vef
    # ═══════════════════════════════════════════════════════════════

    def test_compute_inverse_rate_vef(self):
        invoice = self._create_invoice()
        self.assertIn('foreign_inverse_rate_vef', invoice._fields)
        self.assertIsNotNone(invoice.foreign_inverse_rate_vef)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - _distribute_entry_real_portion
    # ═══════════════════════════════════════════════════════════════

    def test_distribute_entry_real_portion(self):
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": self.general_journal.id,
            "date": fields.Date.today(),
            "line_ids": [
                Command.create({
                    "name": "D", "account_id": self.acc_tax.id,
                    "debit": 100.0, "credit": 0.0,
                }),
                Command.create({
                    "name": "C", "account_id": self.acc_receivable.id,
                    "debit": 0.0, "credit": 100.0,
                }),
            ],
        })
        # With amount=0 the method returns early without unbalancing the move
        move.real_portion_amount = 0.0
        move._distribute_entry_real_portion(move, move.company_currency_id)
        self.assertEqual(move.real_portion_count, 0)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - action_update_account_id
    # ═══════════════════════════════════════════════════════════════

    def test_action_update_account_id(self):
        new_categ = self.env['product.category'].create({
            'name': 'Test No Income Categ',
        })
        new_categ.property_account_income_categ_id = False
        no_inc_product = self.env['product.product'].create({
            'name': 'No Income Product', 'type': 'service', 'list_price': 100.0,
            'categ_id': new_categ.id,
            'taxes_id': [(6, 0, [self.tax_iva16.id])],
            'supplier_taxes_id': [(5, 0, 0)],
        })
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.sale_journal.id,
            "date": fields.Date.today(),
            "invoice_line_ids": [
                Command.create({
                    "product_id": no_inc_product.id,
                    "quantity": 1.0, "price_unit": 100.0,
                    "account_id": self.acc_tax.id,
                    "tax_ids": [(6, 0, [self.tax_iva16.id])],
                }),
            ],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        self.sale_journal.default_account_id = self.account_product.id
        invoice.action_update_account_id()
        line = invoice.line_ids.filtered(lambda l: l.product_id == no_inc_product)[:1]
        if line:
            self.assertEqual(line.account_id, self.sale_journal.default_account_id)

    # ═══════════════════════════════════════════════════════════════
    # account_move_line.py - _onchange_quantity edge case
    # ═══════════════════════════════════════════════════════════════

    def test_line_onchange_quantity_negative(self):
        invoice = self._create_invoice()
        line = invoice.line_ids.filtered(lambda l: l.display_type == 'product')[:1]
        if line:
            line.quantity = -1.0
            with self.assertRaises(ValidationError):
                line._onchange_quantity()

    def test_line_onchange_quantity_zero(self):
        invoice = self.env["account.move"].with_context(
            check_move_validity=False,
        ).create({
            'move_type': 'out_invoice',
            'partner_id': self.partner.id,
            'journal_id': self.sale_journal.id,
            'date': fields.Date.today(),
            'invoice_line_ids': [
                Command.create({
                    'product_id': self.product.id,
                    'quantity': 1.0,
                    'price_unit': 100.0,
                    'account_id': self.account_product.id,
                })
            ],
        })
        line = invoice.line_ids.filtered(lambda l: l.display_type == 'product')[:1]
        if line:
            line.quantity = 0.0
            line._onchange_quantity()
            self.assertAlmostEqual(line.quantity, 0.0, places=2)

    # ═══════════════════════════════════════════════════════════════
    # account_move.py - search_read override
    # ═══════════════════════════════════════════════════════════════

    def test_search_read_active_test(self):
        invoice = self._create_invoice()
        result = self.env['account.move'].search_read(
            [('id', '=', invoice.id)], ['name', 'amount_total']
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['id'], invoice.id)

    # ═══════════════════════════════════════════════════════════════
    # Ticket 14217 - impuesto incluido en el precio no debe duplicarse
    # ni inflarse en la moneda alterna (Bs); regresion portada desde
    # jumpi-rides/odoo-venezuela@56a44f0b9. El disparador es la rama
    # "is_usd_base" de _compute_foreign_subtotal (moneda nativa de la
    # compañía = USD, ver setUp), la misma que aquí sigue tasando
    # foreign_price directamente con tax_ids.compute_all.
    # ═══════════════════════════════════════════════════════════════

    def _create_invoice_with_rate(self, price_unit, taxes, rate, quantity=1.0):
        return self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner.id,
            'journal_id': self.sale_journal.id,
            'date': fields.Date.today(),
            'invoice_date': fields.Date.today(),
            'foreign_currency_id': self.currency_vef.id,
            'manually_set_rate': True,
            'foreign_rate': 1 / rate,
            'foreign_inverse_rate': rate,
            'invoice_line_ids': [
                Command.create({
                    'product_id': self.product.id,
                    'quantity': quantity,
                    'price_unit': price_unit,
                    'account_id': self.account_product.id,
                    'tax_ids': [Command.set(taxes.ids)],
                })
            ],
        })

    def _tax_price_included(self, amount_type='percent'):
        return self.env['account.tax'].create({
            'name': 'IVA 16%% incluido %s' % amount_type,
            'amount': 16,
            'amount_type': amount_type,
            'type_tax_use': 'sale',
            'price_include': True,
            'company_id': self.company.id,
            'country_id': self.country_ve.id,
            'tax_group_id': self.tax_group_iva.id,
            'invoice_repartition_line_ids': [
                (0, 0, {'repartition_type': 'base', 'factor_percent': 100.0}),
                (0, 0, {'repartition_type': 'tax', 'factor_percent': 100.0,
                        'account_id': self.acc_tax.id}),
            ],
            'refund_repartition_line_ids': [
                (0, 0, {'repartition_type': 'base', 'factor_percent': 100.0}),
                (0, 0, {'repartition_type': 'tax', 'factor_percent': 100.0,
                        'account_id': self.acc_tax.id}),
            ],
        })

    def _assert_foreign_equal(self, amount, expected, msg):
        """Compara importes con el factor de redondeo de la moneda alterna."""
        rounding = self.currency_vef.rounding
        self.assertEqual(
            0,
            float_compare(amount, expected, precision_rounding=rounding),
            "%s (obtenido %s, esperado %s)" % (msg, amount, expected),
        )

    def test_14217_foreign_total_matches_price_times_quantity(self):
        """Con impuesto incluido, total alterno = precio alterno x cantidad.

        El impuesto ya viene dentro del precio, así que el total alterno no
        puede desviarse del precio alterno bruto por la cantidad.
        """
        tax_included = self._tax_price_included('division')
        rate = 756.7083

        for quantity in (1.0, 2.0, 3.0, 7.0):
            move = self._create_invoice_with_rate(
                3.60, tax_included, rate, quantity=quantity
            )
            line = move.invoice_line_ids
            expected = float_round(
                line.foreign_price * quantity,
                precision_rounding=self.currency_vef.rounding,
            )
            self._assert_foreign_equal(
                line.foreign_price_total,
                expected,
                "cantidad %s: el total alterno debe ser el precio alterno "
                "por la cantidad" % quantity,
            )

    def test_14217_foreign_price_uses_the_whole_rate(self):
        """El precio alterno debe usar la tasa completa, sin truncarla."""
        rate = 756.7083
        move = self._create_invoice_with_rate(
            3.60, self._tax_price_included('division'), rate
        )
        self.assertEqual(
            0,
            float_compare(move.foreign_inverse_rate, rate, precision_digits=6),
            "la tasa usada como factor no debe perder decimales",
        )
        self._assert_foreign_equal(
            move.invoice_line_ids.foreign_price,
            float_round(3.60 * rate, precision_rounding=self.currency_vef.rounding),
            "el precio alterno debe usar la tasa completa",
        )

    def test_14217_foreign_entry_is_balanced(self):
        """Los apuntes contables deben cuadrar en moneda alterna."""
        tax_included = self._tax_price_included('division')

        for rate in (756.7083, 756.70786, 120.439, 732.5):
            move = self._create_invoice_with_rate(
                3.60, tax_included, rate, quantity=2.0
            )
            self._assert_foreign_equal(
                sum(move.line_ids.mapped('foreign_debit')),
                sum(move.line_ids.mapped('foreign_credit')),
                "tasa %s: el asiento quedo descuadrado en Bs" % rate,
            )

    def test_14217_foreign_subtotal_with_price_included_tax(self):
        """El impuesto incluido en el precio no debe duplicarse en moneda alterna.

        Precio bruto 0,20 $ = 146,50 Bs con IVA 16% incluido: el subtotal
        alterno debe ser la base neta (126,29 Bs) y el total alterno debe
        mantenerse en 146,50 Bs, sin volver a recargar el IVA.
        """
        tax_included = self._tax_price_included()
        rate = 732.5
        move = self._create_invoice_with_rate(0.20, tax_included, rate)
        line = move.invoice_line_ids

        self.assertAlmostEqual(line.foreign_price, 146.50, places=2)
        self.assertAlmostEqual(line.price_subtotal, 0.17, places=2)
        self.assertAlmostEqual(line.foreign_subtotal, 126.29, places=2)
        self.assertAlmostEqual(line.foreign_price_total, 146.50, places=2)

    def test_14217_foreign_subtotal_with_price_excluded_tax(self):
        """Con impuesto no incluido el total alterno sí suma el IVA por encima."""
        rate = 732.5
        move = self._create_invoice_with_rate(0.20, self.tax_iva16, rate)
        line = move.invoice_line_ids

        self.assertAlmostEqual(line.foreign_price, 146.50, places=2)
        self.assertAlmostEqual(line.foreign_subtotal, 146.50, places=2)
        self.assertAlmostEqual(line.foreign_price_total, 169.94, places=2)
        
    # ═══════════════════════════════════════════════════════════════
    # Ticket 14906 – pago en Bs de una factura en USD: el asistente usa
    # el pendiente en Bs de la factura (calculado línea por línea, con el
    # IVA sobre la base en Bs) y no USD x tasa, para no dejar céntimos
    # pendientes en la moneda alterna (caso factura 056829).
    # ═══════════════════════════════════════════════════════════════

    RATE_14906 = 896.1225

    def _invoice_14906(self):
        invoice = self._create_invoice_with_rate(172.41, self.tax_iva16, self.RATE_14906)
        invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _bank_journal_vef(self):
        self.currency_vef.active = True
        return self.env['account.journal'].create({
            'name': 'Banco Bs 14906',
            'code': 'BB146',
            'type': 'bank',
            'currency_id': self.currency_vef.id,
            'company_id': self.company.id,
        })

    def _register_payment_vef(self, invoice, rate=None):
        rate = rate or self.RATE_14906
        wizard = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids,
        ).create({
            'journal_id': self._bank_journal_vef().id,
            'payment_date': invoice.invoice_date,
            'currency_id': self.currency_vef.id,
        })
        wizard.foreign_rate = rate
        wizard.foreign_inverse_rate = rate
        return wizard

    def _invoice_foreign_total(self, invoice):
        return invoice.line_ids.filtered(lambda l: l.display_type == 'payment_term').foreign_debit

    def test_14906_wizard_proposes_invoice_foreign_residual(self):
        """El monto por defecto en Bs es el pendiente en Bs de la factura."""
        invoice = self._invoice_14906()
        invoice_bs = self._invoice_foreign_total(invoice)
        self.assertNotAlmostEqual(
            invoice_bs, invoice.amount_total * self.RATE_14906, places=2,
            msg="Precondición: los Bs de la factura difieren de USD x tasa",
        )

        wizard = self._register_payment_vef(invoice)

        self._assert_foreign_equal(wizard.amount, invoice_bs, "Monto propuesto en Bs")
        self.assertFalse(wizard.payment_difference)

    def test_14906_write_off_settles_invoice_in_both_currencies(self):
        """Pago 0,72 Bs por debajo con no deducible: la factura queda en 0/0."""
        invoice = self._invoice_14906()
        invoice_bs = self._invoice_foreign_total(invoice)
        writeoff_account = self.env['account.account'].create({
            'name': 'GASTOS NO DEDUCIBLES', 'code': '611499', 'account_type': 'expense',
        })
        wizard = self._register_payment_vef(invoice)
        wizard.amount = invoice_bs - 0.72
        self._assert_foreign_equal(wizard.payment_difference, 0.72, "Diferencia propuesta")
        wizard.payment_difference_handling = 'reconcile'
        wizard.writeoff_account_id = writeoff_account.id

        payment = wizard._create_payments()

        lines = payment.move_id.line_ids
        self._assert_foreign_equal(
            sum(lines.mapped('foreign_debit')), sum(lines.mapped('foreign_credit')),
            "El pago cuadra en Bs")
        self.assertIn(invoice.payment_state, ('paid', 'in_payment'))
        self.assertTrue(invoice.currency_id.is_zero(invoice.amount_residual))
        self._assert_foreign_equal(invoice.foreign_amount_residual, 0.0, "Pendiente en Bs")
        self._assert_foreign_equal(
            invoice.tax_totals['foreign_total_residual'], 0.0, "Total por pagar en Bs")

    def test_14906_other_rate_keeps_company_conversion(self):
        """Con otra tasa la diferencia es cambiaria: se mantiene USD x tasa."""
        invoice = self._invoice_14906()
        other_rate = self.RATE_14906 * 1.01

        wizard = self._register_payment_vef(invoice, rate=other_rate)

        self.assertAlmostEqual(wizard.amount, invoice.amount_total * other_rate, delta=0.02)

    def test_14906_total_to_pay_partial_and_unpaid(self):
        """Total por pagar en Bs: completo sin pagar, el pendiente si es parcial."""
        invoice = self._invoice_14906()
        invoice_bs = self._invoice_foreign_total(invoice)
        self._assert_foreign_equal(
            invoice.tax_totals['foreign_total_residual'], invoice_bs, "Sin pagar")

        wizard = self._register_payment_vef(invoice)
        wizard.amount = 100000.00
        wizard.payment_difference_handling = 'open'
        wizard._create_payments()

        self.assertEqual(invoice.payment_state, 'partial')
        self.assertGreater(invoice.foreign_amount_residual, 0.0)
        self._assert_foreign_equal(
            invoice.tax_totals['foreign_total_residual'], invoice.foreign_amount_residual, "Parcial")
