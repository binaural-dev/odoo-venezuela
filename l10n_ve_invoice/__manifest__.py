{
    "name": "Venezuela - Facturación",
    "summary": """
        Módulo de Facturación Venezuela
    """,
    "version": "19.0.1.0.45",
    "license": "LGPL-3",
    "author": "binaural-dev",
    "website": "https://binauraldev.com/",
    "category": "Accounting/Localizations/Account Chart",
    "depends": [
        "l10n_ve_rate",
        "l10n_ve_base",
        "l10n_ve_accountant",
        "l10n_ve_contact",
        "od_journal_sequence",
        "account_debit_note",
    ],
    "data": [
        "security/l10n_ve_invoice_groups.xml",
        "security/ir.model.access.csv",
        "security/ir_rule.xml",
        "data/account_data.xml",
        "data/invoice_free_form_paperformat.xml",
        "data/fiscal_books_paperformat.xml",
        "report/report_ir_actions_report.xml",
        "report/report_invoice_free_form.xml",
        "report/report_invoice_debit_note_title.xml",
        "report/report_fiscal_books.xml",
        "views/account_move.xml",
        "views/account_journal_views.xml",
        "views/res_config_settings.xml",
        "views/menu.xml",
        "wizard/accounting_reports_views.xml",
        "views/account_debit_note_view.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "l10n_ve_invoice/static/src/js/**/*.js",
        ],
        "web.assets_unit_tests": [
            "l10n_ve_invoice/static/tests/unit/**/*.js",
        ],
    },
    "images": ["static/description/icon.png"],
    "application": True,
    "pre_init_hook": "pre_init_hook",
    "post_init_hook": "post_init_hook",
}
