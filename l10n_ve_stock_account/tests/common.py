# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase
from odoo import Command, fields


class StockAccountTestCommon(TransactionCase):
    """Shared fiscal/currency fixtures for l10n_ve_stock_account and
    l10n_ve_donation tests.

    A minimal test database has none of these by default, which several
    unrelated pieces of code implicitly require:
    - `l10n_ve_sale.action_confirm()` needs a `res.currency.rate` for the
      confirmation date (`res.currency.rate.compute_rate(...,
      raise_if_not_found=True)`).
    - `l10n_ve_accountant` requires every product to resolve exactly one
      sale/purchase tax, either explicitly or via the company's default
      fiscal configuration.
    - `account.tax`/`account.tax.group` both require a `country_id` (no
      usable default without real fiscal localization data loaded), and
      `account.move`'s own tax/fiscal-position check requires the
      company's `account_fiscal_country_id` to match.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.company = cls.env.company
        cls.currency_usd = cls.env.ref("base.USD")
        cls.currency_usd.active = True
        cls.currency_vef = cls.env.ref("base.VEF")
        cls.currency_vef.active = True
        cls.company.write({
            "currency_id": cls.currency_vef.id,
            "foreign_currency_id": cls.currency_usd.id,
        })

        cls.env["res.currency.rate"].create({
            "currency_id": cls.currency_usd.id,
            "company_id": cls.company.id,
            "name": fields.Date.today(),
            "rate": 1.0 / 380.0,
        })

        cls.country_ve = cls.env.ref("base.ve")
        cls.company.account_fiscal_country_id = cls.country_ve.id
        cls.tax_group = cls.env["account.tax.group"].create({
            "name": "Test Tax Group",
            "country_id": cls.country_ve.id,
        })
        cls.sale_tax = cls.env["account.tax"].create({
            "name": "Test Sale Tax 16%",
            "amount": 16,
            "type_tax_use": "sale",
            "company_id": cls.company.id,
            "tax_group_id": cls.tax_group.id,
            "country_id": cls.country_ve.id,
        })
        cls.company.account_sale_tax_id = cls.sale_tax.id
        cls.purchase_tax = cls.env["account.tax"].create({
            "name": "Test Purchase Tax 16%",
            "amount": 16,
            "type_tax_use": "purchase",
            "company_id": cls.company.id,
            "tax_group_id": cls.tax_group.id,
            "country_id": cls.country_ve.id,
        })
        cls.company.account_purchase_tax_id = cls.purchase_tax.id

    # === Helpers de devoluciones (tarea 87711) ===

    @classmethod
    def _return_product(cls, name="Producto Devolucion"):
        return cls.env["product.product"].create({
            "name": name,
            "type": "consu",
            "is_storable": True,
        })

    def _validate_picking(self, picking, quantity=None):
        """Confirma, reserva y valida un traslado con la cantidad pedida."""
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.write({"quantity": quantity or move.product_uom_qty, "picked": True})
        picking.with_context(skip_immediate=True, skip_backorder=True).button_validate()
        self.assertEqual(picking.state, "done")
        return picking

    def _make_receipt(self, product, quantity):
        """Recepcion de proveedor validada."""
        picking_type = self.env.ref("stock.picking_type_in")
        supplier = self.env.ref("stock.stock_location_suppliers")
        location_dest = picking_type.default_location_dest_id
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "partner_id": self.env["res.partner"].create({"name": "Proveedor Devolucion"}).id,
            "location_id": supplier.id,
            "location_dest_id": location_dest.id,
            "move_ids": [Command.create({
                "product_id": product.id,
                "product_uom_qty": quantity,
                "product_uom": product.uom_id.id,
                "location_id": supplier.id,
                "location_dest_id": location_dest.id,
            })],
        })
        return self._validate_picking(picking)

    def _delivery_from_sale(self, product, quantity):
        """Entrega validada de un pedido de venta confirmado."""
        self.env["stock.quant"]._update_available_quantity(
            product, self.env.ref("stock.stock_location_stock"), quantity
        )
        order = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Cliente Devolucion"}).id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": quantity,
                "price_unit": 10.0,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        return self._validate_picking(order.picking_ids)

    def _make_return(self, picking, qty_by_product):
        """Devolucion con el asistente nativo; devuelve el traslado creado."""
        wizard = self.env["stock.return.picking"].with_context(
            active_id=picking.id, active_model="stock.picking"
        ).create({})
        for line in wizard.product_return_moves:
            line.quantity = qty_by_product.get(line.product_id, 0.0)
        action = wizard.action_create_returns()
        return self.env["stock.picking"].browse(action["res_id"])
