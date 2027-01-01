import json
import logging
import time
from datetime import timedelta

from odoo import _, api, fields, models, tools
from odoo.exceptions import AccessError, UserError

from ..services.tfhka_client import (
    TFHKA_ENDPOINTS,
    TFHKA_REJECTED_CODES,
    TfhkaBusinessError,
    TfhkaConnectionError,
    _is_rate_limit_message,
)
from ..services.tfhka_service_base import TfhkaDataError
from ..utils import status_message

_logger = logging.getLogger(__name__)

# Wait applied when a single retry is attempted after TFHKA's rate-limit
# business error ("Consulta realizada previamente"). Short on purpose: this
# runs inside a cron transaction, not a web worker, so it can afford to wait
# without starving other requests -- but it's still a single attempt, not a
# loop, so a persistently rate-limited endpoint fails fast into 'error'
# instead of hammering TFHKA in a tight loop.
RATE_LIMIT_RETRY_WAIT = 5

# Intentos consecutivos tolerados ante un fallo de conexión
# (TfhkaConnectionError -- ni siquiera se pudo contactar a TFHKA) antes de
# rendirse y pasar a 'error' para revisión humana. El cron corre cada
# minuto, así que esto tolera ~5 minutos de caída antes de alertar -- ver
# HD-15695.
MAX_CONNECTION_RETRIES = 5

# TFHKA business codes that mean "problem with this document's own data"
# (missing/malformed field, doesn't meet minimum validations) rather than a
# grave system/integration failure. See the digital printer's error code
# table: 203 = rejected for missing/malformed required field, 205 = doesn't
# meet minimum validations (art. 28). Any other code (or no code at all, e.g.
# an auth failure with no TFHKA business code) stays 'error' unless it is a
# TfhkaDataError or TfhkaConnectionError -- see _tfhka_process_digitalization.
DATA_ERROR_TFHKA_CODES = {"203", "205"}

# Safety cap so one cron run can't try to drain an unbounded backlog in a
# single transaction (risking hitting limit_time_cron on a long queue).
QUEUE_BATCH_SIZE = 200

# Safety margin absorbing clock drift between the Odoo app server (which
# stamps date_state via fields.Datetime.now()) and the
# database server (which stamps tfhka.api.log's create_date) when checking
# whether a log postdates a given attempt in _tfhka_reconcile_stuck_processing.
# Measured up to ~2s between these two containers in this environment (and
# it's the kind of gap that can vary run to run, not a fixed constant) --
# 30s is deliberately far more generous than that. Safe to be generous: the
# closest "wrong" candidate this could accidentally match is a *previous*
# attempt's own log, and consecutive attempts on the same document are
# always at least RATE_LIMIT_RETRY_WAIT apart (automatic retry) or minutes
# apart (a human clicking retry), so even 30s of margin can't reach into
# genuinely unrelated territory.
CLOCK_SKEW_MARGIN = timedelta(seconds=30)

# How long a document can sit in 'processing' with no matching success log
# before _tfhka_reconcile_stuck_processing gives up waiting and marks it
# 'error'. The unified cron runs every minute (ir_cron_tfhka_digitalization_
# queue), so in the common case a stuck document has already been sitting
# there for a full interval by the time the *next* run even looks at it --
# this constant mirrors that same interval, it isn't an arbitrary number.
# Below this threshold, "no log yet" is indistinguishable from "TFHKA just
# hasn't answered/logged yet" (network latency, or the scheduler firing a
# hair early), so the record is left untouched in 'processing' and this
# model's queue halts for the rest of this run instead of risking a
# duplicate resubmission or wrongly erroring out a call that may still be
# in flight.
STUCK_PROCESSING_GRACE_PERIOD = timedelta(minutes=1)


class TfhkaDigitalizationMixin(models.AbstractModel):
    """Digitalization queue fields, shared by every TFHKA-digitalizable
    document (account.move, account.retention, stock.picking).

    Replaces synchronous digitalization-on-confirm (which could roll back
    the document's own posting if TFHKA rejected the call, and which had no
    good answer for TFHKA's rate-limit under high volume) with a queue:
    confirming/posting a document only enqueues it (a plain field write, no
    HTTP call, so it can never roll back the posting); a cron advances the
    queue for each model one document at a time, waiting for each response
    before moving to the next.

    Invariant maintained by that cron (see ``_tfhka_cron_process_queue``): a given
    model never has more than one document in 'processing' and never more
    than one active (not cancelled) document in 'error' at the same time
    *within the same queue scope* (see ``_tfhka_queue_scope_field`` below) --
    such a document halts only its own scope's queue until a human resolves
    it, never skipping ahead of an unresolved failure within that scope, and
    the documents waiting behind it say which one it is (see
    ``_tfhka_queue_blocker_domain`` / ``_tfhka_notify_queue_blocked``). Digitalization is only ever
    triggered by that cron step (never inline by a button or a request), so
    nothing else can race it into moving a document to 'processing'.
    """

    _name = "tfhka.digitalization.mixin"
    _description = "TFHKA Digitalization Queue Fields"

    # Field name that partitions this model's queue into independent,
    # separately-halting sub-queues (e.g. "journal_id" on account.move: an
    # error in one journal no longer freezes every other journal -- see
    # HD-15734). False (the default) means a single global queue, exactly
    # today's behavior -- account.retention and stock.picking don't override
    # this and are completely unaffected by the scoping logic below.
    _tfhka_queue_scope_field = False

    tfhka_digitalization_state = fields.Selection(
        [
            ("none", "Not Digitalized"),
            ("queued", "Queued"),
            ("processing", "Processing"),
            ("success", "Digitalized"),
            ("error", "Error"),
            ("data_error", "Data Error"),
            # Only ever written by account.move (see
            # _tfhka_should_mark_not_applicable) -- account.retention and
            # stock.picking have their own, different non-eligibility
            # criteria and never reach this value, even though it's part of
            # this shared Selection like every other value here.
            ("not_applicable", "Not Applicable"),
        ],
        default="none",
        copy=False,
        tracking=True,
        string="TFHKA Digitalization Status",
    )
    tfhka_queued_at = fields.Datetime(
        string="TFHKA Queued At",
        copy=False,
        help="When this document entered the digitalization queue. Determines "
             "the order in which the cron digitalizes queued documents "
             "(oldest first).",
    )
    date_state = fields.Datetime(
        string="TFHKA Digitalization State Date",
        copy=False,
        help="When tfhka_digitalization_state last changed. Kept up to date "
             "automatically (see write()); used by the cron to tell a "
             "healthy 'processing' attempt from one abandoned by an "
             "interrupted run (see STUCK_PROCESSING_GRACE_PERIOD).",
    )
    tfhka_digitalization_error = fields.Text(
        string="TFHKA Digitalization Error",
        copy=False,
        help="Error message from the last failed digitalization attempt. "
             "Cleared once the document digitalizes successfully.",
    )
    tfhka_connection_retry_count = fields.Integer(
        string="TFHKA Connection Retry Count",
        default=0,
        copy=False,
        help="Consecutive failed attempts due to a connection error. Reset "
             "to 0 on a successful digitalization or a manual retry. Once it "
             "reaches MAX_CONNECTION_RETRIES, the document is moved to "
             "'error' instead of being requeued again.",
    )

