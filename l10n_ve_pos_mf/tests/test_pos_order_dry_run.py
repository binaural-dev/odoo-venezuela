# -*- coding: utf-8 -*-
from unittest.mock import patch, MagicMock

from odoo.tests import TransactionCase, tagged
from odoo import fields
from odoo import _
from odoo.exceptions import UserError

@tagged('post_install', '-at_install', 'l10n_ve_pos_mf')
class TestPosOrderDryRun(TransactionCase):
    """Unit tests for the POS dry-run validation helper."""

    def setUp(self):
        super().setUp()
        self.pos_order_model = self.env['pos.order']
        self.sequence = self.env['ir.sequence'].search([('code', '=', 'pos.order')], limit=1)
        if not self.sequence:
            self.sequence = self.env['ir.sequence'].create({
                'name': 'POS Order Sequence',
                'code': 'pos.order',
                'prefix': 'POS',
                'padding': 5,
                'number_next_actual': 1,
            })

        self.invoice_sequence = self.env['ir.sequence'].search([('code', '=', 'account.move')], limit=1)
        if not self.invoice_sequence:
            self.invoice_sequence = self.env['ir.sequence'].create({
                'name': 'Invoice Sequence',
                'code': 'account.move',
                'prefix': 'INV/',
                'padding': 5,
                'number_next_actual': 500,
            })

    def test_01_validate_order_dry_run_returns_true(self):
        """Returns True when dry-run order validation completes without errors."""
        orders = [{'data': {'name': 'Test Order', 'pos_session_id': 1}}]

        session_mock = MagicMock()
        session_mock.config_id.sequence_id = self.sequence

        with patch.object(type(self.env['pos.session']), 'browse', return_value=session_mock):
            with patch.object(self.pos_order_model.__class__, 'create_from_ui', return_value=None) as create_from_ui_mock:
                result = self.pos_order_model.validate_order_dry_run(orders)

        create_from_ui_mock.assert_called_once_with(orders)
        self.assertTrue(result)

    def test_02_validate_order_dry_run_rolls_back_sequence_on_error(self):
        """Restores sequence counter when an exception occurs during dry-run validation."""
        orders = [{'data': {'name': 'Test Order', 'pos_session_id': 1}}]
        original_next = self.sequence.number_next_actual

        def create_from_ui_side_effect(_orders):
            self.sequence.write({'number_next_actual': self.sequence.number_next_actual + 1})
            raise UserError(_('Simulated failure'))

        session_mock = MagicMock()
        session_mock.config_id.sequence_id = self.sequence

        with patch.object(type(self.env['pos.session']), 'browse', return_value=session_mock):
            with patch.object(self.pos_order_model.__class__, 'create_from_ui', side_effect=create_from_ui_side_effect):
                with self.assertRaises(UserError):
                    self.pos_order_model.validate_order_dry_run(orders)

        self.sequence = self.env['ir.sequence'].browse(self.sequence.id)
        self.assertEqual(self.sequence.number_next_actual, original_next)

    def test_03_validate_order_dry_run_restores_invoice_sequence_on_success(self):
        """Ensures format/POS sequence is restored when simulation succeeds."""
        orders = [{'data': {
            'name': 'Test Order Invoiced', 
            'to_invoice': True,
            'pos_session_id': 1
        }}]
        original_next = self.sequence.number_next_actual

        def create_from_ui_side_effect_success(_orders):
            self.sequence.write({'number_next_actual': self.sequence.number_next_actual + 1})
            return []

        session_mock = MagicMock()
        session_mock.config_id.sequence_id = self.sequence

        with patch.object(type(self.env['pos.session']), 'browse', return_value=session_mock):
            with patch.object(self.pos_order_model.__class__, 'create_from_ui', side_effect=create_from_ui_side_effect_success):
                result = self.pos_order_model.validate_order_dry_run(orders)

        self.assertTrue(result)
        self.sequence = self.env['ir.sequence'].browse(self.sequence.id)
        self.assertEqual(
            self.sequence.number_next_actual, 
            original_next,
            "The POS billing sequence increased during successful simulation."
        )
    def _order_with_lines(self, *quantities):
        return [{'data': {
            'name': 'Test Order Qty',
            'pos_session_id': 1,
            'lines': [
                [0, 0, {'qty': qty, 'product_id': False, 'full_product_name': 'Producto %s' % index}]
                for index, qty in enumerate(quantities, start=1)
            ],
        }}]

    def test_04_validate_order_dry_run_rejects_zero_quantity_line(self):
        """Una línea en cantidad 0 bloquea la validación antes de simular la orden:
        la máquina fiscal la facturaría como una unidad (ticket Diesel Chacao)."""
        orders = self._order_with_lines(1, 0)

        with patch.object(self.pos_order_model.__class__, 'create_from_ui') as create_from_ui_mock:
            with self.assertRaises(UserError) as error:
                self.pos_order_model.validate_order_dry_run(orders)

        create_from_ui_mock.assert_not_called()
