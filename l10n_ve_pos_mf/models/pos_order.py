from odoo import models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

import logging

_logger = logging.getLogger(__name__)


class PosOrderInherit(models.Model):
    _inherit = "pos.order"

    mf_reportz = fields.Char(string="Codigo de reporte Z", default=False, copy=False, readonly=True)
    fiscal_machine = fields.Char(
        string="Serial de Maquina fiscal", default=False, copy=False, readonly=True
    )
    mf_invoice_number = fields.Char(
        string="Sequencia en maquina fiscal", default=False, copy=False, readonly=True
    )

    @api.model
    def create_from_ui(self, orders, draft=False):
        # generate_pdf=False: la factura fiscal se imprime vía Web Serial API
        # directo en la máquina fiscal, no depende del PDF/envío automático
        # que genera point_of_sale._generate_pos_order_invoice() (wkhtmltopdf).
        # El PDF sigue disponible bajo demanda (Contabilidad/portal) si alguien
        # lo abre o descarga; solo se deja de generar/enviar de forma eager en
        # cada venta. Aplica a todos los clientes con máquina fiscal.
        return super(
            PosOrderInherit, self.with_context(generate_pdf=False)
        ).create_from_ui(orders, draft=draft)

    def get_order_by_uid(self, uid):
        orders = self.env["pos.order"].search([("pos_reference", "ilike", uid)])
        if not orders:
            return []

        result = orders.read([
            "pos_reference",
            "date_order",
            "fiscal_machine",
            "mf_invoice_number",
            "mf_reportz",
        ])

        for values, order in zip(result, orders):
            values["payment_lines"] = [
                {
                    "payment_method_code": payment.payment_method_id.code_fiscal_printer,
                    "payment_method_name": payment.payment_method_id.name,
                    "amount": payment.amount,
                }
                for payment in order.payment_ids
                if payment.payment_method_id
            ]

        return result

    @api.model
    def _order_fields(self, ui_order):
        res = super()._order_fields(ui_order)
        res["fiscal_machine"] = ui_order.get("fiscal_machine", False)
        res["mf_invoice_number"] = ui_order.get("mf_invoice_number", False)
        res["mf_reportz"] = ui_order.get("mf_reportz", False)
        return res

    def _export_for_ui(self, order):
        res = super()._export_for_ui(order)
        res["fiscal_machine"] = order.fiscal_machine
        res["mf_invoice_number"] = order.mf_invoice_number
        res["mf_reportz"] = order.mf_reportz
        return res

    @api.model
    def _load_pos_data_fields(self, config):
        fields = list(super()._load_pos_data_fields(config))
        extra_fields = ["fiscal_machine", "mf_invoice_number", "mf_reportz"]
        for field_name in extra_fields:
            if field_name not in fields:
                fields.append(field_name)
        return fields

    def _prepare_invoice_vals(self):
        self.ensure_one()
        res = super()._prepare_invoice_vals()
        res["cashbox_id"] = self.config_id.id
        res["mf_serial"] = self.fiscal_machine
        res["mf_invoice_number"] = self.mf_invoice_number
        res["mf_reportz"] = self.mf_reportz
        # DEPRECATED: res["iot_mf"] = self.config_id.iface_fiscal_data_module.id
        # Ya no usamos IoT Box, la máquina fiscal se conecta vía Web Serial API
        return res

    def write_mf_invoice_data(self, mf_invoice_number, fiscal_machine, mf_reportz=False):
        """Persiste los datos de impresion fiscal (mf_invoice_number,
        fiscal_machine, mf_reportz) en el pedido y los propaga al
        account.move asociado (si existe).

        Caso de uso: "Imprimir pedido pendiente" desde el TicketScreen. El
        pedido ya fue validado/sincronizado (y su factura contable, si
        aplica, ya se creo) pero la impresion fiscal se omitio o fallo en
        su momento. Al imprimirlo despues, hay que actualizar tanto el
        pedido como la factura contable ya existente con los datos
        fiscales resultantes.

        Se usa sudo() porque estos campos son readonly=True a nivel de
        modelo (solo deben poblarse mediante el flujo de impresion fiscal,
        nunca editados manualmente por el usuario) y un write() normal
        desde el ORM del frontend los ignora silenciosamente.

        :return: dict con "success" y "account_move_updated" (bool)
        """
        self.ensure_one()
        vals = {
            "mf_invoice_number": mf_invoice_number,
            "fiscal_machine": fiscal_machine,
            "mf_reportz": mf_reportz,
        }
        self.sudo().write(vals)

        account_move_updated = False
        if self.account_move:
            self.account_move.sudo().write({
                "mf_invoice_number": mf_invoice_number,
                "mf_serial": fiscal_machine,
                "mf_reportz": mf_reportz,
            })
            account_move_updated = True
        else:
            _logger.warning(
                "write_mf_invoice_data: pos.order %s no tiene account_move asociado, "
                "no se propagaron los datos fiscales a la factura contable.",
                self.id,
            )

        return {
            "success": True,
            "account_move_updated": account_move_updated,
        }

    @api.model
    def _check_invalid_quantity_lines(self, orders):
        """Rechaza órdenes del PdV con líneas en cantidad inválida.

        Es inválida una línea en cantidad 0, de cualquier producto, y una
        línea con menos de 1 (pero más de 0) de un producto que se vende por
        unidades. Una línea en 0 no se cobra ni mueve inventario en Odoo, pero
        si llega a la máquina fiscal se factura como una unidad y descuadra el
        Reporte Z contra el detalle de ventas (ticket 16793, Diesel Chacao,
        orden Tienda/0211). Las cantidades negativas (devoluciones) y las
        fracciones de peso, volumen, etc. se aceptan.
        """
        precision = self.env["decimal.precision"].precision_get("Product Unit of Measure")
        unit_category = self.env.ref("uom.product_uom_categ_unit", raise_if_not_found=False)
        products = []
        for order in orders or []:
            for line in (order.get("data") or {}).get("lines") or []:
                vals = line[2] if isinstance(line, (list, tuple)) and len(line) > 2 else line
                if not isinstance(vals, dict):
                    continue
                qty = vals.get("qty") or 0.0
                product = self.env["product.product"].browse(vals.get("product_id")).exists()
                is_zero = float_is_zero(qty, precision_digits=precision)
                below_one_unit = (
                    unit_category
                    and product.uom_id.category_id == unit_category
                    and 0 < qty < 1
                )
                if is_zero or below_one_unit:
                    name = vals.get("full_product_name") or product.display_name or _("(sin nombre)")
                    products.append("%s (%s)" % (name, qty))
        if products:
            raise UserError(_(
                "La orden tiene productos con una cantidad inválida: %s.\n"
                "La cantidad debe ser 1 o mayor. Elimine esas líneas o corrija la "
                "cantidad antes de validar.",
                ", ".join(products),
            ))

    @api.model
    def validate_order_dry_run(self, orders):
        self._check_invalid_quantity_lines(orders)
        session_id = False
        if orders and isinstance(orders, list):
            session_id = orders[0].get('data', {}).get('pos_session_id')

        sequence = False
        last_next_number = False

        if session_id:
            session = self.env['pos.session'].browse(session_id)
            
            sequence = session.config_id.sequence_id

        if sequence:
            last_next_number = sequence.number_next_actual

        self.env.cr.execute('SAVEPOINT pos_dry_run')

        try:
            # create_from_ui ya fuerza generate_pdf=False (ver override arriba),
            # así que este pase de prueba tampoco genera/envía el PDF.
            self.create_from_ui(orders)
        except Exception as e:
            self.env.cr.execute('ROLLBACK TO SAVEPOINT pos_dry_run')
            if sequence and last_next_number:
                sequence.sudo().write({'number_next_actual': last_next_number})
            raise e
                
        self.env.cr.execute('ROLLBACK TO SAVEPOINT pos_dry_run')
        if sequence and last_next_number:
            sequence.sudo().write({'number_next_actual': last_next_number})
                
        return True