<<<<<<< HEAD
    tfhka_waiting_for = fields.Reference(
        selection="_selection_tfhka_waiting_for",
        string="TFHKA Waiting For",
        copy=False,
        readonly=True,
        help="Document that must be digitalized before this one. Set by the "
             "queue cron while this document waits, and cleared once it stops "
             "waiting (see _tfhka_hold_if_waiting).",
    )
    tfhka_waiting_since = fields.Datetime(
        string="TFHKA Waiting Since",
        copy=False,
        readonly=True,
    )
    tfhka_waiting_needs_action = fields.Boolean(
        string="TFHKA Waiting Needs Action",
        copy=False,
        readonly=True,
        help="The document this one waits for will not be digitalized by "
             "itself (draft, unpaid, in error...). Lists the waiting document "
             "in the alert banner.",
    )
    tfhka_waiting_reason = fields.Char(
        string="TFHKA Waiting Reason",
        compute="_compute_tfhka_waiting_reason",
    )

    def _selection_tfhka_waiting_for(self):
        return [
            (name, name)
            for name in ("account.move", "account.retention", "stock.picking")
            if name in self.env.registry
        ]

    @api.depends("tfhka_waiting_for", "tfhka_digitalization_state")
    def _compute_tfhka_waiting_reason(self):
        """Se calcula al leerlo, no se guarda: sale en el idioma de quien lo
        mira y con el estado actual del documento esperado."""
        for record in self:
            blocker = record.tfhka_waiting_for and record.tfhka_waiting_for.exists()
            waiting = record.tfhka_digitalization_state == "queued" and blocker
            record.tfhka_waiting_reason = (
                record._tfhka_get_waiting_reason(blocker) if waiting else False
            )

=======
    tfhka_transaction_id = fields.Char(
        string="TFHKA Transaction ID",
        copy=False,
        readonly=True,
        help="Sent to TFHKA as transaccionId, so that Odoo can tell whether a "
             "document found there is this one.",
    )
    tfhka_sent_number = fields.Char(
        string="TFHKA Number Sent",
        copy=False,
        readonly=True,
        help="Number sent to TFHKA and not yet answered for good. While set, "
             "the document is checked in TFHKA before being sent again.",
    )

