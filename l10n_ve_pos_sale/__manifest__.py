{
    "name": "Venezuela - Reporte de Ventas con POS en moneda foránea",
    "summary": "Completa el reporte de Análisis de Ventas en moneda foránea para líneas del POS y enlaza la orden de venta, su factura del POS y los pagos del POS.",
    "license": "LGPL-3",
    "description": "Puentea l10n_ve_sale y l10n_ve_pos para que las líneas de venta originadas en el Punto de Venta también aporten foreign_currency_id, foreign_untaxed_total y foreign_total_billed al reporte sale.report (pivot de Análisis de Ventas). Además da trazabilidad cuando la orden de venta se cobra y factura en el POS: botón Facturas en la orden de venta, botón Órdenes de venta y botón Pagos del PdV en la factura.",
    "author": "Binauraldev",
    "website": "https://binauraldev.com/",
    "category": "Sales/Sales",
    "version": "20.0.1.0.1",
    "depends": [
        "l10n_ve_sale",
        "l10n_ve_pos",
        "pos_sale",
    ],
    "auto_install": True,
    "images": ["static/description/icon.png"],
    "data": [
        "views/account_move_views.xml",
    ],
    "installable": True,
    "binaural_migrated": True,
}
