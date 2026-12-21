"""Align the partner location with its relocated parish, when the city confirms it.

The parish master data had ten parishes under the wrong municipality. ``-u`` moves them in
place (same external id), so no partner loses its ``parish_id``.

In the form the user picks the state first; the municipality and the city are filtered by
state and the parish by municipality. What was wrong was the parish list, not the state or the
municipality the user chose. So the city decides, for every relocated parish and every partner
whose ``municipality`` is still the old one of that parish:

* city of the new state, or no city: the partner did mean that parish, so its ``municipality``
  goes to the new one and its ``state_id`` (when it is still a state of the old municipality)
  to the state of the new municipality;
* city of any other state: the partner is where its city says and what is wrong is the parish.
  Nothing is changed; the partner is counted in the log to be reviewed by hand.

Partners with any other municipality are left untouched, so manual corrections are kept and
running it twice changes nothing.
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


def _city_table(cr):
    return "res_country_city" if _table_exists(cr, "res_country_city") else "res_city"


def _states_of(cr, municipality_id):
    cr.execute(
        "SELECT res_country_state_id FROM res_country_municipality_res_country_state_rel "
        "WHERE res_country_municipality_id = %s",
        (municipality_id,),
    )
    return [row[0] for row in cr.fetchall()]


def _partners(cr, parish_id, municipality_id, new_state, by_city, city_matches, city_table="res_country_city"):
    """Ids of the partners on ``parish_id`` and ``municipality_id`` whose city is (``city_matches``)
    or is not of ``new_state``. A partner without city counts as matching."""
    if not by_city:
        if not city_matches:
            return []
        cr.execute(
            "SELECT id FROM res_partner WHERE parish_id = %s AND municipality = %s",
            (parish_id, municipality_id),
        )
        return [row[0] for row in cr.fetchall()]
    if city_matches:
        cr.execute(
            f"SELECT p.id FROM res_partner p LEFT JOIN {city_table} c ON c.id = p.city_id "  # noqa: S608
            "WHERE p.parish_id = %s AND p.municipality = %s AND (p.city_id IS NULL OR c.state_id = %s)",
            (parish_id, municipality_id, new_state),
        )
    else:
        cr.execute(
            f"SELECT p.id FROM res_partner p JOIN {city_table} c ON c.id = p.city_id "  # noqa: S608
            "WHERE p.parish_id = %s AND p.municipality = %s AND c.state_id IS DISTINCT FROM %s",
            (parish_id, municipality_id, new_state),
        )
    return [row[0] for row in cr.fetchall()]


def align_partner_location(cr):
    """Return ``{"municipality": n, "state": n, "skipped": n}`` with the partners affected."""
    result = {"municipality": 0, "state": 0, "skipped": 0}
    if not _column_exists(cr, "res_partner", "parish_id") or not _column_exists(cr, "res_partner", "municipality"):
        return result
    has_states = _table_exists(cr, "res_country_municipality_res_country_state_rel")
    city_table = _city_table(cr)
    by_city = _column_exists(cr, "res_partner", "city_id") and _table_exists(cr, city_table)
    for parish_xmlid, (old_xmlid, new_xmlid) in RELOCATED_PARISHES.items():
        parish_id, old_id, new_id = (_res_id(cr, name) for name in (parish_xmlid, old_xmlid, new_xmlid))
        if not (parish_id and old_id and new_id):
            continue
        new_states = _states_of(cr, new_id) if has_states else []
        new_state = new_states[0] if len(new_states) == 1 else None
        old_states = [state for state in _states_of(cr, old_id) if state not in new_states] if has_states else []
        # Without a single target state the city cannot decide: keep the municipality-only rule.
        by_city_here = by_city and new_state is not None
        result["skipped"] += len(_partners(cr, parish_id, old_id, new_state, by_city_here, False, city_table))
        partner_ids = _partners(cr, parish_id, old_id, new_state, by_city_here, True, city_table)
        if not partner_ids:
            continue
        cr.execute("UPDATE res_partner SET municipality = %s WHERE id = ANY(%s)", (new_id, partner_ids))
        result["municipality"] += cr.rowcount
        if new_state and old_states:
            cr.execute(
                "UPDATE res_partner SET state_id = %s WHERE id = ANY(%s) AND state_id = ANY(%s)",
                (new_state, partner_ids, old_states),
            )
            result["state"] += cr.rowcount
    return result


def migrate(cr, version):
    result = align_partner_location(cr)
    _logger.info(
        "l10n_ve_location: %s partners had the municipality and %s the state of their parish corrected",
        result["municipality"],
        result["state"],
    )
    if result["skipped"]:
        _logger.warning(
            "l10n_ve_location: %s partners with a relocated parish keep their location because their "
            "city is from another state; their parish is the one to review by hand",
            result["skipped"],
        )
