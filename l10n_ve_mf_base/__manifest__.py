{
    "name": "Venezuela - Máquina Fiscal (Base Web Serial)",
    "summary": "Driver base Web Serial API para impresoras fiscales The Factory HKA (TFHKA).",
    "license": "LGPL-3",
    "category": "Accounting",
    "version": "20.0.1.0.3",
    "author": "Binaural",
    "website": "https://binauraldev.com",
    "depends": ["web", "account"],
    "data": [
        "views/account_tax.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "l10n_ve_mf_base/static/src/core/*.js",
            "l10n_ve_mf_base/static/src/drivers/*.js",
        ],
        "web.assets_unit_tests": [
            "l10n_ve_mf_base/static/tests/unit/**/*",
        ],
    },
    "installable": True,
    "binaural_migrated": True,
    "application": False,
    "auto_install": False,
}
