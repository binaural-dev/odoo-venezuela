from odoo import api, fields, models, _
from odoo.tools import SQL


class RetentionLineReport(models.Model):
    _name = "retention.line.report"
    _description = "Retention Analysis Report"
    _auto = False
    _rec_name = "number_count"
    _order = "number_count"

    number_count = fields.Integer()
    year = fields.Char()
    month = fields.Char()
    voucher = fields.Char(string="Voucher Number")
    vat = fields.Char()
    partner = fields.Char()
    invoice_number = fields.Char()
    invoice_correlative = fields.Char()
    retention_date = fields.Date()
    retention_date_accounting = fields.Date()
    raw_aliquot = fields.Char()
    aliquot = fields.Char(compute="_compute_percentages")
    # Importes monetarios anclados a `currency_id`, que la consulta rellena
    # con la moneda en la que efectivamente vienen. Eran `fields.Float()`
    # pelados, sin `digits` y sin moneda, y la MISMA columna traia importes en
    # moneda de compania o en divisa segun `use_foreign_currency`: un numero en
    # pantalla que no decia en que moneda estaba, y que cambiaba de moneda
    # segun la compania desde la que se mirara.
    currency_id = fields.Many2one("res.currency", string="Currency", readonly=True)
    iva_amount = fields.Monetary(currency_field="currency_id")
    invoice_amount = fields.Monetary(currency_field="currency_id")
    raw_retention_percentage = fields.Char()
    retention_percentage = fields.Char(compute="_compute_percentages")
    retention_amount = fields.Monetary(currency_field="currency_id")
    state = fields.Char()
    state_show = fields.Char(string="State")
    type = fields.Char()
    type_show = fields.Char(string="Type")
    type_retention = fields.Selection(
        [
            ("iva", "IVA"),
            ("stamp", "Stamp Tax 1x1000"),
            ("social_resp", "Social Responsibility"),
        ],
        string="Retention Type",
    )

    @property
    def _table_sql(self) -> SQL:
        return SQL("(%s)", SQL(self._query()))

    def _query(self):
        return f"""
            SELECT {self._select()}
            FROM {self._from()}
            WHERE {self._where()}
        """

    def _select(self):
        base_vef_id = self.env["ir.model.data"]._xmlid_to_res_id(
            "base.VEF", raise_if_not_found=False
        )
        use_foreign_currency = self.env.company.currency_id.id != base_vef_id
        # La moneda viaja junto a los importes: si la consulta cambia de
        # columnas, cambia tambien de moneda, y las dos cosas tienen que
        # decidirse en el mismo sitio o vuelven a divergir.
        amounts_query = """
            rl.iva_amount AS iva_amount,
            rl.invoice_amount AS invoice_amount,
            rl.retention_amount AS retention_amount,
            r.company_currency_id AS currency_id,
        """
        if use_foreign_currency:
            amounts_query = """
                rl.foreign_iva_amount AS iva_amount,
                rl.foreign_invoice_amount AS invoice_amount,
                rl.foreign_retention_amount AS retention_amount,
                r.foreign_currency_id AS currency_id,
            """

        return (
            """
                rl.id,
                row_number() OVER () AS number_count,
                EXTRACT(YEAR FROM r.date)::VARCHAR AS year,
                EXTRACT(MONTH FROM r.date)::VARCHAR AS month,
                r.number AS voucher,
                CONCAT(p.prefix_vat, '-', p.vat) AS vat,
                p.name AS partner,
                i.name AS invoice_number,
                i.correlative AS invoice_correlative,
                r.date_accounting AS retention_date_accounting,
                r.date AS retention_date,
                rl.aliquot::VARCHAR AS raw_aliquot,
                CASE
                    WHEN r.type_retention = 'iva' THEN w.value::VARCHAR
                END AS raw_retention_percentage,
                r.type_retention AS type_retention,"""
            + amounts_query
            + """
                r.state AS state,
                r.type AS type,
                (
                    CASE
                        WHEN r.state = 'draft' THEN 'Borrador'
                        WHEN r.state = 'emitted' THEN 'Emitido'
                        WHEN r.state = 'cancel' THEN 'Anulado'
                    END
                ) AS state_show,
                (
                    CASE
                        WHEN r.type = 'out_invoice' THEN 'Factura de Cliente'
                        WHEN r.type = 'in_invoice' THEN 'Factura de Proveedor'
                    END
                ) AS type_show
            """
        )

    def _from(self):
        return """
            account_retention r
            JOIN account_retention_line rl ON r.id = rl.retention_id
            JOIN account_move i ON rl.move_id = i.id
            JOIN res_partner p ON r.partner_id = p.id
            JOIN res_company co ON co.id = r.company_id
            JOIN res_partner cp ON cp.id = CASE
                WHEN r.type IN (
                    'out_invoice', 'out_refund', 'out_debit', 'out_contingence'
                )
                THEN co.partner_id
                ELSE p.commercial_partner_id
            END
            LEFT JOIN account_withholding_type w ON cp.withholding_type_id = w.id
        """

    def _where(self):
        return """
            r.type_retention IN ('iva', 'stamp', 'social_resp')
            AND (r.type_retention != 'iva' OR w.id IS NOT NULL)
        """

    @api.depends("raw_aliquot", "raw_retention_percentage", "type_retention")
    def _compute_percentages(self):
        for record in self:
            # The stamp tax rate is per thousand; the others, percentages.
            unit = "‰" if record.type_retention == "stamp" else "%"
            record.aliquot = f"{record.raw_aliquot}{unit}"
            record.retention_percentage = (
                f"{record.raw_retention_percentage}%"
                if record.raw_retention_percentage
                else ""
            )
