from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AccountJournal(models.Model):
    _inherit = "account.journal"

    digital_invoice = fields.Boolean(tracking=True)

    digital_invoice_provider = fields.Selection(
        selection_add=[("tfhka", "The Factory HKA")],
        ondelete={"tfhka": "set null"},
    )

    digital_invoice_lock = fields.Boolean(
        compute="_compute_digital_invoice_lock",
        string="Digital invoice lock",
    )

    payment_method_code = fields.Many2one(
        "payment.method.tfhka",
        help="This code identifies the payment method. It is used to digitize and link the corresponding payment method.",
    )

    _DIGITAL_INVOICE_JOURNAL_TYPES = ("sale", "purchase", "cash", "bank")

    @api.constrains("digital_invoice", "digital_invoice_provider", "type")
    def _check_digital_invoice_provider(self):
        """Un diario digital debe saber qué imprenta lo procesa: TFHKA y otras
        imprentas comparten ``digital_invoice`` y sin proveedor no hay cómo
        decidir de quién es el diario."""
        for journal in self:
            if (
                journal.digital_invoice
                and journal.type in self._DIGITAL_INVOICE_JOURNAL_TYPES
                and not journal.digital_invoice_provider
            ):
                raise ValidationError(
                    _(
                        "The journal %(journal)s has digital invoicing enabled but no "
                        "Digital Invoice Provider. Please select one.",
                        journal=journal.display_name,
                    )
                )

    def _is_tfhka_journal(self):
        """True si el diario es digital y lo procesa TFHKA (no otra imprenta)."""
        self.ensure_one()
        return bool(self.digital_invoice and self.digital_invoice_provider == "tfhka")

    @api.depends("digital_invoice", "company_id.invoice_digital_tfhka")
    def _compute_digital_invoice_warning(self):
        return super()._compute_digital_invoice_warning()

    def _is_digital_invoice_journal(self):
        return super()._is_digital_invoice_journal() or (
            self.company_id.invoice_digital_tfhka and self._is_tfhka_journal()
        )

    def _reports_payments_to_printer(self):
        """TFHKA informa los cobros de los diarios de banco o caja marcados
        como digitales, que son los que llevan su forma de pago."""
        return super()._reports_payments_to_printer() or (
            self.company_id.invoice_digital_tfhka and self._is_tfhka_journal()
        )

    def _compute_digital_invoice_lock(self):
        """Compute if the journal has digital invoices and lock the field with readonly attr.

        Sin ``@api.depends`` a propósito: la dependencia real es la existencia de
        account.move digitalizados, que no es expresable como ruta de campos. Al
        no estar almacenado, se recalcula al leer el formulario, que es cuando
        importa. ``limit=1`` porque solo interesa si hay al menos uno.
        """
        move_obj = self.env["account.move"]
        for journal in self:
            has_moves = bool(
                move_obj.search_count(
                    [
                        ("journal_id", "=", journal.id),
                        ("is_digitalized", "=", True),
                    ],
                    limit=1,
                )
            )
            journal.digital_invoice_lock = has_moves
            # Solo si hace falta: escribirlo dispara la validación de imprenta y
            # el diario de una compañía que dejó TFHKA no se podría ni abrir.
            if has_moves and not journal.digital_invoice:
                journal.digital_invoice = True

    def write(self, vals):
        """Prevent disabling digital_invoice if there are existing digital invoices."""
        if "digital_invoice" in vals and not vals.get("digital_invoice"):
            move_obj = self.env["account.move"]
            for journal in self:
                has_moves = move_obj.search_count(
                    [
                        ("journal_id", "=", journal.id),
                        ("is_digitalized", "=", True),
                    ]
                )
                if has_moves:
                    raise ValidationError(
                        _(
                            "Cannot disable digital billing on a journal with existing digital invoices."
                        )
                    )
        return super().write(vals)
