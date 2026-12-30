from odoo.tools import float_round
from odoo import api, models

# Campos de una línea que no cambian los grupos de la MF
# (`account.move._mf_company_unit_cached`): las sincronizaciones los escriben
# línea por línea y, si movieran el contador de cambios, cada línea volvería a
# recorrer todas las demás.
MF_LINE_NEUTRAL_FIELDS = frozenset(
    {
        "write_date",
        "write_uid",
        "balance",
        "amount_currency",
        "debit",
        "credit",
        "foreign_balance",
        "foreign_debit",
        "foreign_credit",
        "not_foreign_recalculate",
        "tax_tag_ids",
        "tax_base_amount",
        "epd_dirty",
        "discount_allocation_dirty",
        "amount_residual",
        "amount_residual_currency",
        "reconciled",
        "matching_number",
        "full_reconcile_id",
    }
)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _mf_foreign_unit_price(self):
        """Net unit price in Bs of a line of a company that does not work in
        Bs, rounded as the fiscal machine prints it: alternate price minus
        discount, with the decimals of its number format (Flag 21)."""
        self.ensure_one()
        price = self.foreign_price * (1 - self._get_effective_discount_percent() / 100.0)
        return float_round(price, precision_digits=self.company_id._mf_price_digits())

    def _set_foreign_amounts(self, discount):
        """The fiscal machine prints unit price x quantity, so the entry in Bs
        is valued from the same unit price."""
        if self.display_type != "product" or not self.move_id._mf_foreign_unit_valued():
            return super()._set_foreign_amounts(discount)
        self.foreign_subtotal, self.foreign_price_total = self._get_foreign_taxes()._l10n_ve_foreign_amounts(
            self._mf_foreign_unit_price(), self.quantity, 0.0, self.foreign_currency_id,
            product=self.product_id, partner=self.partner_id, is_refund=self.is_refund,
        )

    def modified(self, fnames, create=False, before=False):
        if self and fnames and not MF_LINE_NEUTRAL_FIELDS.issuperset(fnames):
            self.env["account.move"]._mf_unit_groups_touch()
        return super().modified(fnames, create=create, before=before)

    def _price_included_split(self):
        """En una factura que se valora como la máquina fiscal
        (`account.move._mf_company_unit_applies`), la base y el total con IVA
        en Bs de una línea con IVA incluido son los de la MF: el ítem (unitario
        en Bs × cantidad) y su parte de la base de la alícuota. Así
        `l10n_ve_accountant`, que rehace la base de estas líneas en cada
        sincronización y calcula su IVA como total − base, deja los mismos
        montos que `_mf_sync_company_unit_amounts`. Los montos en la moneda de
        la factura no cambian, salvo en una factura en Bs, donde son los
        mismos."""
        split = super()._price_included_split()
        move = self.move_id
        if split is None or not move._mf_company_unit_applies():
            return split
        amounts = move._mf_company_unit_line_amounts().get(self.id)
        if amounts is None:
            return split
        base, vat = amounts
        sign = move.direction_sign
        base, included = sign * base, sign * (base + vat)
        if move.currency_id == move.company_currency_id:
            return (base, base, included, included)
        return (split[0], base, split[2], included)

    @api.model
    def _apply_product_real_portion(self, lines):
        """Una factura valorada como la máquina fiscal no reparte la
        diferencia contra Σ USD × tasa: cada línea vale su unitario en Bs ×
        cantidad (`account.move._mf_company_unit_amounts`)."""
        own = lines.move_id.filtered(lambda move: move._mf_company_unit_applies())
        return super()._apply_product_real_portion(lines.filtered(lambda l: l.move_id not in own))
