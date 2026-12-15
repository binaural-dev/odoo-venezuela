from odoo.exceptions import UserError

from .migrations import _common

RERUN_MESSAGE = (
    "This database comes from the v17 operativa line (binaural_* base modules, no odoo-venezuela). "
    "Its modules were just turned into their l10n_ve_* successors, and the change is saved, but "
    "this update was already planned as a fresh install of them. Run the update again with -u all "
    "(a list of modules is not enough): it will upgrade them with their migration scripts.\n"
    "The supported way is a single run with "
    "--pre-upgrade-scripts=<odoo-venezuela>/l10n_ve_base/upgrade_scripts/"
    "pre-10-operative_to_homologated.py and -u all. This second run is only a fallback: the "
    "modules this run already updated before l10n_ve_base are saved with their 19 version and "
    "will not run their end- migration scripts again. Where any of them has one, restore the "
    "database and use the pre-upgrade script instead."
)


def pre_init_hook(env):
    """Stop a database of the v17 operativa line from getting l10n_ve_* installed from scratch.

    This module is only installed from scratch on a database that never had odoo-venezuela. If
    that database has the binaural_* base modules of the v17 operativa line, the pre-upgrade
    script did not run and Odoo is about to install every l10n_ve_* module on top of their data,
    without their migration scripts. The module graph of this update cannot be changed any more,
    so the database is converted, the conversion is saved, and the update is stopped: the next
    run, with -u all, upgrades the successors as on a homologated database.

    It is a fallback, not the supported way, which is the pre-upgrade script
    (upgrade_scripts/pre-10-operative_to_homologated.py). Odoo commits after loading each module,
    so the modules loaded before this one in this run are already saved with their 19 version,
    and their end- scripts, which only run once every module is loaded, are skipped for good.
    l10n_ve_base only depends on base and web, so it loads early and those are few, mostly
    standard modules without migration scripts of their own; the message says what to do where
    that is not the case. The commit here only saves the conversion, since everything before it
    is already committed.

    On a database born in 19, or one from the homologated line, there is nothing to convert and
    the install goes on.
    """
    if not _common.legacy_modules(env.cr):
        return
    _common.convert(env.cr)
    env.cr.commit()
    raise UserError(RERUN_MESSAGE)
