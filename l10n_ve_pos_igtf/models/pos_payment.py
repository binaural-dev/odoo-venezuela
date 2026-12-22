from odoo import fields, models


class PosPayment(models.Model):
    _inherit = "pos.payment"

    include_igtf = fields.Boolean()
    igtf_amount = fields.Float()
    foreign_igtf_amount = fields.Float()
    # IGTF del pago en la moneda de la COMPAÑÍA (Bs.), firmado como
    # `igtf_amount`. Solo lo llena el PdV en cajas cuya moneda no es la de la
    # compañía, donde el IGTF se calcula en Bs. igual que la máquina fiscal
    # (tarea 88203). 0 = «no calculado en Bs.»: el asiento convierte
    # `igtf_amount` con la tasa del pago, como siempre.
    company_igtf_amount = fields.Float(string="IGTF Amount in Company Currency")

    # NO declarar include_igtf / igtf_amount / foreign_igtf_amount /
    # company_igtf_amount en
    # _load_pos_data_fields: los volvería campos REACTIVOS y update_igtf() los
    # reescribe en cada recálculo, marcando los pagos `_dirty` y colgando el
    # POS en un bucle de render/sync. Los inyecta `PosOrder.serializeForORM`
    # (order_model.js) en los comandos de payment_ids, porque las líneas hijas
    # se serializan por recursión directa (``deepSerialization``) y nunca pasan
    # por el `serializeForORM` del modelo JS de pos.payment.
