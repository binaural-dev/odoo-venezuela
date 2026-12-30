from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError


class TfhkaBatchService(models.AbstractModel):
    """Digitalización por lotes contra TFHKA.

    TFHKA no recibe N documentos en un solo POST: solo permite *reservar*
    por adelantado un rango de ``numeroDocumento`` (``/AsignarNumeraciones``,
    ver ``tfhka.api.client.assign_numbering``). Cada documento del lote se
    sigue emitiendo uno a uno por la cola existente
    (``account.move._tfhka_enqueue_digitalization``); este servicio solo
    reserva el rango, fija el número de cada factura dentro de él, la marca
    como parte del lote (``esLote``) y la encola.

    Port de la versión 19.0 (tarea 82342, fix FIFO del ticket 15557) sobre la
    lógica propia de 17.0, con estas diferencias deliberadas:

    * **El rango reservado es el ``sequence_number`` de las facturas.** En
      17.0, en modo "pago primero" (requisito del lote), el número que va a
      TFHKA es siempre el correlativo local de Odoo (ver
      ``tfhka.document.service.send_document``) y la factura no se renombra
      al digitalizar. Si el lote calculara su inicio desde el último número
      de TFHKA, como en 19.0, podría mandar un número distinto al del nombre
      de la factura en Odoo. Aquí se reserva exactamente el rango de Odoo y,
      si no cabe después de lo que TFHKA ya emitió o de lo que otro lote ya
      reservó, se bloquea antes de llamar a TFHKA.
    * **Las validaciones de orden son las de 17.0**
      (``_tfhka_validate_previous_document_queued`` y
      ``_tfhka_check_sequence_gap``), las mismas del botón individual, más
      la comprobación de que las facturas del lote sean consecutivas entre
      sí (que no se haya dejado una por fuera en medio).
    * **Se valida el pago en modo "contado"** antes de reservar
      (``_check_tfhka_payment_required``): la cola de 17.0 lo exige al
      emitir, y una factura sin pagar dentro del lote dejaría un número ya
      reservado y la cola de la compañía detenida en error.

    Solo se puede usar con ``batch_invoicing_tfhka`` activo en la compañía,
    que a su vez requiere ``digitalization_with_payment_tfhka``. Por eso se
    encola directo con ``_tfhka_enqueue_digitalization`` y no con
    ``_tfhka_enqueue_eligible_for_digitalization``, que excluye a propósito
    las compañías en modo pago.
    """

    _name = "tfhka.batch.service"
    _description = "TFHKA Batch Digitalization Service"

    # ------------------------------------------------------------------
    # Validación
    # ------------------------------------------------------------------

    def _check_company(self, moves):
        companies = moves.mapped("company_id")
        if len(companies) > 1:
            raise UserError(_("All invoices in a batch must belong to the same company."))
        company = companies
        if not company.invoice_digital_tfhka:
            raise UserError(_("TFHKA digital invoicing is not enabled for this company."))
        if not company.batch_invoicing_tfhka:
            raise UserError(
                _(
                    "TFHKA batch invoicing is not enabled for this company. Enable "
                    "'Batch Invoicing' in Accounting > Configuration > Settings."
                )
            )
        # res.company.write ya apaga el lote cuando se apaga el modo pago;
        # se revalida por si el flag llegó en True por otra vía (import/SQL).
        if not company.digitalization_with_payment_tfhka:
            raise UserError(
                _(
                    "TFHKA batch invoicing requires 'Digital invoicing with payment "
                    "registration' to be enabled for this company."
                )
            )
        return company

    def _check_eligibility(self, moves):
        """Rechaza, nombrando las facturas, todo lo seleccionado que no se
        pueda mandar a TFHKA: una acción por lotes no debe descartar en
        silencio una factura que el usuario eligió."""
        not_customer = moves.filtered(lambda m: m.move_type not in ("out_invoice", "out_refund"))
        if not_customer:
            raise UserError(
                _(
                    "Only customer invoices, credit notes and debit notes can be batched: %(names)s",
                    names=", ".join(not_customer.mapped("display_name")),
                )
            )

        not_posted = moves.filtered(lambda m: m.state != "posted")
        if not_posted:
            raise UserError(
                _(
                    "The following invoices are not posted: %(names)s",
                    names=", ".join(not_posted.mapped("display_name")),
                )
            )

        already_digitalized = moves.filtered(lambda m: m.is_digitalized)
        if already_digitalized:
            raise UserError(
                _(
                    "The following invoices are already digitalized: %(names)s",
                    names=", ".join(already_digitalized.mapped("name")),
                )
            )

        already_in_queue = moves.filtered(lambda m: m.tfhka_digitalization_state != "none")
        if already_in_queue:
            raise UserError(
                _(
                    "The following invoices already went through the digitalization "
                    "queue: %(names)s",
                    names=", ".join(already_in_queue.mapped("name")),
                )
            )

        already_batched = moves.filtered(lambda m: m.tfhka_batch_ref)
        if already_batched:
            raise UserError(
                _(
                    "The following invoices already belong to a TFHKA batch: %(names)s",
                    names=", ".join(already_batched.mapped("name")),
                )
            )

        not_digital_journal = moves.filtered(lambda m: not m.journal_id.digital_invoice)
        if not_digital_journal:
            raise UserError(
                _(
                    "The following invoices belong to a journal that is not digital: %(names)s",
                    names=", ".join(not_digital_journal.mapped("name")),
                )
            )

        # Modo "contado": la cola rechaza al emitir una factura sin pagar, y
        # con el número ya reservado eso detendría la cola de la compañía.
        moves._check_tfhka_payment_required()

    def _check_sequence_integrity(self, moves):
        """Ninguna factura del lote puede saltarse una anterior que quedó
        fuera de la selección sin digitalizar ni encolar. Se revisa por
        diario y tipo de asiento, que es como 17.0 busca la predecesora de un
        documento (``_tfhka_validate_previous_document_queued``):

        - la primera de cada diario, contra su predecesora real en Odoo, con
          las mismas validaciones del botón individual;
        - cada una de las siguientes debe tener como predecesora real
          exactamente a la anterior de la selección (si se eligen B y D sin
          C, la predecesora real de D es C y se rechaza), y sin hueco de
          numeración entre ambas.

        Se valida toda la selección antes de reservar nada en TFHKA."""
        streams = {}
        for move in moves:
            key = (move.journal_id.id, move.move_type)
            streams.setdefault(key, self.env["account.move"])
            streams[key] += move
        for stream in streams.values():
            self._check_stream_integrity(stream.sorted(key=lambda m: (m.name, m.id)))

    def _check_stream_integrity(self, sorted_moves):
        first = sorted_moves[0]
        first._tfhka_validate_previous_document_queued()
        first._tfhka_check_sequence_gap()
        for previous_in_batch, move in zip(sorted_moves, sorted_moves[1:]):
            real_previous = move._tfhka_batch_find_previous_document()
            if real_previous != previous_in_batch:
                raise UserError(
                    _(
                        "The invoices in a batch must be consecutive: %(name)s comes "
                        "after %(previous_name)s, which is not part of the selection "
                        "and has not been queued yet.",
                        name=move.name,
                        previous_name=real_previous.name,
                    )
                )
            move._tfhka_check_sequence_gap()

    def _last_reserved_batch_number(self, company, document_type, series):
        """Número más alto ya reservado por un lote *anterior* para este
        mismo tipo de documento y serie, se haya emitido o no. 0 si no hay.

        ``/UltimoDocumento`` solo ve lo EMITIDO; un rango reservado por un
        lote cuyas facturas siguen en cola ya está tomado en TFHKA y
        pedirlo de nuevo da "El rango indicado posee una reservación
        previa" (ticket 15557). ``tfhka_batch_ref`` codifica el tipo y la
        serie del lote, así que basta con su prefijo."""
        prefix = f"{document_type}-{series or 'NA'}-"
        reserved = self.env["account.move"].search([
            ("company_id", "=", company.id),
            ("tfhka_batch_ref", "=like", prefix + "%"),
        ])
        return max(reserved.mapped("tfhka_batch_document_number") or [0])

    def _group_by_type_and_series(self, moves):
        doc_service = self.env["tfhka.document.service"]
        grouped = {}
        for move in moves:
            document_type = doc_service._get_document_type(move)
            if not document_type:
                raise UserError(
                    _(
                        "Invoice %(name)s has no valid TFHKA document type (only "
                        "invoices, credit notes and debit notes can be batched).",
                        name=move.name,
                    )
                )
            series = doc_service._get_series(move)
            key = (document_type, series)
            grouped.setdefault(key, self.env["account.move"])
            grouped[key] += move
        return grouped

    def _get_batch_range(self, company, document_type, series, sorted_moves):
        """Rango a reservar: el ``sequence_number`` de las facturas, que es lo
        que 17.0 manda a TFHKA en modo pago. Se rechaza si no queda después
        de lo que TFHKA ya emitió o de lo que otro lote ya reservó: reservar
        igual pediría números ocupados o dejaría el número de TFHKA distinto
        al nombre de la factura en Odoo."""
        start = sorted_moves[0].sequence_number
        end = sorted_moves[-1].sequence_number
        if not start or end - start + 1 != len(sorted_moves):
            raise UserError(
                _(
                    "The invoices of the batch starting at %(name)s do not have a "
                    "consecutive numbering in Odoo.",
                    name=sorted_moves[0].name,
                )
            )

        client = self.env["tfhka.api.client"]
        last = client.get_last_document_number(company, document_type, series, origin=sorted_moves[0])
        try:
            last_emitted = int(last)
        except (TypeError, ValueError):
            raise UserError(
                _(
                    "Could not read the last document number from The Factory HKA "
                    "(response: %(response)s). The batch was not created.",
                    response=last,
                )
            )
        last_reserved = self._last_reserved_batch_number(company, document_type, series)
        last_taken = max(last_emitted, last_reserved)
        if start <= last_taken:
            raise UserError(
                _(
                    "The batch cannot reserve numbers %(start)s to %(end)s for %(name)s: "
                    "number %(last)s is already emitted at The Factory HKA or reserved "
                    "by a previous batch. Odoo's numbering and The Factory HKA's are out "
                    "of sync; review it before batching these invoices.",
                    start=start,
                    end=end,
                    name=sorted_moves[0].name,
                    last=last_taken,
                )
            )
        return start, end

    # ------------------------------------------------------------------
    # Punto de entrada
    # ------------------------------------------------------------------

    def create_batch(self, moves):
        """Reserva un rango de numeración por cada grupo (tipo de documento,
        serie) y encola las facturas del lote en la cola de digitalización.
        Devuelve una notificación con recarga de la vista."""
        if not moves:
            return False

        company = self._check_company(moves)
        self._check_eligibility(moves)

        client = self.env["tfhka.api.client"]
        account_move = self.env["account.move"]

        # Todo lo que no depende de TFHKA se valida antes de reservar nada: si
        # algo de la selección tuviera un problema, no debe quedar un grupo ya
        # reservado y encolado a medias.
        self._check_sequence_integrity(moves)
        plan = []
        for (document_type, series), group in self._group_by_type_and_series(moves).items():
            # Orden por nombre: es el mismo criterio con el que 17.0 busca la
            # predecesora de un documento (respeta el cambio de prefijo anual,
            # donde sequence_number vuelve a 1).
            plan.append((document_type, series, group.sorted(key=lambda m: (m.name, m.id))))
        plan.sort(key=lambda item: (item[2][0].name, item[2][0].id))

        # tfhka_queued_at tiene precisión de segundo: todas las facturas del
        # lote empatarían y la cola (tfhka_queued_at asc, id asc) caería a
        # ordenar por id, que no tiene por qué coincidir con el número
        # reservado. Se escalona un segundo por posición, a lo largo de todo
        # el lote.
        base_queued_at = fields.Datetime.now()
        position = 0

        for document_type, series, sorted_moves in plan:
            start, end = self._get_batch_range(company, document_type, series, sorted_moves)

            detail = [{
                "serie": series,
                "tipoDocumento": document_type,
                "numeroDocumentoInicio": str(start),
                "numeroDocumentoFin": str(end),
            }]
            client.assign_numbering(company, detail, origin=sorted_moves[0])

            batch_ref = f"{document_type}-{series or 'NA'}-{start}-{end}"
            for move in sorted_moves:
                move.write({
                    "tfhka_batch_ref": batch_ref,
                    "tfhka_batch_document_number": move.sequence_number,
                })
                move.message_post(
                    body=_(
                        "Invoice included in TFHKA batch %(ref)s (assigned "
                        "document number: %(number)s).",
                        ref=batch_ref,
                        number=move.sequence_number,
                    ),
                )

            sorted_moves._tfhka_enqueue_digitalization()
            for move in sorted_moves:
                move.tfhka_queued_at = base_queued_at + timedelta(seconds=position)
                position += 1

            # La reserva en TFHKA ya es irreversible aunque esta transacción
            # se revierta después: el grupo queda confirmado (marcado y
            # encolado) aunque falle la reserva del grupo siguiente.
            account_move._tfhka_commit()

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Batch digitalization queued"),
                "message": _(
                    "The selected invoices were queued for TFHKA batch digitalization."
                ),
                "sticky": False,
                "type": "success",
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }
