import logging

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, exceptions, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_is_zero, format_amount

_logger = logging.getLogger(__name__)

# Account types closed against the result account, by "Load Accounts" and
# by the automatic closing wizard.
PL_ACCOUNT_TYPES = (
    "income",
    "expense",
    "income_other",
    "expense_depreciation",
    "expense_direct_cost",
)


class AccountFiscalyearClosingMappingIdSrc(models.Model):
    # _name explicito obligatorio: con _inherit como lista (agregando
    # mail.thread/mail.activity.mixin), sin _name Odoo no extiende
    # account.fiscalyear.closing.mapping -- crea un modelo nuevo aparte
    # (nombrado a partir de la clase), y src_account_id queda huerfano ahi.
    _name = "account.fiscalyear.closing.mapping"
    _inherit = ["account.fiscalyear.closing.mapping", "mail.thread", "mail.activity.mixin"]

    # src_accounts (Char) matchea por codigo, ambiguo si hay cuentas
    # duplicadas con el mismo codigo (comun tras migraciones de plan de
    # cuentas). src_account_id fija sin ambiguedad la cuenta real; se
    # completa automaticamente en onchange_l_map.
    src_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Source account",
    )


class AccountFiscalyearClosingConfig(models.Model):
    _inherit = "account.fiscalyear.closing.config"

    l_map = fields.Boolean(string="Load Accounts")
    
    @api.onchange("l_map")
    def onchange_l_map(self):
        # La compania del cierre (fyc_id.company_id), NO la compania activa
        # de la sesion (self.env.company): con varias companias, la activa
        # puede no ser la del cierre que se esta configurando, y companias
        # distintas suelen repetir el mismo codigo de cuenta.
        company = self.fyc_id.company_id or self.env.company
        # account.account.code es un campo COMPUTADO (ver
        # account/models/account_account.py _compute_code): resuelve
        # code_store (company_dependent) siempre bajo self.env.company, sin
        # importar de que compania(s) sea el registro (company_ids). Sin
        # with_company(company) aqui, a.code sale False para cualquier
        # cuenta de una compania distinta a la activa de sesion, aunque el
        # dominio de busqueda de arriba ya la haya encontrado bien -- esto
        # rompia el fix de "usar la compania del cierre" a medias.
        accounts = (
            self.env["account.account"]
            .with_company(company)
            .search(
                [
                    ("account_type", "in", PL_ACCOUNT_TYPES),
                    ("company_ids", "in", [company.id, False]),
                ]
            )
        )

        # Destination: the result account chosen in the closing, so the
        # mappings show the same account that calculate() will use.
        config_a = self.fyc_id.result_account_id or (
            self.env["account.account"]
            .with_company(company)
            .search(
                [
                    ("account_type", "=", "equity_unaffected"),
                    ("company_ids", "in", [company.id, False]),
                ],
                limit=1,
            )
        )
        maps = []
        cont = 1
        if self.l_map:
            # sync
            for a in accounts:
                if a.code:
                    vals = {
                        "name": a.name,
                        "src_accounts": a.code,
                        "src_account_id": a.id,
                        "dest_account_id": config_a.id,
                        "fyc_config_id": self.id,
                    }
                    cont += 1
                    maps.append((0, 0, vals))
            if len(maps) > 0:
                # self.update({'mapping_ids':maps})
                return {"value": {"mapping_ids": maps}}
        else:
            return {"value": {"mapping_ids": [(5, 0, 0)]}}


    def move_prepare(self, move_lines, rate=0):
        self.ensure_one()
        description = self.name
        journal_id = self.journal_id.id
        return {
            "ref": description,
            "date": self.date,
            "fyc_id": self.fyc_id.id,
            "closing_type": self.move_type,
            "journal_id": journal_id,
            "line_ids": [(0, 0, m) for m in move_lines],
            "foreign_rate": rate,  # Aqui va la informacion la tasa de las lineas
        }

    def _mapping_move_lines_get(self, src, account_map):
        move_lines = []
        dest_totals = {}
        # Add balance/unreconciled move lines
        # for account_map in self.mapping_ids:
        rate = 1.0

        dest = account_map.dest_account_id
        dest_totals.setdefault(dest, 0)
        # aqui filtrar si viene src usar solo esa
        if not src:
            src_accounts = self.env["account.account"].search(
                [
                    ("company_ids", "in", [self.fyc_id.company_id.id]),
                    ("code", "=ilike", account_map.src_accounts),
                ],
                order="code ASC",
            )
        else:
            src_accounts = (
                self.env["account.account"]
                .search(
                    [
                        ("company_ids", "in", [self.fyc_id.company_id.id]),
                        ("code", "=ilike", src),
                    ]
                )
            )
        for account in src_accounts:
            closing_type = self.closing_type_get(account)
            balance = False
            if closing_type == "balance":
                # Get all lines
                lines = account_map.account_lines_get(account)

                balance, move_line, rate = account_map.move_line_prepare(account, lines)
                if move_line:
                    move_lines.append(move_line)
            elif closing_type == "unreconciled":
                continue
            else:
                # Account type has unsupported closing method
                continue
            if dest and balance:
                dest_totals[dest] -= balance
        # Add destination move lines, if any
        for account_map in self.mapping_ids.filtered("dest_account_id"):
            dest = account_map.dest_account_id
            balance = dest_totals.get(dest, 0)
            if not balance:
                continue
            dest_totals[dest] = 0
            move_line = account_map.dest_move_line_prepare(dest, balance)
            if move_line:
                move_lines.append(move_line)
        return move_lines, rate