>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)
    def write(self, vals):
        """Stamps date_state on every tfhka_digitalization_state change --
        the crash-recovery guard (_tfhka_reconcile_stuck_processing) reads
        it to tell how long a document has been in its current state, so
        this must never be left unset when the state moves into
        'processing' (or any other value)."""
        if "tfhka_digitalization_state" in vals:
            vals = dict(vals, date_state=fields.Datetime.now())
        return super().write(vals)

    def _valid_field_parameter(self, field, name):
        return name == "tracking" or super()._valid_field_parameter(field, name)

    def _tfhka_commit(self):
        """Commits the current transaction -- except under the test runner,
        where Odoo's test framework forbids cr.commit()/rollback() (it needs
        the whole test to stay inside one rollback-able savepoint). All the
        durability guarantees this mixin relies on (durable 'processing'
        marker, per-document visibility, crash recovery) only matter in real
        cron/request execution; skipping the commit in tests is safe since
        the test's own transaction rollback at teardown covers cleanup."""
        if not tools.config["test_enable"]:
            self.env.cr.commit()

    def _tfhka_enqueue_digitalization(self):
        """Enqueue: call this instead of generate_document_digital() directly
        from action_post()/button_validate(). Never calls TFHKA -- just a
        field write, so it can't roll back the caller's transaction. A
        cancelled document is skipped: the cron would never take it."""
        for record in self:
            if record.tfhka_digitalization_state in ("queued", "processing") or record.state == "cancel":
                continue
            record.write({
                "tfhka_digitalization_state": "queued",
                "tfhka_queued_at": fields.Datetime.now(),
                "tfhka_digitalization_error": False,
            })

    def _tfhka_get_blocking_document(self):
        """Hook: documento que debe digitalizarse antes que este, o ``None``
        si puede salir ya (por defecto).

        Lo usa la factura hija de terceros, que espera a su padre (tarea
        90428). Es una consulta: no debe escribir ni publicar nada. Dejar
        dicho a quién se espera, y dejar de decirlo, lo hace
        ``_tfhka_hold_if_waiting`` para cualquiera que lo sobrescriba. Debe
        devolver un registro de un modelo con este mixin."""
        return None

    def _tfhka_get_waiting_reason(self, blocker):
        """Por qué espera este documento y qué hay que hacer con ``blocker``."""
        self.ensure_one()
        values = {"blocker": blocker.display_name}
        if "state" in blocker._fields and blocker.state == "draft":
            return _("Waiting for %(blocker)s, which is still a draft: confirm it.", **values)
        if blocker.tfhka_digitalization_state in ("queued", "processing"):
            return _(
                "Waiting for %(blocker)s, which is already in the queue: this "
                "document will follow it.", **values
            )
        if blocker.tfhka_digitalization_state in ("error", "data_error"):
            return _(
                "Waiting for %(blocker)s, whose digitalization failed: fix it "
                "and retry.", **values
            )
        return _(
            "Waiting for %(blocker)s, which has not been sent to the digitalization "
            "queue: generate its digital document (if it must be paid first, "
            "register its payment).", **values
        )

    def _tfhka_hold_if_waiting(self):
        """Devuelve ``True`` si el documento espera a otro y no debe enviarse
        en esta corrida; mantiene al día los avisos de la espera.

        Un documento en espera sigue en 'queued' y NO detiene su ámbito: los
        de detrás siguen su curso. A diferencia de uno en 'error', no se sabe
        cuándo saldrá (la padre puede tardar en pagarse), y retener el diario
        trababa facturas que no tienen que ver con ella (tarea 90428).

        El chatter recibe una nota por documento esperado, no una por
        corrida: se compara el documento, no el texto, que depende del
        idioma. ``tfhka_waiting_needs_action`` lleva la espera al banner solo
        si nadie va a digitalizar al esperado sin intervención: uno que ya
        está en cola se resuelve solo, y si a su vez lo frena un error, ese
        error ya sale en el banner.
        """
        self.ensure_one()
        # El hook devuelve None aquí, pero otros módulos lo redefinen.
        blocker = self._tfhka_get_blocking_document()  # pylint: disable=assignment-from-none
        if not blocker:
            if self.tfhka_waiting_since:
                self.write({
                    "tfhka_waiting_for": False,
                    "tfhka_waiting_since": False,
                    "tfhka_waiting_needs_action": False,
                })
            return False

        needs_action = blocker.tfhka_digitalization_state not in ("queued", "processing")
        if self.tfhka_waiting_for != blocker:
            self.write({
                "tfhka_waiting_for": "%s,%s" % (blocker._name, blocker.id),
                "tfhka_waiting_since": fields.Datetime.now(),
                "tfhka_waiting_needs_action": needs_action,
            })
            self.message_post(body=self._tfhka_get_waiting_reason(blocker))
        elif self.tfhka_waiting_needs_action != needs_action:
            self.tfhka_waiting_needs_action = needs_action
        # Si se llegó hasta aquí, ningún error detiene ya el ámbito: el aviso
        # de _tfhka_notify_queue_blocked quedó viejo, y como este documento
        # no se envía, nadie más lo borraría.
        if self.tfhka_digitalization_error:
            self.tfhka_digitalization_error = False
        return True

    def _tfhka_search_queued(self, domain_extra):
        """Documentos en cola del ámbito, por orden de llegada. Los que ya
        esperan a otro no cuentan para ``QUEUE_BATCH_SIZE``: si no, muchas
        esperas viejas llenarían el lote y nadie más saldría."""
        domain = [("tfhka_digitalization_state", "=", "queued")] + domain_extra
        waiting = self.search_count(domain + [("tfhka_waiting_since", "!=", False)])
        return self.search(
            domain,
            order="tfhka_queued_at asc, id asc",
            limit=QUEUE_BATCH_SIZE + waiting,
        )

    def _tfhka_process_digitalization(self):
        """Digitalize this single document. Returns True/False (success/failure).

        Retries once, waiting RATE_LIMIT_RETRY_WAIT seconds, specifically
        when the failure is TFHKA's rate-limit business error. Any other
        failure (or the retry's own failure) is not retried further here --
        the queue halts there and the document is left in 'error' for a
        human to review and retry manually.

        'queued' is the only valid entry state -- this is only ever called
        by the cron step, on a document it just fetched with that state, so
        this is a defensive guard, not the normal path: it protects against
        any other caller (present or future) triggering a real TFHKA call
        outside the queue on a document that isn't actually pending (e.g.
        one already 'success' or 'processing'), which would either
        re-submit an already-successful document as a duplicate, or race
        an attempt already in flight.
        """
        self.ensure_one()
        if self.tfhka_digitalization_state != "queued":
            _logger.warning(
                "TFHKA: refusing to digitalize %s #%s -- state is %r, not "
                "'queued'.",
                self._name, self.id, self.tfhka_digitalization_state,
            )
            return self.tfhka_digitalization_state == "success"
        self.write({"tfhka_digitalization_state": "processing"})
        # Committed right away -- durable proof that this specific attempt
        # started, so a kill during the TFHKA call below leaves the document
        # visibly 'processing' instead of silently rolling back to 'queued'.
        # See _tfhka_recover_stuck_processing().
        self._tfhka_commit()
        try:
            try:
                self.generate_document_digital()
            except UserError as error:
                if _is_rate_limit_message(str(error)):
                    _logger.warning(
                        "TFHKA rate limit digitalizing %s #%s, retrying once in %ss",
                        self._name, self.id, RATE_LIMIT_RETRY_WAIT,
                    )
                    time.sleep(RATE_LIMIT_RETRY_WAIT)
                    self.generate_document_digital()
                else:
                    raise
            self.write({
                "tfhka_digitalization_state": "success",
                "tfhka_digitalization_error": False,
                "is_digitalized": True,
                "tfhka_connection_retry_count": 0,
                "tfhka_sent_number": False,
            })
            return True
        except Exception as error:
            # A connection error (couldn't even reach TFHKA's server -- not a
            # response of any kind) is transient by definition: requeue it so
            # the cron picks it up again on its own next run, instead of
            # halting the whole model's queue for a human to retry manually
            # (see HD-15695). Only after MAX_CONNECTION_RETRIES consecutive
            # failures does it fall through to the grave 'error' path below,
            # same as everything else.
            if isinstance(error, TfhkaConnectionError):
                retry_count = self.tfhka_connection_retry_count + 1
                if retry_count < MAX_CONNECTION_RETRIES:
                    self.write({
                        "tfhka_digitalization_state": "queued",
                        "tfhka_digitalization_error": str(error),
                        "tfhka_connection_retry_count": retry_count,
                    })
                    self.message_post(
                        body=status_message(
                            _(
                                "TFHKA connection failed, retrying automatically "
                                "(attempt %(count)s/%(max)s)."
                            ) % {
                                "count": retry_count,
                                "max": MAX_CONNECTION_RETRIES,
                            },
                            "error",
                        ),
                    )
                    return False

            # getattr is safe for any exception that can land here (network
            # errors, ValidationError from an empty token, plain UserError
            # for HTTP 401/non-200, TfhkaBusinessError for a TFHKA business
            # code) -- anything without a .tfhka_code (or with a code other
            # than 203/205) falls back to the grave 'error' state, unless it's
            # a TfhkaDataError: a local (our side) pre-flight check caught a
            # missing/invalid document field before ever calling TFHKA -- the
            # same kind of problem TFHKA itself would report as 203/205 had
            # it been sent, so it's classified the same way.
            tfhka_code = getattr(error, "tfhka_code", None)
            is_data_error = tfhka_code in DATA_ERROR_TFHKA_CODES or isinstance(error, TfhkaDataError)
            new_state = "data_error" if is_data_error else "error"
            write_vals = {
                "tfhka_digitalization_state": new_state,
                "tfhka_digitalization_error": str(error),
            }
            if isinstance(error, TfhkaConnectionError):
                # Exhausted MAX_CONNECTION_RETRIES: reset the counter so a
                # future manual retry starts counting from zero again.
                write_vals["tfhka_connection_retry_count"] = 0
                message = _(
                    "TFHKA digitalization failed after %(max)s connection "
                    "attempts: %(error)s"
                ) % {"max": MAX_CONNECTION_RETRIES, "error": error}
            else:
                message = _("TFHKA digitalization failed: %s") % error
            self.write(write_vals)
            self.message_post(body=status_message(message, "error"))
            return False

