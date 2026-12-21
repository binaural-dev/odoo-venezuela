from odoo import fields, models
from odoo.tools import SQL

BOLIVAR = "('VES', 'VEF')"
INCOME_ACCOUNT = (
    "l.account_id IN (SELECT r.account_id FROM res_company_donation_income_account_rel r "
    "WHERE r.company_id = m.company_id)"
)
EXPENSE_ACCOUNT = "a.account_type IN ('expense', 'expense_direct_cost', 'expense_depreciation')"


class DonationReport(models.Model):
    """Read-only report of the donations given and received: one row per
    product (goods) or per document (money, bank statement, donation sale).
    Each source has its own `_select_*`, `_from_*` and `_where_*`: a customer
    module adds a column to a source with `super()` (a dict of
    `column: sql expression`); the sources without it get NULL."""

    _name = "l10n_ve_donation.report"
    _description = "Donations Report"
    _auto = False
    _rec_name = "document"
    _order = "date desc, id"

    date = fields.Date(readonly=True)
    type = fields.Selection(
        [("outgoing", "Given"), ("incoming", "Received")], string="Type", readonly=True
    )
    form = fields.Selection(
        [("goods", "Goods"), ("money", "Money"), ("sale", "Donation Sale")],
        string="Form",
        readonly=True,
    )
    document = fields.Char(readonly=True)
    partner_id = fields.Many2one("res.partner", string="Contact", readonly=True)
    vat = fields.Char(string="Tax ID", readonly=True)
    reason = fields.Char(string="Reason or Reference", readonly=True)
    product_id = fields.Many2one("product.product", readonly=True)
    quantity = fields.Float(digits="Product Unit", readonly=True)
    uom_id = fields.Many2one("uom.uom", string="Unit", readonly=True)
    amount_bs = fields.Float(string="Amount in Bs", digits=(16, 2), readonly=True)
    rate = fields.Float(digits=(16, 4), aggregator="avg", readonly=True)
    amount_usd = fields.Float(string="Amount in USD", digits=(16, 2), readonly=True)
    account_id = fields.Many2one("account.account", string="Account", readonly=True)
    has_entry = fields.Boolean(string="With Entry", readonly=True)
    state = fields.Selection(
        [("valid", "Current"), ("reverted", "Reverted")], string="Status", readonly=True
    )
    company_id = fields.Many2one("res.company", readonly=True)

    @property
    def _table_sql(self):
        return SQL("(%s)", SQL(self._query()))

    def _query(self):
        sources = [
            (self._select_goods(), self._from_goods(), self._where_goods()),
            (self._select_goods_reversal(), self._from_goods_reversal(), self._where_goods()),
            (self._select_money(), self._from_money(), self._where_money()),
            (self._select_statement(), self._from_statement(), self._where_statement()),
            (self._select_sale(), self._from_sale(), self._where_sale()),
        ]
        columns = list(dict.fromkeys(column for select, _from, _where in sources for column in select))
        return " UNION ALL ".join(
            "SELECT {} FROM {} WHERE {}".format(
                ", ".join(f"{select.get(column, 'NULL')} AS {column}" for column in columns),
                from_,
                where,
            )
            for select, from_, where in sources
        )

    # ---- shared pieces

    def _amounts(self, company_amount, foreign_amount, rate, inverse_rate):
        """Bs, USD and rate columns. A company whose currency is not the
        bolivar has them inverted, as `_compute_donation_amounts`."""
        inverted = f"cc.name NOT IN {BOLIVAR}"
        return {
            "amount_bs": f"CASE WHEN {inverted} THEN {foreign_amount} ELSE {company_amount} END",
            "amount_usd": f"CASE WHEN {inverted} THEN {company_amount} ELSE {foreign_amount} END",
            "rate": f"CASE WHEN {inverted} THEN {inverse_rate} ELSE {rate} END",
        }

    def _vat(self, partner):
        """Tax ID with prefix of the commercial contact (`_get_donation_vat`)."""
        return f"""(
            SELECT CASE
                WHEN COALESCE(cp.vat, '') = '' THEN ''
                WHEN COALESCE(cp.prefix_vat, '') = '' THEN cp.vat
                ELSE cp.prefix_vat || '-' || cp.vat END
            FROM res_partner vp JOIN res_partner cp ON cp.id = vp.commercial_partner_id
            WHERE vp.id = {partner})"""

    def _from_company(self, alias):
        return f"""JOIN res_company co ON co.id = {alias}.company_id
            JOIN res_currency cc ON cc.id = co.currency_id"""

    def _lines(self, alias, condition):
        """Balances of the lines of the entry `m` that match `condition`, as
        one row (`balance`, `foreign_balance`, `account_id`), per document.
        shortcut: one account per document (the smallest id), upgrade if an entry
        splits a donation among several accounts."""
        return f"""JOIN LATERAL (
                SELECT SUM(l.balance) AS balance, SUM(l.foreign_balance) AS foreign_balance,
                    MIN(l.account_id) AS account_id
                FROM account_move_line l JOIN account_account a ON a.id = l.account_id
                WHERE l.move_id = m.id AND {condition}
            ) {alias} ON TRUE"""

    def _donor(self):
        """Contact of a donation received (`_get_donation_counterparty`)."""
        return """COALESCE(NULLIF(m.partner_id, co.partner_id), (
                SELECT l.partner_id FROM account_move_line l
                WHERE l.move_id = m.id AND l.partner_id IS NOT NULL
                    AND l.partner_id <> co.partner_id
                ORDER BY l.id LIMIT 1))"""

    def _entry_state(self):
        return """CASE WHEN m.reversed_entry_id IS NOT NULL OR EXISTS (
                SELECT 1 FROM account_move rv
                WHERE rv.reversed_entry_id = m.id AND rv.state = 'posted'
            ) THEN 'reverted' ELSE 'valid' END"""

    # ---- goods: delivery and reception of a donation picking

    def _select_goods(self):
        # Rate of the first posted valuation entry; without it, the rate of the
        # day of the transfer in local time (as `_get_donation_picking_amounts`).
        # shortcut: the rate of the company currency is taken as 1, as in a normal base.
        value = "ABS(sm.value)"
        rate = f"""COALESCE(e.foreign_rate, CASE WHEN cc.name IN {BOLIVAR}
            THEN 1.0 / NULLIF(rt.rate, 0) ELSE rt.rate END, 0)"""
        inverse_rate = "COALESCE(e.foreign_inverse_rate, rt.rate, 0)"
        return {
            "id": "sm.id * 2",
            "date": "(p.date_done AT TIME ZONE 'UTC' AT TIME ZONE 'America/Caracas')::date",
            "type": "pt.code",
            "form": "'goods'",
            "document": "p.name",
            "partner_id": "p.partner_id",
            "vat": self._vat("p.partner_id"),
            "reason": "p.donation_reason",
            "product_id": "sm.product_id",
            "quantity": """(SELECT SUM(sml.quantity_product_uom) FROM stock_move_line sml
                WHERE sml.move_id = sm.id)""",
            "uom_id": "tmpl.uom_id",
            **self._amounts(value, f"{value} * {inverse_rate}", rate, inverse_rate),
            "account_id": "COALESCE(src.valuation_account_id, dst.valuation_account_id)",
            "has_entry": "sm.account_move_id IS NOT NULL",
            "state": """CASE WHEN EXISTS (
                SELECT 1 FROM account_move rv
                WHERE rv.reversed_entry_id = sm.account_move_id AND rv.state = 'posted'
            ) THEN 'reverted' ELSE 'valid' END""",
            "company_id": "sm.company_id",
        }

    def _from_goods(self):
        return f"""stock_move sm
            JOIN stock_picking p ON p.id = sm.picking_id
            JOIN stock_picking_type pt ON pt.id = p.picking_type_id
            JOIN product_product pp ON pp.id = sm.product_id
            JOIN product_template tmpl ON tmpl.id = pp.product_tmpl_id
            LEFT JOIN stock_location src ON src.id = sm.location_id
            LEFT JOIN stock_location dst ON dst.id = sm.location_dest_id
            {self._from_company("sm")}
            LEFT JOIN LATERAL (
                SELECT am.foreign_rate, am.foreign_inverse_rate
                FROM stock_move sm2 JOIN account_move am ON am.id = sm2.account_move_id
                WHERE sm2.picking_id = sm.picking_id AND am.state = 'posted'
                ORDER BY am.id LIMIT 1
            ) e ON TRUE
            LEFT JOIN LATERAL (
                SELECT cr.rate FROM res_currency_rate cr
                WHERE cr.currency_id = co.foreign_currency_id AND cr.company_id = sm.company_id
                    AND cr.name <= (p.date_done AT TIME ZONE 'UTC' AT TIME ZONE 'America/Caracas')::date
                ORDER BY cr.name DESC LIMIT 1
            ) rt ON TRUE"""

    def _where_goods(self):
        # A reception only is a donation when the company has received donations accounts.
        return """sm.state = 'done' AND p.is_donation AND p.sale_id IS NULL AND (
                pt.code = 'outgoing' OR (pt.code = 'incoming' AND EXISTS (
                    SELECT 1 FROM res_company_donation_income_account_rel r
                    WHERE r.company_id = sm.company_id)))"""

    def _select_goods_reversal(self):
        """Reversal of the valuation entry of a goods row: the same row with the
        amounts and the quantity negative, on the date and with the name of the
        reversal entry, so a period adds up as the general ledger does.
        shortcut: the id packs the reversal and the move (`rv.id` below ~4M keeps
        it under 2^53), upgrade if the ids of the entries grow past that."""
        select = self._select_goods()
        negative = {
            column: f"-({select[column]})" for column in ("amount_bs", "amount_usd", "quantity")
        }
        return {
            **select, **negative,
            "id": "rv.id::bigint * 2000000000 + sm.id",
            "date": "rv.date",
            "document": "rv.name",
            "state": "'reverted'",
        }

    def _from_goods_reversal(self):
        return f"""{self._from_goods()}
            JOIN account_move rv ON rv.reversed_entry_id = sm.account_move_id AND rv.state = 'posted'"""

    # ---- money: manual entries, given (expense accounts) and received (income accounts)

    def _select_money(self):
        received = "di.account_id IS NOT NULL"
        partner = f"CASE WHEN {received} THEN {self._donor()} ELSE NULLIF(m.partner_id, co.partner_id) END"
        sign = f"CASE WHEN {received} THEN -1 ELSE 1 END"
        return {
            "id": "m.id * 2 + 1",
            "date": "m.date",
            "type": f"CASE WHEN {received} THEN 'incoming' ELSE 'outgoing' END",
            "form": "'money'",
            "document": "m.name",
            "partner_id": partner,
            "vat": self._vat(f"({partner})"),
            "reason": "m.ref",
            **self._amounts(
                f"{sign} * COALESCE(di.balance, dx.balance)",
                f"{sign} * COALESCE(di.foreign_balance, dx.foreign_balance)",
                "m.foreign_rate",
                "m.foreign_inverse_rate",
            ),
            "account_id": "COALESCE(di.account_id, dx.account_id)",
            "has_entry": "TRUE",
            "state": self._entry_state(),
            "company_id": "m.company_id",
        }

    def _from_money(self):
        return f"""account_move m
            {self._from_company("m")}
            {self._lines("di", INCOME_ACCOUNT)}
            {self._lines("dx", EXPENSE_ACCOUNT)}"""

    def _where_money(self):
        # Not the valuation entry of a picking, nor the reversal of one (its
        # picking is the row). The reversal of a statement entry is money.
        return """m.move_type = 'entry' AND m.state = 'posted' AND m.is_donation
            AND m.statement_line_id IS NULL
            AND NOT EXISTS (
                SELECT 1 FROM stock_move sm WHERE sm.account_move_id IN (m.id, m.reversed_entry_id))
            AND (di.account_id IS NOT NULL OR dx.account_id IS NOT NULL)"""

    # ---- bank statement line reconciled against a received donations account

    def _select_statement(self):
        return {
            "id": "m.id * 2 + 1",
            "date": "m.date",
            "type": "'incoming'",
            "form": "'money'",
            "document": "m.name",
            "partner_id": self._donor(),
            "vat": self._vat(f"({self._donor()})"),
            "reason": "m.ref",
            **self._amounts("-di.balance", "-di.foreign_balance", "m.foreign_rate", "m.foreign_inverse_rate"),
            "account_id": "di.account_id",
            "has_entry": "TRUE",
            "state": self._entry_state(),
            "company_id": "m.company_id",
        }

    def _from_statement(self):
        return f"""account_move m
            {self._from_company("m")}
            {self._lines("di", INCOME_ACCOUNT)}"""

    def _where_statement(self):
        return """m.move_type = 'entry' AND m.state = 'posted' AND m.is_donation
            AND m.statement_line_id IS NOT NULL AND di.account_id IS NOT NULL"""

    # ---- donation sale: the invoice and its automatic credit note are one row

    def _select_sale(self):
        return {
            "id": "m.id * 2 + 1",
            "date": "m.date",
            "type": "'outgoing'",
            "form": "'sale'",
            "document": "i.name || ', ' || m.name",
            "partner_id": "m.partner_id",
            "vat": self._vat("m.partner_id"),
            "reason": "i.ref",
            **self._amounts("ds.balance", "ds.foreign_balance", "m.foreign_rate", "m.foreign_inverse_rate"),
            "account_id": "ds.account_id",
            "has_entry": "TRUE",
            "state": "'valid'",
            "company_id": "m.company_id",
        }

    def _from_sale(self):
        # The base of the credit note on the donation account (the tax is netted).
        return f"""account_move m
            JOIN account_move i ON i.id = m.reversed_entry_id
            {self._from_company("m")}
            {self._lines("ds", "l.display_type = 'product' AND l.account_id = co.donation_account_id")}"""

    def _where_sale(self):
        return """m.move_type = 'out_refund' AND m.state = 'posted' AND m.is_donation
            AND i.move_type = 'out_invoice' AND i.is_donation AND ds.account_id IS NOT NULL"""
