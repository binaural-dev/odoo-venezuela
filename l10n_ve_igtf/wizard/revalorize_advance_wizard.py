from odoo import _, api, fields, models


class RevalorizeAdvanceWizard(models.TransientModel):
    """Ticket 88205: al pulsar «Agregar» sobre un anticipo en Bs (VEF) en una factura en OTRA moneda, el usuario ve
    el monto con Ajuste de Conversión (tasa de la fecha mayor) y el histórico, y elige cuál aplica. Solo se abre cuando la
    configuración «Ajuste de Conversión de moneda alterna» es Mixto; en Activo y Desactivado se aplica directo.
    Los Bs del anticipo no cambian; solo su equivalente en la moneda de la factura. VEF contra VEF no aplica."""

    _name = "l10n_ve.revalorize.advance.wizard"
    _description = "Aplicar anticipo en Bs (revalorizar moneda alterna)"

    move_id = fields.Many2one("account.move", required=True, readonly=True)
    line_id = fields.Many2one("account.move.line", required=True, readonly=True)
    payment_id = fields.Many2one("account.payment", compute="_compute_amounts")
    company_currency_id = fields.Many2one(related="move_id.company_id.currency_id")
    foreign_currency_id = fields.Many2one(related="move_id.currency_id")
    amount_bs = fields.Monetary(string="Advance amount (fixed)", currency_field="company_currency_id", compute="_compute_amounts")
    historic_date = fields.Date(string="Historic rate date", compute="_compute_amounts")
    historic_rate = fields.Float(string="Historic rate", digits=(16, 4), compute="_compute_amounts")
    invoice_date = fields.Date(string="Applied rate date", compute="_compute_amounts")
    invoice_rate = fields.Float(string="Applied rate", digits=(16, 4), compute="_compute_amounts")
    amount_historic = fields.Monetary(string="Historic amount", currency_field="foreign_currency_id", compute="_compute_amounts")
    amount_revalorized = fields.Monetary(string="Conversion adjustment amount", currency_field="foreign_currency_id", compute="_compute_amounts")
    pending_after_historic = fields.Monetary(string="Pending after applying", currency_field="foreign_currency_id", compute="_compute_amounts")
    pending_after_revalorized = fields.Monetary(string="Pending after applying", currency_field="foreign_currency_id", compute="_compute_amounts")
    invoice_residual = fields.Monetary(string="Invoice balance", currency_field="foreign_currency_id", compute="_compute_amounts")
    invoice_residual_bs = fields.Monetary(string="Invoice balance (Bs)", currency_field="company_currency_id", compute="_compute_amounts")
    choice = fields.Selection(
        [("revalorized", "Conversion adjustment"), ("historic", "Historic")], string="Amount to apply",
        compute="_compute_choice", store=True, readonly=False)

    @api.depends("line_id", "move_id")
    def _compute_amounts(self):
        for wiz in self:
            move, line = wiz.move_id, wiz.line_id
            company = move.company_id
            foreign = move.currency_id
            payment = line.payment_id or line.move_id.origin_payment_advanced_payment_id
            wiz.payment_id = payment
            wiz.amount_bs = abs(line.amount_residual_currency)
            wiz.historic_date = line.date
            wiz.invoice_date = move._l10n_ve_advance_amount_date(line, True)[1]
            wiz.amount_historic = move._l10n_ve_advance_amount_date(line, False)[0]
            wiz.amount_revalorized = move._l10n_ve_advance_amount_date(line, True)[0]
            rate = lambda date: foreign._get_conversion_rate(foreign, company.currency_id, company, date)
            wiz.historic_rate = rate(wiz.historic_date)
            wiz.invoice_rate = rate(wiz.invoice_date)
            residual = abs(sum(move.line_ids.filtered(
                lambda l: l.account_id.account_type in ("asset_receivable", "liability_payable")
            ).mapped("amount_residual_currency")))
            wiz.invoice_residual = residual
            wiz.invoice_residual_bs = abs(move.amount_residual_signed)
            wiz.pending_after_historic = max(residual - wiz.amount_historic, 0.0)
            wiz.pending_after_revalorized = max(residual - wiz.amount_revalorized, 0.0)

    @api.depends("payment_id")
    def _compute_choice(self):
        for wiz in self:
            wiz.choice = "historic" if wiz.payment_id.keep_alter_value_vef else "revalorized"

    def action_apply(self):
        self.ensure_one()
        self.move_id.with_context(l10n_ve_revalorize_choice=self.choice).js_assign_outstanding_line(self.line_id.id)
        return {"type": "ir.actions.act_window_close"}
