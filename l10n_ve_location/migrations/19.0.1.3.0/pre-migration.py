"""Une los estados y ciudades repetidos antes de que Odoo cree el índice único.

En bases con ciudades repetidas (creadas a mano desde el contacto) el índice
``res_country_city_name_uniq`` nunca pudo crearse y cada actualización volvía a
fallar. Aquí se unen los registros que son el mismo dato (mismo nombre sin
mayúsculas, acentos ni puntuación, dentro del mismo país y estado), se mueven
todas sus referencias al registro que se conserva y se borran los repetidos.

Registro que se conserva:
  * el que viene de la localización (tiene id externo); si no hay,
  * el más referenciado; en empate, el de menor id.
Un repetido con id externo propio nunca se borra. Uno cuyas referencias no se
pudieron mover tampoco: se avisa en el log y se deja tal cual.
"""

import logging
from collections import defaultdict

import psycopg2

from odoo.addons.l10n_ve_location.utils import normalize_name

_logger = logging.getLogger(__name__)

STATE_TABLE = "res_country_state"
CITY_TABLE = "res_country_city"
CITY_TABLE_V20 = "res_city"


def _table_exists(cr, table):
    cr.execute("SELECT to_regclass(%s)", (table,))
    return bool(cr.fetchone()[0])


def _foreign_keys(cr, table):
    """(tabla, columna) de toda clave foránea de una sola columna hacia ``table``."""
    cr.execute(
        """
        SELECT c.conrelid::regclass::text, quote_ident(a.attname)
          FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
         WHERE c.contype = 'f'
           AND c.confrelid = %s::regclass
           AND array_length(c.conkey, 1) = 1
        """,
        (table,),
    )
    return cr.fetchall()


def _usage(cr, fks):
    """{id: cantidad de referencias} sumando todas las claves foráneas."""
    usage = defaultdict(int)
    for table, column in fks:
        cr.execute(f"SELECT {column}, COUNT(*) FROM {table} WHERE {column} IS NOT NULL GROUP BY {column}")  # noqa: S608
        for record_id, count in cr.fetchall():
            usage[record_id] += count
    return usage


def _xmlid_ids(cr, model):
    cr.execute("SELECT res_id FROM ir_model_data WHERE model = %s", (model,))
    return {row[0] for row in cr.fetchall()}


def _groups(cr, table, model, key_of, fks):
    """Devuelve {canónico: [repetidos borrables]} para los grupos con repetidos."""
    cr.execute(f"SELECT * FROM {table}")  # noqa: S608
    columns = [col.name for col in cr.description]
    rows = [dict(zip(columns, row)) for row in cr.fetchall()]
    with_xmlid = _xmlid_ids(cr, model)
    usage = _usage(cr, fks)
    grouped = defaultdict(list)
    for row in rows:
        key = key_of(row)
        if key:
            grouped[key].append(row["id"])
    result = {}
    for ids in grouped.values():
        if len(ids) < 2:
            continue
        canonical = min(ids, key=lambda i: (i not in with_xmlid, -usage[i], i))
        duplicates = [i for i in ids if i != canonical and i not in with_xmlid]
        if duplicates:
            result[canonical] = duplicates
    return result


def _name_of(row):
    name = row["name"]
    # res.country.state guarda el nombre como jsonb traducible.
    if isinstance(name, dict):
        name = name.get("en_US") or next(iter(name.values()), "")
    return name


def _repoint(cr, fks, mapping):
    """Mueve las referencias de cada repetido a su canónico.

    Devuelve los repetidos que quedaron con alguna referencia sin mover.
    """
    blocked = set()
    for table, column in fks:
        for duplicate, canonical in mapping.items():
            try:
                with cr.savepoint():
                    cr.execute(
                        f"UPDATE {table} SET {column} = %s WHERE {column} = %s",  # noqa: S608
                        (canonical, duplicate),
                    )
                continue
            except psycopg2.IntegrityError:
                pass
            # Tabla de relación many2many: el par ya existe con el canónico.
            cr.execute(
                "SELECT quote_ident(column_name) FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s",
                (table.strip('"'),),
            )
            others = [col for (col,) in cr.fetchall() if col != column]
            if len(others) != 1:
                _logger.warning("No se pudo mover %s.%s de %s a %s", table, column, duplicate, canonical)
                blocked.add(duplicate)
                continue
            other = others[0]
            cr.execute(
                f"DELETE FROM {table} t WHERE t.{column} = %s AND EXISTS "  # noqa: S608
                f"(SELECT 1 FROM {table} o WHERE o.{column} = %s AND o.{other} = t.{other})",
                (duplicate, canonical),
            )
            cr.execute(f"UPDATE {table} SET {column} = %s WHERE {column} = %s", (canonical, duplicate))  # noqa: S608
    return blocked


