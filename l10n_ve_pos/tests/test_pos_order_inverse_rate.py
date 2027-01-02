"""Rate of the register shown on the POS orders list (task #90201)."""

import importlib.util
import os

from odoo.tests import tagged

from .test_pos_session_accounting_common import TestPosSessionAccountingBase

_MIGRATIONS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations")
_SCRIPT = "pre-10-foreign_currency_inverse_rate.py"


def _load_script(version="19.0.1.36.0"):
    """The migrations/<version>/ folders are not packages: load from the path."""
    spec = importlib.util.spec_from_file_location(
        "foreign_currency_inverse_rate", os.path.join(_MIGRATIONS, version, _SCRIPT)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _InverseRateCase(TestPosSessionAccountingBase):
    company_currency_name = "VEF"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.foreign_currency_id = cls.foreign_currency
        cls.session = cls.env["pos.session"].create(
            {
                "config_id": cls.config.id,
                "user_id": cls.env.ref("base.user_admin").id,
            }
        )

    def _order(self, rate):
        return self._create_paid_order(
            self.session, method=self.combined_cash_method, foreign_rate=rate
        )


@tagged("post_install", "-at_install", "bin", "l10n_ve_pos")
class TestPosOrderInverseRateUsd(_InverseRateCase):
    """Company in Bs with USD as foreign currency: the rate is shown in Bs per dollar."""

    foreign_currency_name = "USD"

    def test_usd_rate_is_inverted(self):
        """0.001087 USD per Bs is shown as 919.9632 Bs per USD."""
        order = self._order(0.001087)
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 1 / 0.001087, places=4)

    def test_zero_rate_shows_zero(self):
        """An order without rate shows 0 instead of raising."""
        order = self._order(0.0)
        self.assertEqual(order.foreign_currency_inverse_rate, 0.0)

    def test_history_kept_when_company_changes_foreign_currency(self):
        """Changing the company's foreign currency does not rewrite past orders."""
        order = self._order(0.0025)
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 400.0, places=4)
        self.company.foreign_currency_id = self._get_fixture_currency("EUR")
        self.env.flush_all()
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 400.0, places=4)

    def test_migration_fills_existing_orders(self):
        """The pre-10 script fills the rate of orders that already existed."""
        order = self._order(0.0025)
        zero = self._order(0.0)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE pos_order SET foreign_currency_inverse_rate = NULL WHERE id IN %s",
            [(order.id, zero.id)],
        )
        _load_script().migrate(self.env.cr, "19.0.1.35.2")
        self.env.invalidate_all()
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 400.0, places=4)
        self.assertEqual(zero.foreign_currency_inverse_rate, 0.0)

    def test_migration_skipped_on_install(self):
        """On a fresh install (no previous version) the script does nothing."""
        order = self._order(0.0025)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE pos_order SET foreign_currency_inverse_rate = NULL WHERE id = %s",
            [order.id],
        )
        _load_script().migrate(self.env.cr, None)
        self.env.invalidate_all()
        self.assertFalse(order.foreign_currency_inverse_rate)

    def test_migration_20_fills_existing_orders(self):
        """The 20.0 script fills the orders of a database that was already in 20.0."""
        order = self._order(0.0025)
        zero = self._order(0.0)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE pos_order SET foreign_currency_inverse_rate = NULL WHERE id IN %s",
            [(order.id, zero.id)],
        )
        _load_script("20.0.1.0.8").migrate(self.env.cr, "20.0.1.0.7")
        self.env.invalidate_all()
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 400.0, places=4)
        self.assertEqual(zero.foreign_currency_inverse_rate, 0.0)

    def test_migration_20_keeps_filled_orders(self):
        """Coming from 19.0 with the rate filled, the 20.0 script does not rewrite it."""
        order = self._order(0.0025)
        self.env.flush_all()
        self.company.foreign_currency_id = self._get_fixture_currency("EUR")
        self.env.flush_all()
        _load_script("20.0.1.0.8").migrate(self.env.cr, "19.0.1.36.0")
        self.env.invalidate_all()
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 400.0, places=4)


@tagged("post_install", "-at_install", "bin", "l10n_ve_pos")
class TestPosOrderInverseRateOtherCurrency(_InverseRateCase):
    """Company in Bs with another foreign currency: the rate is shown as is."""

    foreign_currency_name = "EUR"

    def test_other_currency_rate_kept(self):
        order = self._order(0.0025)
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 0.0025, places=4)

    def test_migration_keeps_other_currency_rate(self):
        order = self._order(0.0025)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE pos_order SET foreign_currency_inverse_rate = NULL WHERE id = %s",
            [order.id],
        )
        _load_script().migrate(self.env.cr, "19.0.1.35.2")
        self.env.invalidate_all()
        self.assertAlmostEqual(order.foreign_currency_inverse_rate, 0.0025, places=4)
