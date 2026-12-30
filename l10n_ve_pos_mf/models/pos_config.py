from odoo import models, fields, api, _

class PosConfigInherit(models.Model):
    _inherit = "pos.config"

    # Campos de configuración de la máquina fiscal (Web Serial API)
    serial_machine = fields.Char(
        string="Serial de Máquina Fiscal",
        help="Serial de la impresora fiscal conectada (se llena automáticamente)"
    )
    
    flag_21 = fields.Selection(
        [
            ('00', 'Estándar (8+2 enteros, 5+3 cantidad)'),
            ('01', 'Precisión decimal (7+3 enteros, 5+3 cantidad)'),
            ('02', 'Alta precisión (6+4 enteros, 5+3 cantidad)'),
            ('30', 'Montos grandes (14+2 enteros, 14+3 cantidad)')
        ],
        string="Flag 21 - Formato de Números",
        default='00',
        required=True,
        help="Determina el formato de números en la impresora fiscal TFHKA.\n"
             "00 = Estándar (la mayoría de impresoras)\n"
             "30 = Para montos muy grandes (empresas grandes)"
    )
    
    traditional_line = fields.Boolean(
        string="Línea Tradicional",
        default=False,
        help="Activar si la impresora usa formato de línea tradicional"
    )
    
    has_cashbox = fields.Boolean(
        string="Tiene Gaveta de Efectivo",
        default=True,
        help="Si está activado, la gaveta se abrirá automáticamente al cobrar en efectivo"
    )
    
    # Campos de configuración general
    access_button_mf = fields.Boolean(
        string="Mostrar Botón de Conexión MF",
        default=True
    )
    
    message_in_head = fields.Boolean(
        string="Mensaje en Encabezado",
        default=False
    )

    enable_auto_sync = fields.Boolean(
        string="Habilitar Sincronización Automática",
        default=True,
        help="Si está activo, sincroniza automáticamente pedidos offline en segundo plano"
    )

    auto_sync_interval = fields.Integer(
        string="Intervalo de Sincronización (segundos)",
        default=60,
        help="Intervalo en segundos para sincronizar pedidos offline con Odoo"
    )
    
    mf_skip_invoice_pdf = fields.Boolean(
        string="Omitir PDF de Factura",
        default=True,
        help="Si está activo, no genera ni descarga el PDF de la factura al validar un pedido fiscal"
    )
    
    mf_unit_base = fields.Boolean(
        string="IVA incluido como la máquina fiscal",
        compute="_compute_mf_unit_base",
        help="Las órdenes con IVA incluido de esta caja se valoran como las "
        "imprime la máquina fiscal: base de cada unidad a 4 decimales por la cantidad.",
    )

    @api.depends("company_id.currency_id", "currency_id", "access_button_mf")
    def _compute_mf_unit_base(self):
        """Cajas en Bs de una compañía en Bs que imprimen por máquina fiscal.

        Con este módulo el comprobante de toda caja sale por la MF, salvo:
        - el autopago sin máquina (`access_button_mf` apagado);
        - una caja con facturación digital (`digital_invoice_enabled`, de
          `binaural_unidigital_pos`), que nunca imprime por la MF.

        No depende de que la máquina esté conectada: el total no puede cambiar
        al enchufarla, y un pedido pendiente se imprime después con los montos
        con que se cobró. Una caja en otra moneda queda fuera: cobra en la suya
        y solo convierte a Bs. Sin almacenar: no necesita columna.
        """
        vef = self.env.ref("base.VEF")
        for config in self:
            config.mf_unit_base = (
                config.company_id.currency_id == vef
                and config.currency_id == vef
                and config.access_button_mf
                and not ("digital_invoice_enabled" in config._fields and config.digital_invoice_enabled)
            )

    @api.model
    def _load_pos_data_fields(self, config):
        """Exponer campos de configuración fiscal al frontend POS"""
        fields_list = list(super()._load_pos_data_fields(config))
        # Si el core devuelve [] significa "todos los campos"
        if not fields_list:
            return fields_list
        
        fiscal_fields = [
            'serial_machine',
            'flag_21',
            'traditional_line',
            'has_cashbox',
            'access_button_mf',
            'message_in_head',
            'enable_auto_sync',
            'auto_sync_interval',
            'mf_skip_invoice_pdf',
            'mf_unit_base',
        ]
        
        for field_name in fiscal_fields:
            if field_name not in fields_list:
                fields_list.append(field_name)
        
        return fields_list
