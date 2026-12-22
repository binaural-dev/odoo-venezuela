"""Anticipos en «Conciliar» desde Apuntes contables (`l10n_ve_accountant`).

* Los anticipos que ofrece la factura (su widget de anticipos) también son créditos.
  Se aplican con `js_assign_outstanding_line`, que crea el asiento de cruce.
* Un asiento manual cargado en una cuenta de anticipos no es un anticipo (ticket 16874):
  queda fuera con su motivo.
* Anticipo en Bs contra factura en otra moneda con la compañía en «Mixto» (ticket 88205):
  se elige aquí, como en el wizard de la factura, si se aplica el monto histórico o el
  revalorizado.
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
    revalorize_choice = fields.Selection(
        REVALORIZE_CHOICES, string="Bs. advance amount to apply",
        compute="_compute_revalorize_choice", store=True, readonly=False,
        help="Bs. advance against an invoice in another currency: apply the historic amount or the conversion "
             "adjustment, as in the invoice.")

    def _l10n_ve_revalorize_plan(self):
        return self.plan_ids.filtered(
            lambda plan: plan.apply and plan.document_id._l10n_ve_revalorize_applies(plan.line_id))

    @api.depends("plan_ids.apply", "company_id.revalorize_alter_mode")
    def _compute_revalorize_needed(self):
        for wizard in self:
            wizard.revalorize_needed = (
                wizard.company_id.revalorize_alter_mode == "mixed" and bool(wizard._l10n_ve_revalorize_plan()))

    @api.depends("plan_ids.apply")
    def _compute_revalorize_choice(self):
        for wizard in self:
            choice = self.env.context.get("l10n_ve_revalorize_choice")
            if not choice:
                plan = wizard._l10n_ve_revalorize_plan()[:1]
                payment = plan.line_id.payment_id or plan.line_id.move_id.origin_payment_advanced_payment_id
                choice = "historic" if payment.keep_alter_value_vef else "revalorized"
            wizard.revalorize_choice = choice

    def _l10n_ve_review_choices_key(self):
        choice = self.revalorize_choice if self.revalorize_needed else ""
        return "%s%s" % (super()._l10n_ve_review_choices_key(), choice or "")

    def _l10n_ve_apply_context(self):
        context = super()._l10n_ve_apply_context()
        if self.revalorize_needed and self.revalorize_choice:
            context["l10n_ve_revalorize_choice"] = self.revalorize_choice
        return context