<<<<<<< HEAD
    def _tfhka_queue_blocker_domain(self):
        """Documentos que detienen la cola de su ámbito: en 'error' o
        'data_error' y no cancelados.

        El orden estricto por ámbito es intencional (TFHKA exige numeración
        consecutiva, y un documento que se adelanta deja al anterior con un
        número de control mayor y una fecha «anterior a la última
        digitalizada»). Pero un documento cancelado ya no se va a enviar:
        si quedó en error al cancelarse (``button_cancel`` lo permite en ese
        estado), detenía el diario para siempre sin que nada lo dijera
        (tarea 90602, HT-11). Lo mismo aplica a retenciones y guías.
        """
        domain = [("tfhka_digitalization_state", "in", ("error", "data_error"))]
        if "state" in self._fields:
            domain.append(("state", "!=", "cancel"))
        return domain

    def _tfhka_notify_queue_blocked(self, blocker, domain_extra):
        """Dice a cada documento en cola del ámbito qué documento lo detiene
        (tareas 90462 y 90602).

        Antes la cola se detenía sin mensaje ni registro en el log de la API,
        y el documento que esperaba parecía colgado. El aviso queda en
        ``tfhka_digitalization_error`` (visible en el formulario también en
        cola) y en el chatter, una sola vez por documento que bloquea: el cron
        corre cada minuto y no debe repetirlo.
        """
        state_label = dict(
            self._fields["tfhka_digitalization_state"]._description_selection(self.env)
        ).get(blocker.tfhka_digitalization_state, blocker.tfhka_digitalization_state)
        message = _(
            "Waiting for %(blocker)s, which is in %(state)s: documents are sent "
            "to TFHKA in order. Fix it and retry its digitalization, and this "
            "one will follow."
        ) % {"blocker": blocker.display_name, "state": state_label}
        waiting = self.search(
            [("tfhka_digitalization_state", "=", "queued")] + domain_extra
        ).filtered(lambda record: record.tfhka_digitalization_error != message)
        if not waiting:
            return
        _logger.info(
            "TFHKA: %s #%s (%s) halts the queue of %s waiting document(s).",
            blocker._name, blocker.id, blocker.tfhka_digitalization_state, len(waiting),
        )
        for record in waiting:
            record.tfhka_digitalization_error = message
            record.message_post(body=message)
