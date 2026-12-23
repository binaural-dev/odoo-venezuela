from odoo import Command

from odoo.addons.l10n_ve_stock_account.tests.common import StockAccountTestCommon


class TestDonationCommon(StockAccountTestCommon):
    """Fixtures shared by the tests of `l10n_ve_donation`.

    The fiscal/currency setup (company, VEF/USD, rate, taxes) comes from
    `StockAccountTestCommon`. This class adds the donation configuration:
    accounts, journals, the donation warehouse with its `inventory`
    destination (and its valuation account), a dedicated outgoing operation
    type, and a storable product with automated (real_time) valuation.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.company
        company_ids = [Command.set([company.id])]

        cls.partner = cls.env["res.partner"].create({
            "name": "Test Partner",
            "country_id": cls.env.ref("base.ve").id,
            "email": "test@example.com",
        })

        # Accounts
        cls.account_income = cls.env["account.account"].create({
            "name": "Income Test",
            "code": "DON410001",
            "account_type": "income",
            "company_ids": company_ids,
        })
        cls.account_expense = cls.env["account.account"].create({
            "name": "Expense Test",
            "code": "DON610001",
            "account_type": "expense",
            "company_ids": company_ids,
        })
        cls.account_stock = cls.env["account.account"].create({
            "name": "Stock Valuation Test",
            "code": "DON110101",
            "account_type": "asset_current",
            "company_ids": company_ids,
        })
        cls.account_receivable = cls.env["account.account"].search(
            [("account_type", "=", "asset_receivable"), ("company_ids", "in", company.ids)],
            limit=1,
        ) or cls.env["account.account"].create({
            "name": "Receivable Test",
            "code": "DON110001",
            "account_type": "asset_receivable",
            "company_ids": company_ids,
        })
        if not cls.company.partner_id.property_account_receivable_id:
            cls.company.partner_id.property_account_receivable_id = cls.account_receivable

        # Journals
        cls.journal_sale = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", company.id)], limit=1
        ) or cls.env["account.journal"].create({
            "name": "Test Sale Journal",
            "code": "TSJ",
            "type": "sale",
            "company_id": company.id,
        })
        cls.journal_general = cls.env["account.journal"].create({
            "name": "Test Stock Journal",
            "code": "TGJ",
            "type": "general",
            "company_id": company.id,
        })
        company.write({
            "donation_account_id": cls.account_expense.id,
            "account_stock_journal_id": cls.journal_general.id,
        })

        # Product category with automated valuation
        cls.product_categ = cls.env["product.category"].create({
            "name": "Donation Test Category",
            "property_account_income_categ_id": cls.account_income.id,
            "property_account_expense_categ_id": cls.account_expense.id,
            "property_valuation": "real_time",
            "property_cost_method": "standard",
            "property_stock_valuation_account_id": cls.account_stock.id,
            "property_stock_journal": cls.journal_general.id,
        })

        # Donation product (service) used by the credit notes
        cls.product_donation = cls.env["product.product"].create({
            "name": "Donation Product",
            "type": "service",
            "list_price": 100.0,
            "categ_id": cls.product_categ.id,
        })
        cls.product_donation.product_tmpl_id.is_donation_product = True

        # Storable product with real_time valuation
        cls.product_storable = cls.env["product.product"].create({
            "name": "Storable Product",
            "type": "consu",
            "is_storable": True,
            "list_price": 100.0,
            "standard_price": 15.0,
            "categ_id": cls.product_categ.id,
        })

        # Warehouses
        cls.warehouse_normal = cls.env["stock.warehouse"].search(
            [("company_id", "=", company.id), ("is_donation_warehouse", "=", False)],
            limit=1,
        )
        cls.warehouse_donation = cls.env["stock.warehouse"].create({
            "name": "Donation Warehouse",
            "code": "DWH",
            "company_id": company.id,
            "is_donation_warehouse": True,
        })

        # Donation destination: an `inventory` location of the donation
        # warehouse with its valuation account set.
        cls.location_donation = cls.env["stock.location"].create({
            "name": "Donations",
            "usage": "inventory",
            "location_id": cls.warehouse_donation.view_location_id.id,
            "company_id": company.id,
            "valuation_account_id": cls.account_expense.id,
        })

        # A dedicated outgoing type (as the real "Donations" type of a
        # donation warehouse), not the standard "Delivery Orders" type.
        cls.picking_type_donation = cls.env["stock.picking.type"].create({
            "name": "Donation Picking",
            "code": "outgoing",
            "warehouse_id": cls.warehouse_donation.id,
            "sequence_code": "DWHDON",
            "default_location_src_id": cls.warehouse_donation.lot_stock_id.id,
            "default_location_dest_id": cls.location_donation.id,
            "is_donation_picking_type": True,
        })

    @classmethod
    def _create_stock(cls, product, quantity, location):
        cls.env["stock.quant"]._update_available_quantity(product, location, quantity)

    def _document_donation_reception(self, picking):
        """Give a donation reception what it needs to be validated: the support
        of its declared value and, in each line, a declared value that is the
        cost of the product, so that the value of the goods is the one the
        test expects. Other pickings are not changed."""
        if not (
            picking.is_donation
            and picking.picking_type_code == "incoming"
            and not picking.sale_id
            and picking.company_id.donation_income_account_ids
        ):
            return picking
        if not (picking.donation_support_type and picking.donation_support_attachment_ids):
            attachment = self.env["ir.attachment"].create({
                "name": "act.pdf", "raw": b"act", "res_model": "stock.picking", "res_id": picking.id,
            })
            picking.write({
                "donation_support_type": "act",
                "donation_support_attachment_ids": [Command.set(attachment.ids)],
            })
        for move in picking.move_ids:
            if not move.donation_no_reliable_value and not move._has_declared_donation_price():
                move.donation_price_unit = move.product_id.standard_price
        return picking

    def _create_donation_picking(self, quantity=1.0, partner=None, reason=None,
                                 product=None, validate=False):
        """Outgoing donation delivery created as the Donations menu does
        (`is_donation` set, no sale order)."""
        product = product or self.product_storable
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.picking_type_donation.id,
            "location_id": self.picking_type_donation.default_location_src_id.id,
            "location_dest_id": self.picking_type_donation.default_location_dest_id.id,
            "partner_id": partner.id if partner else False,
            "donation_reason": reason,
            "is_donation": True,
            "move_ids": [Command.create({
                "product_id": product.id,
                "product_uom_qty": quantity,
                "product_uom": product.uom_id.id,
                "location_id": self.picking_type_donation.default_location_src_id.id,
                "location_dest_id": self.picking_type_donation.default_location_dest_id.id,
            })],
        })
        # The unit market value (proposed with the sales price) cannot be lower than the cost.
        for move in picking.move_ids:
            move.donation_market_value = max(move.donation_market_value, move._get_donation_unit_cost())
        if validate:
            self._create_stock(product, quantity, picking.location_id)
            picking.action_confirm()
            picking.action_assign()
            picking.move_ids.write({"quantity": quantity, "picked": True})
            picking.button_validate()
        return picking


class TestDonationReceptionCommon(TestDonationCommon):
    """Fixtures of a donation reception: a received donations location with the
    income account of the company, the reception picking type and products of
    each costing method. Used by the tests of the declared value."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.donor = cls.env["res.partner"].create({"name": "Donor Reception Test"})
        cls.location_received = cls.env["stock.location"].create({
            "name": "Donations received (declared value)",
            "usage": "inventory",
            "location_id": cls.warehouse_donation.view_location_id.id,
            "company_id": cls.company.id,
            "valuation_account_id": cls.account_income.id,
        })
        # A reception only is a donation received when the company has its accounts.
        cls.company.donation_income_account_ids = cls.account_income
        cls.picking_type_receipt = cls.env["stock.picking.type"].create({
            "name": "Donation Receipt (declared value)",
            "code": "incoming",
            "warehouse_id": cls.warehouse_donation.id,
            "sequence_code": "DVRCV",
            "default_location_src_id": cls.location_received.id,
            "default_location_dest_id": cls.warehouse_donation.lot_stock_id.id,
            "is_donation_picking_type": True,
        })
        cls.categ_average = cls.env["product.category"].create({
            "name": "Donation Average Category",
            "property_valuation": "real_time",
            "property_cost_method": "average",
            "property_stock_valuation_account_id": cls.account_stock.id,
            "property_stock_journal": cls.journal_general.id,
            "property_account_income_categ_id": cls.account_income.id,
            "property_account_expense_categ_id": cls.account_expense.id,
        })
        cls.product_average = cls._new_product("Average Product", cls.categ_average, purchase_ok=False)
        costing = {
            "property_valuation": "real_time",
            "property_stock_valuation_account_id": cls.account_stock.id,
            "property_stock_journal": cls.journal_general.id,
            "property_account_income_categ_id": cls.account_income.id,
            "property_account_expense_categ_id": cls.account_expense.id,
        }
        cls.categ_fifo = cls.env["product.category"].create(
            {"name": "Donation FIFO Category", "property_cost_method": "fifo", **costing})
        cls.categ_standard = cls.env["product.category"].create(
            {"name": "Donation Standard Category", "property_cost_method": "standard", **costing})
        cls.product_fifo = cls._new_product("FIFO Product", cls.categ_fifo, purchase_ok=False)
        cls.product_standard = cls._new_product("Standard Product", cls.categ_standard, cost=100.0, purchase_ok=False)
        cls.product_lot = cls.env["product.product"].create({
            "name": "Lot Valuated Product", "type": "consu", "is_storable": True,
            "tracking": "lot", "lot_valuated": True, "purchase_ok": False,
            "categ_id": cls.categ_average.id,
        })

    @classmethod
    def _new_product(cls, name, categ, cost=0.0, purchase_ok=True):
        return cls.env["product.product"].create({
            "name": name,
            "type": "consu",
            "is_storable": True,
            "categ_id": categ.id,
            "standard_price": cost,
            "purchase_ok": purchase_ok,
        })

    def _reception(self, product=None, quantity=10.0, price=None, no_reliable=False,
                   reason=None, uom=None, extra_lines=()):
        """Donation reception as the Donations menu creates it. `price` is the
        declared unit value, `extra_lines` more (product, quantity, price)."""
        product = product or self.product_average
        dest = self.warehouse_donation.lot_stock_id
        lines = [(product, quantity, price, uom)] + [
            (line[0], line[1], line[2], None) for line in extra_lines
        ]
        return self.env["stock.picking"].create({
            "picking_type_id": self.picking_type_receipt.id,
            "location_id": self.location_received.id,
            "location_dest_id": dest.id,
            "partner_id": self.donor.id,
            "is_donation": True,
            "move_ids": [
                Command.create({
                    "product_id": line_product.id,
                    "product_uom_qty": line_quantity,
                    "product_uom": (line_uom or line_product.uom_id).id,
                    "location_id": self.location_received.id,
                    "location_dest_id": dest.id,
                    "donation_price_unit": line_price or 0.0,
                    "donation_no_reliable_value": no_reliable,
                    "donation_no_value_reason": reason,
                })
                for line_product, line_quantity, line_price, line_uom in lines
            ],
        })

    def _support(self, picking, support_type="act"):
        """Support of the reception: its type and one attached document."""
        attachment = self.env["ir.attachment"].create({
            "name": "act.pdf", "raw": b"act", "res_model": "stock.picking", "res_id": picking.id,
        })
        picking.write({
            "donation_support_type": support_type,
            "donation_support_attachment_ids": [Command.set(attachment.ids)],
        })
        return picking

    def _validate(self, picking, backorder=False):
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty if not backorder else move.product_uom_qty * 0.6
            move.picked = True
        picking = picking.with_context(skip_backorder=True) if backorder else picking
        return picking.button_validate()

    def _stock_in(self, product, quantity):
        """Regular receipt (no purchase order): the units enter at the cost of
        the product, to leave an existing stock to the average cost tests."""
        warehouse = self.warehouse_normal
        picking_type = warehouse.in_type_id
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "location_id": picking_type.default_location_src_id.id,
            "location_dest_id": picking_type.default_location_dest_id.id,
            "move_ids": [Command.create({
                "product_id": product.id,
                "product_uom_qty": quantity,
                "product_uom": product.uom_id.id,
                "location_id": picking_type.default_location_src_id.id,
                "location_dest_id": picking_type.default_location_dest_id.id,
            })],
        })
        self._validate(picking)
        return picking
