{
    "name": "Venezuela - POS (Punto de Venta)",
    "summary": """
        Módulo de POS (Punto de Venta) en Venezuela
    """,
    "license": "LGPL-3",
    "author": "binaural-dev",
    "support": "contacto@binaural.dev",
    "category": "Point of Sale",
    "website": "https://binauraldev.com/",
    "version": "20.0.1.0.14",
    # any module necessary for this one to work correctly
    "depends": [
        "base",
        "point_of_sale",
        "l10n_ve_rate",
        "l10n_ve_contact",
        "l10n_ve_stock",
        "l10n_ve_location",
        "l10n_ve_accountant",
        "l10n_ve_invoice",
        "account_debit_note",
    ],
    # always loaded
    "data": [
        "data/res_group.xml",
        "data/ir_config_parameter_data.xml",
        "views/pos_payment_method.xml",
        "views/pos_order.xml",
        "views/pos_order_debit_note.xml",
        "views/res_config_settings.xml",
        "views/pos_payment_views.xml",
        "views/pos_session_views.xml",
        "views/res_partner_views.xml",
        "views/report_saledetails.xml",
        "views/pos_order_report_views.xml",
        "security/res_group.xml",
        "wizard/payment_report.xml",
        "report/payment_report.xml",
        "report/pos_order_receipt.xml",
        'security/ir.access.csv',
    ],
    "images": ["static/description/icon.png"],
    "application": True,
    "pre_init_hook": "pre_init_hook",
    "assets": {
        "point_of_sale._assets_pos": [
            "l10n_ve_pos/static/src/**/**",
            "l10n_ve_pos/static/src/**/**/**/*",
            "l10n_ve_pos/static/src/overrides/models/payment_model.js",
            # Al final: sus parches se apoyan en los de overrides/.
            ("remove", "l10n_ve_pos/static/src/debit_note/**/*"),
            "l10n_ve_pos/static/src/debit_note/**/*",
        ],
        "web.assets_tests": [
            "l10n_ve_pos/static/tests/tours/**/*",
        ],
        "web.assets_unit_tests": [
            "l10n_ve_pos/static/tests/unit/**/*",
        ],
    },
    "installable": True,
    "binaural_migrated": True,
}
