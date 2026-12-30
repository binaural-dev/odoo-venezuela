"""Validaciones del método de pago del PdV al guardarlo (ticket 15399).

1. La configuración por moneda de un método de efectivo no puede tener su
   diario y su diario afectado (``cross_journal``) en la misma cuenta
   transitoria: el cruce de la venta en efectivo iría de una cuenta a ella
   misma. En 20 la configuración vive en ``pos.payment.method.currency`` y la
   regla aplica cuando el efectivo se cruza al cierre (el diario afectado no es
   un diario de efectivo de esa moneda, ADR-023).
2. El diario del método tiene que estar en la moneda de cada una de sus cajas
   (la regla del core ``pos.config._check_currencies``), revisado también al
   guardar el método y no solo al guardar la caja o al abrir la sesión.

La compañía está en Bs con USD de alterna, como en producción: los diarios del
fixture y la caja trabajan en la moneda de la compañía.
"""

from contextlib import contextmanager

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .test_pos_session_accounting_common import TestPosSessionAccountingBase

SAME_SUSPENSE = "use the same suspense account"
OTHER_CURRENCY = "must be in the currency of its Point of Sale"


@tagged("post_install", "-at_install", "l10n_ve_pos")
class TestPosPaymentMethodValidations(TestPosSessionAccountingBase):
    company_currency_name = "VEF"
    foreign_currency_name = "USD"
    sales_in_foreign = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usd = cls.foreign_currency
        cls.eur = cls.env.ref("base.EUR")
        cls.eur.active = True
        cls.suspense_method = cls._account("T Transitoria del metodo", "190150T")
        cls.suspense_real = cls._account("T Transitoria de la caja real", "190151T")
        cls.suspense_other = cls._account("T Otra transitoria", "190152T")

        # Diario del método (el transitorio, en la moneda de la compañía) y
        # caja real en USD, cada uno con su transitoria.
        cls.method_journal = cls._cash_journal(
            "T Efectivo USD (transitorio)", "TM150", suspense=cls.suspense_method
        )
        cls.real_journal = cls._cash_journal(
            "T Banco USD", "TR150", currency=cls.usd, suspense=cls.suspense_real, journal_type="bank"
        )

    @classmethod
    def _account(cls, name, code, account_type="asset_current"):
        return cls.env["account.account"].create(
            {
                "name": name,
                "code": code,
                "account_type": account_type,
                "company_ids": [Command.set(cls.company.ids)],
            }
        )

    @classmethod
    def _cash_journal(cls, name, code, currency=None, suspense=None, journal_type="cash"):
        vals = {
            "name": name,
            "type": journal_type,
            "code": code,
            "company_id": cls.company.id,
            "default_account_id": cls._account(
                name, code + "0", "asset_cash" if journal_type == "cash" else "asset_current"
            ).id,
        }
        if currency:
            vals["currency_id"] = currency.id
        if suspense:
            vals["suspense_account_id"] = suspense.id
        return cls.env["account.journal"].create(vals)

    @contextmanager
    def _rejected(self, message):
        """``assertRaises`` de Odoo, que deshace en un savepoint lo que la
        escritura rechazada alcanzó a guardar (``assertRaisesRegex`` no lo
        hace), y el mensaje esperado."""
        with self.assertRaises(ValidationError) as catcher:
            yield
        self.assertIn(message, str(catcher.exception))

    def _set_cross_journal(self, method, cross_journal):
        """Guarda el diario afectado en la configuración de USD del método,
        creándola si el método todavía no la tiene."""
        setting = method.currency_setting_ids.filtered(lambda s: s.currency_id == self.usd)
        if setting:
            setting.write({"cross_journal": cross_journal})
        else:
            self.env["pos.payment.method.currency"].create(
                {
                    "payment_method_id": method.id,
                    "currency_id": self.usd.id,
                    "cross_journal": cross_journal,
                }
            )

    def _foreign_method(self, **vals):
        """Método de efectivo con la configuración de USD y su diario afectado."""
        cross_journal = vals.pop("cross_journal", self.real_journal.id)
        method = self.env["pos.payment.method"].create(
            {
                "name": "T Efectivo USD",
                "type": "cash",
                "company_id": self.company.id,
                "journal_id": self.method_journal.id,
                "currency_ids": [Command.set(self.usd.ids)],
                **vals,
            }
        )
        self._set_cross_journal(method, cross_journal)
        return method

    # ------------------------------------------------------------------
    # 1. Cuentas transitorias distintas en los dos diarios del cruce
    # ------------------------------------------------------------------

    def test_same_suspense_account_rejected_on_method(self):
        self.real_journal.suspense_account_id = self.suspense_other
        self.method_journal.suspense_account_id = self.suspense_other
        with self._rejected(SAME_SUSPENSE):
            self._foreign_method()

    def test_company_default_suspense_account_rejected(self):
        """La configuración por defecto de Odoo: los dos diarios toman la
        transitoria de la compañía."""
        self.company.account_journal_suspense_account_id = self.suspense_other
        method_journal = self._cash_journal("T Metodo por defecto", "TD150")
        real_journal = self._cash_journal(
            "T Real por defecto", "TE150", currency=self.usd, journal_type="bank"
        )
        self.assertEqual(method_journal.suspense_account_id, self.suspense_other)
        self.assertEqual(real_journal.suspense_account_id, self.suspense_other)
        with self._rejected(SAME_SUSPENSE):
            self._foreign_method(journal_id=method_journal.id, cross_journal=real_journal.id)

    def test_same_suspense_account_rejected_from_the_journals(self):
        self._foreign_method()
        with self._rejected(SAME_SUSPENSE):
            self.real_journal.suspense_account_id = self.suspense_method
        with self._rejected(SAME_SUSPENSE):
            self.method_journal.suspense_account_id = self.suspense_real

    def test_distinct_suspense_accounts_are_saved(self):
        method = self._foreign_method()
        self.real_journal.suspense_account_id = self.suspense_other
        self.assertEqual(
            method.currency_setting_ids.cross_journal.suspense_account_id, self.suspense_other
        )

    def test_missing_suspense_account_is_allowed_on_method(self):
        journal = self._cash_journal("T Sin transitoria", "TS150")
        journal.suspense_account_id = False
        self.real_journal.suspense_account_id = False
        self._foreign_method(journal_id=journal.id)

    def test_method_without_cross_move_is_not_checked(self):
        self.real_journal.suspense_account_id = self.suspense_method
        method = self.env["pos.payment.method"].create(
            {
                "name": "T Banco Bs",
                "type": "bank",
                "company_id": self.company.id,
                "journal_id": self._cash_journal(
                    "T Banco Bs", "TG150", suspense=self.suspense_method, journal_type="bank"
                ).id,
                "currency_ids": [Command.set(self.usd.ids)],
            }
        )
        self._set_cross_journal(method, self.real_journal.id)
        self.assertEqual(method.currency_setting_ids.cross_journal, self.real_journal)

    def test_method_saved_before_the_rule(self):
        """Un método guardado con las dos transitorias iguales antes de la
        regla sigue en uso; al cambiarle un diario se rechaza."""
        method = self._foreign_method()
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE account_journal SET suspense_account_id = %s WHERE id = %s",
            (self.suspense_method.id, self.real_journal.id),
        )
        self.env.invalidate_all()
        method.name = "T Efectivo USD renombrado"
        with self._rejected(SAME_SUSPENSE):
            self._set_cross_journal(method, self.real_journal.id)

    # ------------------------------------------------------------------
    # 2. Diario del método en la moneda de sus cajas
    # ------------------------------------------------------------------

    def test_journal_in_other_currency_than_pos_rejected_on_method(self):
        self.assertEqual(self.config.currency_id, self.company.currency_id)
        usd_journal = self._cash_journal("T Banco USD", "TB150", currency=self.usd)
        with self._rejected(OTHER_CURRENCY):
            self.combined_bank_method.journal_id = usd_journal

    def test_pos_added_from_method_rejected(self):
        usd_journal = self._cash_journal(
            "T Efectivo USD sin caja", "TF150", currency=self.usd, journal_type="bank"
        )
        method = self.env["pos.payment.method"].create(
            {"name": "T USD sin caja", "type": "bank", "company_id": self.company.id, "journal_id": usd_journal.id}
        )
        with self._rejected(OTHER_CURRENCY):
            method.config_ids = [Command.link(self.config.id)]

    def test_journal_in_pos_currency_is_saved(self):
        journal = self._cash_journal(
            "T Efectivo Bs", "TV150", currency=self.company.currency_id, journal_type="bank"
        )
        method = self.env["pos.payment.method"].create(
            {
                "name": "T Efectivo Bs",
                "type": "bank",
                "company_id": self.company.id,
                "journal_id": journal.id,
                "config_ids": [Command.link(self.config.id)],
            }
        )
        self.assertIn(method, self.config.payment_method_ids)

    def test_journal_without_currency_is_saved(self):
        journal = self._cash_journal("T Efectivo sin moneda", "TN150", journal_type="bank")
        method = self.env["pos.payment.method"].create(
            {
                "name": "T Efectivo sin moneda",
                "type": "bank",
                "company_id": self.company.id,
                "journal_id": journal.id,
                "config_ids": [Command.link(self.config.id)],
            }
        )
        self.assertIn(method, self.config.payment_method_ids)

    def test_method_without_pos_accepts_any_journal_currency(self):
        """Sin caja no se valida la moneda, tampoco en un método en moneda
        alterna; se valida cuando se le agrega una caja."""
        usd_journal = self._cash_journal(
            "T Efectivo USD alterna", "TA150", currency=self.usd, journal_type="bank"
        )
        method = self._foreign_method(journal_id=usd_journal.id, type="bank")
        with self._rejected(OTHER_CURRENCY):
            method.config_ids = [Command.link(self.config.id)]
