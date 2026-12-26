import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class AccountJournal(models.Model):
    _inherit = "account.journal"

    series_correlative_sequence_id = fields.Many2one(
        "ir.sequence", string="Series control number", tracking=True
    )

    is_contingency = fields.Boolean(default=False, tracking=True)
    is_debit = fields.Boolean(default=False, tracking=True)

    digital_invoice_provider = fields.Selection(
        selection=[],
        string="Digital Invoice Provider",
        default=lambda self: self._default_digital_invoice_provider(),
        tracking=True,
        help="Digital invoice printer (imprenta digital) that processes the "
        "invoices of this journal. Each printer module adds its own option.",
    )

    # Sin guardar: solo se calcula donde se muestra, el formulario del diario.
    digital_invoice_warning = fields.Text(
        string="Digital Invoicing Warning",
        compute="_compute_digital_invoice_warning",
        compute_sudo=True,
        help="Settings that are missing for this journal and would show up later, "
        "at the digital printer or in the sales book. It never blocks saving.",
    )

    @api.model
    def _default_digital_invoice_provider(self):
        """Si hay una sola imprenta instalada, es la del diario; con varias
        (o ninguna) el usuario debe elegirla."""
        options = self._fields["digital_invoice_provider"].get_values(self.env)
        return options[0] if len(options) == 1 else False

    @api.depends(
        "type",
        "refund_sequence",
        "sequence_id.prefix",
        "sequence_id.suffix",
        "refund_sequence_id.prefix",
        "refund_sequence_id.suffix",
        "inbound_payment_method_line_ids.name",
        "inbound_payment_method_line_ids.payment_account_id",
        "company_id.general_aliquot_sale",
        "company_id.reduced_aliquot_sale",
        "company_id.extend_aliquot_sale",
        "company_id.not_show_reduced_aliquot_sale",
        "company_id.not_show_extend_aliquot_sale",
        "digital_invoice_provider",
    )
    def _compute_digital_invoice_warning(self):
        for journal in self:
            journal.digital_invoice_warning = (
                "\n".join(journal._get_digital_invoice_warnings()) or False
            )

    def _is_digital_invoice_journal(self):
        """Hook: el diario emite documentos por una imprenta digital activa en
        su compañía. Cada imprenta responde por los suyos."""
        self.ensure_one()
        return False

    def _reports_payments_to_printer(self):
        """Hook: los cobros de este diario de banco o caja se informan a una
        imprenta digital."""
        self.ensure_one()
        return False

    def _get_digital_invoice_warnings(self):
        """Lo que le falta al diario para la facturación digital (tarea 90435).

        Son avisos, no validaciones: sin ellos el problema aparece después, en
        la imprenta o en el libro de ventas, sin decir qué configurar."""
        self.ensure_one()
        warnings = []
        if self.type == "sale" and self._is_digital_invoice_journal():
            warnings += [
                self._get_sale_aliquot_warning(),
                self._get_refund_sequence_warning(),
            ]
        if self.type in ("bank", "cash") and self._reports_payments_to_printer():
            warnings.append(self._get_payment_account_warning())
        return [warning for warning in warnings if warning]

    def _get_sale_aliquot_warning(self):
        """El libro de ventas clasifica cada monto por las alícuotas de la
        compañía y deja fuera, sin avisar, el que no encuentra (HT-09). La
        exenta no hace falta: sin ella, lo que tiene impuesto 0 es exento."""
        company = self._get_sales_book_company()
        missing = []
        if not company.general_aliquot_sale:
            missing.append(_("General Aliquot"))
        if not company.reduced_aliquot_sale and not company.not_show_reduced_aliquot_sale:
            missing.append(_("Reduced Aliquot"))
        if not company.extend_aliquot_sale and not company.not_show_extend_aliquot_sale:
            missing.append(_("Extended Aliquot"))
        if not missing:
            return False
        return _(
            "Sales book: %(company)s has no %(aliquots)s. Amounts with those rates "
            "are left out of the book. Set them in the accounting settings, or hide "
            "the reduced and extended ones if the company does not use them.",
            company=company.display_name,
            aliquots=", ".join(missing),
        )

    def _get_sales_book_company(self):
        """Compañía cuyas alícuotas usa el libro: el de una sucursal del mismo
        RIF es, por defecto, el consolidado de su matriz."""
        company = self.company_id
        parents = company.parent_ids - company
        books = self.env["wizard.accounting.reports"]
        return next(
            (parent for parent in parents if company in books._get_same_vat_branches(parent)),
            company,
        )

    def _get_refund_sequence_warning(self):
        """Factura y nota de crédito no deben poder llamarse igual (HT-08). Se
        comparan prefijo y sufijo como están escritos, sin resolver fechas."""
        refund_sequence = self.refund_sequence and self.refund_sequence_id
        if self.refund_sequence and not refund_sequence and not self._origin:
            # Diario sin guardar: la secuencia se crea al guardarlo.
            return False
        if not refund_sequence:
            return _(
                "Credit notes: the journal has no sequence of its own for them, so "
                "they take their number from the invoice sequence. Set it in the "
                "Sequence tab if this journal also issues invoices."
            )
        sequence = self.sequence_id
        if (refund_sequence.prefix or "", refund_sequence.suffix or "") != (
            sequence.prefix or "",
            sequence.suffix or "",
        ):
            return False
        return _(
            "Credit notes: their sequence has the same prefix and suffix as the "
            "invoice sequence, so a credit note and an invoice can get the same "
            "name. Change one of them in the Sequence tab."
        )

    def _get_payment_account_warning(self):
        """Sin cuenta en el método de pago, el cobro no genera asiento y no
        llega a la imprenta (HT-06)."""
        lines = self.inbound_payment_method_line_ids.filtered(
            lambda line: not line.payment_account_id
        )
        if not lines:
            return False
        return _(
            "Payments: these payment methods have no payment account: %(methods)s. "
            "Their payments get no journal entry and cannot be reported to the "
            "digital printer. Set the account in the Incoming Payments tab.",
            methods=", ".join(line.name or "" for line in lines),
        )
