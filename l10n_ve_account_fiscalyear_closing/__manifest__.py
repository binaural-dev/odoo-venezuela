{
    "name": "Venezuela - Cierre Fiscal",
    "summary": """
        Procesos de cierre de fin de año fiscal en Venezuela
    """,
    "license": "LGPL-3",
    "author": "binaural-dev",
    "website": "https://binauraldev.com/",
    "category": "Accounting/Localizations/Account Chart",
    "version": "19.0.1.4.0",
    "depends": [
        "account_fiscal_year_closing",
        "l10n_ve_accountant",
        "l10n_ve_contact",
        "l10n_ve_rate",
    ],
    "data": [
        "security/res_groups.xml",
        "security/ir.model.access.csv",
        "views/account_fiscalyear_closing.xml",
        "views/res_config_settings_views.xml",
        "wizard/account_fiscalyear_closing_reset_wizard.xml",
        "wizard/account_fiscalyear_closing_auto_wizard.xml",
        "views/account_fiscalyear_closing_template.xml",
    ],
    "images": ["static/description/icon.png"],
    "application": True,
}
