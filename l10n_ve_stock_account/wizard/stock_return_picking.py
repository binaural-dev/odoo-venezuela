import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from datetime import datetime, timedelta

_logger = logging.getLogger(__name__)

# Texto fijo (sin traducir) que la guía imprime junto a «Otras causas».
RETURN_TRANSFER_REASON_TEXT = "Devolución"

from odoo.exceptions import UserError


class StockReturnInvoicePicking(models.TransientModel):
    _inherit = "stock.return.picking"

    def _prepare_picking_default_values(self):
        """Las devoluciones nacen marcadas, con el motivo «Otras causas» y el
        texto «Devolución». Solo aplica a la devolución (copy() o create() sin
        origen); el cambio (exchange) usa _prepare_picking_default_values_based_on
        y no recibe estos valores."""
        vals = super()._prepare_picking_default_values()
        vals["is_return"] = True
        other_causes = self.env.ref(
            "l10n_ve_stock_account.transfer_reason_other_causes",
            raise_if_not_found=False,
        )
        if other_causes:
            vals["transfer_reason_id"] = other_causes.id
            vals["other_causes_transfer_reason"] = RETURN_TRANSFER_REASON_TEXT
        return vals

    def _create_return(self):
        """in this function the picking is marked as return"""

        new_picking = super(StockReturnInvoicePicking, self)._create_return()
        new_picking.write({"is_return": True})
        return new_picking
