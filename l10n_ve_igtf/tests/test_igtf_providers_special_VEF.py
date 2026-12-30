import logging
from odoo.tests import tagged , Form
from odoo.exceptions import UserError, ValidationError
from odoo import Command, fields

from .test_igtf_common_providers_special_VEF import IGTFTestCommon 
from .form_helpers import assert_not_offered_as_payment, assert_surplus_applied, assert_surplus_reconciled, set_payment_amount

_logger = logging.getLogger(__name__)


@tagged("igtf_providers_vef_1", "igtf_run", "-at_install", "post_install")
class TestIGTFNEW(IGTFTestCommon): 
    
    def _assert_move_lines_equal(self, move, expected_lines):
        """
        Valida que el asiento contable tenga el número de líneas esperado y que
        los valores de Débito, Crédito y Cuenta coincidan para cada línea.
        """
        debug_info = "\n".join([
            f"Cuenta: {l.account_id.code} | Debe: {l.debit} | Haber: {l.credit}" 
            for l in move.line_ids
        ])

        self.assertEqual(
            len(move.line_ids), 
            len(expected_lines), 
            f"El asiento debe tener {len(expected_lines)} líneas, pero tiene {len(move.line_ids)}.\n"
            f"Detalle encontrado:\n{debug_info}"
        )

        for expected_line in expected_lines:
            expected_account = expected_line['account']
            expected_debit = expected_line.get('debit', False)
            expected_credit = expected_line.get('credit', False)

            expected_foreign_debit = expected_line.get('foreign_debit', False)
            expected_foreign_credit = expected_line.get('foreign_credit', False)

            expected_amount_currency = expected_line.get('amount_currency', False)
            found_line = move.line_ids.filtered(lambda l: l.account_id.id == expected_account.id)
            
            
            if not found_line:
                _logger.error(
                    f"FALLA DE LÍNEA: Cuenta esperada NO encontrada: "
                    f"'{expected_account.name}' - '{expected_account.name}'. "
                    f"Líneas reales en el asiento: {[(l.account_id.name, l.account_id.name, l.debit, l.credit) for l in move.line_ids]}"
                )
            else:
                _logger.info(
                    f"LÍNEA ENCONTRADA: Cuenta '{found_line.account_id.name}' - '{found_line.account_id.name}'. "
                    f"Débito Real: {found_line.debit}, Crédito Real: {found_line.credit}"
                    f"Débito amount_currency: {found_line.foreign_debit}, Crédito Real Alterno: {found_line.foreign_credit}"
                    F"Monto en moneda: {found_line.amount_currency}"
                )
            
            
            self.assertTrue(found_line, 
                f"Línea contable para la cuenta '{expected_account.name}' ({expected_account.name}) no encontrada.")
            
            if expected_debit and not expected_foreign_debit:
                self.assertAlmostEqual(found_line.debit, expected_debit, 2, 
                    f"Débito de la cuenta '{expected_account.name}' incorrecto. Esperado: {expected_debit}, Real: {found_line.debit}")
                
            if expected_credit and not expected_foreign_credit:
                self.assertAlmostEqual(found_line.credit, expected_credit, 2, 
                    f"Crédito de la cuenta '{expected_account.name}' incorrecto. Esperado: {expected_credit}, Real: {found_line.credit}")

            
            if expected_foreign_debit and not expected_debit:
                self.assertAlmostEqual(found_line.foreign_debit, expected_foreign_debit, 2, 
                    f"Débito foraneo de la cuenta '{expected_account.name}' incorrecto. Esperado: {expected_foreign_debit}, Real: {found_line.foreign_debit}")
                
            if expected_foreign_credit and not expected_credit: 
                self.assertAlmostEqual(found_line.foreign_credit, expected_foreign_credit, 2, 
                    f"Crédito foraneo de la cuenta '{expected_account.name}' incorrecto. Esperado: {expected_foreign_credit}, Real: {found_line.foreign_credit}")

            if expected_amount_currency:
                self.assertAlmostEqual(found_line.amount_currency, expected_amount_currency, 2, 
                    f"Monto en moneda de la cuenta '{expected_account.name}' incorrecto. Esperado: {expected_amount_currency}, Real: {found_line.amount_currency}")
        
        total_debit = sum(line.debit for line in move.line_ids)
        total_credit = sum(line.credit for line in move.line_ids)

        self.assertAlmostEqual(total_debit, total_credit, 2, 
            "El asiento no balancea (Débito != Crédito).")
        
        _logger.info("Validación detallada de líneas contables: OK.")

   
    def test01_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 1000.00
        payment_amount = 600.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_usd
            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))
       
        self.assert_payment_values(payment, 600.00 , 17.48 ,'paid',self.acc_igtf_prov)

        expected_lines = [
            {'account': self.account_bank_usd, 'amount_currency': -600.00},
            {'account': self.acc_payable, 'amount_currency': 582.52},
            {'account': self.acc_igtf_prov, 'amount_currency': 17.48 },
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)

    
    def test02_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 1000.00
        payment_amount = 600.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date =fields.Date.today()
            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))
      
        invoice = self.env['account.move'].browse(invoice.id)
        self.assert_invoice_values(invoice, 582.52, 417.48, 'partial')
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        
        expected_lines = [
            {'account': self.account_bank_usd, 'amount_currency': -600.00},
            {'account': self.acc_payable, 'amount_currency': 582.52},
            {'account': self.acc_igtf_prov, 'amount_currency': 17.48 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)


    def test03_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 1000.00
        payment_amount = 600.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        context = {'default_payment_type': 'outbound', 'default_partner_type': 'supplier', 'search_default_outbound_filter': 1, 'default_move_journal_types': ('bank', 'cash'), 'display_account_trust': True, 'default_is_advance_payment': True}
        with Form(self.env['account.payment'] .with_context(
               context
            )) as pay_form:
            pay_form.partner_id = self.partner
            pay_form.journal_id = self.bank_journal_usd
            set_payment_amount(pay_form, payment_amount)
            
        payment =pay_form.save()
        payment.action_post()

        outstanding_line = payment.move_id.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0 
        )
        invoice = self.env['account.move'].browse(invoice.id)
        invoice.with_context({}).js_assign_outstanding_line(outstanding_line.id)
        invoice = self.env['account.move'].browse(invoice.id)
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        
        expected_lines = [
            {'account': self.advance_supp_acc, 'debit': 0.0, 'credit': 234176.64},
            {'account': self.acc_payable, 'debit': 227354.29, 'credit': 0.0},
            {'account': self.acc_igtf_prov, 'debit': 6822.35, 'credit': 0.0 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)

    
    def test04_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 1000.00
        payment_amount = 500.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()

        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_eur
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))
        invoice = self.env['account.move'].browse(invoice.id)
        
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        expected_lines = [
            {'account': self.account_bank_eur, 'debit': 0.0, 'credit': 236415.00},
            {'account': self.acc_payable, 'debit': 229530.6, 'credit': 0.0 },
            {'account': self.acc_igtf_prov, 'debit': 6884.40, 'credit': 0.0 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)
        self.assert_invoice_values(invoice, 588.1, 411.9, 'partial')

    def test05_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 1000.00
        payment_amount = 1200.00

        invoice = self._create_invoice_eur(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()

        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))
        invoice = self.env['account.move'].browse(invoice.id)
        
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        expected_lines = [
            {'account': self.account_bank_usd, 'debit': 0.0, 'credit': 468353.28},
            {'account': self.acc_payable, 'debit': 454712.49 , 'credit': 0.0},
            {'account': self.acc_igtf_prov, 'debit': 13640.79, 'credit': 0.0 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)
        self.assert_invoice_values(invoice, 961.68, 38.32, 'partial')

    def test06_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 500000.00
        payment_amount = 1000.00

        invoice = self._create_invoice_vef(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()

        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_eur
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))
        invoice = self.env['account.move'].browse(invoice.id)
        
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        expected_lines = [
            {'account': self.account_bank_eur, 'debit': 0.0, 'credit': 472830.00},
            {'account': self.acc_payable, 'debit': 459056.46, 'credit':  0.0},
            {'account': self.acc_igtf_prov, 'debit': 13773.54, 'credit':  0.0},
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)
        self.assert_invoice_values(invoice, 459056.46, 40943.54, 'partial')

    
    def test07_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 500000.00
        payment_amount = 1000.00

        invoice = self._create_invoice_vef(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()

        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))
        invoice = self.env['account.move'].browse(invoice.id)
        
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        expected_lines = [
            {'account': self.account_bank_usd, 'debit': 0.0, 'credit': 390294.40},
            {'account': self.acc_payable, 'debit': 378925.12, 'credit': 0.0 },
            {'account': self.acc_igtf_prov, 'debit': 11369.28, 'credit': 0.0 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)
        self.assert_invoice_values(invoice, 378925.12, 121074.88, 'partial')

    
    def test08_payment_from_invoice_with_igtf_journal_1(self):

        invoice_amount = 1000.00
        payment_amount = 1500.00
        invoice_amount2 = 400.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))


        self.assert_invoice_values(invoice, 1000.00, 0.0, 'paid')

        advance = len(payment.advanced_move_ids)
        self.assertAlmostEqual(advance, 1, 2, "Debe existir asiento de residual")
        
        residual_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        outstanding_line = residual_advance.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0
        )

        invoice = self.env['account.move'].browse(invoice.id)
        
        expected_lines = [
            {'account': self.account_bank_usd, 'amount_currency': -1500.00 },
            {'account': self.acc_payable,  'amount_currency': 1470.00 },
            {'account': self.acc_igtf_prov, 'amount_currency': 30.00 },
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)
        

        expected_lines = [
            {'account': self.advance_supp_acc, 'amount_currency': 470},
            {'account': self.acc_payable, 'amount_currency': -470},
            
        ]
        self._assert_move_lines_equal(residual_advance, expected_lines)
        assert_surplus_reconciled(self, payment, residual_advance)

        
        invoice_2 = self._create_invoice_usd(invoice_amount2)
        invoice_2.with_context(move_action_post_alert=True).action_post()
        invoice_2 = self.env['account.move'].browse(invoice_2.id)
        assert_not_offered_as_payment(self, invoice_2, payment)
        invoice_2.with_context({}).js_assign_outstanding_line(outstanding_line.id)

       
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        expected_lines = [
            {'account': self.advance_supp_acc, 'amount_currency': -412.00},
            {'account': self.acc_payable, 'amount_currency': 400.00},
            {'account': self.acc_igtf_prov, 'amount_currency': 12.00 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)

        assert_surplus_applied(self, payment, residual_advance, 58.0)
        self.assert_invoice_values(invoice_2, 400, 0.0, 'paid')

    def test08_payment_from_invoice_with_igtf_journal_2(self):

        invoice_amount = 1000.00
        payment_amount = 1500.00
        invoice_amount2 = 400.00
        invoice_amount3 = 300.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))

        self.assert_invoice_values(invoice, 1000.00, 0.0, 'paid')

        advance = len(payment.advanced_move_ids)
        self.assertAlmostEqual(advance, 1, 2, "Debe existir asiento de residual")
        
        residual_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        outstanding_line = residual_advance.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0
        )

        invoice = self.env['account.move'].browse(invoice.id)
        
        expected_lines = [
            {'account': self.account_bank_usd, 'amount_currency': -1500.00 },
            {'account': self.acc_payable,  'amount_currency': 1470.00 },
            {'account': self.acc_igtf_prov, 'amount_currency': 30.00 },
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)
        

        expected_lines = [
            {'account': self.advance_supp_acc, 'amount_currency': 470},
            {'account': self.acc_payable, 'amount_currency': -470},
            
        ]
        self._assert_move_lines_equal(residual_advance, expected_lines)
        assert_surplus_reconciled(self, payment, residual_advance)

        invoice_2 = self._create_invoice_usd(invoice_amount2)
        invoice_2.with_context(move_action_post_alert=True).action_post()
        invoice_2 = self.env['account.move'].browse(invoice_2.id)
        assert_not_offered_as_payment(self, invoice_2, payment)
        invoice_2.with_context({}).js_assign_outstanding_line(outstanding_line.id)

       
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        expected_lines = [
            {'account': self.advance_supp_acc, 'amount_currency': -412.00},
            {'account': self.acc_payable, 'amount_currency': 400.00},
            {'account': self.acc_igtf_prov, 'amount_currency': 12.00 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)

        assert_surplus_applied(self, payment, residual_advance, 58.0)
        self.assert_invoice_values(invoice_2, 400.00, 0.0, 'paid')

        invoice_3 = self._create_invoice_usd(invoice_amount3)

        invoice_3.with_context(move_action_post_alert=True).action_post()
        
        with Form.from_action(self.env, invoice_3.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_bs
            pay_form.payment_date = fields.Date.today()
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()
        payment = self.env['account.payment'].browse(action.get('res_id'))

        self.assert_invoice_values(invoice_3, 0.0, 0.0, 'paid')

    def test09_payment_from_invoice_with_igtf_journal_1(self):

        invoice_amount = 1500.00
        payment_amount = 1000.00

        invoice = self._create_invoice_eur(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_eur
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        
        
        payment = self.env['account.payment'].browse(action.get('res_id'))

        self.assert_invoice_values(invoice, 970.87, 529.13, 'partial')

        expected_lines = [
            {'account': self.account_bank_eur, 'amount_currency': -1000.00},
            {'account': self.acc_payable, 'amount_currency': 970.87},
            {'account': self.acc_igtf_prov, 'amount_currency': 29.13 },
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)

        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_bs
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, 200000.00)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()
        
        payment = self.env['account.payment'].browse(action.get('res_id'))

        expected_lines = [
            {'account': self.account_bank_vef, 'amount_currency': -200000.00},
            {'account': self.acc_payable, 'amount_currency': 200000.00},
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)

        self.assert_invoice_values(invoice, 970.87, 106.14, 'partial')


    def test09_payment_from_invoice_with_igtf_journal_2(self):

        invoice_amount = 1500.00
        payment_amount = 1000.00
        payment_amount2 = 200000.00

        invoice = self._create_invoice_eur(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_eur
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()

        
        
        payment = self.env['account.payment'].browse(action.get('res_id'))

        self.assert_invoice_values(invoice, 970.87, 529.13, 'partial')

        expected_lines = [
            {'account': self.account_bank_eur, 'amount_currency': -1000.00},
            {'account': self.acc_payable, 'amount_currency': 970.87},
            {'account': self.acc_igtf_prov, 'amount_currency': 29.13 },
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)

        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_bs
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount2)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()
        
        payment = self.env['account.payment'].browse(action.get('res_id'))

        expected_lines = [
            {'account': self.account_bank_vef, 'amount_currency': -payment_amount2},
            {'account': self.acc_payable, 'amount_currency': payment_amount2},
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)

        self.assert_invoice_values(invoice, 970.87, 106.14, 'partial')
       

    
    def test10_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 500000.00
        payment_amount = 2000.00
        invoice_amount2 = 800.00

        invoice = self._create_invoice_vef(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()

            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment = pay_form.record
        action = payment.action_create_payments()
        
        payment = self.env['account.payment'].browse(action.get('res_id'))

        self.assertTrue(payment, "Debe existir el pago restante como anticipo")

        self.assert_invoice_values(invoice, 500000.00, 0.0, 'paid')
        self.assert_payment_values(payment, 2000.00, 38.43, False, self.acc_igtf_prov)
        expected_lines = [
            {'account': self.account_bank_usd, 'amount_currency': -2000},
            {'account': self.acc_payable, 'amount_currency': 1961.57},
            {'account': self.acc_igtf_prov, 'amount_currency': 38.43 },
        ]
        self._assert_move_lines_equal(payment.move_id, expected_lines)

        invoice2 = self._create_invoice_eur(invoice_amount2)
        invoice2.with_context(move_action_post_alert=True).action_post()

        advance = len(payment.advanced_move_ids)
        self.assertAlmostEqual(advance, 1, 2, "Debe existir asiento de residual")

        residual_advance = payment.advanced_move_ids[0]

        expected_lines = [
            {'account': self.advance_supp_acc, 'amount_currency': 680.49},
            {'account': self.acc_payable, 'amount_currency': -680.49},
        ]
        self._assert_move_lines_equal(residual_advance, expected_lines)
        assert_surplus_reconciled(self, payment, residual_advance)


        outstanding_line = residual_advance.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0
        )

        assert_not_offered_as_payment(self, invoice2, payment)
        invoice2.with_context({}).js_assign_outstanding_line(outstanding_line.id)

        cross_move = self.env['account.move'].search([], order='id desc', limit=2)

        expected_lines = [
            {'account': self.advance_supp_acc, 'amount_currency': -680.49},
            {'account': self.acc_payable, 'amount_currency': 660.67},
            {'account': self.acc_igtf_prov, 'amount_currency': 19.82 },
        ]
        self._assert_move_lines_equal(cross_move[1], expected_lines)

        assert_surplus_applied(self, payment, residual_advance, 0.0)
        self.assert_invoice_values(invoice2, 545.35,  254.65, 'partial')

    def test11_payment_from_invoice_with_igtf_journal(self):

        invoice_amount = 1000.00
        payment_amount = 600.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
        context = {'default_payment_type': 'outbound', 'default_partner_type': 'supplier', 'search_default_outbound_filter': 1, 'default_move_journal_types': ('bank', 'cash'), 'display_account_trust': True, 'default_is_advance_payment': True}
        with Form(self.env['account.payment'] .with_context(
               context
            )) as pay_form:
            pay_form.partner_id = self.partner
            pay_form.journal_id = self.bank_journal_usd
            set_payment_amount(pay_form, payment_amount)
            
        payment =pay_form.save()
        payment.action_post()

        outstanding_line = payment.move_id.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0
        )

        invoice = self.env['account.move'].browse(invoice.id)
        invoice.with_context({}).js_assign_outstanding_line(outstanding_line.id)
        invoice = self.env['account.move'].browse(invoice.id)
        cross_move_advance = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)
        
        
        expected_lines = [
            {'account': self.advance_supp_acc, 'debit': 0.0, 'credit': 234176.64},
            {'account': self.acc_payable, 'debit': 227354.29, 'credit': 0.0},
            {'account': self.acc_igtf_prov, 'debit': 6822.35, 'credit': 0.0 },
        ]
        self._assert_move_lines_equal(cross_move_advance, expected_lines)
        
        invoice_receivable_line = invoice.line_ids.filtered(
            lambda l: l.account_id == self.acc_payable and l.credit > 0
        )

        # outstanding_line vive en la cuenta de anticipo; su contraparte
        # conciliada es la linea del cruce en esa MISMA cuenta, no la
        # linea de CxP de la factura (cuenta distinta). El partial que
        # realmente conecta la factura con el cruce cuelga de
        # invoice_receivable_line (cuenta de CxP, lado credito en una
        # factura de proveedor).
        partial_reconcile = invoice_receivable_line.matched_debit_ids

        invoice.with_context({}).js_remove_outstanding_partial(partial_reconcile.id)

        invoice = self.env['account.move'].browse(invoice.id)
        self.assertEqual(
            invoice.payment_state, 'not_paid',
            f"Tras desconciliar el cruce de anticipo, payment_state debe volver a "
            f"'not_paid', no quedar en {invoice.payment_state!r}"
        )

    def test12_payment_from_invoice_with_igtf_journal_desconciliation(self):
        
        invoice_amount = float(2691.20)
        payment_amount = float(4036.80)
        expected_igtf = 80.74
        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
     
        cxc_credit_amount = payment_amount - expected_igtf 

        action_data = invoice.action_register_payment()
        
        with Form(
            self.env['account.payment.register'].with_context(
               action_data['context']  
            )
        ) as pay_form:
            
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()
            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment_register_wiz_2 = pay_form.record

        action = payment_register_wiz_2.action_create_payments()
        
        payment = self.env['account.payment'].browse(action.get('res_id'))
        payment_move = payment.move_id 
        advance = len(payment.advanced_move_ids)
        self.assertAlmostEqual(advance, 1, 2, "Debe existir asiento de residual")
        
        self.assertTrue(payment_move, "Debe haberse creado el asiento de pago asociado al payment.")
        self.assertAlmostEqual(payment.igtf_amount, expected_igtf, 2, "El IGTF calculado debe ser $58.25.")

        expected_lines = [
            {
                'account': self.account_bank_usd,      
                'amount_currency': -payment_amount,       
            },
           
            {
                'account': self.acc_payable,
                'amount_currency': cxc_credit_amount,   
            },
             {
                'account': self.acc_igtf_prov,  
                'amount_currency': expected_igtf,       
            },
        ]
        
        self._assert_move_lines_equal(payment_move, expected_lines)
        
        self.assertEqual(
            invoice.payment_state, 
            'paid', 
            f"La factura debe estar en estado 'paid' (pagada), estado actual: {invoice.payment_state}"
        )

        self.assertAlmostEqual(invoice.foreign_bi_igtf,2691.2, 2, "Bi_igtf DEbe ser 2691.2 usd")
        
        outstanding_line = payment_move.line_ids.filtered(
            lambda l: l.account_id == self.acc_payable and l.debit > 0
        )

        invoice = self.env['account.move'].browse(invoice.id)
        
        invoice_receivable_line = invoice.line_ids.filtered(
            lambda l: l.account_id == self.acc_payable and l.credit > 0
        )

        partial_reconcile = outstanding_line.matched_credit_ids.filtered(
            lambda p: p.credit_move_id == invoice_receivable_line
        )

        action = invoice.with_context({}).js_remove_outstanding_partial(partial_reconcile.id)
        
        self.assertEqual(action.get('res_model'), 'move.action.cancel.advance.payment.wizard')

        wizard_context = action.get('context', {})
        wizard = self.env['move.action.cancel.advance.payment.wizard'].with_context(wizard_context).create({
            'move_id': wizard_context.get('default_move_id'),
            'payment_id': wizard_context.get('default_payment_id'),
        })

        wizard.action_confirm()

        self.assertAlmostEqual(invoice.bi_igtf,0.0, 2, "Bi_igtf DEbe ser 0.0 USD")
        self.assertEqual(
            invoice.payment_state, 
            'not_paid', 
            f"La factura debe estar en estado 'not_paid' (no pagada), estado actual: {invoice.payment_state}"
        )

        #Ahora es un anticipo
        outstanding_line = payment_move.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0
        )

        invoice.with_context({}).js_assign_outstanding_line(outstanding_line.id)

        self.assertEqual(
            invoice.payment_state, 
            'paid', 
            f"La factura debe estar en estado 'paid' (pagada), estado actual: {invoice.payment_state}"
        )

        self.assertAlmostEqual(invoice.bi_igtf,1050360.29, 2, "Bi_igtf DEbe ser 1050360.29 vef")

    def test13_payment_from_invoice_with_igtf_journal_desconciliation(self):
        
        invoice_amount = float(2691.20)
        payment_amount = float(2000.00)
        expected_igtf = 58.25
        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()
     
        cxc_credit_amount = payment_amount - expected_igtf 

        action_data = invoice.action_register_payment()
        
        with Form(
            self.env['account.payment.register'].with_context(
               action_data['context']  
            )
        ) as pay_form:
            
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()
            pay_form.save()
            set_payment_amount(pay_form, payment_amount)
            pay_form.save()

        payment_register_wiz_2 = pay_form.record

        action = payment_register_wiz_2.action_create_payments()
        
        payment = self.env['account.payment'].browse(action.get('res_id'))
        payment_move = payment.move_id 
        
        
        self.assertTrue(payment_move, "Debe haberse creado el asiento de pago asociado al payment.")
        self.assertAlmostEqual(payment.igtf_amount, expected_igtf, 2, "El IGTF calculado debe ser $58.25.")

        expected_lines = [
            {
                'account': self.account_bank_usd,      
                'amount_currency': -payment_amount,       
            },
           
            {
                'account': self.acc_payable,
                'amount_currency': cxc_credit_amount,   
            },
             {
                'account': self.acc_igtf_prov,  
                'amount_currency': expected_igtf,       
            },
        ]
        
        self._assert_move_lines_equal(payment_move, expected_lines)
        
        self.assertEqual(
            invoice.payment_state, 
            'partial', 
            f"La factura debe estar en estado 'partial' (parcialmente pagada), estado actual: {invoice.payment_state}"
        )

        self.assertAlmostEqual(invoice.foreign_bi_igtf,1941.75, 2, "Bi_igtf debe ser 1941.75 usd")
        
        outstanding_line = payment_move.line_ids.filtered(
            lambda l: l.account_id == self.acc_payable and l.debit > 0
        )

        self.assertTrue(outstanding_line, "debe haber outstanding_line")

        invoice = self.env['account.move'].browse(invoice.id)
        
        invoice_receivable_line = invoice.line_ids.filtered(
            lambda l: l.account_id == self.acc_payable and l.credit > 0
        )

        partial_reconcile = outstanding_line.matched_credit_ids.filtered(
            lambda p: p.credit_move_id == invoice_receivable_line
        )

        invoice = self.env['account.move'].browse(invoice.id)
        self.assertTrue(partial_reconcile, "debe haber reconciliacion parcial")
        invoice.with_context({}).js_remove_outstanding_partial(partial_reconcile.id)

        self.assertAlmostEqual(invoice.foreign_bi_igtf,0.0, 2, "Bi_igtf DEbe ser 0.0 USD")
        self.assertEqual(
            invoice.payment_state, 
            'not_paid', 
            f"La factura debe estar en estado 'not_paid' (no pagada), estado actual: {invoice.payment_state}"
        )

        #Ahora es un anticipo
        outstanding_line = payment_move.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0
        )
        invoice.with_context({}).js_assign_outstanding_line(outstanding_line.id)

        self.assertEqual(
            invoice.payment_state, 
            'partial', 
            f"La factura debe estar en estado 'partial' (parcialmente    pagada), estado actual: {invoice.payment_state}"
        )

        self.assertAlmostEqual(invoice.foreign_bi_igtf,1941.75, 2, "Bi_igtf debe ser 1941.75 usd")

    def test14_payment_from_invoice_with_igtf_journal_paiment_multi_invoice(self):
        
        invoice_amount = float(2691.20)
        expected_igtf = 80.736

        invoices = self.env['account.move']
        for i in range(2):
            invoice = self._create_invoice_usd(invoice_amount)
            invoice.with_context(move_action_post_alert=True).action_post()
            invoices |= invoice


       
        lines_to_pay = invoices.line_ids.filtered(
            lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable') 
            and not l.reconciled  # Solo las que no han sido pagadas totalmente
        )

        # 2. Obtener el contexto de la acción desde esas líneas
        action = lines_to_pay.action_register_payment()
        ctx = action['context']
        
        # Aseguramos que el active_model pay_form.save() sea el correcto para el wizard
        ctx.update({
            'active_model': 'account.move.line',
            'active_ids': lines_to_pay.ids,
        })
        
        with Form(
            self.env['account.payment.register'].with_context(
               ctx
            )
        ) as pay_form:
            
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()
            pay_form.save()
            pay_form.group_payment = False
            pay_form.save()

        payment_register_wiz_2 = pay_form.record
        
        
        action = payment_register_wiz_2.action_create_payments()
    
        payments = self.env['account.payment'].search(action.get('domain'))

        
        for pay in payments:
            
            expected_lines = [
                {
                    'account': self.account_bank_usd,      
                    'amount_currency': -2771.9359999999997,       
                },
            
                {
                    'account': self.acc_igtf_prov,  
                    'amount_currency': expected_igtf,       
                },
                {
                    'account': self.acc_payable,
                    'amount_currency': invoice_amount,   
                },
            ]

            self._assert_move_lines_equal(pay.move_id, expected_lines)

        for rec in invoices:

            self.assertAlmostEqual(rec.foreign_bi_igtf,2691.20, 2, "Bi_igtf DEbe ser 2691.20 vef")

    
    def test15_payment_from_invoice_with_igtf_journal_paiment_multi_invoice(self):
        
        invoice_amount = float(2691.20)

        invoices = self.env['account.move']
        for i in range(2):
            invoice = self._create_invoice_usd(invoice_amount)
            invoice.with_context(move_action_post_alert=True).action_post()
            invoices |= invoice



        lines_to_pay = invoices.line_ids

        # 2. Obtener el contexto de la acción desde esas líneas
        action = lines_to_pay.action_register_payment()
        ctx = action['context']
        
        # Aseguramos que el active_model pay_form.save() sea el correcto para el wizard
        ctx.update({
            'active_model': 'account.move.line',
            'active_ids': lines_to_pay.ids,
        })
        
        with Form(
            self.env['account.payment.register'].with_context(
               ctx
            )
        ) as pay_form:
            
            pay_form.journal_id = self.bank_journal_usd
            pay_form.payment_date = fields.Date.today()
            pay_form.group_payment = True
            pay_form.save()

        payment_register_wiz_2 = pay_form.record
        
        action = payment_register_wiz_2.action_create_payments()

        payment = self.env['account.payment'].browse(action.get('res_id'))
        payment_move = payment.move_id 


        expected_lines = [
            {
                'account': self.account_bank_usd,      
                'amount_currency': -5543.87,
            },
            {
                'account': self.acc_igtf_prov,  
                'amount_currency': 161.47,
            },
            {
                'account': self.acc_payable,
                'amount_currency': 5382.4
            },
        ]

        self._assert_move_lines_equal(payment_move, expected_lines)

    def test16_cross_move_sin_igtf_explicit_debit_credit(self):
        """Cross move sin IGTF debe tener debit/credit explícitos en todas las líneas."""
        invoice_amount = 1000.00
        payment_amount = 600.00

        invoice = self._create_invoice_usd(invoice_amount)
        invoice.with_context(move_action_post_alert=True).action_post()

        context = {
            'default_payment_type': 'outbound',
            'default_partner_type': 'supplier',
            'search_default_outbound_filter': 1,
            'default_move_journal_types': ('bank', 'cash'),
            'display_account_trust': True,
            'default_is_advance_payment': True,
        }
        with Form(self.env['account.payment'].with_context(context)) as pay_form:
            pay_form.partner_id = self.partner
            pay_form.journal_id = self.bank_journal_bs
            set_payment_amount(pay_form, payment_amount)
        payment = pay_form.save()
        payment.action_post()

        outstanding_line = payment.move_id.line_ids.filtered(
            lambda l: l.account_id == self.advance_supp_acc and l.debit > 0
        )
        self.assertTrue(outstanding_line, "Debe existir línea de anticipo")

        invoice.with_context({}).js_assign_outstanding_line(outstanding_line.id)

        cross_move = self.env['account.move'].search([('l10n_ve_exchange_foreign_diff_entry', '=', False)], order='id desc', limit=1)

        expected_lines = [
            {'account': self.acc_payable, 'debit': 600.00},
            {'account': self.advance_supp_acc, 'credit': 600.00},
        ]
        self._assert_move_lines_equal(cross_move, expected_lines)

