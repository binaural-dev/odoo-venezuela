{
    "name": "Venezuela - Contactos",
    "summary": """
       Módulo para información de contactos de Venezuela
    """,
    "license": "LGPL-3",
    "description": """
       Módulo para información de contactos de Venezuela
    """,
    "author": "binaural-dev",
    "website": "https://binauraldev.com/",
    "category": "Contacts/Contacts",
    "version": "19.0.1.9.6",
    "depends": ["base", "base_vat", "contacts", "account", "l10n_ve_rate", "l10n_ve_location"],
    "data": [
        "security/res_groups.xml",
        "security/ir.model.access.csv",
        "views/res_partner.xml",
        "views/res_config_settings.xml",
    ],
    "images": ["static/description/icon.png"],
    "application": True,
}
