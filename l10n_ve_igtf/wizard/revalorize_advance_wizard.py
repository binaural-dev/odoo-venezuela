from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import clean_context


class RevalorizeAdvanceWizard(models.TransientModel):
    """Ticket 88205: al pulsar «Agregar» sobre un anticipo en Bs (VEF) en una factura en OTRA moneda, el usuario ve
    el monto con Ajuste de Conversión (tasa de la fecha mayor) y el histórico, y elige cuál aplica. Solo se abre cuando la
    configuración «Ajuste de Conversión de moneda alterna» es Mixto; en Activo y Desactivado se aplica directo.
    Los Bs del anticipo no cambian; solo su equivalente en la moneda de la factura. VEF contra VEF no aplica.

    Ticket 88008: antes de aplicar muestra el diferencial cambiario exacto que generará cada opción
    (vista previa de `l10n_ve_accountant`, calculada al crear el wizard) y pide confirmarlo."""

    _name = "l10n_ve.revalorize.advance.wizard"
    _description = "Aplicar anticipo en Bs (revalorizar moneda alterna)"

    move_id = fields.Many2one("account.move", required=True, readonly=True)
    line_id = fields.Many2one("account.move.line", required=True, readonly=True)
    payment_id = fields.Many2one("account.payment", compute="_compute_amounts")
    company_currency_id = fields.Many2one(related="move_id.company_id.currency_id")
    foreign_currency_id = fields.Many2one(related="move_id.currency_id")
    alternate_currency_id = fields.Many2one(related="move_id.company_id.foreign_currency_id")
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

    # --- Vista previa del diferencial cambiario (TA-88008) ---
    # Se guarda al crear el wizard, una vez por opción: el cálculo escribe y deshace
    # dentro de un savepoint, y eso no puede correr en un onchange ni en una lectura.
    preview_native_revalorized = fields.Monetary(currency_field="company_currency_id", string="Preview: native difference (conversion adjustment)", readonly=True)
    preview_foreign_revalorized = fields.Monetary(currency_field="alternate_currency_id", string="Preview: alternate difference (conversion adjustment)", readonly=True)
    preview_date_revalorized = fields.Date(string="Preview: date (conversion adjustment)", readonly=True)
    preview_note_revalorized = fields.Boolean(string="Preview: note (conversion adjustment)", readonly=True)
    preview_native_historic = fields.Monetary(currency_field="company_currency_id", string="Preview: native difference (historic)", readonly=True)
    preview_foreign_historic = fields.Monetary(currency_field="alternate_currency_id", string="Preview: alternate difference (historic)", readonly=True)
    preview_date_historic = fields.Date(string="Preview: date (historic)", readonly=True)
    preview_note_historic = fields.Boolean(string="Preview: note (historic)", readonly=True)
    preview_shifts_revalorized = fields.Text(string="Preview: moved dates (conversion adjustment)", readonly=True)
    preview_shifts_historic = fields.Text(string="Preview: moved dates (historic)", readonly=True)
    preview_journal_id = fields.Many2one("account.journal", string="Preview: journal", readonly=True)
    preview_error = fields.Char(string="Preview: error", readonly=True)

    exchange_native = fields.Monetary(
        string="Exchange difference (company currency)", currency_field="company_currency_id",
        compute="_compute_exchange_display")
    exchange_foreign = fields.Monetary(
        string="Exchange difference (alternate currency)", currency_field="alternate_currency_id",
        compute="_compute_exchange_display")
    exchange_date = fields.Date(string="Entry date", compute="_compute_exchange_display")
    exchange_journal_id = fields.Many2one(
        "account.journal", string="Journal", compute="_compute_exchange_display")
    exchange_document = fields.Char(string="Document", compute="_compute_exchange_display")
    exchange_needed = fields.Boolean(compute="_compute_exchange_display")
    exchange_message = fields.Char(compute="_compute_exchange_display")
    exchange_date_message = fields.Text(string="Moved posting dates", compute="_compute_exchange_display")
    exchange_acknowledged = fields.Boolean(string="I have reviewed the exchange difference and the posting dates")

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

    @api.model_create_multi
    def create(self, vals_list):
        wizards = super().create(vals_list)
        for wiz in wizards:
            wiz._l10n_ve_compute_exchange_previews()
        return wizards

    def _l10n_ve_apply(self, choice):
        """El cruce real de la opción `choice`; lo usan la vista previa y `action_apply`.
        Sin los `default_*` del contexto: el wizard se abre desde la factura y su
        `default_move_type` haría del asiento de cruce un documento de venta."""
        self.ensure_one()
        self.move_id.with_context(
            clean_context(self.env.context), l10n_ve_revalorize_choice=choice,
        ).js_assign_outstanding_line(self.line_id.id)

    def _l10n_ve_compute_exchange_previews(self):
        """Calcula y guarda el diferencial de cada opción disponible."""
        self.ensure_one()
        Move = self.env["account.move"]
        company = self.move_id.company_id
        choices = ("revalorized", "historic")  # el wizard solo se abre en Mixto: las dos opciones se ofrecen
        vals = {}
        for choice in choices:
            preview = Move._l10n_ve_exchange_preview(lambda c=choice: self._l10n_ve_apply(c))
            summary = Move._l10n_ve_exchange_preview_summary(preview, company)
            if summary["error"]:
                vals["preview_error"] = summary["error"]
                continue
            vals.update({
                "preview_native_%s" % choice: summary["native"],
                "preview_foreign_%s" % choice: summary["foreign"],
                "preview_date_%s" % choice: summary["date"],
                "preview_note_%s" % choice: summary["has_note"],
                "preview_shifts_%s" % choice: Move._l10n_ve_date_shift_text(preview["shifts"]) or False,
            })
            if summary["journal_id"]:
                vals["preview_journal_id"] = summary["journal_id"]
        # El rollback de la vista previa vacía la caché: se escribe al final.
        self.write(vals)

    @api.depends(
        "choice", "preview_error", "preview_journal_id",
        "preview_native_revalorized", "preview_foreign_revalorized", "preview_date_revalorized", "preview_note_revalorized",
        "preview_native_historic", "preview_foreign_historic", "preview_date_historic", "preview_note_historic",
        "preview_shifts_revalorized", "preview_shifts_historic",
    )
    def _compute_exchange_display(self):
        for wiz in self:
            choice = wiz.choice or "historic"
            native = wiz["preview_native_%s" % choice]
            foreign = wiz["preview_foreign_%s" % choice]
            foreign_currency = wiz.alternate_currency_id or wiz.company_currency_id
            wiz.exchange_native = native
            wiz.exchange_foreign = foreign
            wiz.exchange_date = wiz["preview_date_%s" % choice]
            wiz.exchange_journal_id = wiz.preview_journal_id
            wiz.exchange_document = (
                _("Debit/credit note") if wiz["preview_note_%s" % choice] else _("Journal entry")
            )
            has_exchange = not wiz.company_currency_id.is_zero(native) or not foreign_currency.is_zero(foreign)
            wiz.exchange_date_message = wiz["preview_shifts_%s" % choice]
            wiz.exchange_needed = has_exchange or bool(wiz.exchange_date_message)
            wiz.exchange_message = wiz._l10n_ve_exchange_text(native, foreign) if has_exchange else False

    def _l10n_ve_exchange_text(self, native, foreign):
        """«Esta aplicación registrará un diferencial cambiario: nativo de 50,00 Bs (ganancia).»"""
        self.ensure_one()
        return _("This application will record an exchange difference: %s.",
                 self.env["account.move"]._l10n_ve_exchange_text(native, foreign, self.move_id.company_id))

    def action_apply(self):
        self.ensure_one()
        if self.exchange_needed and not self.exchange_acknowledged:
            raise UserError(_(
                "Confirm that you have reviewed the exchange difference and the posting dates before applying."))

        Move = self.env["account.move"]
        documents = self.move_id | self.line_id.move_id
        expected = (self.exchange_native, self.exchange_foreign)
        native_currency = self.company_currency_id
        foreign_currency = self.alternate_currency_id or native_currency
        company = self.move_id.company_id
        snapshot = Move._l10n_ve_exchange_snapshot()
        self._l10n_ve_apply(self.choice)

        # Guardia: el diferencial que se creó de verdad debe ser el que se mostró.
        # Si no (otra tasa, otro parcial aplicado mientras tanto, o la vista previa
        # no se pudo calcular), se lanza el error y no se guarda nada.
        rows = Move._l10n_ve_exchange_rows_since(snapshot, documents)
        actual = Move._l10n_ve_exchange_preview_summary({"rows": rows, "error": False}, company)
        matches = (
            native_currency.compare_amounts(actual["native"], expected[0]) == 0
            and foreign_currency.compare_amounts(actual["foreign"], expected[1]) == 0
        )
        if not matches:
            raise UserError(_(
                "%(message)s It is not the one shown when this window opened. "
                "Nothing was saved: close this window and apply the advance again to review it.",
                message=self._l10n_ve_exchange_text(actual["native"], actual["foreign"])
                if not (native_currency.is_zero(actual["native"]) and foreign_currency.is_zero(actual["foreign"]))
                else _("This application records no exchange difference."),
            ))
        return {"type": "ir.actions.act_window_close"}