def _delete(cr, table, fks, ids):
    """Borra los repetidos que ya no tienen referencias; avisa de los demás."""
    removable = []
    for record_id in ids:
        still_used = False
        for fk_table, column in fks:
            cr.execute(f"SELECT 1 FROM {fk_table} WHERE {column} = %s LIMIT 1", (record_id,))  # noqa: S608
            if cr.fetchone():
                still_used = True
                break
        if still_used:
            _logger.warning("%s %s sigue referenciado y no se borra", table, record_id)
        else:
            removable.append(record_id)
    if removable:
        cr.execute(f"DELETE FROM {table} WHERE id = ANY(%s)", (removable,))  # noqa: S608
    return removable


def merge_duplicate_states(cr):
    """Une los estados con el mismo nombre dentro del país. Devuelve {repetido: canónico}."""
    fks = _foreign_keys(cr, STATE_TABLE)
    groups = _groups(
        cr,
        STATE_TABLE,
        "res.country.state",
        lambda row: (row["country_id"], normalize_name(_name_of(row))) if _name_of(row) else None,
        fks,
    )
    return {dup: canon for canon, dups in groups.items() for dup in dups}


def _city_table(cr):
    """The cities of 19 (res_country_city) until they move to res_city of Odoo 20."""
    if _table_exists(cr, CITY_TABLE):
        return CITY_TABLE, "res.country.city"
    return CITY_TABLE_V20, "res.city"


def merge_duplicate_cities(cr, state_mapping):
    """Une las ciudades con el mismo nombre normalizado, contando los estados ya unificados."""
    city_table, city_model = _city_table(cr)
    fks = _foreign_keys(cr, city_table)
    groups = _groups(
        cr,
        city_table,
        city_model,
        lambda row: (
            row["country_id"],
            state_mapping.get(row["state_id"], row["state_id"]),
            normalize_name(_name_of(row)),
        )
        if _name_of(row)
        else None,
        fks,
    )
    mapping = {dup: canon for canon, dups in groups.items() for dup in dups}
    if not mapping:
        return 0
    blocked = _repoint(cr, fks, mapping)
    mapping = {dup: canon for dup, canon in mapping.items() if dup not in blocked}
    canonicals = list(set(mapping.values()))
    # res.partner.city es related almacenado: se alinea con el nombre de la ciudad conservada.
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'res_partner' AND column_name = 'city'")
    if cr.fetchone():
        city_name = "c.name->>'en_US'" if city_table == CITY_TABLE_V20 else "c.name"
        cr.execute(
            f"UPDATE res_partner p SET city = {city_name} FROM {city_table} c "  # noqa: S608
            f"WHERE p.city_id = c.id AND c.id = ANY(%s) AND p.city IS DISTINCT FROM {city_name}",
            (canonicals,),
        )
    return len(_delete(cr, city_table, fks, list(mapping)))


def migrate(cr, version):
    if not _table_exists(cr, STATE_TABLE) or not (
        _table_exists(cr, CITY_TABLE) or _table_exists(cr, CITY_TABLE_V20)
    ):
        return
    state_mapping = merge_duplicate_states(cr)
    # Primero las ciudades (con el estado ya unificado) para que al mover los estados
    # no choquen con el índice único.
    cities = merge_duplicate_cities(cr, state_mapping)
    states = 0
    if state_mapping:
        fks = _foreign_keys(cr, STATE_TABLE)
        blocked = _repoint(cr, fks, state_mapping)
        states = len(_delete(cr, STATE_TABLE, fks, [d for d in state_mapping if d not in blocked]))
    _logger.info("l10n_ve_location: %s ciudades y %s estados repetidos unidos", cities, states)
