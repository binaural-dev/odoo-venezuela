{
    "name": "Venezuela - Localización",
    "summary": "Municipios y parroquias de Venezuela; las ciudades son las de Odoo.",
    "license": "LGPL-3",
    "author": "binaural-dev",
    "website": "https://binauraldev.com/",
    "category": "Accounting/Accounting",
<<<<<<< HEAD
    "version": "20.0.1.0.2",
    "depends": ["base", "contacts", "base_address_extended"],
=======
    "version": "19.0.1.3.2",
    "depends": ["base", "contacts"],
>>>>>>> d5a175bac (Merge pull request #1806 from binaural-dev/19.0_imp-ta_90204_orden_direccion_contactos)
    "data": [
        "data/res_country_state_data.xml",
        "data/res_country_municipality_data.xml",
        "data/res_country_parish_data.xml",
        "views/res_country_parish_views.xml",
        "views/res_partner_zone_views.xml",
        "views/res_country_municipality_views.xml",
        "views/res_country_city_views.xml",
        "views/res_partner_views.xml",
        "views/menus.xml",
        'security/ir.access.csv',
    ],
    "application": True,
    "pre_init_hook": "pre_init_hook",
    "installable": True,
    "binaural_migrated": True,
}
