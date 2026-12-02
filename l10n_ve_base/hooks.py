import logging
import os
import sys

from odoo.exceptions import UserError

from .migrations import _common

_logger = logging.getLogger(__name__)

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

# Set on the re-executed process so a second hit of this hook (the conversion did not stick, or
# some other code keeps reintroducing the legacy modules) raises instead of looping forever.
REEXEC_GUARD_ENV = "L10N_VE_BASE_OPERATIVE_REEXEC"


def pre_init_hook(env):
    """Stop a database of the v17 operativa line from getting l10n_ve_* installed from scratch.

    This module is only installed from scratch on a database that never had odoo-venezuela. If
    that database has the binaural_* base modules of the v17 operativa line, the pre-upgrade
    script did not run and Odoo is about to install every l10n_ve_* module on top of their data,
    without their migration scripts. The module graph of this update cannot be changed any more,
    so the database is converted and the conversion is saved.

    The supported way is the pre-upgrade script (upgrade_scripts/pre-10-operative_to_homologated.py),
    with -u all. Where the caller cannot be made to pass --pre-upgrade-scripts, or to run the
    update a second time itself -- Odoo.sh's own hosted "Upgrade" test is the known case: every
    commit restarts the whole upgrade from the original dump, with no CLI control at all -- this
    re-executes the current odoo-bin process in place (os.execv, same argv, same PID) right after
    the commit: Odoo.sh sees one process that simply took a bit longer, not a failed run, and the
    module graph is rebuilt from scratch in the new process, which this time finds the successors
    already installed and upgrades them with -u all.

    This re-run, automatic or by hand, is still only a fallback: Odoo commits after loading each
    module, so the modules loaded before this one in this run are already saved with their 19
    version, and their end- scripts, which only run once every module is loaded, are skipped for
    good. l10n_ve_base only depends on base and web, so it loads early and those are few, mostly
    standard modules without migration scripts of their own; where any of them has one, restore
    the database and use the pre-upgrade script instead. REEXEC_GUARD_ENV only guards against
    looping forever if the conversion does not stick -- it does not change this limitation.

    On a database born in 19, or one from the homologated line, there is nothing to convert and
    the install goes on.
    """
    if not _common.legacy_modules(env.cr):
        return
    _common.convert(env.cr)
    env.cr.commit()
    if os.environ.get(REEXEC_GUARD_ENV):
        # Already re-executed once and still landed here: the conversion did not stick. Fall back
        # to asking a human to look, instead of looping forever.
        raise UserError(RERUN_MESSAGE)
    _logger.warning(RERUN_MESSAGE)
    _logger.warning("Re-executing %s to run the update again in place.", sys.argv)
    os.environ[REEXEC_GUARD_ENV] = "1"
    os.execv(sys.executable, [sys.executable] + sys.argv)