=======
    def _tfhka_blocking_domain(self):
        """Documents that hold their queue scope. A cancelled one never does:
        it is not going to be sent, so nothing can resolve it."""
        return [
            ("tfhka_digitalization_state", "in", ("error", "data_error")),
            ("state", "!=", "cancel"),
        ]

    def _tfhka_queued_domain(self):
        """Documents waiting their turn. A draft or cancelled one is never
        sent, however it got here (see ``_tfhka_leave_queue``)."""
        return [
            ("tfhka_digitalization_state", "=", "queued"),
            ("state", "not in", ("draft", "cancel")),
        ]
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)

    def _tfhka_queue_scope_domains(self, states):
        """Partitions this model's queue into independent scopes (see
        ``_tfhka_queue_scope_field``).

        Returns a list of ``(scope_key, domain_leg)`` pairs, one per distinct
        value of ``_tfhka_queue_scope_field`` that currently has at least one
        document in ``states`` -- so an idle journal with nothing queued
        doesn't get its own pointless empty pass. ``domain_leg`` is the extra
        domain to AND onto any search/search_count to stay within that scope;
        ``scope_key`` is a hashable value identifying it (a journal id, or
        ``False``).

        When the model defines no scope field, returns a single
        ``[(False, [])]`` -- one scope covering the whole model, with an
        empty (no-op) domain leg, i.e. today's behavior unchanged byte for
        byte for account.retention/stock.picking.
        """
        field = self._tfhka_queue_scope_field
        if not field:
            return [(False, [])]
        groups = self._read_group(
            [("tfhka_digitalization_state", "in", states)],
            groupby=[field],
        )
        return [
            (value.id if value else False, [(field, "=", value.id if value else False)])
            for (value,) in groups
        ] or [(False, [])]

    def _tfhka_recover_stuck_processing(self, domain_extra=None):
        """Called at the start of a cron tick, once per queue scope (see
        _tfhka_cron_process_queue) -- ``domain_extra`` restricts it to that
        scope; ``None``/empty means the whole model (today's behavior for
        models with no scope field). A healthy attempt is never observed
        here: one cron tick always resolves 'processing' to 'success'/'error'
        before it ends, so the only way a fresh tick can find one is a
        previous run that got interrupted mid-flight (Odoo killed, e.g.
        hitting limit_time_cron while waiting on TFHKA).

        A record can only be found here if a *previous* run was interrupted:
        this cron job never overlaps with itself (ir.cron's row lock), and
        within one run records are processed one at a time -- so there is
        never a moment where another execution is legitimately still working
        on a record already in 'processing' when a fresh run starts.

        For each one, checks tfhka.api.log (written on an isolated cursor,
        so it survived the crash even though this record's own write didn't)
        for a successful '/Emision' call logged after this specific attempt
        started. Found -> TFHKA actually processed it; replay the success
        bookkeeping from the logged response instead of resubmitting (which
        would risk a duplicate). Not found -> falls to
        _tfhka_reconcile_stuck_processing's own time-based decision (error
        once STUCK_PROCESSING_GRACE_PERIOD has passed, otherwise left as-is).

        Processed oldest-first (``date_state asc``) so that,
        if more than one document of this model is stuck, an old one that's
        past the grace period gets resolved before a fresh one halts the
        loop -- order matters here, not just cosmetics.

        Returns True if it's safe to keep processing this scope's queue this
        run (every stuck record was resolved, or there were none), False if
        at least one record is still within its grace period and was left
        untouched -- the caller must halt this scope's queue for this run
        without even checking the error/data_error guard, so as not to
        advance past a document that may still be legitimately in flight.
        """
        stuck = self.search(
            [("tfhka_digitalization_state", "=", "processing")] + (domain_extra or []),
            order="date_state asc",
        )
        for record in stuck:
            resolved = record._tfhka_reconcile_stuck_processing()
            self._tfhka_commit()
            if not resolved:
                return False
        return True

    def _tfhka_reconcile_stuck_processing(self):
        """Returns True if this record was resolved (success or error),
        False if it's still within STUCK_PROCESSING_GRACE_PERIOD and was
        left untouched in 'processing'."""
        self.ensure_one()
        log_entry = self.env["tfhka.api.log"].sudo().search(
            [
                ("res_model", "=", self._name),
                ("res_id", "=", self.id),
                ("endpoint", "=", TFHKA_ENDPOINTS["emision"]),
                ("success", "=", True),
                ("create_date", ">=", self.date_state - CLOCK_SKEW_MARGIN),
            ],
            order="create_date desc",
            limit=1,
        )
        if log_entry:
            self._tfhka_reconcile_success_from_log(log_entry)
            self.write({
                "tfhka_digitalization_state": "success",
                "tfhka_digitalization_error": False,
                "is_digitalized": True,
                "tfhka_sent_number": False,
            })
            self.message_post(
                body=status_message(
                    _(
                        "TFHKA digitalization was interrupted before Odoo could record the "
                        "result, but the API log shows it actually succeeded (see The Factory "
                        "HKA API Log #%s). Recovered automatically -- the document was not "
                        "resubmitted."
                    ) % log_entry.id,
                    "success",
                ),
            )
            return True

        elapsed = fields.Datetime.now() - self.date_state
        if elapsed > STUCK_PROCESSING_GRACE_PERIOD:
            minutes = STUCK_PROCESSING_GRACE_PERIOD.seconds // 60
            self.write({
                "tfhka_digitalization_state": "error",
                "tfhka_digitalization_error": _(
                    "TFHKA digitalization was interrupted and no successful response "
                    "was found in the API log after waiting %(minutes)s minute(s). "
                    "There is no confirmation TFHKA received this document. Retrying "
                    "checks with TFHKA before sending it again."
                ) % {"minutes": minutes},
            })
            self.message_post(
                body=status_message(
                    _(
                        "TFHKA digitalization was interrupted before Odoo could record the "
                        "result, and no matching successful call was found in the API log "
                        "after waiting %(minutes)s minute(s). Marked as error instead of "
                        "being requeued automatically. Retrying checks with TFHKA before "
                        "sending it again."
                    ) % {"minutes": minutes},
                    "error",
                ),
            )
            return True

        _logger.info(
            "TFHKA: %s #%s has been in 'processing' for %s, still within the %s grace "
            "period -- leaving untouched and halting this model's queue for this cron run.",
            self._name, self.id, elapsed, STUCK_PROCESSING_GRACE_PERIOD,
        )
        return False

    def _tfhka_reconcile_success_from_log(self, log_entry):
        """Replays the bookkeeping a normal successful digitalization would
        have done, using the response TFHKA already gave us (stored in
        ``log_entry``) instead of calling TFHKA again. Each concrete model
        (account.move, account.retention, stock.picking) must implement
        this, since each records success differently (different fields,
        and account.move additionally resyncs its own sequence)."""
        raise NotImplementedError(
            "%s must implement _tfhka_reconcile_success_from_log()" % self._name
        )

    def _tfhka_cron_process_queue(self):
        """Cron entry point -- operates on self (the concrete model the
        calling cron is bound to: account.move, account.retention or
        stock.picking).

        Runs once per queue scope (see ``_tfhka_queue_scope_field`` /
        ``_tfhka_queue_scope_domains``) -- for account.move that's once per
        journal; for models with no scope field it's a single pass over the
        whole model, exactly as before HD-15734.

        Queue lock: if a scope already has a document in 'error' or
        'data_error', nothing in that scope is processed -- that document
        must be resolved (retried successfully) before the rest of *that
        scope's* queue can advance. Same halt applies, even earlier, if a
        document is still within its stuck-processing grace period (see
        _tfhka_recover_stuck_processing) -- it may still be legitimately in
        flight, so nothing else in that scope is touched this run either.
        Other scopes (other journals) are untouched by any of this.
        """
        for _scope_key, domain_extra in self._tfhka_queue_scope_domains(
            ("queued", "processing", "error", "data_error")
        ):
            if not self._tfhka_recover_stuck_processing(domain_extra):
                continue