class AccountFiscalyearClosing(models.Model):
    _inherit = ["account.fiscalyear.closing", "mail.thread", "mail.activity.mixin"]

    result_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Result Account",
        domain="[('account_type', '=', 'equity_unaffected'),"
        " ('company_ids', 'parent_of', company_id)]",
        tracking=True,
        help="Account that receives the profit or loss of the period. If "
        "empty, the first 'Current Year Earnings' account of the company "
        "is used.",
    )
    lock_on_post = fields.Boolean(
        string="Lock Period on Post",
        tracking=True,
        copy=False,
        help="When posting, set the company's lock date for everyone to the "
        "end date of the closing. Resetting the closing to draft restores "
        "the previous lock date.",
    )
    lock_date_before_post = fields.Date(
        string="Lock Date Before Post",
        readonly=True,
        copy=False,
        help="Company lock date for everyone before this closing locked the "
        "period. It is restored when the closing is reset to draft.",
    )
    lock_date_set = fields.Date(
        string="Lock Date Set by Closing",
        readonly=True,
        copy=False,
        help="Lock date this closing set when it was posted. Empty if the "
        "closing did not change the lock date.",
    )

    @api.constrains("result_account_id", "company_id")
    def _check_result_account_id(self):
        Account = self.env["account.account"]
        for closing in self.filtered("result_account_id"):
            account = closing.result_account_id
            if account.account_type != "equity_unaffected":
                raise ValidationError(
                    _(
                        "The result account %(account)s must be of type "
                        "'Current Year Earnings'.",
                        account=account.display_name,
                    )
                )
            if not Account.search_count(
                [
                    ("id", "=", account.id),
                    ("company_ids", "parent_of", closing.company_id.ids),
                ]
            ):
                raise ValidationError(
                    _(
                        "The result account %(account)s does not belong to "
                        "the company %(company)s.",
                        account=account.display_name,
                        company=closing.company_id.display_name,
                    )
                )

    def _get_result_account(self):
        """Account that receives the result of the period.

        The one chosen in the closing; if empty, the first 'Current Year
        Earnings' account of the closing company, as before.
        """
        self.ensure_one()
        if self.result_account_id:
            return self.result_account_id
        return self.env["account.account"].search(
            [
                ("account_type", "=", "equity_unaffected"),
                ("company_ids", "in", [self.company_id.id, False]),
            ],
            limit=1,
        )

    def _get_closing_journals(self):
        """Journals whose moves the closing takes, or False for all of them.

        Extensions return a subset, e.g. only fiscal or only operative
        journals. Used for the balances, the draft check and the remaining
        balance.
        """
        self.ensure_one()
        return False

    def _journal_filter(self, field="journal_id"):
        """Domain that limits records to the closing journals."""
        journals = self._get_closing_journals()
        return [] if journals is False else [(field, "in", journals.ids)]

    def draft_moves_check(self):
        for closing in self:
            draft_moves = self.env["account.move"].search(
                [
                    ("company_id", "=", closing.company_id.id),
                    ("state", "=", "draft"),
                    ("date", ">=", closing.date_start),
                    ("date", "<=", closing.date_end),
                ]
                + closing._journal_filter()
            )
            if draft_moves:
                msg = _("Se encontraron uno o más movimientos sin asentar: \n")
                for move in draft_moves:
                    msg += "ID: %s, Date: %s, Number: %s, Ref: %s\n" % (
                        move.id,
                        move.date,
                        move.name,
                        move.ref,
                    )
                raise ValidationError(msg)
        return True

    def button_post(self):
        for closing in self:
            # move_ids keeps cancelled entries from earlier recalculations
            # around for audit (see account_fiscal_year_closing.py's
            # _moves_remove); action_post() on an already-cancelled move
            # raises, so only post the ones still active.
            closing.active_move_ids.action_post()
        res = super().button_post()
        self.filtered("lock_on_post")._lock_period()
        return res

    def _lock_period(self):
        """Set the company lock date for everyone to the end of the closing.

        The previous lock date is stored so that resetting the closing to
        draft can restore it. A lock date already at or after the end of the
        closing is left as it is.
        """
        for closing in self:
            company = closing.company_id
            previous = company.fiscalyear_lock_date
            if previous and previous >= closing.date_end:
                continue
            company.sudo().fiscalyear_lock_date = closing.date_end
            closing.write(
                {
                    "lock_date_before_post": previous,
                    "lock_date_set": closing.date_end,
                }
            )

    def button_cancel(self):
        """Hidden in the form: going back goes through 'Reset to Draft'.

        Still guarded for calls from code: it needs the reset permission and
        never applies to a posted closing.
        """
        self._check_reset_permission()
        if any(closing.state == "posted" for closing in self):
            raise UserError(
                _(
                    "A posted closing cannot be cancelled. Use 'Reset to "
                    "Draft' instead."
                )
            )
        return super().button_cancel()

    def button_recover(self):
        """Cancelled to draft also needs the reset permission."""
        self._check_reset_permission()
        return super().button_recover()

    def _check_reset_permission(self):
        if not self.env.user.has_group(
            "l10n_ve_account_fiscalyear_closing.group_fiscalyear_closing_reset"
        ):
            raise AccessError(
                _("You are not allowed to reset fiscal year closings to draft.")
            )

    def action_open_reset_to_draft(self):
        self.ensure_one()
        self._check_reset_to_draft()
        return {
            "name": _("Reset Closing to Draft"),
            "type": "ir.actions.act_window",
            "res_model": "account.fiscalyear.closing.reset.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_closing_id": self.id},
        }

    def _check_reset_to_draft(self):
        """Raise if a calculated or posted closing cannot go back to draft.

        Blocks when the user lacks the permission (accounting administrators
        have it through the group), when a later closing of the same company
        is posted, or when a lock date that the closing did not set covers
        its posted moves (a hard lock date can never be removed; a manual
        lock date must be moved back by hand first).
        """
        self._check_reset_permission()
        for closing in self:
            if closing.state not in ("calculated", "posted"):
                raise UserError(
                    _(
                        "Only calculated or posted closings can be reset to "
                        "draft. %(closing)s is neither.",
                        closing=closing.display_name,
                    )
                )
            if closing.state != "posted":
                # Nothing posted yet: no later closing or lock date can
                # depend on it.
                continue
            later = self.search(
                [
                    ("company_id", "=", closing.company_id.id),
                    ("state", "=", "posted"),
                    ("date_start", ">", closing.date_end),
                ]
                + closing._get_overlap_extra_domain(),
                order="date_start",
                limit=1,
            )
            if later:
                raise UserError(
                    _(
                        "The closing %(later)s is posted and comes after "
                        "%(closing)s. Reset it to draft first.",
                        later=later.display_name,
                        closing=closing.display_name,
                    )
                )
            moves = closing.active_move_ids.filtered(lambda m: m.state == "posted")
            if not moves:
                continue
            first_date = min(moves.mapped("date"))
            company = closing.company_id
            hard_lock = company.user_hard_lock_date
            if hard_lock and first_date <= hard_lock:
                raise UserError(
                    _(
                        "The company has a hard lock date (%(date)s) that "
                        "covers the moves of %(closing)s. A hard lock date "
                        "cannot be removed, so the closing cannot be reset "
                        "to draft.",
                        date=hard_lock,
                        closing=closing.display_name,
                    )
                )
            lock = company.fiscalyear_lock_date
            if closing._locked_by_itself():
                lock = closing.lock_date_before_post
            if lock and first_date <= lock:
                raise UserError(
                    _(
                        "The lock date for everyone (%(date)s) covers the "
                        "moves of %(closing)s and was not set by this "
                        "closing. Move the lock date back before "
                        "%(first_date)s and try again.",
                        date=lock,
                        closing=closing.display_name,
                        first_date=first_date,
                    )
                )

    def _locked_by_itself(self):
        """The company lock date is still the one this closing set."""
        self.ensure_one()
        return bool(
            self.lock_date_set
            and self.company_id.fiscalyear_lock_date == self.lock_date_set
        )

    def action_reset_to_draft(self, reason):
        """Take a calculated or posted closing back to draft.

        Posted moves are cancelled (kept for audit) and the others deleted,
        the lock date the closing set is restored, and the reason is logged
        in the chatter.
        """
        reason = (reason or "").strip()
        if not reason:
            raise UserError(_("Write the reason for resetting the closing to draft."))
        self._check_reset_to_draft()
        for closing in self:
            body = _("Closing reset to draft. Reason: %(reason)s", reason=reason)
            if closing._locked_by_itself():
                previous = closing.lock_date_before_post
                closing.company_id.sudo().fiscalyear_lock_date = previous
                body = Markup("%s<br/>%s") % (
                    body,
                    _(
                        "Lock date for everyone restored to %(date)s.",
                        date=previous or _("none"),
                    ),
                )
            closing._moves_remove()
            closing.write(
                {
                    "state": "draft",
                    "calculation_date": False,
                    "lock_date_before_post": False,
                    "lock_date_set": False,
                }
            )
            closing.message_post(body=body, subtype_xmlid="mail.mt_note")
        return True

    def _get_remaining_balance(self):
        """Balance left in the closed accounts for the period.

        Counts the closing's own moves even before they are posted. Returns
        (company currency, foreign currency); both are zero when the closing
        leaves every account at zero.
        """
        self.ensure_one()
        accounts = self.move_config_ids.mapping_ids.src_account_id
        if not accounts:
            return 0.0, 0.0
        [(balance, foreign)] = self.env["account.move.line"]._read_group(
            [
                ("company_id", "=", self.company_id.id),
                ("account_id", "in", accounts.ids),
                ("date", ">=", self.date_start),
                ("date", "<=", self.date_end),
                "|",
                ("parent_state", "=", "posted"),
                ("move_id", "in", self.active_move_ids.ids),
            ]
            + self._journal_filter(),
            aggregates=["balance:sum", "foreign_balance:sum"],
        )
        return balance or 0.0, foreign or 0.0

    def _post_result_summary(self, result, result_foreign):
        """Log the result of the period and what is left in the closed accounts.

        ``result`` is positive for a profit and negative for a loss.
        """
        self.ensure_one()
        currency = self.company_id.currency_id
        foreign_currency = self.company_id.foreign_currency_id

        def amounts(amount, foreign):
            text = format_amount(self.env, amount, currency)
            if foreign_currency:
                text += " / " + format_amount(self.env, foreign, foreign_currency)
            return text

        remaining, remaining_foreign = self._get_remaining_balance()
        label = (
            _("Profit of the period")
            if result >= 0
            else _("Loss of the period")
        )
        body = Markup("<p><b>%s: %s</b></p><p>%s</p><p>%s</p>") % (
            label,
            amounts(abs(result), abs(result_foreign)),
            _(
                "%(count)s closing moves against %(account)s.",
                count=len(self.active_move_ids),
                account=self._get_result_account().display_name,
            ),
            _(
                "Remaining balance in the closed accounts: %(amount)s",
                amount=amounts(remaining, remaining_foreign),
            ),
        )
        self.message_post(body=body, subtype_xmlid="mail.mt_note")

    # Todo el registro de las cuentas esta en esta funcion
    def calculate(self):
        # _check_fiscal_lock_date se hereda tal cual del modulo base
        # (account_fiscal_year_closing); solo se invoca aqui porque este
        # metodo redefine calculate() por completo, sin llamar a super().
        self._check_fiscal_lock_date()

        for closing in self:
            # dest_account y currencies deben calcularse por cada closing
            # usando closing.company_id: sobre un recordset multi-registro
            # (y potencialmente multi-compania) self.company_id no tiene
            # sentido, y self.env.company es la compania activa de sesion
            # del usuario, no necesariamente la del cierre que se procesa.
            dest_account = closing._get_result_account()
            if not dest_account:
                raise UserError(
                    _(
                        "No account of type 'Current Year Earnings' "
                        "(equity_unaffected) found configured for company "
                        "%(company)s. Configure the chart of accounts "
                        "before performing the fiscal closing."
                    )
                    % {"company": closing.company_id.display_name}
                )
            currencies = {
                "bsd_id": self.env.ref("base.VEF"),
                "foreign_currency": closing.company_id.foreign_currency_id,
            }

            # Perform checks, raise exception if check fails
            if closing.check_draft_moves:
                closing.draft_moves_check()

            skipped_accounts = self.env["account.account"]
            for config in closing.move_config_ids.filtered("enabled"):
                balances, mapped_accounts = closing._get_balances(config)
                accounts_with_balance = self.env["account.account"].browse(
                    {closing._balance_account_id(b) for b in balances}
                )
                skipped_accounts |= closing._create_closing_moves(
                    config, balances, dest_account, currencies
                )
                # Cuentas mapeadas que ni siquiera aparecen en "balances":
                # no tuvieron ninguna linea posteada en el periodo (distinto
                # de tener saldo 0 por movimientos que se cancelan entre si).
                skipped_accounts |= mapped_accounts - accounts_with_balance

            if skipped_accounts:
                closing.message_post(
                    body=_(
                        "Las siguientes cuentas mapeadas no generaron linea "
                        "de cierre por no tener saldo (en bolivares ni en "
                        "moneda alterna) en el periodo %(start)s - %(end)s: "
                        "%(accounts)s."
                    )
                    % {
                        "start": closing.date_start,
                        "end": closing.date_end,
                        "accounts": ", ".join(
                            "%s %s" % (a.code, a.name) for a in skipped_accounts
                        ),
                    }
                )

            # Sin esto, un cierre sin ninguna cuenta con saldo en el periodo
            # (o sin ninguna configuracion habilitada) pasaba a "calculated"
            # en silencio, con 0 asientos generados, indistinguible en la UI
            # de un cierre que si genero asientos. Se usa active_move_ids
            # (no move_ids) porque move_ids conserva para siempre los
            # asientos cancelados de recalculos anteriores de un cierre ya
            # posteado, asi que nunca queda vacio y esta validacion nunca
            # dispararia en ese escenario si se usara move_ids.
            if not closing.active_move_ids:
                raise UserError(
                    _(
                        "No fiscal closing entries were generated for "
                        "%(company)s between %(start)s and %(end)s: none of "
                        "the mapped accounts had a balance to close in that "
                        "period. Check the account mappings and the period "
                        "dates before calculating again."
                    )
                    % {
                        "company": closing.company_id.display_name,
                        "start": closing.date_start,
                        "end": closing.date_end,
                    }
                )

        return True

    def _get_balances(self, config):
        # src_account_id (id) es la fuente de verdad: src_accounts (codigo)
        # es ambiguo si hay cuentas duplicadas con el mismo codigo. Solo se
        # cae a codigo para mappings viejos sin src_account_id todavia.
        mapped_ids = config.mapping_ids.filtered("src_account_id").mapped(
            "src_account_id"
        )
        codes_without_id = config.mapping_ids.filtered(
            lambda m: not m.src_account_id
        ).mapped("src_accounts")
        src_accounts = mapped_ids
        if codes_without_id:
            src_accounts |= self.env["account.account"].search(
                [
                    ("company_ids", "in", [self.company_id.id]),
                    ("code", "in", codes_without_id),
                ],
                order="code ASC",
            )

        domain = [
            ("company_id", "=", self.company_id.id),
            ("account_id", "in", src_accounts.ids),
            ("date", ">=", self.date_start),
            ("date", "<=", self.date_end),
            ("move_id.state", "=", "posted"),
        ] + self._journal_filter()

        balances = self.env["account.move.line"].read_group(
            domain=domain,
            fields=["balance", "foreign_balance", "account_id"],
            groupby=["account_id"],
        )
        return balances, src_accounts

    @api.model
    def _balance_account_id(self, balance_dict):
        """Account id of a balance: read_group gives (id, name); extensions
        that build their own balances (e.g. per subsidiary) give the id."""
        account = balance_dict["account_id"]
        return account[0] if isinstance(account, (list, tuple)) else account

    def _create_closing_moves(self, config, balances, dest_account, currencies):
        """Create one closing move per balance; return the skipped accounts."""
        vals = []
        skipped_accounts = self.env["account.account"]
        for balance_dict in balances:
            move_vals = self._prepare_closing_move_vals(
                config, balance_dict, dest_account, currencies
            )
            if move_vals is None:
                skipped_accounts |= self.env["account.account"].browse(
                    self._balance_account_id(balance_dict)
                )
                continue
            vals.append(move_vals)
        self.env["account.move"].create(vals)
        return skipped_accounts

    def _prepare_closing_move_vals(self, config, balance_dict, dest_account, currencies):
        """Values of the closing move of one balance, or None to skip it.

        Extensions add their own values (e.g. the subsidiary of the move).
        """
        company_currency = self.company_id.currency_id
        foreign_currency = currencies.get("foreign_currency")
        balance = company_currency.round(balance_dict.get("balance", 0) or 0)
        foreign_balance = balance_dict.get("foreign_balance", 0) or 0
        if foreign_currency:
            foreign_balance = foreign_currency.round(foreign_balance)
        # Saltar solo si no hay nada que cerrar en NINGUNA moneda. En
        # bimoneda, una cuenta puede tener saldo real en bolivares sin
        # tener ningun movimiento en dolares (foreign_balance == 0) y
        # aun asi debe cerrarse; exigir foreign_balance != 0 la
        # descartaba por completo.
        if balance == 0 and foreign_balance == 0:
            return None
        return {
            "ref": config.name,
            "date": config.date,
            "fyc_id": self.id,
            "closing_type": config.move_type,
            "journal_id": config.journal_id.id,
            # manually_set_rate/foreign_rate/foreign_inverse_rate no se
            # setean: el foreign_balance de cada linea ya viene
            # extraido de los datos reales de account_move_line, no se
            # deriva ninguna tasa sintetica a partir de los totales.
            "line_ids": [
                (
                    0,
                    0,
                    {
                        "account_id": self._balance_account_id(balance_dict),
                        # amount_currency siempre en moneda de la
                        # compania: es el campo maestro, de ahi
                        # Odoo deriva debit/credit correctamente.
                        # No fijar "currency_id"/"amount_currency"
                        # explicitos dejaba que el asiento heredara
                        # la moneda del diario y Odoo recalculara
                        # amount_currency solo, a la tasa del dia
                        # del cierre (no la del periodo cerrado).
                        "currency_id": company_currency.id,
                        "amount_currency": -balance,
                        # foreign_balance (alterno) debe respetar el
                        # signo de amount_currency, no el suyo
                        # propio: aqui ambos se invierten igual.
                        "foreign_balance": -foreign_balance,
                        "not_foreign_recalculate": True,
                        "name": config.name,
                        "date": config.date,
                    },
                ),
                (
                    0,
                    0,
                    {
                        "account_id": dest_account.id,
                        "currency_id": company_currency.id,
                        "amount_currency": balance,
                        "foreign_balance": foreign_balance,
                        "not_foreign_recalculate": True,
                        "name": _("Result"),
                        "date": config.date,
                    },
                ),
            ],
        }


