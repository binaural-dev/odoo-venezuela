import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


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
    pos_cross_real_statement_line_ids = fields.One2many(
        "account.bank.statement.line",
        "pos_cross_real_move_id",
        string="PoS Cross Statement Lines",
        readonly=True,
    )

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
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
        método. Se reconocen por el diario (``cross_account_journal`` de un
        método) y por la referencia, que empieza por la sesión
        (``pos.session._cross_move_ref``):

        - ``sales``: la segunda parte es un pedido de la sesión o "Ventas".
        - ``cash_15219``: de esas, las de un método de efectivo de la sesión que
          dejan en el debe la transitoria de su diario, el signo de la 15219.
        - ``other``: el resto (entradas, salidas, diferencias), para revisarlas.

        Solo los detecta: no publica ni cancela nada.
        """
        journals = (
            self.env["pos.payment.method"]
            .sudo()
            .with_context(active_test=False)
            .search([("cross_account_journal", "!=", False)])
            .cross_account_journal
        )
        moves = self.sudo().search(
            [
                ("journal_id", "in", journals.ids),
                ("state", "=", "draft"),
                ("pos_cross_session_id", "=", False),
                ("ref", "like", " · "),
            ],
            order="company_id, date, id",
        )
        sessions = self.env["pos.session"].sudo().search(
            [("name", "in", list({move.ref.split(" · ")[0] for move in moves}))]
        )
        session_by_name = {session.name: session for session in sessions}
        result = {}
        for move in moves:
            parts = move.ref.split(" · ")
            session = session_by_name.get(parts[0])
            if not session or session.company_id != move.company_id:
                continue
            found = result.setdefault(
                move.company_id,
                {"sales": self.browse(), "cash_15219": self.browse(), "other": self.browse()},
            )
            lang = move.company_id.partner_id.lang or "en_US"
            sales_labels = {"Sales", self.with_context(lang=lang).env._("Sales")}
            if parts[1] not in sales_labels and parts[1] not in session.order_ids.mapped("name"):
                found["other"] |= move
                continue
            found["sales"] |= move
            cash_suspense = session.config_id.payment_method_ids.filtered(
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
    def _l10n_ve_pos_log_legacy_draft_crosses(self):
        """Deja en el log, por compañía, los cruces de
        ``_l10n_ve_pos_legacy_draft_crosses`` y si la compañía publica ya sus
        cruces nuevos (``pos_post_cross_moves``). Lo llama la migración
        19.0.1.33.0."""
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
        """
        pos_session_opened = self.env["pos.session"].search(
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
        válido, el core no deja borrarla y el cruce sigue publicado.

        sudo: quien pasa el cruce a borrador es contabilidad, pero la línea la
        pudo crear un cajero en el cierre (``_create_cross_move_for``).
        """
        statement_lines.sudo().exists().unlink()

class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    pos_order_line_ids = fields.Many2many("pos.order.line")