<<<<<<< HEAD
            blocker = self.search(
                self._tfhka_queue_blocker_domain() + domain_extra,
=======
            if self.search_count(self._tfhka_blocking_domain() + domain_extra):
                continue
            queued = self.search(
                self._tfhka_queued_domain() + domain_extra,
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)
                order="tfhka_queued_at asc, id asc",
                limit=1,
            )
            if blocker:
                self._tfhka_notify_queue_blocked(blocker, domain_extra)
                continue
            for record in self._tfhka_search_queued(domain_extra):
                if record._tfhka_hold_if_waiting():
                    self._tfhka_commit()
                    continue  # espera a otro documento; los de detrás siguen
                success = record._tfhka_process_digitalization()
                # Commit right after each document so its result is visible in
                # Odoo immediately, instead of only once the whole batch (up to
                # QUEUE_BATCH_SIZE documents) finishes processing.
                self._tfhka_commit()
                if not success:
                    break  # halt this scope's queue here; resumes once retried successfully

    def _tfhka_cron_process_queue_multi(self, model_names):
        """Entry point for the single unified cron: drains every model's
        queue, interleaved one document at a time (model A's 1st, model
        B's 1st, model C's 1st, model A's 2nd, ...) instead of draining
        one model's entire backlog before starting the next -- otherwise
        a large backlog in one model (e.g. account.move) would starve the
        others for this whole run, since they'd never get a turn until it
        finished. The rotation is actually over *(model, queue scope)* pairs,
        not bare models (see ``_tfhka_queue_scope_field``): account.move
        contributes one entry per journal that currently has work, each
        halting independently, instead of one entry for the whole model --
        an error in one journal no longer starves every other journal's
        turn (HD-15734). Models with no scope field (account.retention,
        stock.picking) still contribute exactly one entry, unchanged. A
        (model, scope) pair drops out of the rotation once its own queue is
        empty or halts on an error; the run ends once every pair has dropped
        out, or after QUEUE_BATCH_SIZE rounds.

        ``model_names`` may include models that don't exist in this registry
        or never inherited this mixin (e.g. stock.picking when the dispatch
        guide module isn't installed) -- those are silently skipped, so the
        same call works regardless of which optional modules are present.

        Each (model, scope) pair still halts independently on its own first
        error, exactly like ``_tfhka_cron_process_queue``, it just does so
        without blocking any other pair's turn in this same run. Same
        isolation applies to a scope whose stuck-processing recovery leaves
        a document untouched within its grace period (see
        ``_tfhka_recover_stuck_processing``) -- only that pair is added to
        ``halted``.
        """
        models = []
        for model_name in model_names:
            if model_name not in self.env.registry:
                continue
            model = self.env[model_name]
            if not hasattr(model, "_tfhka_process_digitalization"):
                continue
            models.append(model)

        halted = set()  # {(model_name, scope_key), ...}
        queues = {}  # {(model_name, scope_key): recordset}
        for model in models:
            for scope_key, domain_extra in model._tfhka_queue_scope_domains(
                ("queued", "processing", "error", "data_error")
            ):
                key = (model._name, scope_key)
                if not model._tfhka_recover_stuck_processing(domain_extra):
                    halted.add(key)
                    continue
<<<<<<< HEAD
                blocker = model.search(
                    model._tfhka_queue_blocker_domain() + domain_extra,
                    order="tfhka_queued_at asc, id asc",
                    limit=1,
                )
                if blocker:
                    model._tfhka_notify_queue_blocked(blocker, domain_extra)
                    halted.add(key)
                    continue
                queue = model._tfhka_search_queued(domain_extra)