class AccountFiscalyearClosingMapping(models.Model):
    _inherit = "account.fiscalyear.closing.mapping"

    def move_line_prepare(self, account, account_lines, partner_id=False):
        self.ensure_one()
        move_line = {}
        balance = 0
        precision = self.env["decimal.precision"].precision_get("Account")
        description = self.name or account.name
        date = self.fyc_config_id.fyc_id.date_end
        rate = 1.0
        bsd_id = self.env.ref("base.VEF").id
        if self.fyc_config_id.move_type == "opening":
            date = self.fyc_config_id.fyc_id.date_opening
        if account_lines:
            debits = sum(account_lines.mapped("debit"))
            credits = sum(account_lines.mapped("credit"))
            foreign_debits = sum(account_lines.mapped("foreign_debit"))
            foreign_credits = sum(account_lines.mapped("foreign_credit"))

            balance = debits - credits
            foreign_balance = foreign_debits - foreign_credits
            # balance = sum(account_lines.mapped("debit")) - sum(account_lines.mapped("credit"))

            # foreign_balance = sum(account_lines.mapped("foreign_debit")) - sum(
            #     account_lines.mapped("foreign_credit")
            # )
            foreign_currency = account_lines[0].foreign_currency_id
            if not float_is_zero(balance, precision_digits=precision):
                rate = (
                    foreign_balance / balance
                    if balance > foreign_balance
                    else balance / foreign_balance
                )
                # for line in account_lines:
                # _logger.warning("NO ENTIENDO")
                #
                # line.move_id.write(
                #     {
                #         "manually_set_rate": True,
                #         "foreign_inverse_rate": rate
                #         if bsd_id == foreign_currency.id
                #         else 1 / rate,
                #         "foreign_rate": rate,
                #     }
                # )
                move_line = {
                    "account_id": account.id,
                    "debit": balance < 0 and -balance,
                    "credit": balance > 0 and balance,
                    "name": description,
                    "date": date,
                    "partner_id": partner_id,
                    "foreign_rate": rate,
                    "foreign_inverse_rate": (rate if bsd_id == foreign_currency.id else 1 / rate),
                }
            else:
                balance = 0
        return balance, move_line, abs(rate)

    def account_lines_get(self, account):
        self.ensure_one()
        start = self.fyc_config_id.fyc_id.date_start
        end = self.fyc_config_id.fyc_id.date_end
        company_id = self.fyc_config_id.fyc_id.company_id.id
        domain = [
            ("company_id", "=", company_id),
            # ("account_id", "=", account.id),
            ("date", ">=", start),
            ("date", "<=", end),
            ("move_id.state", "!=", "cancel"),
        ]
        return self.env["account.move.line"].read_group(
            domain=domain,
            fields=[
                "debit",
                "credit",
                "foreign_debit",
                "foreign_credit",
                "account_id",
            ],
            groupby=["account_id"],
        )

    def account_partners_get(self, account):
        self.ensure_one()
        start = self.fyc_config_id.fyc_id.date_start
        end = self.fyc_config_id.fyc_id.date_end
        company_id = self.fyc_config_id.fyc_id.company_id.id
        return self.env["account.move.line"].read_group(
            [
                ("company_id", "=", company_id),
                ("account_id", "=", account.id),
                ("date", ">=", start),
                ("date", "<=", end),
            ],
            ["partner_id", "credit", "debit"],
            ["partner_id"],
        )
