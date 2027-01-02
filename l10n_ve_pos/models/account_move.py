import logging
import re

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools.sql import table_exists

_logger = logging.getLogger(__name__)

# Con lo que empezaba la ``ref`` de un cruce de ventas antes de la tarea 86801.
# Nunca tuvo traducción, y su cadena ya no está en el código.
LEGACY_SALES_CROSS_LABEL = "PoS Payment Method Adjustment"


class AccountMove(models.Model):
    _inherit = "account.move"

    pos_cross_session_id = fields.Many2one(
        "pos.session",
        string="PoS Cross Session",
        readonly=True,
        copy=False,
        index="btree_not_null",
        help="PoS session whose cross move this is.",
    )
    pos_cross_payment_method_id = fields.Many2one(
        "pos.payment.method",
        string="PoS Cross Payment Method",
        readonly=True,
        copy=False,
        help="Payment method whose money this PoS cross move takes to the real journal.",
    )
    pos_cross_currency_id = fields.Many2one(
        "res.currency",
        string="PoS Cross Currency",
        readonly=True,
        copy=False,
        help="Currency of the payments this PoS cross move takes to the real journal.",
    )
    pos_cross_real_statement_line_ids = fields.One2many(
        "account.bank.statement.line",
        "pos_cross_real_move_id",
        string="PoS Cross Statement Lines",
        readonly=True,
    )

    def _post(self, soft=True):
        """Keep in ``l10n_ve_pos_payments_data`` the closing entry of a session
        that core has just posted, for ``pos.payment.method._create_payment_line``
        to stamp its alternate amounts before core reconciles it. A PoS cross
        move gets its statement line in the real journal (``_post_pos_cross``)."""
        posted = super()._post(soft)
        data = self.env.context.get("l10n_ve_pos_payments_data")
        if data is not None and data.get("session_closing") and not data.get("move"):
            data["move"] = posted.filtered(
                lambda move: move.move_type in ("out_invoice", "out_refund")
            )[:1]
        posted.filtered(
            lambda move: move.pos_cross_payment_method_id and move.pos_cross_session_id
        )._post_pos_cross()
        return posted

    def _post_pos_cross(self):
        """Lo que sigue a publicar un cruce del PdV, al crearlo (con
        ``pos_post_cross_moves``) o cuando contabilidad publica el borrador: su
        línea de extracto en el diario real, conciliada contra él
        (``pos.session._create_cross_real_statement_lines``). Un módulo que
        concilia otras líneas contra el cruce lo extiende."""
        for move in self:
            move.pos_cross_session_id.sudo()._create_cross_real_statement_lines(
                move.pos_cross_payment_method_id, move
            )

    @api.model
    def _l10n_ve_pos_legacy_draft_crosses(self):
        """Cruces del PdV que quedaron en borrador antes de la tarea 86801, por
        compañía: ``{company: {"sales": moves, "cash_15219": moves, "other": moves}}``.

        Antes de la tarea todos los cruces nacían en borrador, sin
        ``pos_cross_session_id`` ni ``pos_cross_payment_method_id``: publicados
        ahora no crean su línea en el diario real (``_post``). Los de venta en
        efectivo traen además el signo de la 15219 (``pos.session
        ._get_sales_cross_sign``): publicados, cargan dos veces la transitoria del
        método. Se reconocen por el diario
        (``_l10n_ve_pos_cross_account_journals``) y por la referencia
        (``_l10n_ve_pos_legacy_cross_origins``):

        - ``sales``: los de ventas.
        - ``cash_15219``: de esas, las de un método de efectivo de la sesión que
          dejan en el debe la transitoria de su diario, el signo de la 15219.
          Cuentan también los métodos de efectivo archivados: la migración a 20.0
          los une en uno por caja y los quita de ella.
        - ``other``: el resto (entradas, salidas, diferencias), para revisarlas.

        Solo los detecta: no publica ni cancela nada.
        """
        journals = self._l10n_ve_pos_cross_account_journals()
        archived_cash_methods = self.env["pos.payment.method"].sudo().search(
            [("active", "=", False), ("journal_id.type", "=", "cash")]
        )
        moves = self.sudo().search(
            [
                ("journal_id", "in", journals.ids),
                ("state", "=", "draft"),
                ("pos_cross_session_id", "=", False),
                ("ref", "!=", False),
            ],
            order="company_id, date, id",
        )
        result = {}
        for move, (is_sale, session) in moves._l10n_ve_pos_legacy_cross_origins().items():
            found = result.setdefault(
                move.company_id,
                {"sales": self.browse(), "cash_15219": self.browse(), "other": self.browse()},
            )
            if not is_sale:
                found["other"] |= move
                continue
            found["sales"] |= move
            cash_methods = session.config_id.payment_method_ids | archived_cash_methods.filtered(
                lambda method: method.company_id == move.company_id
            )
            cash_suspense = cash_methods.filtered(
                lambda method: method.journal_id.type == "cash"
            ).journal_id.suspense_account_id
            for account in cash_suspense:
                balance = sum(
                    move.line_ids.filtered(lambda l: l.account_id == account).mapped("balance")
                )
                if move.company_id.currency_id.compare_amounts(balance, 0) > 0:
                    found["cash_15219"] |= move
                    break
        return result

    @api.model
    def _l10n_ve_pos_cross_account_journals(self):
        """Diarios de los cruces del PdV: el ``cross_account_journal`` de cada
        método y moneda (``pos.payment.method.currency``).

        Al subir desde 19.0, la migración 19.0.1.38.0 corre antes de que la
        20.0.1.0.0 cree esos registros: los diarios están todavía en su plan
        (``l10n_ve_pos_method_merge``), que se borra al terminar."""
        journals = (
            self.env["pos.payment.method.currency"]
            .sudo()
            .search([("cross_account_journal", "!=", False)])
            .cross_account_journal
        )
        if table_exists(self.env.cr, "l10n_ve_pos_method_merge"):
            self.env.cr.execute(
                "SELECT DISTINCT cross_account_journal FROM l10n_ve_pos_method_merge "
                "WHERE cross_account_journal IS NOT NULL"
            )
            journals |= journals.browse([row[0] for row in self.env.cr.fetchall()])
        return journals

    def _l10n_ve_pos_legacy_cross_origins(self):
        """``{move: (es de ventas, sesión)}`` de los asientos cuya ``ref`` es la de
        un cruce del PdV; los demás no están. La sesión puede faltar en una venta
        si ya no se encuentra su pedido.

        Referencias que creaba 19.0 antes de la tarea 86801:

        - venta de un pago: ``PoS Payment Method Adjustment - <pedido> - <pago>``,
          con ``#<id>`` si el pago no tiene nombre;
        - ventas combinadas: ``PoS Payment Method Adjustment - <sesión>``;
        - entrada o salida (``binaural_pos_close``): ``<etiqueta> - #<id de la
          línea de extracto>``;
        - diferencia (``binaural_pos_close``): ``<etiqueta> - <sesión>``.

        Y las de la tarea antes de guardar la sesión en el cruce, que empiezan por
        ella: ``<sesión> · <pedido o Ventas> · ...``.

        Los nombres de caja, pedido y pago pueden llevar `` - ``: se prueban todos
        los cortes de la referencia en vez de contar sus partes."""

        def names_of(ref):
            parts = ref.split(" - ")
            # De la más larga a la más corta, para que gane el nombre completo.
            sessions = [" - ".join(parts[start:]) for start in range(1, len(parts))]
            orders = [
                " - ".join(parts[1:end]) for end in range(len(parts) - 1, 1, -1)
            ]
            return sessions, orders

        refs = {move: move.ref for move in self if move.ref}
        ids = {}
        session_names, order_names = set(), set()
        for move, ref in refs.items():
            sessions, orders = names_of(ref)
            session_names.update(sessions, [ref.split(" · ")[0]])
            order_names.update(orders)
            if match := re.search(r" - #(\d{1,9})$", ref):
                ids[move] = int(match[1])

        def by_company_and_name(model, names):
            records = self.env[model].sudo().search([("name", "in", list(names))])
            return {(record.company_id, record.name): record for record in records}

        sessions_by_name = by_company_and_name("pos.session", session_names)
        orders_by_name = by_company_and_name("pos.order", order_names)
        payments = self.env["pos.payment"].sudo().browse(set(ids.values())).exists()
        lines = self.env["account.bank.statement.line"].sudo().browse(set(ids.values())).exists()
        payments_by_id = {payment.id: payment for payment in payments}
        lines_by_id = {line.id: line for line in lines}

        origins = {}
        no_session = self.env["pos.session"]
        for move, ref in refs.items():
            company = move.company_id
            parts = ref.split(" · ")
            session = sessions_by_name.get((company, parts[0])) if len(parts) > 1 else None
            if session:
                lang = company.partner_id.lang or "en_US"
                sales = {"Sales", self.with_context(lang=lang).env._("Sales")}
                origins[move] = (
                    parts[1] in sales or parts[1] in session.order_ids.mapped("name"),
                    session,
                )
                continue

            has_label = ref.startswith(f"{LEGACY_SALES_CROSS_LABEL} - ")
            sessions, orders = names_of(ref)
            payment = payments_by_id.get(ids.get(move))
            if payment and ref.endswith(f" - {payment.pos_order_id.name} - #{payment.id}"):
                if payment.company_id == company:
                    origins[move] = (True, payment.session_id)
                continue
            session = next(filter(None, (sessions_by_name.get((company, n)) for n in sessions)), None)
            if session:
                origins[move] = (has_label, session)
                continue
            if has_label:
                order = next(filter(None, (orders_by_name.get((company, n)) for n in orders)), None)
                origins[move] = (True, order.session_id if order else no_session)
                continue
            line = lines_by_id.get(ids.get(move))
            if line and line.pos_session_id and line.company_id == company:
                origins[move] = (False, line.pos_session_id)
        return origins

    @api.model
    def _l10n_ve_pos_log_legacy_draft_crosses(self):
        """Deja en el log, por compañía, los cruces de
        ``_l10n_ve_pos_legacy_draft_crosses`` y si la compañía publica ya sus
        cruces nuevos (``pos_post_cross_moves``). Lo llaman las migraciones
        19.0.1.38.0 y 20.0.1.0.14."""
        found = self._l10n_ve_pos_legacy_draft_crosses()
        for company, moves in found.items():
            _logger.warning(
                "Compañía %s (id %s, publica los cruces nuevos: %s): %s cruces del PdV en "
                "borrador de antes de la tarea 86801. Ventas (cancelarlas): %s. De esas, "
                "en efectivo con el signo de la 15219: %s. Otros (entradas, salidas y "
                "diferencias, revisarlos): %s.",
                company.name,
                company.id,
                company.pos_post_cross_moves,
                len(moves["sales"]) + len(moves["other"]),
                self._l10n_ve_pos_describe_moves(moves["sales"]),
                self._l10n_ve_pos_describe_moves(moves["cash_15219"]),
                self._l10n_ve_pos_describe_moves(moves["other"]),
            )
        if not found:
            _logger.info("No hay cruces del PdV en borrador de antes de la tarea 86801.")
        return found

    @api.model
    def _l10n_ve_pos_describe_moves(self, moves):
        """``N [id ref; ...]`` de los asientos ``moves``."""
        if not moves:
            return "0"
        return "%s [%s]" % (
            len(moves),
            "; ".join(f"{move.id} {move.ref}" for move in moves),
        )

    def button_draft(self):
        """
        Validate if the journal entry is linked to a POS session that is still opened

        The sessions are read with ``sudo()``: billing users without the Point of
        Sale also reset invoices to draft, and the check must hold for them too.
        """
        pos_session_opened = self.env["pos.session"].sudo().search(
            [("state", "=", "opened"), ("company_id", "=", self.env.company.id)]
        )
        for pos_session in pos_session_opened:
            all_related_moves = pos_session._get_related_account_moves()
            if (
                self.id in all_related_moves.mapped(lambda x: x.id)
                and not self.env.company.pos_move_to_draft
            ):
                raise UserError(
                    _("You cannot modify a journal entry linked to a POS session that is still opened")
                )
        statement_lines = self.sudo().pos_cross_real_statement_line_ids
        res = super().button_draft()
        self._unlink_pos_cross_real_statement_lines(statement_lines)
        return res

    def _unlink_pos_cross_real_statement_lines(self, statement_lines):
        """Borra las líneas de extracto que el cruce creó en el diario real al
        publicarse (``_post_pos_cross``), cuando vuelve a borrador o se cancela
        (``button_cancel`` pasa por ``button_draft``).

        Esas líneas son la consecuencia de publicar el cruce: el dinero llega al
        diario real porque el cruce está publicado. Si el cruce deja de estarlo,
        se quitan, y al publicarlo de nuevo se crean con los montos que tenga
        entonces. Si quedaran, el diario real mostraría dinero que no se movió
        o un monto viejo. Borrar la línea deshace su conciliación con el cruce.
        Con el registro de auditoría restrictivo de la compañía, el core cancela
        su asiento en vez de borrarlo. Si contabilidad ya la metió en un extracto
        publicado y válido, el core no deja borrarla y el cruce sigue publicado.

        sudo: quien pasa el cruce a borrador es contabilidad, pero la línea la
        pudo crear un cajero en el cierre (``_create_cross_move_for``).
        """
        statement_lines.sudo().exists().unlink()


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    pos_order_line_ids = fields.Many2many("pos.order.line", copy=False)