<<<<<<< HEAD
<<<<<<< HEAD
        self.assertIn('cantidad inválida', str(error.exception))
=======
>>>>>>> 106bc410a ([FIX] l10n_ve_mf_base,l10n_ve_pos_mf: línea en cantidad 0)
=======
        self.assertIn('cantidad inválida', str(error.exception))
>>>>>>> 1c3f80959 ([FIX] l10n_ve_pos_mf: alerta con cantidad menor a 1)
        self.assertIn('Producto 2', str(error.exception))
        self.assertNotIn('Producto 1', str(error.exception))

    def test_05_validate_order_dry_run_allows_fractional_and_refund_quantities(self):
        """Las cantidades fraccionarias y negativas (devoluciones) se aceptan."""
        orders = self._order_with_lines(0.5, -1, 2)

        session_mock = MagicMock()
        session_mock.config_id.sequence_id = self.sequence

        with patch.object(type(self.env['pos.session']), 'browse', return_value=session_mock):
            with patch.object(self.pos_order_model.__class__, 'create_from_ui', return_value=None) as create_from_ui_mock:
                result = self.pos_order_model.validate_order_dry_run(orders)

        create_from_ui_mock.assert_called_once_with(orders)
        self.assertTrue(result)
<<<<<<< HEAD
<<<<<<< HEAD
=======
>>>>>>> 1c3f80959 ([FIX] l10n_ve_pos_mf: alerta con cantidad menor a 1)

    def test_06_validate_order_dry_run_rejects_less_than_one_unit(self):
        """Menos de 1 de un producto que se vende por unidades bloquea la
        validación; la misma fracción en un producto por peso se acepta."""
        unit_product = self.env['product.product'].create({
            'name': 'Franela por unidad',
            'uom_id': self.env.ref('uom.product_uom_unit').id,
            'uom_po_id': self.env.ref('uom.product_uom_unit').id,
        })
        kg_product = self.env['product.product'].create({
            'name': 'Producto por kilo',
            'uom_id': self.env.ref('uom.product_uom_kgm').id,
            'uom_po_id': self.env.ref('uom.product_uom_kgm').id,
        })

        def order(product, qty):
            return [{'data': {
                'name': 'Test Order Qty',
                'pos_session_id': 1,
                'lines': [[0, 0, {'qty': qty, 'product_id': product.id, 'full_product_name': product.name}]],
            }}]

        with patch.object(self.pos_order_model.__class__, 'create_from_ui') as create_from_ui_mock:
            with self.assertRaises(UserError) as error:
                self.pos_order_model.validate_order_dry_run(order(unit_product, 0.5))
        create_from_ui_mock.assert_not_called()
        self.assertIn('Franela por unidad (0.5)', str(error.exception))

        session_mock = MagicMock()
        session_mock.config_id.sequence_id = self.sequence
        with patch.object(type(self.env['pos.session']), 'browse', return_value=session_mock):
            with patch.object(self.pos_order_model.__class__, 'create_from_ui', return_value=None) as create_from_ui_mock:
                self.assertTrue(self.pos_order_model.validate_order_dry_run(order(kg_product, 0.5)))
                self.assertTrue(self.pos_order_model.validate_order_dry_run(order(unit_product, 1)))
        self.assertEqual(create_from_ui_mock.call_count, 2)

    def test_07_pos_ui_uom_marks_unit_category(self):
        """Las UdM que se cargan en el PdV indican si son de la categoría Unidad."""
        session = self.env['pos.session']
        params = session._loader_params_uom_uom()
        uoms = {uom['id']: uom for uom in session._get_pos_ui_uom_uom(params)}
        self.assertTrue(uoms[self.env.ref('uom.product_uom_unit').id]['mf_unit_category'])
        self.assertFalse(uoms[self.env.ref('uom.product_uom_kgm').id]['mf_unit_category'])
<<<<<<< HEAD
=======
>>>>>>> 106bc410a ([FIX] l10n_ve_mf_base,l10n_ve_pos_mf: línea en cantidad 0)
=======
>>>>>>> 1c3f80959 ([FIX] l10n_ve_pos_mf: alerta con cantidad menor a 1)
