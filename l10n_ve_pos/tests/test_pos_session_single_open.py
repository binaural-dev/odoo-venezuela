"""One open session per cash register under simultaneous openings (ta 89993).

The core constraint counts only the sessions visible to the transaction, so
several cashiers opening the same register at the same time each created
their own session. ``l10n_ve_pos`` takes the write lock of the ``pos.config``
row before creating the session; the waiting transactions fail with a
serialization error and ``odoo.http.retrying`` repeats them, so they find the
session of the first one. A unit test cannot run two real transactions, so it
checks the lock and the reuse; the concurrency itself is exercised with real
cursors on a database copy (see the task report).
"""

from unittest.mock import patch

from odoo.tests import tagged

from .test_pos_session_accounting_common import TestPosSessionClosingBase


@tagged("post_install", "-at_install", "l10n_ve_pos", "pos_single_open")
class TestPosSessionSingleOpen(TestPosSessionClosingBase):
    def _open_and_get_queries(self):
        config = self.close_config.with_company(self.company)
        real_execute = self.env.cr.execute
        queries = []

        def spy(query, *args, **kwargs):
            queries.append(str(query))
            return real_execute(query, *args, **kwargs)

        with patch.object(self.env.cr, "execute", side_effect=spy):
            config._action_to_open_ui()
        return queries

    def _lock_positions(self, queries):
        return [
            i
            for i, query in enumerate(queries)
            if "UPDATE pos_config SET id = id" in query
        ]

    def test_open_ui_locks_the_config_row_before_creating_the_session(self):
        self.assertFalse(self.close_config.current_session_id)
        queries = self._open_and_get_queries()
        locks = self._lock_positions(queries)
        inserts = [
            i
            for i, query in enumerate(queries)
            if 'INSERT INTO "pos_session"' in query
        ]
        self.assertEqual(len(locks), 1, queries)
        self.assertEqual(len(inserts), 1, queries)
        self.assertLess(locks[0], inserts[0])

    def test_second_opening_reuses_the_session_without_locking(self):
        self._open_and_get_queries()
        session = self.close_config.current_session_id
        self.assertTrue(session)
        queries = self._open_and_get_queries()
        self.assertEqual(self._lock_positions(queries), [], queries)
        self.assertEqual(self.close_config.current_session_id, session)
        sessions = self.env["pos.session"].search(
            [("config_id", "=", self.close_config.id), ("state", "!=", "closed")]
        )
        self.assertEqual(sessions, session)
