{
    "name": "Venezuela - Contabilidad - Préstamos multimoneda",
    "summary": """
        Extiende los préstamos de Odoo (account_loans) para registrarlos en Bs, USD o EUR con
        una moneda alterna: plan de amortización en ambas monedas, asientos de asignación,
        intereses, pago y reclasificación con la tasa BCV del día de la cuota. El diferencial
        cambiario lo registran la conciliación y la revaluación estándar de Odoo.
    """,
    "license": "LGPL-3",
    "author": "binaural-dev",
    "website": "https://binauraldev.com/",
    "category": "Accounting/Localizations/Account Chart",
    "version": "19.0.1.0.4",
    "depends": ["l10n_ve_accountant", "account_loans"],
    "data": [
        "wizard/account_loan_compute_wizard_views.xml",
        "views/account_loan_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
