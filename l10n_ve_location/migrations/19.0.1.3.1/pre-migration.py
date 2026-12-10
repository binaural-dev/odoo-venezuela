"""Align the partner location with its relocated parish.

The parish master data had ten parishes under the wrong municipality. ``-u`` moves them in
place (same external id), so no partner loses its ``parish_id``. But the partner stores its
own ``municipality`` and ``state_id``: one who picked such a parish under the wrong
municipality (the only one the view domain allowed) would be left with a municipality and a
state that no longer contain the parish, and someone would have to fix them by hand.

Before the data is loaded, for every relocated parish:

* a partner whose ``municipality`` is still the old one of its parish gets the new one;
* a partner whose ``municipality`` is now the new one and whose ``state_id`` is still a state
  of the old municipality gets the state of the new municipality.

Partners with any other municipality or state are left untouched, so manual corrections are
kept and running it twice changes nothing. The city cannot be deduced: partners whose city
belongs to another state are only counted in the log.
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


def _column_exists(cr, table, column):
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
        (table, column),
    )
    return bool(cr.fetchone())


def _table_exists(cr, table):
    cr.execute("SELECT to_regclass(%s)", (table,))
    return bool(cr.fetchone()[0])


def _states_of(cr, municipality_id):
    cr.execute(
        "SELECT res_country_state_id FROM res_country_municipality_res_country_state_rel "
        "WHERE res_country_municipality_id = %s",
        (municipality_id,),
    )
    return [row[0] for row in cr.fetchall()]


def align_partner_location(cr):
    """Return ``{"municipality": n, "state": n, "city_mismatch": n}`` with the partners affected."""
    result = {"municipality": 0, "state": 0, "city_mismatch": 0}
    if not _column_exists(cr, "res_partner", "parish_id"):
        return result
    align_state = _table_exists(cr, "res_country_municipality_res_country_state_rel")
    check_city = _column_exists(cr, "res_partner", "city_id") and _table_exists(cr, "res_country_city")
    for parish_xmlid, (old_xmlid, new_xmlid) in RELOCATED_PARISHES.items():
        parish_id, old_id, new_id = (_res_id(cr, name) for name in (parish_xmlid, old_xmlid, new_xmlid))
        if not (parish_id and old_id and new_id):
            continue
        cr.execute(
            "UPDATE res_partner SET municipality = %s WHERE parish_id = %s AND municipality = %s",
            (new_id, parish_id, old_id),
        )
        result["municipality"] += cr.rowcount
        if not align_state:
            continue
        new_states = _states_of(cr, new_id)
        old_states = [state for state in _states_of(cr, old_id) if state not in new_states]
        if len(new_states) != 1 or not old_states:
            continue
        cr.execute(
            "UPDATE res_partner SET state_id = %s "
            "WHERE parish_id = %s AND municipality = %s AND state_id = ANY(%s)",
            (new_states[0], parish_id, new_id, old_states),
        )
        result["state"] += cr.rowcount
        if check_city:
            cr.execute(
                "SELECT count(*) FROM res_partner p JOIN res_country_city c ON c.id = p.city_id "
                "WHERE p.parish_id = %s AND p.state_id = %s AND c.state_id IS DISTINCT FROM p.state_id",
                (parish_id, new_states[0]),
            )
            result["city_mismatch"] += cr.fetchone()[0]
    return result


def migrate(cr, version):
    result = align_partner_location(cr)
    _logger.info(
        "l10n_ve_location: %s partners had the municipality and %s the state of their parish corrected",
        result["municipality"],
        result["state"],
    )
    if result["city_mismatch"]:
        _logger.warning(
            "l10n_ve_location: %s partners with a relocated parish have a city from another state; "
            "review their city by hand",
            result["city_mismatch"],
        )