=======
                if model.search_count(model._tfhka_blocking_domain() + domain_extra):
                    halted.add(key)
                    continue
                queue = model.search(
                    model._tfhka_queued_domain() + domain_extra,
                    order="tfhka_queued_at asc, id asc",
                    limit=QUEUE_BATCH_SIZE,
                )
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)
                if queue:
                    queues[key] = queue

        max_len = max((len(queue) for queue in queues.values()), default=0)
        for index in range(max_len):
            for key, queue in list(queues.items()):
                if key in halted or index >= len(queue):
                    continue
                record = queue[index]
                if record._tfhka_hold_if_waiting():
                    self._tfhka_commit()
                    continue  # espera a otro documento; los de detrás siguen
                success = record._tfhka_process_digitalization()
                self._tfhka_commit()
                if not success:
                    halted.add(key)  # halt only this (model, scope) pair; others keep going

    def _tfhka_digitalization_alert_data(self, model_names):
        """Records currently blocking their model's queue (see
        ``_tfhka_queue_blocker_domain``: 'error'/'data_error', not cancelled),
        across the given models, for the top-of-page alert
        banner (see ``views/tfhka_digitalization_alert.xml``).

        Internal-users only, and no ``sudo()``: the banner renders on every
        page (it's injected into ``web.layout``), including portal/public
        pages, so this must never run a real search for a non-internal
        visitor, and must only ever return records the current user could
        already open on their own -- respecting normal access rights and
        record rules, scoped to the companies actually allowed in this
        session (``self.env.companies``), not a client-supplied cookie.
        """
        return [
            {"name": record.display_name, "url": record._tfhka_alert_url()}
            for record in self._tfhka_search_for_alert(
                model_names, lambda model: model._tfhka_queue_blocker_domain()
            )
        ]

    def _tfhka_digitalization_waiting_data(self, model_names):
        """Documentos en cola que esperan a otro que no va a salir sin que
        alguien actúe, para el bloque «En espera» del mismo banner. Mismas
        reglas de acceso que ``_tfhka_digitalization_alert_data``."""
        alerts = []
        for record in self._tfhka_search_for_alert(model_names, lambda model: [
            ("tfhka_digitalization_state", "=", "queued"),
            ("tfhka_waiting_needs_action", "=", True),
        ]):
            blocker = record.tfhka_waiting_for and record.tfhka_waiting_for.exists()
            # El esperado puede estar borrado o fuera del alcance de este
            # usuario: no se muestra su nombre a quien no puede abrirlo.
            if not blocker or not blocker.has_access("read"):
                continue
            alerts.append({
                "name": record.display_name,
                "url": record._tfhka_alert_url(),
                "reason": record.tfhka_waiting_reason,
                "blocker_url": blocker._tfhka_alert_url(),
            })
        return alerts

    def _tfhka_alert_url(self):
        self.ensure_one()
        return "/mail/view?model=%s&res_id=%s" % (self._name, self.id)

    def _tfhka_search_for_alert(self, model_names, get_domain):
        """Registros de ``model_names`` que cumplen ``get_domain(modelo)`` y el
        usuario puede ver. Lista vacía, sin buscar nada, si no es interno."""
        if not self.env.user._is_internal():
            return []
        found = []
        for model_name in model_names:
            if model_name not in self.env.registry:
                continue
            model = self.env[model_name]
            if not hasattr(model, "_tfhka_process_digitalization"):
                continue
            try:
<<<<<<< HEAD
                found.extend(model.search(
                    get_domain(model) + [("company_id", "in", self.env.companies.ids)]
                ))
