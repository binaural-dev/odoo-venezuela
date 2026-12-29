"""Formulario del traslado con un usuario solo de Inventario (ticket 17189).

``invoice_count`` y los botones de facturación que dependen de él están siempre
en el formulario, así que no pueden exigir acceso a ``account.move``.
"""

from odoo import Command
from odoo.tests import Form, new_test_user, tagged

from .common import StockAccountTestCommon


@tagged("post_install", "-at_install", "l10n_ve_stock_account")
class TestStockPickingStockUser(StockAccountTestCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stock_user = new_test_user(
            cls.env,
            login="stock_user_form_17189",
            groups="base.group_user,stock.group_stock_user",
            company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)],
        )
        cls.sale_journal = cls.env["account.journal"].create(
            {
                "name": "Ventas 17189",
                "type": "sale",
                "code": "V7189",
                "company_id": cls.company.id,
            }
        )
        cls.partner = cls.env["res.partner"].create({"name": "Cliente 17189"})
        cls.product = cls.env["product.product"].create(
            {"name": "Producto 17189", "type": "consu"}
        )
        picking_type = cls.env.ref("stock.picking_type_out")
        cls.picking = cls.env["stock.picking"].create(
            {
                "partner_id": cls.partner.id,
                "picking_type_id": picking_type.id,
                "location_id": picking_type.default_location_src_id.id,
                "location_dest_id": cls.env.ref("stock.stock_location_customers").id,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": cls.product.id,
                            "product_uom_qty": 1,
                            "location_id": picking_type.default_location_src_id.id,
                            "location_dest_id": cls.env.ref(
                                "stock.stock_location_customers"
                            ).id,
                        }
                    )
                ],
            }
        )

    def _picking_as_stock_user(self):
        # Sin la caché del administrador: si no, el acceso no se comprueba.
        self.env.flush_all()
        self.env.invalidate_all()
        return self.picking.with_user(self.stock_user)

    def _create_invoice(self):
        return self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "journal_id": self.sale_journal.id,
                "transfer_ids": [Command.set(self.picking.ids)],
            }
        )

    def test_stock_user_has_no_invoice_access(self):
        self.assertFalse(
            self.env["account.move"].with_user(self.stock_user).has_access("read")
        )

    def test_stock_user_opens_picking_form(self):
        with Form(self._picking_as_stock_user()) as form:
            self.assertEqual(form.invoice_count, 0)

    def test_invoice_count_for_stock_user(self):
        self._create_invoice()
        cancelled = self._create_invoice()
        cancelled.button_cancel()

        self.assertEqual(self._picking_as_stock_user().invoice_count, 1)
