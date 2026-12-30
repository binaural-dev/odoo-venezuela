from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    invoice_print_type = fields.Selection(
        selection=[("free", "Forma Libre"), ("fiscal", "Máquina Fiscal")],
        string="Tipo de Impresión de Factura",
        default="free",
    )

    mf_flag_21 = fields.Selection(
        selection=[
            ("00", "00 - Estándar (8+2 enteros, 5+3 cantidad)"),
            ("01", "01 - Precisión decimal (7+3 enteros, 5+3 cantidad)"),
            ("02", "02 - Alta precisión (6+4 enteros, 5+3 cantidad)"),
            ("30", "30 - Montos grandes (14+2 enteros, 14+3 cantidad)"),
        ],
        string="Flag 21 - Formato de Números (MF)",
        default="00",
        help="Formato numérico configurado en la impresora fiscal TFHKA. "
        "Usado por la impresión fiscal Web Serial desde Facturación/Contabilidad.",
    )

    mf_unpaid_balance = fields.Selection(
        selection=[
            ("print", "Print: the balance goes out as payment method 01"),
            ("block", "Do not print until fully paid"),
        ],
        string="Invoices Not Fully Paid (Fiscal Printer)",
        default="print",
        required=True,
        help="The fiscal printer only closes the document when the payments cover the total. "
        "\"Print\" sends the unpaid balance as payment method 01, as before (\"Efectivo 1\" by "
        "default; it can be renamed on the printer with PE). \"Do not print\" refuses to print "
        "an invoice or debit note with a balance, also on credit: it is printed once it is "
        "paid. Credit notes are not blocked.",
    )
    
    def _mf_price_digits(self):
        """Decimals of the unit price the fiscal machine prints (Flag 21)."""
        self.ensure_one()
        return {"01": 3, "02": 4}.get(self.mf_flag_21, 2)