=======
                records = model.search(
                    model._tfhka_blocking_domain() + [("company_id", "in", self.env.companies.ids)]
                )
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)
            except AccessError:
                continue
        return found

    def action_tfhka_retry_digitalization(self):
        """Button shown when state is 'error' or 'data_error' (see the
        views). Only re-queues the document -- the cron (never this
        request) is what actually digitalizes it, so a double-click before
        the view refreshes the button's visibility, or two sessions
        retrying the same document, can never race the cron into moving
        the same document to 'processing' twice. Silently ignores any
        record not currently in 'error'/'data_error', and any draft or
        cancelled one: sending it would issue a fiscal document that is not
        confirmed in Odoo.

        Deliberately does not go through _tfhka_enqueue_digitalization():
        that resets tfhka_queued_at to now, which would send the document
        to the back of the FIFO queue -- behind every document queued
        while it sat in 'error'/'data_error'. A retry must resume the
        queue at the same position it halted it, so tfhka_queued_at is
        left untouched (e.g. document #5 of 10 fails and gets retried: it
        must be processed next, not after #6-#10)."""
        eligible = self.filtered(
            lambda record: record.tfhka_digitalization_state in ("error", "data_error")
            and record.state not in ("draft", "cancel")
        )
        eligible.write({
            "tfhka_digitalization_state": "queued",
            "tfhka_digitalization_error": False,
            "tfhka_connection_retry_count": 0,
        })

    def _tfhka_check_no_unconfirmed_emission(self):
        """A document being sent, or whose delivery is unconfirmed, may already
        exist in TFHKA with its current amounts: it cannot be edited nor
        cancelled."""
        sending = self.filtered(lambda r: r.tfhka_digitalization_state == "processing")
        if sending:
            raise UserError(
                _("%(names)s is being sent to TFHKA. Wait for the digitalization to finish.")
                % {"names": ", ".join(sending.mapped("display_name"))}
            )
        pending = self.filtered(lambda r: r.tfhka_sent_number and not r.is_digitalized)
        if pending:
            raise UserError(
                _(
                    "%(names)s was sent to TFHKA and there is no confirmation yet. Retry "
                    "the digitalization, or resolve it with 'Issued by TFHKA' or 'Not "
                    "issued by TFHKA' first."
                )
                % {"names": ", ".join(pending.mapped("display_name"))}
            )

    def _tfhka_leave_queue(self):
        """Call before cancelling: the document stops waiting for TFHKA, or
        raises if it may already be there."""
        self._tfhka_check_no_unconfirmed_emission()
        self.filtered(lambda r: r.tfhka_digitalization_state == "queued").write({
            "tfhka_digitalization_state": "none",
            "tfhka_digitalization_error": False,
            "tfhka_connection_retry_count": 0,
        })

    def _tfhka_backfill_sent_number(self):
        """Upgrade: documents whose last emission got no definitive answer
        before this module tracked it, so they are checked before resending."""
        records = self.search([
            ("tfhka_digitalization_state", "in", ("queued", "processing", "error", "data_error")),
            ("tfhka_sent_number", "=", False),
            ("is_digitalized", "=", False),
        ])
        for record in records:
            log = self.env["tfhka.api.log"].sudo().search(
                [
                    ("res_model", "=", record._name),
                    ("res_id", "=", record.id),
                    ("endpoint", "=", TFHKA_ENDPOINTS["emision"]),
                ],
                order="id desc",
                limit=1,
            )
            if not log or not log.request_payload:
                continue
            try:
                response = json.loads(log.response_payload or "{}")
            except ValueError:
                response = {}
            if isinstance(response, dict) and str(response.get("codigo")) in TFHKA_REJECTED_CODES:
                continue
            number = (
                json.loads(log.request_payload)
                .get("documentoElectronico", {})
                .get("encabezado", {})
                .get("identificacionDocumento", {})
                .get("numeroDocumento")
            )
            if number:
                record.tfhka_sent_number = number

    def _tfhka_check_can_resolve_unconfirmed(self):
        self.ensure_one()
        if not self.env.user.has_group("account.group_account_manager"):
            raise AccessError(_("Only an accounting administrator can resolve an unconfirmed document."))
        # 'data_error' too: a resend can fail on the document's own data while
        # the earlier delivery is still unconfirmed.
        if self.tfhka_digitalization_state not in ("error", "data_error") or not self.tfhka_sent_number:
            raise UserError(_("This document has no unconfirmed delivery to resolve."))

    def action_tfhka_confirm_not_issued(self):
        """The user checked TFHKA and the document is not there: stop taking
        the earlier unanswered attempts into account.

        The document is released, not queued: the user then retries, corrects
        or cancels it. Queued, it would be locked again, and one that TFHKA
        always rejects would have no way out.

        TFHKA is asked first: if it reports the number under this document's
        own transaccionId, or does not answer the question, nothing changes."""
        self._tfhka_check_can_resolve_unconfirmed()
        number = self.tfhka_sent_number
        document_type, series = self._tfhka_document_identity()
        try:
            issued = self.env["tfhka.api.client"].get_document_state(
                self.company_id, document_type, number, series, origin=self
            )
        except TfhkaBusinessError as error:
            raise UserError(
                _(
                    "The Factory HKA did not say whether it issued number %(number)s, so nothing "
                    "changed. Wait a minute and try again.\n%(error)s"
                )
                % {"number": number, "error": error}
            ) from error
        control_number = issued.get("numeroControl")
        if self.tfhka_transaction_id and issued.get("transaccionId") == self.tfhka_transaction_id:
            raise UserError(
                _(
                    "The Factory HKA did issue number %(number)s for this document, with control "
                    "number %(control)s. Use 'Issued by TFHKA' to register it."
                )
                % {"number": number, "control": control_number or "-"}
            )
        message = _(
            "%(user)s confirmed that TFHKA did not issue number %(number)s for this document. "
            "Retry the digitalization, correcting its data first if needed."
        ) % {"user": self.env.user.name, "number": number}
        if control_number:
            message += " " + _(
                "TFHKA has that number with control number %(control)s: before retrying, make "
                "sure it belongs to another document."
            ) % {"control": control_number}
        self.write({
            "tfhka_sent_number": False,
            "tfhka_digitalization_error": message,
            "tfhka_connection_retry_count": 0,
        })
        self.message_post(body=message)

    def _tfhka_check_can_register_issued(self):
        self._tfhka_check_can_resolve_unconfirmed()
        if self.state == "draft":
            raise UserError(_("Confirm the document before registering it as issued by TFHKA."))

    def _tfhka_document_identity(self):
        """``(document type, series)`` this document has in TFHKA. Implemented
        by every queued model."""
        raise NotImplementedError(
            "%s must implement _tfhka_document_identity()" % self._name
        )

    def action_tfhka_open_issued_wizard(self):
        self._tfhka_check_can_register_issued()
        return {
            "type": "ir.actions.act_window",
            "name": _("Issued by TFHKA"),
            "res_model": "tfhka.issued.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_res_model": self._name,
                "default_res_id": self.id,
                "default_document_number": self.tfhka_sent_number,
            },
        }

    def _tfhka_register_issued(self, control_number, document_number):
        """Records a document that TFHKA issued but Odoo never got the answer
        for, without sending it again. Implemented by every queued model."""
        raise NotImplementedError(
            "%s must implement _tfhka_register_issued()" % self._name
        )

    def action_tfhka_generate_digital(self):
        """Manual 'Generate Digital ...' button: enqueue only. The actual
        TFHKA call always happens through the queue/cron -- never inline in
        this request -- so this can't bypass the queue's safety guarantees
        (rate-limit pacing, halt-on-error) even if it's ever invoked on more
        than one record at once (e.g. a "digitalization with payment"
        invoice, for which this button is the only enqueue trigger)."""
        self._tfhka_enqueue_digitalization()
