"""Align the partner municipality with the municipality of its relocated parish.

The parish master data had ten parishes under the wrong municipality. ``-u`` moves them in
place (same external id), so no partner loses its ``parish_id``. But the partner stores its
own ``municipality``: one who picked such a parish under the wrong municipality (the only one
the view domain allowed) would be left with a municipality that no longer contains the parish.

Before the data is loaded, every partner whose ``municipality`` is still the old one of its
parish gets the new one. Partners with any other municipality are left untouched.
"""

import logging

_logger = logging.getLogger(__name__)

MODULE = "l10n_ve_location"

# parish -> (old municipality, correct municipality)
RELOCATED_PARISHES = {
    "res_country_parish_651": ("res_country_municipality_1", "res_country_municipality_288"),
    "res_country_parish_652": ("res_country_municipality_1", "res_country_municipality_289"),
    "res_country_parish_653": ("res_country_municipality_1", "res_country_municipality_289"),
    "res_country_parish_654": ("res_country_municipality_1", "res_country_municipality_289"),
    "res_country_parish_655": ("res_country_municipality_1", "res_country_municipality_289"),
    "res_country_parish_673": ("res_country_municipality_2", "res_country_municipality_1"),
    "res_country_parish_674": ("res_country_municipality_2", "res_country_municipality_1"),
    "res_country_parish_675": ("res_country_municipality_2", "res_country_municipality_1"),
    "res_country_parish_676": ("res_country_municipality_333", "res_country_municipality_1"),
    "res_country_parish_677": ("res_country_municipality_2", "res_country_municipality_1"),
}


def _res_id(cr, xmlid_name):
    cr.execute("SELECT res_id FROM ir_model_data WHERE module = %s AND name = %s", (MODULE, xmlid_name))
    row = cr.fetchone()
    return row[0] if row else None


def align_partner_municipality(cr):
    """Return how many partners had their municipality corrected."""
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'parish_id'")
    if not cr.fetchone():
        return 0
    updated = 0
    for parish_xmlid, (old_xmlid, new_xmlid) in RELOCATED_PARISHES.items():
        parish_id, old_id, new_id = (_res_id(cr, name) for name in (parish_xmlid, old_xmlid, new_xmlid))
        if not (parish_id and old_id and new_id):
            continue
        cr.execute(
            "UPDATE res_partner SET municipality = %s WHERE parish_id = %s AND municipality = %s",
            (new_id, parish_id, old_id),
        )
        updated += cr.rowcount
    return updated


def migrate(cr, version):
    updated = align_partner_municipality(cr)
    _logger.info("l10n_ve_location: %s partners had the municipality of their parish corrected", updated)
