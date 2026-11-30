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
            ("print", "Imprimir: el saldo sale por el medio de pago 01"),
            ("block", "No imprimir hasta que esté pagada"),
        ],
        string="Facturas sin pagar completas (MF)",
        default="print",
        required=True,
        help="La máquina fiscal solo cierra el documento si los pagos cubren el total. "
        "«Imprimir» manda el saldo sin pagar por el medio de pago 01, como hasta ahora "
        "(«Efectivo 1» de fábrica; su nombre se puede cambiar en la máquina con PE). "
        "«No imprimir» rechaza imprimir una factura o nota de débito con saldo, también "
        "a crédito: se imprime cuando esté pagada. Las notas de crédito no se bloquean.",
    )
