from odoo import api, fields, models


class AccountTaxInherit(models.Model):
    _inherit = "account.tax"

    # Mismo campo (nombre y semántica) que define l10n_ve_pos_mf: si ambos
    # módulos están instalados, Odoo fusiona la definición sin conflicto.
    fiscal_code = fields.Integer(
        string="Código Fiscal (MF)",
        default=0,
        help="Código para la máquina fiscal TFHKA: 0=Exento, 1=IVA General, "
        "2=IVA Reducido, 3=IVA Adicional",
    )

    @api.model
    def _fix_price_included_summary_from_base_lines(self, res, base_lines, record):
        """En el formulario, antes de guardar, l10n_ve_accountant rehace el
        IVA incluido del resumen línea por línea desde el precio. Una factura
        en Bs valorada como la máquina fiscal
        (`account.move._mf_company_unit_valued`) ya trae en sus líneas base los
        montos de la MF: el resumen es el mismo que al guardar."""
        if (
            record._name == "account.move"
            and record.currency_id == record.company_currency_id
            and record._mf_company_unit_valued()
        ):
            return
        return super()._fix_price_included_summary_from_base_lines(res, base_lines, record)
