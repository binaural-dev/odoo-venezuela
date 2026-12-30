from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def external_sender(env, asks_flag=True):
    """Simulate a module that sends every reconciliation to another system, the way the
    H and O integrations call `send_payment` from `account.partial.reconcile.create`.

    Yields a dict with the ids of every partial created (`created`, rehearsals included)
    and of the ones "sent" outside (`sent`). With `asks_flag` the module follows the
    contract: it skips the call while `_l10n_ve_skip_external()` is True."""
    Partial = type(env['account.partial.reconcile'])
    original = Partial.create
    record = {'created': [], 'sent': []}

    def create(self, vals_list):
        partials = original(self, vals_list)
        record['created'].extend(partials.ids)
        if not asks_flag or not self.env['account.move']._l10n_ve_skip_external():
            record['sent'].extend(partials.ids)
        return partials

    with patch.object(Partial, 'create', create):
        yield record
