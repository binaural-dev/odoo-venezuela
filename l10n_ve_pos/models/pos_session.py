from datetime import datetime

from odoo import models, fields, api, _, Command
from odoo.tools import SQL, float_is_zero, float_compare, format_date, formatLang, plaintext2html
from odoo.exceptions import AccessError, UserError, ValidationError
import logging

_logger = logging.getLogger(__name__)

# Contexto del cruce de una venta en efectivo que quedó en la cuenta de su propio
# diario (``PosSession._cross_sale_stays_in_journal``): su transitoria es esa
# cuenta, no la ``suspense_account_id`` del diario.
CROSS_SALE_FROM_JOURNAL_ACCOUNT = "l10n_ve_pos_cross_sale_from_journal_account"


class PosSession(models.Model):
    _inherit = "pos.session"

    foreign_currency_id = fields.Many2one(
        "res.currency",
        related="config_id.foreign_currency_id",
        string="Foreign Currency",
    )

    @api.model
    def _load_pos_data_models(self, config):
        return super()._load_pos_data_models(config) + ["pos.payment.method.currency"]

    # Día de la tasa de la sesión: el de su apertura, fijo hasta el cierre.
    # ``pos.config._compute_rate`` busca la tasa de ese día mientras la sesión
    # está activa: después de medianoche, o en una recarga del PdV, la caja no
    # pasa a la tasa de otro día. Una corrección de la tasa de ESE día sí entra
    # al recargar los datos.
    foreign_rate_date = fields.Date(
        string="Rate Date",
        readonly=True,
        copy=False,
        help="Day of the rate the session works with: the day it was opened. "
        "Every order of the session uses the rate of that day, even after midnight.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        # Ticket 16394: dos cajeros abriendo la misma caja a la vez creaban 2
        # sesiones (open_ui, el asistente de pos_self_order o cualquier otro
        # camino que cree la sesion). Odoo corre en REPEATABLE READ: este UPDATE
        # real (no-op) de la fila de la caja hace que la segunda transaccion
        # falle por serializacion cuando la primera confirma; la capa RPC la
        # reintenta y en el reintento el que llama ya ve la sesion y entra a
        # ella (si no la revisa, `_check_pos_config` la ve y lo frena en vez de
        # dejar un duplicado silencioso). No usar FOR UPDATE:
        # bloquear sin modificar la fila no la haria fallar y, con su snapshot
        # viejo, crearia otra sesion. El fallo es esperado: no se registra ERROR.
        config_ids = tuple(
            {vals["config_id"] for vals in vals_list if vals.get("config_id") and not vals.get("rescue")}
        )
        if config_ids:
            self.env.cr.execute(
                SQL("UPDATE pos_config SET write_date = write_date WHERE id IN %s", config_ids),
                log_exceptions=False,
            )
        return super().create(vals_list)

    @api.model
    def _load_pos_data_fields(self, config):
        res = super()._load_pos_data_fields(config)
        return res + ["foreign_rate_date"]

    def _get_rate_date(self):
        """Día de la tasa con la que trabaja la sesión: el de su apertura o,
        si todavía no abrió, el día del usuario. Toda conversión de la sesión
        (caja, monedas, precios, entradas y salidas de efectivo) usa este día."""
        self.ensure_one()
        return self.foreign_rate_date or fields.Date.context_today(self)

    def _set_opening_control_data(self, cashbox_value: int, notes: str):
        """Fija el día de la tasa de la sesión al abrirla (caja y kiosko pasan
        por aquí).

        Sin tasa del día la sesión no abre: con tasa 0 el PdV no puede
        convertir ni sincronizar las órdenes.
        """
        self._set_opening_rate()
        return super()._set_opening_control_data(cashbox_value, notes)

    def _set_opening_rate(self):
        for session in self:
            foreign_currency = session.config_id.foreign_currency_id
            if not foreign_currency:
                continue
            rate_date = fields.Date.context_today(session)
            rate_values = (
                self.env["res.currency.rate"]
                .with_company(session.config_id.company_id)
                .compute_rate(foreign_currency.id, rate_date, raise_if_not_found=False)
            )
            if not rate_values.get("foreign_inverse_rate"):
                raise UserError(
                    _(
                        "The register cannot be opened: there is no %(currency)s rate for "
                        "%(date)s. Load the rate of the day and try again.",
                        currency=foreign_currency.name,
                        date=format_date(self.env, rate_date),
                    )
                )
            session.foreign_rate_date = rate_date
            session.config_id.invalidate_recordset(
                ["foreign_rate", "foreign_inverse_rate"]
            )

    def check_opening_rate(self, loaded_rates):
        """Compara la tasa que tiene cargada el navegador con la de la sesión.

        El PdV la llama antes de confirmar la apertura: el popup no recarga
        los datos, así que una caja cargada la noche anterior abriría con la
        tasa de ayer. También cubre otra pestaña o equipo que quedó con datos
        viejos de la misma sesión.

        :param dict loaded_rates: ``{"foreign_inverse_rate": float,
            "currencies": {"<currency id>": rate}}`` tal como los tiene el PdV.
        :return: ``{"status": "ok"}``, ``{"status": "missing", ...}`` si no hay
            tasa del día, o ``{"status": "outdated", ...}`` si la del navegador
            no es la de la sesión.
        """
        self.ensure_one()
        config = self.config_id
        foreign_currency = config.foreign_currency_id
        if not foreign_currency:
            return {"status": "ok"}
        if not config.foreign_inverse_rate:
            return {
                "status": "missing",
                "currency": foreign_currency.name,
                "date": format_date(self.env, fields.Date.context_today(self)),
            }
        if not isinstance(loaded_rates, dict):
            loaded_rates = {}
        loaded_currencies = {}
        currencies = loaded_rates.get("currencies")
        for currency_id, rate in (currencies.items() if isinstance(currencies, dict) else []):
            if str(currency_id).isdigit() and isinstance(rate, (int, float)):
                loaded_currencies[int(currency_id)] = rate
        loaded_inverse_rate = self._as_rate(loaded_rates.get("foreign_inverse_rate"))
        expected_currencies = self._get_pos_currency_rates(
            self.env["res.currency"].browse(list(loaded_currencies)).exists()
        )
        outdated = not self._same_rate(
            loaded_inverse_rate, config.foreign_inverse_rate
        ) or any(
            not self._same_rate(loaded_currencies.get(currency_id), rate)
            for currency_id, rate in expected_currencies.items()
        )
        if not outdated:
            return {"status": "ok"}
        return {
            "status": "outdated",
            "currency": foreign_currency.name,
            "rate": formatLang(self.env, config.foreign_rate, dp="Tasa"),
            "date": format_date(self.env, self._get_rate_date()),
        }

    @api.model
    def _as_rate(self, value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0

    @api.model
    def _same_rate(self, loaded, expected):
        if not loaded or not expected:
            return not loaded and not expected
        return float_compare(loaded / expected, 1.0, precision_digits=9) == 0

    def _get_pos_currency_rates(self, currencies):
        """Tasa (``res.currency.rate``) de cada moneda tal como la usa el PdV de
        esta sesión: la del día de la sesión. La moneda extranjera de la
        compañía con la tasa exacta de ese día, la misma de la caja."""
        self.ensure_one()
        config = self.config_id
        rate_date = self._get_rate_date()
        rates = {}
        for currency in currencies.with_context(date=rate_date).with_company(
            config.company_id
        ):
            rates[currency.id] = currency.rate
        foreign_currency = config.foreign_currency_id
        if (
            foreign_currency in currencies
            and foreign_currency != config.company_id.currency_id
            and config.foreign_inverse_rate
        ):
            # foreign_inverse_rate es company_rate (moneda extranjera por unidad
            # de la moneda de la compañía), el mismo sentido que res.currency.rate
            rates[foreign_currency.id] = config.foreign_inverse_rate
        return rates

    def load_data(self, local_data=None):
        """Odoo 20 ``load_data`` (replaces ``load_pos_data``).

        IMPORTANT: the ``load_data`` response must contain only model keys.
        Adding ad-hoc top-level keys (e.g. ``prefix_vats``) breaks RecordStore
        parsing with "Index 'id' not defined for model ..." in POS bootstrap.

        With ``pos_show_just_products_with_available_qty`` the products come
        back whole on every load (new session, opening from the backend), not
        only the ones modified since the browser cache, so the PoS gets the
        current stock. Costs like the first load. See ``pos.load.mixin``.
        """
        if local_data is None:
            local_data = {}
        session = self
        if self.config_id.pos_show_just_products_with_available_qty:
            session = self.with_context(pos_reload_stock_dependent_data=True)
        return super(PosSession, session).load_data(local_data)

    def get_pos_ui_product_pricelist_item_by_product(
        self, product_tmpl_ids, product_ids, config_id
    ):
        """Agrega los items de las listas BASE de la cadena.

        El core restringe el dominio a ``config._get_available_pricelists()``
        (ver ``point_of_sale/models/pos_session.py``). Las listas base de la
        cadena no están entre las disponibles — no pueden estarlo, porque
        ``pos.config`` exige que toda lista disponible tenga la moneda del PdV
        (constraint en ``pos_config.py``) y las listas base están justamente en
        otra moneda. Resultado: los productos que entran por búsqueda
        on-demand llegan sin los items donde viven los precios fijos, y
        ``getPrice()`` cae a ``list_price``.

        Se llama al core y se le suman los items faltantes, en vez de
        reimplementar el método, para no heredar su mantenimiento.

        KEEP IN SYNC WITH:
          ``models/product_pricelist.py`` :: ``_load_pos_data_domain``
          (la carga inicial debe cubrir las mismas listas que esta).
        """
        res = super().get_pos_ui_product_pricelist_item_by_product(
            product_tmpl_ids, product_ids, config_id
        )

        pos_config = self.env["pos.config"].browse(config_id)
        available_ids = set(pos_config._get_available_pricelists().ids)
        chain_ids = self.env["product.pricelist"]._pos_expand_base_pricelists(
            available_ids
        )
        missing_ids = chain_ids - available_ids
        if not missing_ids:
            return res

        item_model = self.env["product.pricelist.item"]
        today = fields.Date.today()
        # Espejo del dominio del core, cambiando solo el conjunto de listas.
        item_domain = [
            "&",
            ("pricelist_id", "in", list(missing_ids)),
            *item_model._check_company_domain(self.company_id),
            "|",
            "&",
            ("product_id", "=", False),
            ("product_tmpl_id", "in", product_tmpl_ids),
            ("product_id", "in", product_ids),
            "|",
            ("date_start", "=", False),
            ("date_start", "<=", today),
            "|",
            ("date_end", "=", False),
            ("date_end", ">=", today),
        ]
        extra_items = item_model.search(item_domain)
        if not extra_items:
            return res

        # Dedup por id: si el core alguna vez amplía su propio conjunto de
        # listas, no queremos entregar el mismo item dos veces.
        known_item_ids = {item["id"] for item in res.get("product.pricelist.item", [])}
        extra_items = extra_items.filtered(lambda item: item.id not in known_item_ids)
        if not extra_items:
            return res

        item_fields = item_model._load_pos_data_fields(pos_config)
        res["product.pricelist.item"] += extra_items.read(item_fields, load=False)

        # Las listas base también tienen que viajar: sin el registro de la
        # lista, el many2one ``base_pricelist_id`` del item no resuelve en el
        # navegador y volvemos al mismo fallback silencioso.
        pricelist_model = self.env["product.pricelist"]
        known_pricelist_ids = {p["id"] for p in res.get("product.pricelist", [])}
        extra_pricelists = extra_items.pricelist_id.filtered(
            lambda pricelist: pricelist.id not in known_pricelist_ids
        )
        if extra_pricelists:
            res["product.pricelist"] += pricelist_model._load_pos_data_read(
                extra_pricelists, pos_config
            )

        return res

    def _validate_cross_move(self):
        """Create the moves that clear each foreign-currency payment's
        transitory account into the ``cross_journal`` of its currency.

        A payment is crossed when it was made in a currency other than the
        order's (``pos.payment.is_foreign_currency``). Its cross journals come
        from the settings of its payment method for that currency
        (``pos.payment.method.currency``): the cash method of a register takes
        Bs, USD and EUR, so what Odoo 19 kept on three methods is keyed by
        method and currency.

        Granularity follows the method's ``split_transactions`` ("Identify
        Customer") flag, mirroring how native Odoo groups its own receivable
        lines in ``_accumulate_amounts``:

        - ``split_transactions=True``  -> one move per ``pos.payment``.
        - ``split_transactions=False`` -> one move per payment method,
          currency and session with up to two legs: the incoming payments
          (``amount > 0``) netted together and the outgoing ones
          (``amount < 0``) netted together, each with its own pair of lines
          (see ``_create_combined_cross_move``). Netting sales and refunds
          into a single pair broke when they were valued at different rates:
          the net in Bs and the net in the foreign currency could end up with
          opposite signs (a line rejected by
          ``account_move_line_check_amount_currency_balance_sign``), or the
          first one at zero with the others not (nothing crossed). Only when
          every net is zero is nothing created.

        Reading ``pos.payment`` directly, rather than the ``account.payment``
        the native bank pipeline produces, is what lets cash and bank methods
        share this code path.

        Every move is posted when created, and a cross that lands on the real
        journal's transitory account gets its statement line in that journal
        (see ``_create_cross_move``).

        Cash methods go through ``use_suspense=True`` (see
        ``_cross_move_uses_suspense``), which is what makes their move run
        between the two journals' suspense accounts.

        A method whose cash in/out is already crossed movement by movement
        does not cross its sales (``_crosses_sales``): the cash out takes that
        money to the real journal.
        """
        for session in self:
            foreign_payments = session.order_ids.payment_ids.filtered(
                lambda p: p.is_foreign_currency
                and p.payment_method_id.type != "pay_later"
                and session._crosses_sales(p.payment_method_id)
            )
            pairs = {
                (p.payment_method_id, p.foreign_currency_id) for p in foreign_payments
            }
            for payment_method, currency in sorted(
                pairs, key=lambda pair: (pair[0].id, pair[1].id)
            ):
                use_suspense = session._cross_move_uses_suspense(payment_method)
                if not session._is_cross_move_eligible(
                    payment_method, currency, use_suspense=use_suspense
                ):
                    continue
                method_payments = foreign_payments.filtered(
                    lambda p: p.payment_method_id == payment_method
                    and p.foreign_currency_id == currency
                )
                sign = session._get_sales_cross_sign(payment_method)
                cross_session = session._get_sales_cross_session(payment_method)
                if payment_method.split_transactions:
                    for payment in method_payments:
                        cross_session._create_cross_move_for(
                            payment_method,
                            currency,
                            amount=sign * payment.amount,
                            foreign_amount=sign * payment.foreign_amount,
                            currency_amount=sign * payment.amount_currency,
                            foreign_rate=payment.foreign_rate,
                            partner=payment.partner_id,
                            date=payment.create_date,
                            ref=session._cross_move_ref(payment),
                            use_suspense=use_suspense,
                        )
                    continue

                cross_session._create_combined_cross_move(
                    payment_method,
                    currency,
                    [
                        session._sign_cross_amounts(sign, leg)
                        for leg in session._get_combined_cross_legs(method_payments)
                    ],
                    # The operative rate is a session-level setting, so every
                    # payment being netted here already shares it. Read it off
                    # a payment rather than off ``config_id.foreign_rate``:
                    # the config value can be edited after the session opened,
                    # while the payments carry the rate actually applied.
                    foreign_rate=method_payments[0].foreign_rate,
                    date=session.stop_at or fields.Datetime.now(),
                    ref=session._cross_move_ref(payment_method=payment_method),
                    use_suspense=use_suspense,
                )

    def _get_combined_cross_legs(self, payments, amount_of=None, foreign_amount_of=None,
                                 currency_amount_of=None):
        """Legs of the combined cross move of one payment method and currency:
        the incoming payments (``amount > 0``) netted together and the
        outgoing ones (``amount < 0``) netted together, each one only if it
        has payments.

        Every payment of a leg has the same sign in every currency, so each
        leg is coherent on its own, whatever rate each payment was valued at.

        ``amount_of`` / ``foreign_amount_of`` / ``currency_amount_of`` read a
        payment's amount in the currency of the move lines, the alternate
        currency and the currency it was paid in (by default ``amount``,
        ``foreign_amount`` and ``amount_currency``), so a module can pass its
        own conversions.

        :return: list of ``{"amount", "foreign_amount", "currency_amount"}``.
        """
        amount_of = amount_of or (lambda payment: payment.amount)
        foreign_amount_of = foreign_amount_of or (lambda payment: payment.foreign_amount)
        currency_amount_of = currency_amount_of or (lambda payment: payment.amount_currency)
        legs = []
        for sign in (1, -1):
            leg_payments = payments.filtered(lambda p: sign * amount_of(p) > 0)
            if not leg_payments:
                continue
            legs.append({
                "amount": sum(amount_of(p) for p in leg_payments),
                "foreign_amount": sum(foreign_amount_of(p) for p in leg_payments),
                "currency_amount": sum(currency_amount_of(p) for p in leg_payments),
            })
        return legs

    def _create_combined_cross_move(self, payment_method, currency, legs, foreign_rate,
                                    date, ref, use_suspense=False):
        """One cross move for every payment of ``payment_method`` in
        ``currency`` in the session (combine granularity), with one pair of
        lines per leg of ``_get_combined_cross_legs`` (incoming / outgoing),
        each built exactly like the move of a single payment
        (``_get_cross_move_line_vals``, ``use_suspense`` inversion included).

        Nothing is created when the nets of the legs are all zero in the
        company currency, the alternate currency and ``currency``: there is
        nothing to cross. A zero net in Bs with euros or dollars left still
        crosses them to the real journal.

        No partner on the move or its lines, matching the native combined
        ``account.payment``.
        """
        self.ensure_one()
        if not legs or self._cross_legs_net_is_zero(currency, legs):
            return self.env["account.move"]
        partner = self.env["res.partner"]
        line_vals = []
        for leg in legs:
            line_vals += self._get_cross_move_line_vals(
                payment_method, currency, leg["amount"], leg["foreign_amount"],
                foreign_rate, partner, use_suspense=use_suspense,
                currency_amount=leg["currency_amount"],
            )
        self._check_cross_move_line_accounts(payment_method, currency, line_vals)
        return self._create_cross_move(
            payment_method, currency, line_vals, foreign_rate, date, ref, partner
        )

    def _cross_legs_net_is_zero(self, currency, legs):
        """Whether the legs net to zero in the company currency, the
        alternate currency and the currency they were paid in."""
        nets = [
            (sum(leg["amount"] for leg in legs), self.company_id.currency_id),
            (sum(leg["foreign_amount"] for leg in legs), self.foreign_currency_id),
            (sum(leg["currency_amount"] for leg in legs), currency),
        ]
        return all(
            float_is_zero(amount, precision_rounding=net_currency.rounding if net_currency else 0.01)
            for amount, net_currency in nets
        )

    def _get_sales_cross_sign(self, payment_method):
        """Sign the sales of ``payment_method`` are crossed with: ``-1`` for a
        cash method (between the suspense accounts, see
        ``_cross_move_uses_suspense``), ``1`` otherwise.

        A cash sale is crossed like the cash out that takes it to the real
        journal: credit the account its cash is on and debit the
        ``cross_journal``'s suspense account. On the session's cash journal that
        account is the method journal's suspense account, where native
        ``try_cash_in_out`` leaves the cash out as a DEBIT; on any other journal
        it is the journal's own account (``_cross_sale_stays_in_journal``).
        ``_create_cross_move_for`` (``use_suspense=True``, the convention of the
        cash in/out) reads a negative amount as a cash out. Crossed with its own
        sign, the sale debited the method's suspense account a second time and
        took the money out of the real journal (ticket 15219, fixed in task
        86801).
        """
        return -1 if self._cross_move_uses_suspense(payment_method) else 1

    def _cross_sale_stays_in_journal(self, payment_method):
        """Whether the cash of a sale of ``payment_method`` stays on its
        journal's own account (``default_account_id``, debited by the native
        closing statement line) because no cash out reaches that journal.

        The core registers cash in/out only on the journal of the session's
        cash method (see its ``try_cash_in_out``), and ``binaural_pos_close``
        only on its drawers, whose methods do not cross their sales. Odoo 20
        allows one cash method per register, so this is for a session that still
        has a second one: it keeps its sales on its journal's account, so its
        cross takes them from there.

        The session's cash journal is read here because Odoo 20 dropped
        ``pos.session.cash_journal_id``: it is the journal of its first cash
        method, as Odoo 19 computed it.
        """
        cash_methods = self.payment_method_ids.filtered(lambda pm: pm.type == "cash")
        return payment_method.type == "cash" and payment_method.journal_id != cash_methods[:1].journal_id

    def _get_sales_cross_session(self, payment_method):
        """The session the sales cross of ``payment_method`` is created with:
        with ``CROSS_SALE_FROM_JOURNAL_ACCOUNT`` when its cash stays on its
        journal's account (``_cross_sale_stays_in_journal``), so that
        ``_get_cross_transitory_account`` drains that account instead of the
        journal's suspense account. The real side is the same (the
        ``cross_journal``'s suspense account, with its statement line)."""
        if self._cross_move_uses_suspense(payment_method) and self._cross_sale_stays_in_journal(
            payment_method
        ):
            return self.with_context(**{CROSS_SALE_FROM_JOURNAL_ACCOUNT: True})
        return self

    def _sign_cross_amounts(self, sign, values):
        """``values`` (a leg of ``_get_combined_cross_legs``) with its amounts
        multiplied by ``sign``; anything else stays as it is."""
        keys = ("amount", "foreign_amount", "currency_amount")
        return {
            key: sign * value if key in keys and value is not None else value
            for key, value in values.items()
        }

    def _crosses_sales(self, payment_method):
        """Whether the sales of ``payment_method`` take part in the cross of
        ``_validate_cross_move``.

        Always here. A module that crosses each cash in/out of a drawer
        (``binaural_pos_close``) answers ``False`` for the method of that
        drawer: the cash out that empties it already takes the money of the
        sales to the real journal, so crossing the sales as well moves it
        twice.
        """
        return True

    def _cross_move_uses_suspense(self, payment_method):
        """Whether the SALE cross move of ``payment_method`` runs between the
        two journals' suspense accounts ("Cuenta transitoria").

        Cash methods do. The cash a session takes in leaves the POS journal's
        own account through the **cash out the cashier registers when closing**
        — native ``try_cash_in_out`` credits ``journal_id.default_account_id``
        and parks the amount in ``journal_id.suspense_account_id``. So that
        account is already balanced without the cross move; draining it here
        as well credited it twice and left both suspense accounts loaded with
        nothing to offset them. Routing the sale through ``use_suspense=True``
        instead credits the method journal's suspense account, where the cash
        out parked the money as a debit, and debits the ``cross_journal``'s
        (with the sign of ``_get_sales_cross_sign``).

        Bank methods keep the previous behaviour (``outstanding_account_id``
        → the ``cross_journal``'s real liquidity account): no cash out takes
        their balance out of the outstanding account.

        This only covers the sale path. Callers outside ``_validate_cross_move``
        pass their own flag: cash in/out (``binaural_pos_close``) already used
        ``use_suspense=True``.
        """
        return payment_method.type == "cash"

    def _is_cross_move_eligible(self, payment_method, currency, use_suspense=False):
        """Whether the payments of ``payment_method`` made in ``currency``
        take part in the automatic cross move.

        Never if the company does not use the cross moves
        (``res.company.pos_use_cross_moves``). Everything that crosses asks
        here first: the sales, the cash in/out of ``binaural_pos_close`` and
        the accounts required to open the session. An override that decides on
        its own (``binaural_pos_multicurrency``) must respect it too.

        The method must have settings for the currency
        (``pos.payment.method.currency``) with both cross journals: a foreign
        currency without them is skipped in silence - that configuration is
        incomplete, not wrong. The cash whose ``cross_journal`` is a cash
        journal of its currency does not cross either: it is booked there when
        it is paid (``pos.payment.method._get_foreign_cash_journal``).
        ``use_suspense`` must match whatever will be
        passed to ``_create_cross_move_for`` - see
        ``_get_cross_transitory_account``.

        Under ``use_suspense=True`` BOTH legs come from a journal's
        ``suspense_account_id``, and either can be empty. An empty destination
        is not a harmless skip: ``_get_cross_real_account`` returns an empty
        recordset, the line is built with ``account_id = False`` and the
        insert violates ``account_move_line_check_accountable_required_fields``
        - inside ``close_session_from_ui``, so it would take the session
        close down with it. Hence the explicit check on the destination too;
        the skip is logged, since the session can no longer be opened with
        those accounts missing (``pos.config._check_cross_move_accounts``)
        and only a session opened before they were cleared gets here.

        The ``use_suspense=False`` branch does not skip on a missing
        ``cross_journal`` payment method line account: opening the session
        requires it from every module that crosses that way (the bank sales
        here, by method type - see ``_get_cross_move_missing_accounts`` -, the
        foreign cash drawer difference in ``binaural_pos_close``), and
        ``_create_cross_move_for`` raises a readable error for a session
        created before it was cleared.
        """
        if not self.company_id.pos_use_cross_moves:
            return False
        settings = payment_method._get_currency_settings(currency)
        if not (
            payment_method.type != "pay_later"
            and settings.cross_account_journal
            and settings.cross_journal
        ):
            return False
        if self._get_foreign_cash_journal(payment_method, currency):
            # The cash of that currency is already booked in its cash journal
            # (``pos.payment.method._create_cash_payment_line``): nothing to cross.
            return False
        if not use_suspense:
            return bool(self._get_cross_transitory_account(payment_method))
        return self._cross_move_suspense_accounts_ready(payment_method, currency)

    def _get_foreign_cash_journal(self, payment_method, currency):
        """Cash journal where this session books the cash that
        ``payment_method`` takes in ``currency``
        (``pos.payment.method._get_foreign_cash_journal``): only in a register
        in the company currency, for a currency other than the register's.
        Registers in another currency keep their cash in the journal of the
        method."""
        self.ensure_one()
        if not self.is_in_company_currency or not currency or currency == self.currency_id:
            return self.env["account.journal"]
        return payment_method._get_foreign_cash_journal(currency)

    def _cross_move_suspense_accounts_ready(self, payment_method, currency):
        """Whether both suspense accounts of a ``use_suspense=True`` cross move
        of ``payment_method`` in ``currency`` are set; if not, logs the skip
        and returns False.
        """
        settings = payment_method._get_currency_settings(currency)
        if self._get_cross_transitory_account(
            payment_method, use_suspense=True
        ) and self._get_cross_real_account(
            payment_method, currency, outbound=False, use_suspense=True
        ):
            return True
        _logger.warning(
            "Cross move of payment method %s (%s) skipped in session %s: %s",
            payment_method.name,
            settings.currency_id.name,
            self.name,
            ", ".join(self._get_cross_move_missing_accounts(payment_method, currency)),
        )
        return False

    def _get_cross_move_missing_accounts(self, payment_method, currency):
        """Describe each account the cross move of ``payment_method`` in
        ``currency`` needs and is not set, one string per account (empty list:
        nothing missing).

        Only what this module's own cross move uses, by method type (see
        ``_cross_move_uses_suspense``): a bank sale lands on the
        ``cross_journal``'s payment method line accounts, a cash sale crosses
        between the two journals' suspense accounts. Other ``use_suspense=False``
        callers on a cash method (``binaural_pos_close``'s opening/closing
        differences) add the payment method line accounts themselves.
        """
        if self._cross_move_uses_suspense(payment_method):
            return self._get_cross_move_missing_suspense_accounts(payment_method, currency)
        return self._get_cross_move_missing_payment_accounts(payment_method, currency)

    def _get_cross_move_missing_payment_accounts(self, payment_method, currency):
        """The ``cross_journal``'s incoming/outgoing payment method line
        accounts that are not set (``_get_cross_real_account`` with
        ``use_suspense=False``). ``l10n_ve_accountant`` only requires them on
        bank journals, and Odoo creates cash journals without them."""
        journal = payment_method._get_currency_settings(currency).cross_journal.display_name
        return [
            f"{journal}: {label}"
            for outbound, label in (
                (False, _("incoming payments account")),
                (True, _("outgoing payments account")),
            )
            if not self._get_cross_real_account(payment_method, currency, outbound=outbound)
        ]

    def _get_cross_move_missing_suspense_accounts(self, payment_method, currency):
        """The ``suspense_account_id`` of the method's journal and of the
        ``cross_journal`` of the currency that is not set (``use_suspense=True``)."""
        settings = payment_method._get_currency_settings(currency)
        return [
            _("%(journal)s: suspense account", journal=journal.display_name)
            for journal in payment_method.journal_id | settings.cross_journal
            if not journal.suspense_account_id
        ]

    def _get_foreign_cash_journal_missing_accounts(self, payment_method, currency):
        """The accounts that are not set in the cash journal where this session
        books the cash taken in ``currency`` (empty without such a journal). The
        default one receives the cash and the suspense one is the counterpart of
        its cash in/out."""
        journal = self._get_foreign_cash_journal(payment_method, currency)
        if not journal:
            return []
        return [
            description
            for account, description in (
                (
                    journal.default_account_id,
                    _("%(journal)s: default account", journal=journal.display_name),
                ),
                (
                    journal.suspense_account_id,
                    _("%(journal)s: suspense account", journal=journal.display_name),
                ),
            )
            if not account
        ]

    def _get_cross_transitory_account(self, payment_method, use_suspense=False):
        """Return the account the cross move drains.

        Which account that is depends on *what created the balance being
        cleared*, not just the payment method type:

        - ``use_suspense=False`` (bank sales): the account where native Odoo
          parked the money once the session closed.

          - ``bank``: ``_create_combine_account_payment`` posts an
            ``account.payment`` with ``force_outstanding_account_id =
            payment_method.outstanding_account_id`` (native
            ``pos_session.py:1104``), so the balance sits in the outstanding
            account.
          - ``cash``: there is no outstanding account at all —
            ``outstanding_account_id`` is ``invisible="type != 'bank'"`` in
            the native view
            (``point_of_sale/views/pos_payment_method_views.xml:24``),
            because Odoo routes cash straight to the journal. The statement
            line debits the journal's own default account and credits the
            POS receivable (``_get_combine_statement_line_vals``, native
            line 1452), so the balance sits in ``journal_id.default_account_id``.
            A cash sale on a journal no cash out reaches crosses from there
            even under ``use_suspense=True`` (``_get_sales_cross_session``).

          The company's default POS receivable account stays on as a
          last-resort fallback so that an incomplete journal setup degrades
          into a skipped cross move (see ``_is_cross_move_eligible``) rather
          than an ``account_move_line_check_accountable_required_fields``
          violation from a NULL ``account_id``.

        - ``use_suspense=True`` (cash sales — see
          ``_cross_move_uses_suspense`` — and plain cash in/out,
          ``binaural_pos_close``'s ``try_cash_in_out``): that flow never sets an explicit
          ``counterpart_account_id``, so native
          ``_prepare_move_line_default_vals`` falls back to
          ``journal_id.suspense_account_id`` — Odoo's own "Cuenta
          transitoria" field
          (``account/i18n/es.po``: ``Suspense Account`` → ``Cuenta
          transitoria``). That is the account actually left unexplained by
          that flow, not ``default_account_id`` (which already got
          reconciled by the other cross move, see
          ``_line_vals_move_cross_incoming``/``_outgoing``'s ``use_suspense``
          branch for why draining it requires inverting debit/credit too).
        """
        if use_suspense:
            if self.env.context.get(CROSS_SALE_FROM_JOURNAL_ACCOUNT):
                # Venta en efectivo que quedó en la cuenta de su diario
                # (``_get_sales_cross_session``).
                return payment_method.journal_id.default_account_id
            return payment_method.journal_id.suspense_account_id
        if payment_method.type == "cash":
            account = payment_method.journal_id.default_account_id
        else:
            account = (
                payment_method.outstanding_account_id
                or payment_method.journal_id.default_account_id
            )
        return account or self.company_id.account_default_pos_receivable_account_id

    def _get_cross_real_account(self, payment_method, currency, outbound, use_suspense=False):
        """Return the ``cross_journal`` account that receives/gives the value.

        ``use_suspense=False`` (bank sales): the
        journal's own inbound/outbound payment method line account — the
        confirmed liquidity account, same as the native ``account.payment``/
        bank pipeline would use.

        ``use_suspense=True`` (cash sales and cash in/out): lands in
        ``cross_journal.suspense_account_id`` instead — pending an actual
        bank statement to reconcile it, the same "not yet confirmed"
        treatment already applied to the origin leg (see
        ``_get_cross_transitory_account``). A journal has a single suspense
        account regardless of direction, so ``outbound`` is unused here.
        """
        account_method = payment_method._get_currency_settings(currency).cross_journal
        if use_suspense:
            return account_method.suspense_account_id
        line_ids = (
            account_method.outbound_payment_method_line_ids
            if outbound
            else account_method.inbound_payment_method_line_ids
        )
        return line_ids.payment_account_id

    def _cross_line_amount_currency(
        self, line_currency, currency, amount, foreign_amount, currency_amount
    ):
        """``amount_currency`` of the cross line that sits on the
        ``cross_journal`` (``line_currency``): the alternate amount when that
        journal is in the session's foreign currency, what the customer handed
        over when it is in the payment's currency (EUR), the local amount
        otherwise."""
        if line_currency == self.foreign_currency_id:
            return foreign_amount
        if line_currency == currency and line_currency != self.company_id.currency_id:
            return currency_amount
        return amount

    def _line_vals_move_cross_incoming(
        self, payment_method, currency, amount, foreign_amount, foreign_rate, partner,
        use_suspense=False, currency_amount=0.0,
    ):
        """Build the cross-move lines for an incoming (amount >= 0) movement.

        Debits the ``cross_journal``'s real bank account and credits the
        transitory account resolved by ``_get_cross_transitory_account``,
        clearing it.

        Takes plain amounts instead of a ``pos.payment`` so the same lines
        serve both granularities of ``_validate_cross_move``: one payment
        (split) or the net of every payment of the method (combine).

        NOTE: the Odoo 17 legacy compared against a hardcoded currency id
        (``== 3``, VEF in the original dev database). Fixed to compare
        against ``self.foreign_currency_id`` (the session's configured
        foreign currency), which does not assume a fixed id.

        ``use_suspense`` only changes *which* account
        ``_get_cross_transitory_account`` resolves — ``_create_cross_move_for``
        is what inverts debit/credit for that case, by swapping which of
        ``_line_vals_move_cross_incoming``/``_outgoing`` gets called (see
        there for why).
        """
        transitory_account = self._get_cross_transitory_account(
            payment_method, use_suspense=use_suspense
        ).id
        account_method = payment_method._get_currency_settings(currency).cross_journal
        real_account = self._get_cross_real_account(
            payment_method, currency, outbound=False, use_suspense=use_suspense
        ).id
        line_currency = account_method.currency_id or self.env.company.currency_id
        line_amount_currency = self._cross_line_amount_currency(
            line_currency, currency, amount, foreign_amount, currency_amount
        )

        return [
            Command.create(
                {
                    "account_id": real_account,
                    "partner_id": partner.id,
                    "amount_currency": line_amount_currency,
                    "credit": 0.0,
                    "foreign_credit": 0.0,
                    "debit": amount,
                    "foreign_debit": foreign_amount,
                    "not_foreign_recalculate": True,
                    "foreign_rate": foreign_rate,
                    "currency_id": line_currency.id,
                }
            ),
            Command.create(
                {
                    "account_id": transitory_account,
                    "partner_id": partner.id,
                    "amount_currency": -foreign_amount
                    if self.company_id.currency_id == self.foreign_currency_id
                    else -amount,
                    "debit": 0.0,
                    "foreign_debit": 0.0,
                    "credit": amount,
                    "foreign_credit": foreign_amount,
                    "not_foreign_recalculate": True,
                    "foreign_rate": foreign_rate,
                    "currency_id": self.company_id.currency_id.id,
                }
            ),
        ]

    def _line_vals_move_cross_outgoing(
        self, payment_method, currency, amount, foreign_amount, foreign_rate, partner,
        use_suspense=False, currency_amount=0.0,
    ):
        """Build the cross-move lines for an outgoing (amount < 0) movement.

        Mirror of ``_line_vals_move_cross_incoming`` for change/refunds:
        debits the transitory account (see ``_get_cross_transitory_account``)
        and credits the ``cross_journal``'s real bank account, using
        absolute magnitudes.
        """
        transitory_account = self._get_cross_transitory_account(
            payment_method, use_suspense=use_suspense
        ).id
        account_method = payment_method._get_currency_settings(currency).cross_journal
        real_account = self._get_cross_real_account(
            payment_method, currency, outbound=True, use_suspense=use_suspense
        ).id
        line_currency = account_method.currency_id or self.env.company.currency_id
        line_amount_currency = self._cross_line_amount_currency(
            line_currency, currency, amount, foreign_amount, currency_amount
        )

        return [
            Command.create(
                {
                    "account_id": transitory_account,
                    "partner_id": partner.id,
                    "amount_currency": abs(foreign_amount)
                    if self.company_id.currency_id == self.foreign_currency_id
                    else abs(amount),
                    "credit": 0.0,
                    "foreign_credit": 0.0,
                    "debit": abs(amount),
                    "foreign_debit": abs(foreign_amount),
                    "not_foreign_recalculate": True,
                    "foreign_rate": foreign_rate,
                    "currency_id": self.company_id.currency_id.id,
                }
            ),
            Command.create(
                {
                    "account_id": real_account,
                    "partner_id": partner.id,
                    "amount_currency": line_amount_currency,
                    "debit": 0.0,
                    "foreign_debit": 0.0,
                    "credit": abs(amount),
                    "foreign_credit": abs(foreign_amount),
                    "not_foreign_recalculate": True,
                    "foreign_rate": foreign_rate,
                    "currency_id": line_currency.id,
                }
            ),
        ]

    def _cross_move_ref(self, payment=None, payment_method=None):
        """Human-readable reference identifying what a cross move clears,
        starting with the session (``Caja 1/00050 · Sales · Efectivo USD``).

        ``name`` cannot carry this text — it is the move's sequential
        "Number", assigned by the journal on posting (see
        ``_create_cross_move``) — so ``ref`` is the only field the accountant
        sees in the journal entries list to tell one move from another. It is
        also the label of every line of the move, which is what the real
        journal's reconciliation dashboard shows: with the session in it, a
        line cannot be matched against the cross of another session.

        Under split granularity a session produces one move per payment, all
        with the same date, amount shape and journal; without a discriminator
        they are indistinguishable in that list (the move header carries no
        partner either — the partner lives on the lines). So the reference
        goes down to the individual payment, not just the order: an order can
        hold several payments of the same method, in which case the order name
        alone would still repeat.

        ``pos.payment.name`` is a free "Label" that only payment terminals
        populate — it is empty for manual payments — and ``display_name``
        falls back to the formatted amount, which is not unique either. Hence
        the database id as the last-resort discriminator: it is the only value
        guaranteed to differ, and it lets the accountant look the payment up
        directly.

        Under combine granularity a single move covers every payment of the
        method in the session, so the session and the method (``payment_method``)
        are the right granularity.
        """
        if payment:
            parts = [self.name, payment.pos_order_id.name, payment.name or f"#{payment.id}"]
        else:
            parts = [self.name, _("Sales"), payment_method.name if payment_method else ""]
        return " · ".join(part for part in parts if part)

    def _cross_move_header_partner(self, partner):
        """Partner that is safe to put on the cross move's header.

        ``account.move.partner_id`` is ``check_company=True``
        (``account/models/account_move.py:425``) while
        ``account.move.line.partner_id`` is not, and ``pos.order.partner_id``
        has no company check at all
        (``point_of_sale/models/pos_order.py:316``) — so Odoo happily accepts
        an order whose customer belongs to another company. Propagating that
        partner to the header would raise ``UserError`` and **block the whole
        session close**, which is far too high a price for what is only a
        readability nicety in the journal entries list.

        In that case drop it: the lines still carry the partner and ``ref``
        still identifies the payment (see ``_cross_move_ref``).
        """
        if partner.company_id and partner.company_id != self.company_id:
            return self.env["res.partner"]
        return partner

    def _create_cross_move_for(
        self, payment_method, currency, amount, foreign_amount, foreign_rate, partner,
        date, ref, use_suspense=False, currency_amount=0.0,
    ):
        """Create one clearing move for ``payment_method`` and ``currency``.

        The sign of ``amount`` picks the direction: incoming for sales,
        outgoing for change/refunds. The combine granularity does not come
        through here: ``_create_combined_cross_move`` builds one move with an
        incoming and an outgoing leg (``_get_cross_move_line_vals`` for each).

        ``use_suspense=True`` (cash sales and ``binaural_pos_close``'s plain
        cash in/out) clears ``journal_id.suspense_account_id`` instead of
        ``default_account_id`` — see ``_get_cross_transitory_account``. That
        account carries the OPPOSITE native polarity from
        ``default_account_id`` for the same movement (a balanced 2-line
        entry always splits debit/credit between its two accounts), so
        clearing it needs the mirror-image entry: same magnitude, opposite
        role. Rather than duplicating ``_line_vals_move_cross_incoming``/
        ``_outgoing`` with the roles hand-swapped (and every sign/currency
        field re-derived), this reuses them as-is by swapping *which one*
        gets called and negating the amounts fed to it — the already-correct
        abs()/sign logic in the builder then produces exactly the mirrored
        entry. Confirmed line-by-line against a manual T-account trace
        (see ``proposal.md``): for an entrada, calling the *outgoing*
        builder with ``-amount`` debits the suspense account and credits
        ``cross_journal`` (draining the placeholder, moving Banco Real
        opposite to the sales-like direction); for a salida, the mirrored
        call to the *incoming* builder credits suspense and debits
        ``cross_journal``.
        """
        line_vals = self._get_cross_move_line_vals(
            payment_method, currency, amount, foreign_amount, foreign_rate, partner,
            use_suspense=use_suspense, currency_amount=currency_amount,
        )
        self._check_cross_move_line_accounts(payment_method, currency, line_vals)
        return self._create_cross_move(
            payment_method, currency, line_vals, foreign_rate, date, ref, partner
        )

    def _get_cross_move_line_vals(
        self, payment_method, currency, amount, foreign_amount, foreign_rate, partner,
        use_suspense=False, currency_amount=0.0,
    ):
        """The pair of lines that crosses ``amount`` (one payment, or one leg
        of a combined move), with the direction picked by its sign and the
        ``use_suspense`` inversion explained in ``_create_cross_move_for``."""
        is_outgoing = amount < 0
        call_amount, call_foreign_amount = amount, foreign_amount
        call_currency_amount = currency_amount
        if use_suspense:
            is_outgoing = not is_outgoing
            call_amount, call_foreign_amount = -amount, -foreign_amount
            call_currency_amount = -currency_amount
        line_builder = (
            self._line_vals_move_cross_outgoing
            if is_outgoing
            else self._line_vals_move_cross_incoming
        )
        return line_builder(
            payment_method, currency, call_amount, call_foreign_amount, foreign_rate,
            partner, use_suspense=use_suspense, currency_amount=call_currency_amount,
        )

    def _check_cross_move_line_accounts(self, payment_method, currency, line_vals):
        """Readable error instead of a NULL ``account_id`` violation when an
        account of the cross move of ``payment_method`` is not set."""
        if all(command[2]["account_id"] for command in line_vals):
            return
        raise UserError(
            _(
                "The cross move of the payment method %(method)s cannot be created "
                "because these accounts are not set:\n%(accounts)s\n"
                "Set them in the journal configuration and try again.",
                method=payment_method.name,
                accounts="\n".join(
                    f"- {account}"
                    for account in self._get_cross_move_missing_accounts(
                        payment_method, currency
                    )
                    or [_("an account of the move lines")]
                ),
            )
        )

    def _create_cross_move(
        self, payment_method, currency, line_vals, foreign_rate, date, ref, partner
    ):
        """Create the move that clears the transitory account to zero.

        Args:
            payment_method (pos.payment.method): method being cleared.
            currency (res.currency): foreign currency of the payments cleared.
            line_vals (list): ``Command`` list of move lines to create.
            foreign_rate (float): operative rate stamped on the move.
            date (date | datetime): accounting date of the move. A Datetime
                (``stop_at``, a payment's ``create_date``) is in UTC and is
                turned into the user's day, see below.
            ref (str): reference identifying what is being cleared (see
                ``_cross_move_ref``).
            partner (res.partner): partner for the move header; empty under
                combine granularity, where one move spans several customers.

        Returns:
            account.move: the cross move, posted unless the company leaves
            them in draft.

        Every line takes ``ref`` as its label (see ``_cross_move_ref``).

        By default (``res.company.pos_post_cross_moves``) the move is posted
        right away: a draft cannot be reconciled from the real journal's
        dashboard, and every session close used to leave its crosses in draft
        for accounting to post one by one. Posting it gives a line on the real
        journal's transitory account its statement line in that journal,
        reconciled against it (``account.move._post_pos_cross``). A company
        that leaves them in draft gets that when accounting posts the move.
        ``pos_cross_session_id``, ``pos_cross_payment_method_id`` and
        ``pos_cross_currency_id`` tell the posting which session, method and
        currency the move crosses.

        ``name`` (the move's sequential "Number") is intentionally left
        unset so that on posting Odoo's native ``_compute_name`` assigns the
        next sequence from ``cross_account_journal`` — setting it explicitly
        here would permanently block that assignment (``_compute_name`` only
        calls ``_set_next_sequence()`` when ``name`` is empty/``'/'``). The
        descriptive text goes in ``ref`` instead.

        ``account.move.date`` is a Date: a Datetime would be cut with
        ``.date()`` to the UTC day, which from 8 pm in Caracas is already the
        next one. ``l10n_ve_accountant`` then asks for that day's rate, which
        does not exist yet, and the session cannot be closed (ticket 16145).
        The core dates its own payment moves the same way
        (``fields.Date.context_today(self, timestamp=payment.payment_date)``).
        """
        if isinstance(date, datetime):
            date = fields.Date.context_today(self, date)
        # sudo: the cross is part of closing the session or registering a cash
        # move, which the cashier (point_of_sale.group_pos_user) does without
        # accounting rights; the core books the session the same way
        # (``_validate_session``: ``record.sudo()``).
        move = self.env["account.move"].sudo().with_company(self.company_id).create(
            {
                "ref": ref,
                "partner_id": self._cross_move_header_partner(partner).id,
                "date": date,
                "journal_id": payment_method._get_currency_settings(
                    currency
                ).cross_account_journal.id,
                "line_ids": [
                    Command.create({**command[2], "name": ref}) for command in line_vals
                ],
                "foreign_currency_id": self.foreign_currency_id.id,
                "foreign_rate": foreign_rate,
                "company_id": self.company_id.id,
                "pos_cross_session_id": self.id,
                "pos_cross_payment_method_id": payment_method.id,
                "pos_cross_currency_id": currency.id,
            }
        )
        if self.company_id.pos_post_cross_moves:
            move.action_post()
        return move.with_env(self.env)

    def _create_cross_real_statement_lines(self, payment_method, move):
        """One statement line in the real journal (the ``cross_journal`` of the
        method for the currency the move crosses, ``pos_cross_currency_id``) for
        each line of the cross ``move`` on that journal's transitory account
        (``suspense_account_id``), with the same amount, alternate amount,
        partner and label.

        That is where a cash cross leaves the money (``use_suspense=True``:
        cash sales, cash in/out, see ``_get_cross_real_account``), and no
        other movement takes it on to the real journal's own account: its
        dashboard had nothing to reconcile and the statement lines had to be
        entered by hand. Each statement line is reconciled right away against
        its own cross line (``_reconcile_statement_line_with_cross``), one to
        one: Odoo does not reconcile a statement line against several lines
        of its own transitory account ("the journal entry must always have
        only one suspense line"). ``create`` returns the lines in the order of
        ``vals_list``, the order of ``cross_lines``.

        The statement line moves the real journal's account by the same
        amount, in that journal's currency (the ``amount_currency`` of the
        cross line, which is in that currency). Its counterpart lands on the
        same transitory account with the opposite sign: reconciling both
        clears it.

        Nothing is created if that transitory account is also the one of the
        method's journal: both lines of the cross are then on it and there is
        no way to tell the real one (the configuration needs a transitory
        account per journal). That is read from the move itself, not from the
        method's accounts: posting a draft later comes without the context
        the cross was created with (``CROSS_SALE_FROM_JOURNAL_ACCOUNT``).

        Called each time the move is posted (``account.move._post_pos_cross``).
        Resetting the move to draft or cancelling it deletes its statement
        lines (``account.move._unlink_pos_cross_real_statement_lines``): posted
        again, it gets new ones with the amounts it has then. A move that
        still has them gets none new.
        """
        self.ensure_one()
        journal = payment_method._get_currency_settings(move.pos_cross_currency_id).cross_journal
        suspense_account = journal.suspense_account_id
        statement_lines = move.sudo().pos_cross_real_statement_line_ids
        if not suspense_account or move.line_ids.account_id == suspense_account:
            return statement_lines
        cross_lines = move.line_ids.filtered(lambda l: l.account_id == suspense_account)
        if statement_lines:
            return statement_lines
        vals_list = [
            {
                "journal_id": journal.id,
                "date": move.date,
                "payment_ref": line.name,
                # ``partner_id`` of a statement line is ``check_company``, like the
                # move header's: a customer of another company would block the close.
                "partner_id": self._cross_move_header_partner(line.partner_id).id,
                "amount": line.amount_currency,
                "foreign_amount": line.foreign_debit - line.foreign_credit,
                "pos_cross_real_move_id": move.id,
            }
            for line in cross_lines
        ]
        if not vals_list:
            return statement_lines
        statement_lines = (
            statement_lines.sudo()
            .with_company(self.company_id)
            .with_context(no_retrieve_partner=True)
            .create(vals_list)
        )
        for statement_line, cross_line in zip(statement_lines, cross_lines):
            self._reconcile_statement_line_with_cross(statement_line, cross_line)
        return statement_lines

    def _reconcile_statement_line_with_cross(self, statement_line, cross_line):
        """Concilia la línea de extracto ``statement_line`` contra la línea del
        cruce ``cross_line`` que mueve el mismo dinero en la misma cuenta
        transitoria.

        La línea de extracto deja su contrapartida en la transitoria de su diario
        y el cruce la saldó con el signo contrario: conciliarlas deja la
        transitoria en cero y la línea conciliada en el tablero de contabilidad,
        sin que nadie tenga que hacerlo a mano desde ahí.

        Solo concilia si el cruce está publicado (un borrador se concilia cuando
        contabilidad lo publica, ``account.move._post_pos_cross``), la cuenta es
        conciliable, la línea de extracto tiene una única línea abierta en esa
        cuenta y ambas suman cero en la moneda de la compañía. Si no, la deja
        como estaba, para conciliarla a mano. Es el caso de un cruce a una tasa
        distinta de la del día de la línea de extracto, que convierte a la de su
        fecha (por ejemplo, un reembolso a la tasa de la venta o una sesión que
        pasó la medianoche): al conciliarlo a mano, Odoo crea la diferencia en
        cambio, que aquí no se genera sola.

        Devuelve si las concilió.
        """
        account = cross_line.account_id
        if cross_line.parent_state != "posted" or not account.reconcile or cross_line.reconciled:
            return False
        suspense_line = statement_line.move_id.line_ids.filtered(
            lambda l: l.account_id == account and not l.reconciled
        )
        if len(suspense_line) != 1:
            return False
        if not self.company_id.currency_id.is_zero(suspense_line.balance + cross_line.balance):
            return False
        (suspense_line | cross_line).sudo().reconcile()
        return True

    def update_closing_notes(self, notes):
        """Store the closing note the cashier typed in the closing popup.

        Odoo 19 sent it with ``update_closing_control_state_session``; Odoo 20
        keeps it in the popup state and never sends it, so the popup calls this
        method before closing, for every register.
        """
        self.ensure_one()
        if not self.env.user.has_group("point_of_sale.group_pos_user"):
            raise AccessError(_("You don't have the access rights to close the register."))
        if self.state == "closed":
            return False
        self.closing_notes = notes or False
        return True

    def _handle_cash_statement_entries(self, payment_method_closing=None):
        """At closing, post the cash details message Odoo 19 posted in the
        chatter of the session: the closing difference, the expected and the
        counted cash of the register, with the closing note. Odoo 20 posts
        only the opening one."""
        if payment_method_closing is None:
            payment_method_closing = {}
        cash_method = self.config_id._get_cash_payment_method()
        is_closing = bool(cash_method and self.bank_statement_id)
        if is_closing:
            counted = payment_method_closing.get(str(cash_method.id), 0)
            counted = counted or payment_method_closing.get(cash_method.id, 0)
            offset = self._get_closing_cash_offset()
            expected = self.bank_statement_id.balance_end - offset
            counted -= offset
        res = super()._handle_cash_statement_entries(payment_method_closing)
        if is_closing:
            self._post_closing_cash_details_message(expected, counted - expected, self.closing_notes)
        return res

    def _get_closing_cash_offset(self):
        """Amount of the cash statement that the cash count of the closing
        does not cover. Modules that keep part of the cash apart (a secondary
        drawer) return it here, so the message shows the count of the register."""
        self.ensure_one()
        return 0.0

    def _post_closing_cash_details_message(self, expected, difference, notes):
        self.ensure_one()
        currency = self.currency_id
        message = _("Closing difference: %s \n", currency.format(difference))
        message += _("Closing expected: %s \n", currency.format(expected))
        message += _("Closing counted: %s \n", currency.format(expected + difference))
        if notes:
            message += _("Opening control message: ")
            message += notes
        self.message_post(
            body=plaintext2html(message),
            email_from=self.env.user.email or "admin@example.com",
        )

    def close_session_from_ui(self, payment_method_closing=None):
        """Create the cross moves and round the orders once the session is
        closed. Odoo 20 closes from the UI and from the backend button through
        this single entry point (Odoo 19 went through ``action_pos_session_close``).
        """
        if payment_method_closing is None:
            payment_method_closing = {}
        res = super().close_session_from_ui(payment_method_closing)
        if not res.get("status"):
            return res

        self._validate_cross_move()

        orders = self.env["pos.order"].search([("session_id", "=", self.id)])
        for order in orders:
            order.amount_total = self._apply_rounding(order.amount_total)
            for line in order.lines:
                line.price_subtotal = self._apply_rounding(line.price_subtotal)
        return res

    def _apply_rounding(self, amount):
        return round(amount, 2)

    def _create_session_account_move(self, orders):
        """Stamp the operative rate on the closing entry and hand
        ``pos.payment.method._create_payment_line`` the payments the entry
        groups, so it stamps their alternate amount on the entries it creates
        before core reconciles them with the ``payment_term`` lines.

        Odoo 20 builds one closing entry per kind of order (sales, refunds),
        with one ``payment_term`` line per payment method, and then creates and
        reconciles, per line, the cash statement line or the ``account.payment``
        that settles it.
        """
        if not orders:
            return super()._create_session_account_move(orders)
        payments_data = orders._prepare_account_move_line_data_for_payments()
        data = {"session_closing": True, "entries": payments_data}
        move = super(
            PosSession, self.with_context(l10n_ve_pos_payments_data=data)
        )._create_session_account_move(orders.with_context(l10n_ve_pos_payments_data=data))
        if move:
            self._restore_closing_foreign_amounts(move, payments_data)
            move.write(
                {
                    "foreign_rate": self.config_id.foreign_rate,
                    "foreign_inverse_rate": self.config_id.foreign_inverse_rate,
                }
            )
        return move

    def _create_partial_reversal_move_from_session_closing(self, orders):
        """Give the entry that takes ``orders`` out of the closing entry, when
        they are invoiced afterwards, the alternate amounts of their payments:
        core builds its ``payment_term`` lines without them, and the receivable
        of the invoice was left with the whole alternate amount of the sale.
        """
        move = super()._create_partial_reversal_move_from_session_closing(orders)
        orders[:1]._restore_term_foreign_amounts(
            move, orders._prepare_account_move_line_data_for_payments(orders.partner_id)
        )
        return move

    def _restore_closing_foreign_amounts(self, move, payments_data):
        """Give the closing entry the alternate amounts of the sales, as Odoo 19
        stamped them: each ``payment_term`` line carries the sum of the
        alternate amounts the register charged on the payments it groups, and
        the other lines are scaled to them so the entry stays balanced.

        Odoo 20 builds the closing entry as an invoice, and
        ``l10n_ve_accountant`` values an invoice at the rate of its date: with
        the rate moved between the sale and the closing, the term lines would
        carry a different alternate amount than the payments that settle them.
        The payments keep the rate of the sale (``_create_payment_line``), and
        no exchange difference entry is left behind at the reconciliation.
        """
        foreign_currency = self.foreign_currency_id
        term_lines = move.line_ids.filtered(
            lambda line: line.display_type == "payment_term"
        ).sorted("id")
        if not foreign_currency or len(term_lines) != len(payments_data):
            return
        term_balance = 0.0
        for line, entry in zip(term_lines, payments_data):
            foreign_amount = abs(entry["metadata"]["foreign_amount"])
            sign = 1 if line.balance > 0 else -1
            line.write(
                {
                    "foreign_debit": foreign_amount if sign > 0 else 0.0,
                    "foreign_credit": foreign_amount if sign < 0 else 0.0,
                    "not_foreign_recalculate": True,
                }
            )
            term_balance += sign * foreign_amount
        other_lines = (move.line_ids - term_lines).filtered(
            lambda line: not foreign_currency.is_zero(line.foreign_balance)
        )
        other_balance = sum(other_lines.mapped("foreign_balance"))
        target_balance = -term_balance
        if foreign_currency.is_zero(other_balance) or foreign_currency.is_zero(
            other_balance - target_balance
        ):
            return
        remaining = target_balance
        ordered = other_lines.sorted(lambda line: abs(line.foreign_balance))
        for line in ordered[:-1]:
            share = foreign_currency.round(
                line.foreign_balance * target_balance / other_balance
            )
            self._write_closing_foreign_balance(line, share)
            remaining -= share
        self._write_closing_foreign_balance(ordered[-1], foreign_currency.round(remaining))

    def _write_closing_foreign_balance(self, line, balance):
        line.write(
            {
                "foreign_debit": balance if balance > 0 else 0.0,
                "foreign_credit": -balance if balance < 0 else 0.0,
                "not_foreign_recalculate": True,
            }
        )
