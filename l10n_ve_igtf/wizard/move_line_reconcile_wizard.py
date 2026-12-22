"""Anticipos en «Conciliar» desde Apuntes contables (`l10n_ve_accountant`).

* Los anticipos que ofrece la factura (su widget de anticipos) también son créditos.
  Se aplican con `js_assign_outstanding_line`, que crea el asiento de cruce.
* Un asiento manual cargado en una cuenta de anticipos no es un anticipo (ticket 16874):
  queda fuera con su motivo.
* Línea de un asiento de cruce de anticipo: solo la concilia el cruce, y al
  desconciliar el cruce se cancela; queda fuera con su motivo.
* Anticipo en Bs contra factura en otra moneda (ticket 88205): cada anticipo
  muestra lo mismo que la ventana «Aplicar anticipo» de la factura (Bs fijos,
  fecha y tasa histórica, fecha y tasa de la conversión, monto con cada opción).
  En «Mixto» se elige por anticipo el monto histórico o el revalorizado.
"""
from odoo import _, api, fields, models

REVALORIZE_CHOICES = [("revalorized", "Conversion adjustment"), ("historic", "Historic")]


class AccountMove(models.Model):
    _inherit = "account.move"

    def _l10n_ve_reconcile_candidates(self):
        candidates = super()._l10n_ve_reconcile_candidates()
        self.invalidate_recordset(["invoice_outstanding_credits_debits_widget_advance_payment"])
        widget = self.invoice_outstanding_credits_debits_widget_advance_payment or {}
        known = {line.id for line, _amount in candidates}
        return candidates + [
            (self.env["account.move.line"].browse(entry["id"]), entry["amount"])
            for entry in widget.get("content", [])
            if entry["id"] not in known
        ]


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _l10n_ve_reconcile_reject_reason(self, documents):
        if self.move_id._is_advance_cross() and documents:
            return _("Advance cross entry: only the cross reconciles it, and unreconciling the cross cancels it. "
                     "Undo it from the payment or the invoice.")
        if self.account_id.is_advance_account and not self.reconciled and documents:
            if not self._l10n_ve_is_payment_origin():
                return _("Entry on an advance account that does not come from a payment: it is not an advance.")
            if self._l10n_ve_reconcile_same_side(documents):
                # An advance account is never the invoice's account: the side is what rules it out.
                return self._l10n_ve_reconcile_same_side_reason()
        return super()._l10n_ve_reconcile_reject_reason(documents)


class L10nVeReconcileWizard(models.TransientModel):
    _inherit = "l10n_ve.reconcile.wizard"

    revalorize_needed = fields.Boolean(compute="_compute_revalorize_needed")
    revalorize_mixed = fields.Boolean(compute="_compute_revalorize_needed")
    advance_plan_ids = fields.One2many(
        "l10n_ve.reconcile.wizard.plan", compute="_compute_advance_plan_ids", string="Bs advances")

    @api.depends("plan_ids.revalorize_applies", "company_id.revalorize_alter_mode")
    def _compute_revalorize_needed(self):
        for wizard in self:
            wizard.revalorize_needed = any(wizard.plan_ids.mapped("revalorize_applies"))
            wizard.revalorize_mixed = wizard.company_id.revalorize_alter_mode == "mixed"

    @api.depends("plan_ids.revalorize_applies", "plan_ids.revalorize_choice", "plan_ids.applied")
    def _compute_advance_plan_ids(self):
        for wizard in self:
            wizard.advance_plan_ids = wizard.plan_ids.filtered("revalorize_applies")

    @api.depends("document_ids", "move_line_ids")
    def _compute_plan(self):
        super()._compute_plan()
        # The amount of a Bs advance is the one of the option it is applied with, as in «Apply advance».
        for plan in self.plan_ids.filtered("revalorize_applies"):
            plan._onchange_revalorize_choice()

    def _l10n_ve_plan_context(self, plan):
        context = super()._l10n_ve_plan_context(plan)
        if self.revalorize_mixed and plan.revalorize_applies and plan.revalorize_choice:
            context["l10n_ve_revalorize_choice"] = plan.revalorize_choice
        return context

    def _l10n_ve_review_choices_key(self):
        choices = ",".join(
            "%s:%s" % (plan.id, plan.revalorize_choice)
            for plan in self._l10n_ve_plan_to_apply() if self.revalorize_mixed and plan.revalorize_applies)
        return "%s%s" % (super()._l10n_ve_review_choices_key(), choices)


class L10nVeReconcileWizardPlan(models.TransientModel):
    _inherit = "l10n_ve.reconcile.wizard.plan"

    company_currency_id = fields.Many2one(related="document_id.company_currency_id")
    revalorize_applies = fields.Boolean(compute="_compute_revalorize_applies", store=True)
    revalorize_choice = fields.Selection(
        REVALORIZE_CHOICES, string="Bs. advance amount to apply",
        compute="_compute_revalorize_choice", store=True, readonly=False,
        help="Bs. advance against an invoice in another currency: apply the historic amount or the conversion "
             "adjustment, as in the invoice. Only chosen here in the Mixed mode; otherwise the payment decides.")
    advance_bs = fields.Monetary(string="Advance (fixed Bs)", currency_field="company_currency_id",
                                 compute="_compute_advance_info")
    historic_date = fields.Date(string="Historic date", compute="_compute_advance_info")
    historic_rate = fields.Float(string="Historic rate", digits=(16, 4), compute="_compute_advance_info")
    conversion_date = fields.Date(string="Conversion date", compute="_compute_advance_info")
    conversion_rate = fields.Float(string="Conversion rate", digits=(16, 4), compute="_compute_advance_info")
    amount_historic = fields.Monetary(string="Historic amount", compute="_compute_advance_info")
    amount_revalorized = fields.Monetary(string="Conversion adjustment amount", compute="_compute_advance_info")

    @api.depends("document_id", "line_id")
    def _compute_revalorize_applies(self):
        for plan in self:
            document, line = plan.document_id._origin, plan.line_id._origin
            plan.revalorize_applies = bool(document and line and document._l10n_ve_revalorize_applies(line))

    @api.depends("line_id", "revalorize_applies")
    def _compute_revalorize_choice(self):
        for plan in self:
            if not plan.revalorize_applies:
                plan.revalorize_choice = False
                continue
            line = plan.line_id._origin
            choice = self.env.context.get("l10n_ve_revalorize_choice")
            if not choice:
                choice = "revalorized" if plan.document_id._origin._l10n_ve_revalorize_choice(
                    line.payment_id or line.move_id.origin_payment_advanced_payment_id) else "historic"
            plan.revalorize_choice = choice

    @api.depends("document_id", "line_id", "revalorize_applies")
    def _compute_advance_info(self):
        names = ("advance_bs", "historic_date", "historic_rate", "conversion_date", "conversion_rate",
                 "amount_historic", "amount_revalorized")
        for plan in self:
            info = (plan.document_id._origin._l10n_ve_advance_conversion_info(plan.line_id._origin)
                    if plan.revalorize_applies else {})
            plan.advance_bs = info.get("amount_bs", 0.0)
            for name in names[1:]:
                plan[name] = info.get(name, False if "date" in name else 0.0)

    @api.onchange("revalorize_choice")
    def _onchange_revalorize_choice(self):
        for plan in self.filtered("revalorize_applies"):
            plan.amount = plan.amount_revalorized if plan.revalorize_choice == "revalorized" else plan.amount_historic
