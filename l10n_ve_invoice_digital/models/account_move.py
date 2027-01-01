import json

from odoo import models, api, fields, _
from odoo.exceptions import UserError, ValidationError

from ..services.tfhka_document_service import VES_CURRENCY_NAMES


class AccountMove(models.Model):
    _inherit = ["account.move", "tfhka.digitalization.mixin"]

    # An error digitalizing one invoice must not freeze invoicing in every
    # other journal -- see tfhka.digitalization.mixin._tfhka_queue_scope_field
    # and HD-15734.
    _tfhka_queue_scope_field = "journal_id"

    # Resetting to draft or cancelling an invoice while it's in flight with
    # TFHKA (queued/processing) or already digitalized (success) let it be
    # edited and re-sent with different amounts, or digitalized after being
    # cancelled -- assigning a real control number to a document that no
    # longer matches what TFHKA has, and in one reported case leaving a
    # sequence mismatch that froze the whole journal's queue (see HD-15459).
    # 'error'/'data_error' are deliberately NOT included: a failed document
    # must still be cancellable/reopenable as the controlled way out of the
    # queue -- see tfhka.digitalization.mixin.action_tfhka_retry_digitalization
    # for the other way out (retry instead of giving up).
    _TFHKA_EDIT_LOCKED_STATES = ("queued", "processing", "success")

    is_digitalized = fields.Boolean(string="Digitized (TFHKA)", default=False, copy=False, tracking=True)
    tfhka_batch_ref = fields.Char(
        copy=False,
        tracking=True,
        string="TFHKA Batch Reference",
        help="Identifies the TFHKA digitalization batch this invoice belongs to. "
             "Only set when the invoice was assigned via 'Generate TFHKA "
             "Digitalization Batch'.",
    )
    tfhka_batch_document_number = fields.Integer(
        copy=False,
        string="TFHKA Batch Document Number",
        help="Document number reserved for this invoice within its batch (via "
             "/AsignarNumeraciones). When set, it replaces the normal 'last "
             "document + 1' calculation at emission time.",
    )
    tfhka_document_number = fields.Char(
        copy=False,
        readonly=True,
        string="TFHKA Document Number",
        help="Number The Factory accepted for this document, stored whenever "
             "it is digitalized. It is usually the journal sequence number; it "
<<<<<<< HEAD
             "differs when the document was sent with a number reserved "
             "elsewhere (e.g. a Third Party child invoice, which takes the "
             "number right after its parent's).",
=======
             "differs when the document could not be renamed to that number.",
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)
    )
    show_digital_invoice = fields.Boolean(compute="_compute_invisible_check", copy=False)
    show_digital_debit_note = fields.Boolean(string="Show Digital Note Debit", compute="_compute_invisible_check", copy=False)
    show_digital_credit_note = fields.Boolean(string="Show Digital Note Credit", compute="_compute_invisible_check", copy=False)

    show_payment_box = fields.Boolean(
        default=False,
        copy=False,
        tracking=True,
        help="If enabled, the digital invoice includes the payment methods block (formasPago).",
    )
    digitalization_with_payment_active = fields.Boolean(
        related="company_id.digitalization_with_payment_tfhka",
    )
    journal_digital_invoice = fields.Boolean(
        related="journal_id.digital_invoice",
        string="Journal Is Digital",
        help="Whether the journal has digital invoicing enabled (any printer).",
    )
    journal_is_tfhka = fields.Boolean(
        compute="_compute_journal_is_tfhka",
        string="Journal Is TFHKA",
        help="Used to hide the TFHKA digitalization fields when the journal is "
        "not digital or is processed by another digital printer.",
    )

    @api.depends("journal_id.digital_invoice", "journal_id.digital_invoice_provider")
    def _compute_journal_is_tfhka(self):
        for move in self:
            move.journal_is_tfhka = bool(
                move.journal_id and move.journal_id._is_tfhka_journal()
            )

    # --- Serie de proveedor (ticket helpdesk #15078) ---
    # No todos los proveedores usan serie, por lo tanto el campo no es
    # obligatorio ni tiene formato forzado: varía por proveedor.
    vendor_series_tfhka = fields.Char(
        string="Supplier Series",
        copy=False,
        help="Series the supplier uses to identify their documents (separate "
             "from the document number). Sent to The Factory HKA when "
             "digitalizing IVA/ISLR retentions for this vendor bill. Leave "
             "empty if the supplier does not use a series. Do not repeat the "
             "series inside the document number: numeroDocumento is taken "
             "from the digits of the document name as-is.",
    )
    invoice_digital_tfhka_active = fields.Boolean(
        related="company_id.invoice_digital_tfhka",
        string="TFHKA Digital Invoicing Active",
        help="Used to show the vendor document series field only when TFHKA "
             "digitalization is active for the company.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        moves._apply_payment_driven_multi_currency()
        return moves

    def write(self, vals):
        """Prevent disabling multi_currency_invoice while it is locked by a USD payment."""
        skip_guard = self.env.context.get('tfhka_skip_multi_currency_guard')
        if not skip_guard and 'multi_currency_invoice' in vals and not vals.get('multi_currency_invoice'):
            for move in self:
                if move.show_payment_box and move._has_usd_reconciled_payment():
                    raise ValidationError(
                        _(
                            "Cannot disable multi-currency invoicing: a payment in USD is already "
                            "linked to this invoice."
                        )
                    )
        if "is_digitalized" in vals and not vals["is_digitalized"]:
            # Sin digitalizar ya no hay número aceptado: el que quedaba
            # saldría en el PDF y como factura afectada de una NC.
            vals = {"tfhka_document_number": False, **vals}
        res = super().write(vals)
        if not skip_guard:
            self._apply_payment_driven_multi_currency()
        return res

    def _tfhka_locked_for_editing(self):
        return self.filtered(
            lambda move: move.tfhka_digitalization_state in self._TFHKA_EDIT_LOCKED_STATES
        )

    def _tfhka_vendor_bills_with_digitalized_retention(self):
        """Vendor bills already used by a digitalized TFHKA retention (IVA/
        ISLR) -- reopening or cancelling the bill afterward would leave that
        retention's amounts/dates pointing at a document that no longer
        matches what was actually sent to TFHKA. The bill itself never goes
        through TFHKA digitalization (only sales invoices do), so this is
        independent of ``tfhka_digitalization_state``/
        ``_tfhka_locked_for_editing`` above, which only ever applies to
        account.move's own digitalization."""
        lines = self.env["account.retention.line"].search([
            ("move_id", "in", self.ids),
            ("retention_id.is_digitalized", "=", True),
        ])
        return self.browse(lines.mapped("move_id").ids)

    def button_draft(self):
        self._tfhka_check_no_unconfirmed_emission()
        locked = self._tfhka_locked_for_editing()
        if locked:
            raise UserError(
                _(
                    "Cannot reset %(names)s to draft: already queued, being sent, or already "
                    "digitalized with TFHKA. Wait for the digitalization to finish, or annul it "
                    "in The Factory HKA first if it already has a control number."
                )
                % {"names": ", ".join(locked.mapped("display_name"))}
            )
        retention_locked = self._tfhka_vendor_bills_with_digitalized_retention()
        if retention_locked:
            raise UserError(
                _(
                    "Cannot reset %(names)s to draft: already used by a digitalized TFHKA "
                    "retention. Annul the retention in The Factory HKA first if it needs to change."
                )
                % {"names": ", ".join(retention_locked.mapped("display_name"))}
            )
        return super().button_draft()

    def button_cancel(self):
        self._tfhka_check_no_unconfirmed_emission()
        locked = self._tfhka_locked_for_editing()
        if locked:
            raise UserError(
                _(
                    "Cannot cancel %(names)s: already queued, being sent, or already digitalized "
                    "with TFHKA. Wait for the digitalization to finish, or annul it in The Factory "
                    "HKA first if it already has a control number."
                )
                % {"names": ", ".join(locked.mapped("display_name"))}
            )
        retention_locked = self._tfhka_vendor_bills_with_digitalized_retention()
        if retention_locked:
            raise UserError(
                _(
                    "Cannot cancel %(names)s: already used by a digitalized TFHKA retention. "
                    "Annul the retention in The Factory HKA first if it needs to change."
                )
                % {"names": ", ".join(retention_locked.mapped("display_name"))}
            )
        return super().button_cancel()

    def action_post(self):
        for invoice in self:
            invoice._tfhka_validate_mixed_invoicing()
            invoice._tfhka_validate_invoice_date()

        # Marca de contexto: l10n_ve_payment_extension crea y postea las
        # retenciones de proveedor (IVA/ISLR) dentro de esta misma cadena de
        # super(); el contexto se propaga hasta account.retention.action_post()
        # para que sepa que la retención vino de la factura y pueda
        # auto-digitalizarse (ver account_retention.py).
        res = super(AccountMove, self.with_context(l10n_ve_invoice_digital_auto_retention=True)).action_post()
        return res

    def _tfhka_validate_invoice_date(self):
        """Validates that the emission date of the current invoice is not earlier than the date of the last digitalized invoice."""
        self.ensure_one()
        if not self._is_eligible_for_tfhka():
            return

        domain = [
            ("state", "=", "posted"),
            ("journal_id.digital_invoice", "=", True),
            ("journal_id.digital_invoice_provider", "=", "tfhka"),
            ("journal_id", "=", self.journal_id.id),
            ("move_type", "=", self.move_type),
            ("is_digitalized", "=", True),
        ]

        # O19: invoice_date_display es la fecha fiscal del documento; invoice_date
        # queda reservada al cálculo de la tasa de cambio (ver l10n_ve_accountant).
        last_invoice = self.env["account.move"].search(
            domain, order="invoice_date_display desc, name desc", limit=1
        )

        current_invoice_date = self.invoice_date_display or fields.Date.today()

        if last_invoice and last_invoice.invoice_date_display:
            if current_invoice_date < last_invoice.invoice_date_display:
                raise ValidationError(
                    _(
                        "The emission date of the current invoice is earlier than the date of "
                        "the last digitalized invoice (%(invoice_date)s). "
                        "This could cause sequence inconsistencies."
                    )
                    % {"invoice_date": last_invoice.invoice_date_display}
                )

    def _tfhka_is_eligible_for_digitalization(self):
        """True when this move should be queued for normal digitalization:
        posted, digital journal, not already digitalized, and not in
        "digitalization with payment" mode (driven by payment reconciliation
        instead -- see ``digitalization_with_payment_tfhka``).

        ``posted`` matters because confirming does not always post: with
        draft third-party children, ``action_post`` returns their wizard and
        leaves the parent in draft (binaural_third_party_invoice). Queuing it
        there would raise the "not posted" error and undo the confirmation;
        that wizard queues it once it is posted. Extracted from
        ``_tfhka_enqueue_eligible_for_digitalization`` so
        ``_tfhka_should_mark_not_applicable`` can reason about the same
        criteria without duplicating them."""
        self.ensure_one()
        return (
            self.state == "posted"
            and not self.is_digitalized
            and self.company_id.invoice_digital_tfhka
            and self.journal_id._is_tfhka_journal()
            and not self.company_id.digitalization_with_payment_tfhka
        )

    def _tfhka_should_mark_not_applicable(self):
        """True only for the exact case this state exists for: the company
        uses TFHKA, this move is a type that would normally be a candidate
        (out_invoice/out_refund), but its journal doesn't have digital
        invoicing enabled. Deliberately narrower than "not eligible" -- an
        already-digitalized move must never be marked 'not_applicable'.

        Applies regardless of ``digitalization_with_payment_tfhka``: that
        mode only changes *how* an eligible move gets enqueued (manually via
        ``action_tfhka_generate_digital`` instead of automatically at
        posting), it does not bypass the digital-journal requirement -- the
        manual button itself is hidden without one too (see
        ``_compute_invisible_check``, which guards ``show_digital_invoice``
        on the same ``journal_id.digital_invoice`` check). A non-digital
        journal is a dead end either way."""
        self.ensure_one()
        return (
            self.company_id.invoice_digital_tfhka
            and self.move_type in ("out_invoice", "out_refund")
            and not self.journal_id._is_tfhka_journal()
        )

    def _tfhka_enqueue_eligible_for_digitalization(self):
        """Enqueues each eligible move for TFHKA digitalization (queue
        processed by cron, see ``tfhka.digitalization.mixin``), and marks as
        ``not_applicable`` any move that will never be digitalized because
        its journal isn't digital (see ``_tfhka_should_mark_not_applicable``)
        -- otherwise it would sit in ``'none'`` forever, indistinguishable
        from "not posted yet".

        Called from ``move.action.post.alert.wizard.action_confirm()`` and
        from ``third.party.move.action.post.alert.wizard`` (in
        ``binaural_third_party_invoice_digital``) right after posting --
        the latter is why this lives on the move itself rather than inline
        in the base wizard: it lets that module reuse the same eligibility
        check (and now the same ``not_applicable`` marking) to also enqueue
        Third Party child invoices once they get posted alongside their
        parent, a flow the base wizard never sees since it only ever
        receives the parent invoice.
        """
        not_applicable = self.filtered(
            lambda record: record.tfhka_digitalization_state == "none"
            and record._tfhka_should_mark_not_applicable()
        )
        if not_applicable:
            not_applicable.write({"tfhka_digitalization_state": "not_applicable"})

        eligible = self.filtered(lambda record: record._tfhka_is_eligible_for_digitalization())
        eligible._tfhka_enqueue_digitalization()

    def _tfhka_process_digitalization(self):
        """Override: an invoice already queued whose journal is not processed
        by TFHKA (queued before journals declared their printer, or whose
        journal changed printer while it waited) leaves the queue without
        calling TFHKA. Returns True so it does not halt its journal."""
        self.ensure_one()
        if self.tfhka_digitalization_state == "queued" and not self.journal_id._is_tfhka_journal():
            self.write({
                "tfhka_digitalization_state": "not_applicable",
                "tfhka_digitalization_error": False,
                "tfhka_connection_retry_count": 0,
            })
            self.message_post(
                body=_("Removed from the TFHKA queue: its journal is not processed by TFHKA.")
            )
            return True
        return super()._tfhka_process_digitalization()

    def _tfhka_reconcile_success_from_log(self, log_entry):
        """See ``tfhka.digitalization.mixin._tfhka_recover_stuck_processing``:
        replays ``tfhka.document.service._register_success`` using the
        response TFHKA already gave us for the interrupted attempt, instead
        of resubmitting. ``document_number`` is read back from the original
        *request* (not recomputed) because, in normal mode, it was TFHKA's
        own last-number-at-the-time plus one -- recomputing it now would give
        a different (wrong) number, since TFHKA's counter already moved past
        it once this document was accepted."""
        self.ensure_one()
        response = json.loads(log_entry.response_payload)
        request_payload = json.loads(log_entry.request_payload)
        document_number = (
            request_payload.get("documentoElectronico", {})
            .get("encabezado", {})
            .get("identificacionDocumento", {})
            .get("numeroDocumento")
        )
        self.env["tfhka.document.service"]._register_success(self, response, document_number)

<<<<<<< HEAD
    def _get_tfhka_document_number(self):
        """Número con el que The Factory conoce este documento.

        Normalmente es el correlativo del diario: en modo normal la factura se
        renombra al número que adoptó, y en modo con pago se envía el local.
        La excepción es un documento enviado con un número reservado sin
        renombrarse (la factura hija de terceros toma el siguiente al de su
        padre, tarea 90428): su número en The Factory solo está en
        ``tfhka_document_number``. Lo usan la
=======
    def _tfhka_register_issued(self, control_number, document_number):
        self.ensure_one()
        self.env["tfhka.document.service"]._register_success(
            self, {"resultado": {"numeroControl": control_number}}, document_number
        )

    def _tfhka_document_identity(self):
        service = self.env["tfhka.document.service"]
        return service._get_document_type(self), service._get_series(self)

    def _get_tfhka_document_number(self):
        """Número con el que The Factory conoce este documento.

        Normalmente es el correlativo del diario, porque la factura se
        renombra al número que adoptó. Si no se pudo renombrar, su número en
        The Factory solo está en ``tfhka_document_number``. Lo usan la
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)
        descarga del PDF y el número de la factura afectada de NC/ND y
        retenciones.
        """
        self.ensure_one()
        return self.tfhka_document_number or str(self.sequence_number)

    def _is_eligible_for_tfhka(self):
        """Check if the invoice should process TFHKA logic."""
        self.ensure_one()
        config_invoice_can_be_digitalized = self.company_id.invoice_digital_tfhka
        if not self.journal_id._is_tfhka_journal() or not config_invoice_can_be_digitalized:
            return False
        if self.move_type not in ("out_invoice", "out_refund"):
            return False
        return True

    def _tfhka_validate_mixed_invoicing(self):
        """Validates if mixed invoicing is allowed."""
        self.ensure_one()
        config_invoice_can_be_digitalized = self.company_id.invoice_digital_tfhka
        config_mix_invoicing = self.company_id.mix_invoicing_tfhka

        if not self.journal_id.digital_invoice and config_invoice_can_be_digitalized and not config_mix_invoicing:
            if self.move_type in ['out_invoice', 'out_refund']:
                raise ValidationError(_(
                    "The company is configured for strict digital invoicing (mixed invoicing is disabled). "
                    "Only journals with digital invoicing enabled are allowed for this operation. "
                    "Please check the company configuration or select a valid digital journal."
                ))

    def action_tfhka_generate_digital(self):
        """Override: in "digitalization with payment" mode this button is the
        ONLY entry point to the queue (see _tfhka_is_eligible_for_digitalization,
        always False in that mode), so it's the only place that can stop a
        sequence gap or an un-queued predecessor before the document reaches
        'queued'. Validated BEFORE calling super() (the mixin's write to the
        queue) so a failure here never touches tfhka_digitalization_state."""
        self._check_tfhka_posted_state()
        not_tfhka = self.filtered(lambda m: not m.journal_id._is_tfhka_journal())
        if not_tfhka:
            raise UserError(
                _("The following invoices belong to a journal that is not digital or is not processed by TFHKA: %(names)s")
                % {"names": ", ".join(not_tfhka.mapped("display_name"))}
            )
        for move in self:
            move._tfhka_validate_sequence_before_queue()
        self._check_tfhka_payment_required()
        return super().action_tfhka_generate_digital()

    def _tfhka_enqueue_digitalization(self):
        """Override: an invoice only enters the TFHKA queue if it is posted.

        The mixin is shared with retentions and dispatch guides, which have
        their own states, so the check lives here and not in the mixin.
        Covers every path that queues an invoice (the button, the post
        wizard, batches, third-party children), not only the button."""
        self._check_tfhka_posted_state()
        return super()._tfhka_enqueue_digitalization()

    def _check_tfhka_posted_state(self):
        """Only posted invoices can reach TFHKA.

        The "Generate Digital ..." buttons are hidden unless the move is
        posted (see ``_compute_invisible_check``), but the method can still
        be called directly (RPC or an integration). Without this guard a
        draft invoice, or a cancelled one that already got a number, was
        queued and sent to TFHKA. The whole recordset is checked before
        anything is queued: in a mixed batch nothing is queued, and the
        error lists every offending invoice."""
        unposted = self.filtered(lambda move: move.state != "posted")
        if unposted:
            raise ValidationError(
                _(
                    "The following invoices are not posted and cannot be "
                    "sent to TFHKA:\n%s",
                    "\n".join(unposted.mapped("display_name")),
                )
            )

    def _check_tfhka_payment_required(self):
        """In 'cash' mode, block digitalization until the invoice is paid.

        Same criteria as binaural_unidigital.AccountMove.
        _check_unidigital_payment_required: accepts ``paid``, ``in_payment``
        and ``reversed`` as satisfying the "paid" requirement, excludes
        credit notes (``out_refund``), and only applies in "digitalization
        with payment" mode (``digitalization_with_payment_tfhka``) -- the
        exact TFHKA analog of ``unidigital_invoice_payment_register``. All
        invoices are validated together and reported in a single error
        listing every offending invoice.

        Only called from ``action_tfhka_generate_digital()``: in payment
        mode that's the sole entry point to the queue (see the docstring
        above), so gating it there is enough -- the normal/automatic flow
        never enqueues while this mode is active (see
        ``_tfhka_is_eligible_for_digitalization``).
        """
        unpaid = self.filtered(
            lambda invoice: (
                invoice.move_type != "out_refund"
                and invoice.company_id.digitalization_with_payment_tfhka
                and invoice.company_id.payment_mode_tfhka == "cash"
                and invoice.payment_state not in ("paid", "in_payment", "reversed")
            )
        )
        if unpaid:
            raise ValidationError(
                _(
                    "The following invoices must have their payment in "
                    "process, be fully paid, or be reversed before they can "
                    "be digitalized:\n%s",
                    "\n".join(unpaid.mapped("name")),
                )
            )

    def _tfhka_validate_sequence_before_queue(self):
        """Sequence guard exclusive to "digitalization with payment" mode
        (company_id.digitalization_with_payment_tfhka). No-op in normal mode:
        there, invoices are enqueued automatically at posting time, in strict
        chronological order, so this guard has nothing retroactive to check."""
        self.ensure_one()
        if not self.company_id.digitalization_with_payment_tfhka:
            return
        previous = self._tfhka_find_previous_queue_document()
        self._tfhka_check_sequence_gap(previous)
        self._tfhka_check_previous_document_queued(previous)
        for reserved in self._tfhka_get_reserved_documents_since(previous):
            self._tfhka_check_previous_document_queued(reserved)

    def _tfhka_get_reserved_documents_since(self, previous):
        """Hook: documentos que tomaron un número de esta misma numeración
        entre ``previous`` y esta factura (sin incluir los de ellas), sin
        llevarlo en su nombre (``tfhka_batch_document_number``). Ninguno por
        defecto.

        Lo usa la factura hija de terceros, que está en otro diario y toma
        el número siguiente al de su padre (tarea 90428). Sin contarlo, la
        factura que sigue parecía tener un salto de numeración."""
        return self.browse()

    def _tfhka_sibling_sequence_journals(self):
        """Journals whose moves are numbered under the exact same ir.sequence
        as this move's own journal (for this move_type) -- normally just
        ``self.journal_id`` alone, but some setups intentionally share one
        sequence across two journals (e.g. an invoicing split where both
        report to TFHKA under the same numbering stream/series). TFHKA's
        strictly-consecutive-numbering requirement applies to that shared
        stream, not to Odoo's journal_id, so the "previous document" search
        must span every journal drawing from the same sequence -- this is
        what makes the sequence guard work the same way whether the
        sequence is exclusive to one journal or shared across several."""
        self.ensure_one()
        journal = self.journal_id
        sequence_field = (
            "refund_sequence_id"
            if self.move_type == "out_refund" and journal.refund_sequence_id
            else "sequence_id"
        )
        sequence = journal[sequence_field]
        if not sequence:
            return journal
        return self.env["account.journal"].search([
            ("company_id", "=", self.company_id.id),
            (sequence_field, "=", sequence.id),
        ])

    def _tfhka_find_previous_queue_document(self):
        """The posted move immediately before this one (by name) among every
        journal sharing this move's numbering sequence -- see
        _tfhka_sibling_sequence_journals(). Same domain/order pattern as
        _tfhka_validate_invoice_date (above) and binaural_unidigital.
        AccountMove._check_previous_invoice_digitalized, broadened from a
        single journal_id to the sibling-journal set."""
        self.ensure_one()
        return self.env["account.move"].search(
            [
                ("id", "!=", self.id),
                ("company_id", "=", self.company_id.id),
                ("journal_id", "in", self._tfhka_sibling_sequence_journals().ids),
                ("move_type", "=", self.move_type),
                ("state", "=", "posted"),
                ("name", "<", self.name),
            ],
            order="name desc",
            limit=1,
        )

    def _tfhka_check_sequence_gap(self, previous):
        """Hard block: this move's sequence_number must be exactly one more
        than its predecessor's (see _tfhka_find_previous_queue_document).
        Computed directly instead of trusting account.move.made_sequence_gap
        -- that field is maintained per journal_id, so it can't see a gap (or
        can false-positive) when two journals share one sequence, and isn't
        reliably populated for moves created outside the normal posting flow
        that triggers _inverse_name(). No override wizard -- the gap must be
        resolved in Odoo (fix the irregularity, e.g. a cancelled document
        that ate a number) before digitalizing; TFHKA requires strictly
        consecutive numbering.

        Numbers taken by a document of another journal (see
        _tfhka_get_reserved_documents_since) are not a gap: The Factory does
        receive them, just not under a name of this sequence."""
        self.ensure_one()
        if not previous:
            return
        # Se comparan cantidades, no los números uno a uno: un diario recién
        # alineado con la imprenta puede saltar millones.
        missing = self.sequence_number - previous.sequence_number - 1
        taken = set()
        if missing > 0:
            reserved = self._tfhka_get_reserved_documents_since(previous)
            taken = set(reserved.mapped("tfhka_batch_document_number"))
            missing -= len(taken)
        if missing:
            expected = previous.sequence_number + 1
            while expected in taken:
                expected += 1
            raise ValidationError(_(
                "Cannot queue %(name)s for digitalization: there is a numbering gap "
                "between it and the previous document, %(previous_name)s. The next "
                "number was %(expected)s. Fix the sequence irregularity in Odoo first."
            ) % {"name": self.name, "previous_name": previous.name, "expected": expected})

    def _tfhka_check_previous_document_queued(self, previous):
        """Hard block: the previous document in this numbering sequence (see
        _tfhka_find_previous_queue_document) must have entered the
        digitalization queue at least once -- 'none' is the only mark of
        "never pressed the button"; queued/processing/success/error/
        data_error/not_applicable already went through the queue once and
        don't block."""
        self.ensure_one()
        if previous and previous.tfhka_digitalization_state == "none":
            raise ValidationError(_(
                "Cannot queue %(name)s for digitalization: the previous document, "
                "%(previous_name)s, is not digitalized or queued yet."
            ) % {"name": self.name, "previous_name": previous.name})

    # --- MULTI-MONEDA ---
    # Flag por factura: habilita el selector de moneda de línea.
    # Requiere que multi_currency_invoice_tfhka esté activo en la compañía.
    multi_currency_invoice = fields.Boolean(
        string='Multi-Currency Invoice',
        default=False,
        copy=False,
        tracking=True,
        help="When enabled, the 'Line Currency' selector appears, allowing you to choose "
             "between the base currency (VES) and the pricelist currency (USD/EUR). The "
             "document is then reported to TFHKA in both currencies. "
             "Requires 'Multi-currency digital invoicing' in company settings."
    )
    # Indica si la funcionalidad multi-moneda está disponible (según compañía).
    # Controla la visibilidad del campo multi_currency_invoice en vista.
    multi_currency_enabled = fields.Boolean(
        string='Multi-currency enabled',
        compute='_compute_multi_currency_enabled',
        store=False
    )

    @api.depends('company_id.multi_currency_invoice_tfhka')
    def _compute_multi_currency_enabled(self):
        for move in self:
            move.multi_currency_enabled = move.company_id.multi_currency_invoice_tfhka

    # Bloquea multi_currency_invoice cuando el cuadro de pago está activo y
    # ya hay un pago en divisa conciliado con la factura: en ese caso el
    # multi-moneda pasa a ser obligatorio (no se puede desmarcar).
    multi_currency_invoice_lock = fields.Boolean(
        compute='_compute_multi_currency_invoice_lock',
        string='Multi-Currency Invoice Lock',
    )

    @api.depends('show_payment_box', 'invoice_payments_widget',
                 'journal_id.digital_invoice', 'journal_id.digital_invoice_provider')
    def _compute_multi_currency_invoice_lock(self):
        for move in self:
            if move._is_other_printer_journal():
                move.multi_currency_invoice_lock = False
                continue
            is_locked = move.show_payment_box and move._has_usd_reconciled_payment()
            move.multi_currency_invoice_lock = is_locked
            if is_locked and not move.multi_currency_invoice:
                move.multi_currency_invoice = True
            elif not is_locked and move.multi_currency_invoice:
                pricelist_currency = move._get_pricelist_currency()
                pricelist_is_foreign = (
                    pricelist_currency and pricelist_currency != move.company_id.currency_id
                )
                if not pricelist_is_foreign:
                    move.multi_currency_invoice = False
                    move.line_currency_id = False

    def _is_other_printer_journal(self):
        """La factura es de un diario digital de otra imprenta. Las imprentas
        comparten ``multi_currency_invoice``, y cada una decide el de sus
        facturas: TFHKA marcaba las de Unidigital al recibir un pago en
        divisa, y Unidigital rechazaba el pago (tarea 89433)."""
        self.ensure_one()
        journal = self.journal_id
        return bool(journal.digital_invoice and not journal._is_tfhka_journal())

    def _apply_payment_driven_multi_currency(self):
        """Fuerza la multi-moneda cuando la dirige un pago en divisa conciliado.

        Vive en ``create``/``write`` y no dentro de un ``compute`` (como hacía
        17.0): escribir un campo almacenado como efecto lateral de un compute
        depende de cuándo se recalcule el campo técnico y deja el flag sin
        aplicar en escrituras que no lo disparan. Mismo patrón que
        ``binaural_unidigital._unidigital_apply_payment_driven_multicurrency``.
        """
        for move in self:
            if move.move_type not in ('out_invoice', 'out_refund'):
                continue
            if move._is_other_printer_journal():
                continue
            if not (move.show_payment_box and move._has_usd_reconciled_payment()):
                continue
            vals = {}
            if not move.multi_currency_invoice:
                vals['multi_currency_invoice'] = True
            if not move.line_currency_id:
                pricelist_currency = move._get_pricelist_currency()
                if pricelist_currency and pricelist_currency != move.company_id.currency_id:
                    # Tarifa en divisa: usar la moneda de la tarifa.
                    vals['line_currency_id'] = pricelist_currency.id
                else:
                    # Tarifa en moneda base: usar la moneda del pago en divisa.
                    payment_currency = move._get_payment_driven_currency()
                    if payment_currency:
                        vals['line_currency_id'] = payment_currency.id
            if vals:
                move.with_context(tfhka_skip_multi_currency_guard=True).write(vals)

    def _has_usd_reconciled_payment(self):
        """Check if any payment reconciled with this invoice is in foreign currency.

        Se considera "divisa" cualquier moneda que no sea el bolívar, en lugar
        del literal 'USD' de 17.0, para que el bloqueo funcione también con
        EUR/COP. Se comprueba contra el bolívar y no contra
        ``company_id.foreign_currency_id`` porque el rol de moneda base y alterna
        puede estar invertido según la configuración de la compañía.
        Mismo criterio que ``binaural_unidigital._has_foreign_payment_local``.
        """
        self.ensure_one()
        content = (self.invoice_payments_widget or {}).get('content', [])
        if not content:
            return False
        payment_ids = [item.get('account_payment_id') for item in content if item.get('account_payment_id')]
        payments = self.env['account.payment'].browse(payment_ids).exists()
        return any(
            payment.currency_id.name not in VES_CURRENCY_NAMES for payment in payments
        )

    # ------------------------------------------------------------------
    # Moneda de línea derivada de la tarifa
    # ------------------------------------------------------------------

    def _get_pricelist_currency(self):
        """Divisa implícita en la tarifa de la factura, con respaldo heredado.

        ``account_invoice_pricelist`` fuerza ``currency_id`` a la moneda de la
        tarifa, así que la tarifa es la fuente de verdad de la divisa del
        documento. Para registros sin tarifa (o creados por API) se cae a la
        moneda extranjera de la compañía. La cadena es la misma que consume
        el servicio, para que la UI y el payload nunca discrepen.
        """
        self.ensure_one()
        pricelist_currency = (
            self.pricelist_id.currency_id if "pricelist_id" in self._fields else False
        )
        return pricelist_currency or self.company_id.foreign_currency_id

    def _get_payment_driven_currency(self):
        """Primera moneda extranjera entre los pagos en divisa conciliados.

        Se usa como moneda de línea cuando la factura no tiene tarifa en divisa
        pero se reconcilia un pago en moneda extranjera (modo pago-primero).
        Devuelve un recordset vacío si no hay ningún pago en divisa.
        """
        self.ensure_one()
        if not self.show_payment_box:
            return self.env["res.currency"]
        content = (self.invoice_payments_widget or {}).get("content", [])
        payment_ids = [
            item.get("account_payment_id")
            for item in content
            if item.get("account_payment_id")
        ]
        if not payment_ids:
            return self.env["res.currency"]
        payments = self.env["account.payment"].browse(payment_ids).exists()
        foreign = payments.filtered(
            lambda p: p.currency_id.name not in VES_CURRENCY_NAMES
        ).mapped("currency_id")
        return foreign[:1]

    multi_currency_available = fields.Boolean(
        string='Multi-currency available',
        compute='_compute_multi_currency_available',
        help="Técnico: True cuando la tarifa está en una moneda distinta a la "
             "moneda base de la compañía. Controla si el usuario puede marcar "
             "'Multi-Currency Invoice'.",
    )
    allowed_line_currency_ids = fields.Many2many(
        'res.currency',
        string='Allowed Line Currencies',
        compute='_compute_allowed_line_currency_ids',
        help="Técnico: monedas admitidas en 'Line Currency' — la moneda base "
             "(VES) y la moneda de la tarifa seleccionada.",
    )
    line_currency_id = fields.Many2one(
        'res.currency',
        string='Line Currency',
        copy=False,
        tracking=True,
        domain="[('id', 'in', allowed_line_currency_ids)]",
        help="Currency used for the product line prices sent to TFHKA. It can only "
             "be the company base currency (VES) or the pricelist currency; the "
             "document is totalled in both currencies from this selection.",
    )

    @api.depends('pricelist_id', 'pricelist_id.currency_id',
                 'company_id.currency_id', 'company_id.foreign_currency_id',
                 'show_payment_box', 'invoice_payments_widget')
    def _compute_multi_currency_available(self):
        for move in self:
            pricelist_currency = move._get_pricelist_currency()
            pricelist_foreign = bool(
                pricelist_currency and pricelist_currency != move.company_id.currency_id
            )
            payment_driven = (
                move.show_payment_box and move._has_usd_reconciled_payment()
            )
            move.multi_currency_available = pricelist_foreign or payment_driven

    @api.depends('pricelist_id', 'pricelist_id.currency_id',
                 'company_id.currency_id', 'company_id.foreign_currency_id',
                 'show_payment_box', 'invoice_payments_widget')
    def _compute_allowed_line_currency_ids(self):
        for move in self:
            currencies = move.company_id.currency_id | move._get_pricelist_currency()
            if move.show_payment_box and move._has_usd_reconciled_payment():
                payment_currency = move._get_payment_driven_currency()
                if payment_currency:
                    currencies |= payment_currency
            move.allowed_line_currency_ids = [(6, 0, currencies.ids)]

    @api.onchange('pricelist_id')
    def _onchange_pricelist_id_tfhka(self):
        """La tarifa manda: al cambiarla se recalcula qué es válido."""
        for move in self:
            if not move.multi_currency_available:
                move.multi_currency_invoice = False
                move.line_currency_id = False
            elif (
                move.line_currency_id
                and move.line_currency_id not in move.allowed_line_currency_ids
            ):
                move.line_currency_id = False

    @api.onchange('multi_currency_invoice')
    def _onchange_multi_currency_invoice_tfhka(self):
        for move in self:
            if not move.multi_currency_invoice:
                move.line_currency_id = False
            elif not move.line_currency_id and move.multi_currency_available:
                move.line_currency_id = move._get_pricelist_currency()

    @api.constrains('multi_currency_invoice', 'line_currency_id', 'pricelist_id', 'move_type')
    def _check_multi_currency_consistency(self):
        for move in self:
            if move.move_type not in ('out_invoice', 'out_refund'):
                continue
            if not move.multi_currency_invoice:
                continue
            payment_driven = move.show_payment_box and move._has_usd_reconciled_payment()
            if not payment_driven and not move.multi_currency_available:
                raise ValidationError(
                    _(
                        "'Multi-Currency Invoice' cannot be enabled when the selected "
                        "pricelist is in the company base currency (%(currency)s)."
                    )
                    % {"currency": move.company_id.currency_id.name}
                )
            if (
                move.line_currency_id
                and move.line_currency_id not in move.allowed_line_currency_ids
            ):
                raise ValidationError(
                    _(
                        "'Line Currency' must be either the company base currency "
                        "(%(base)s) or the pricelist currency (%(pricelist)s)."
                    )
                    % {
                        "base": move.company_id.currency_id.name,
                        "pricelist": move._get_pricelist_currency().name or "-",
                    }
                )

    @api.constrains('name')
    def _check_name_has_no_unresolved_placeholder(self):
        """Red de seguridad: un ``name`` con un marcador de secuencia sin
        interpolar (p. ej. ``FCON/%(range_year)s/00000059``) significa que
        alguna ruta de código armó el nombre a mano en vez de pedirle el
        siguiente valor a ``ir.sequence`` (``get_next_char``/``next_by_id``,
        que sí interpolan). Se valida acá, en vez de solo en ``action_post``,
        porque esta corrupción puede ocurrir después de postear (p. ej. la
        sincronización de secuencia de TFHKA en
        ``tfhka.document.service._register_success``, que corre post-post).
        """
        for move in self:
            if move.name and "%(" in move.name:
                raise ValidationError(
                    _(
                        "Cannot set '%(name)s' as the document number: it still contains "
                        "an unresolved sequence placeholder. This usually means the name "
                        "was built by hand instead of asking the journal's sequence for "
                        "the next value -- use ir.sequence.get_next_char() instead of "
                        "concatenating the raw prefix."
                    )
                    % {"name": move.name}
                )

    def copy_data(self, default=None):
        """Propaga la configuración multi-moneda a notas de crédito y débito.

        Tanto el asistente de reversión como el de nota de débito crean el
        documento vía ``copy``. Los campos son ``copy=False`` para no arrastrar
        valores obsoletos en un duplicado normal, así que hay que reinyectarlos
        aquí cuando la copia es realmente una NC/ND.
        """
        data_list = super().copy_data(default=default)
        default = default or {}
        if not (default.get("reversed_entry_id") or default.get("debit_origin_id")):
            return data_list

        for move, data in zip(self, data_list):
            data["multi_currency_invoice"] = move.multi_currency_invoice
            data["line_currency_id"] = move.line_currency_id.id
            if "pricelist_id" in move._fields:
                data.setdefault("pricelist_id", move.pricelist_id.id)
        return data_list

    def generate_document_digital(self):
        # Toda la lógica vive en la capa de servicios (tfhka.document.service).
        return self.env["tfhka.document.service"].send_document(self)

    def action_tfhka_create_batch(self):
        # Toda la lógica vive en la capa de servicios (tfhka.batch.service).
        return self.env["tfhka.batch.service"].create_batch(self)

    @api.depends('state', 'debit_origin_id', 'reversed_entry_id', 'is_digitalized')
    def _compute_invisible_check(self):
        for record in self:
            record.show_digital_invoice = True
            record.show_digital_debit_note = True
            record.show_digital_credit_note = True

            if (
                record.state != "posted"
                or record.is_digitalized
                or not record.company_id.invoice_digital_tfhka
                or not record.journal_id._is_tfhka_journal()
            ):
                continue

            if (
                record.reversed_entry_id
                and record.reversed_entry_id.is_digitalized
            ):
                record.show_digital_credit_note = False

            elif (
                record.debit_origin_id
                and record.debit_origin_id.is_digitalized
            ):
                record.show_digital_debit_note = False

            elif (
                record.move_type == "out_invoice"
                and not record.debit_origin_id
            ):
                record.show_digital_invoice = False
