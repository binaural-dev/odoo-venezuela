# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_iot_mf")
class TestIgtfPaymentMethod(TransactionCase):
    """Con IGTF activo, el "Método de pago" del diario debe estar entre
    20 y 24 (únicos códigos con los que el driver fiscal emite el IGTF)."""

    def setUp(self):
        super().setUp()
        if "is_igtf" not in self.env["account.journal"]._fields:
            self.skipTest("l10n_ve_igtf no está instalado: no existe is_igtf.")
        self.journal_model = self.env["account.journal"]

    def _create_journal(self, payment_method, is_igtf=True, code="TIGTF"):
        return self.journal_model.create(
            {
                "name": "Diario IGTF test %s" % payment_method,
                "code": code,
                "type": "bank",
                "is_igtf": is_igtf,
                "payment_method": payment_method,
            }
        )

    def test_01_igtf_with_code_01_raises(self):
        with self.assertRaises(ValidationError):
            self._create_journal("01")

    def test_02_igtf_with_code_20_passes(self):
        journal = self._create_journal("20")
        self.assertEqual(journal.payment_method, "20")

    def test_03_igtf_with_code_24_passes(self):
        journal = self._create_journal("24")
        self.assertEqual(journal.payment_method, "24")

    def test_04_igtf_with_non_numeric_code_raises(self):
        with self.assertRaises(ValidationError):
            self._create_journal("2A")

    def test_05_igtf_disabled_with_code_01_passes(self):
        journal = self._create_journal("01", is_igtf=False)
        self.assertEqual(journal.payment_method, "01")

    def test_06_write_invalid_code_on_igtf_journal_raises(self):
        journal = self._create_journal("20")
        with self.assertRaises(ValidationError):
            journal.write({"payment_method": "01"})

    def test_07_enabling_igtf_with_code_01_raises(self):
        journal = self._create_journal("01", is_igtf=False)
        with self.assertRaises(ValidationError):
            journal.write({"is_igtf": True})

    def test_08_igtf_with_empty_code_raises(self):
        with self.assertRaises(ValidationError):
            self._create_journal("")

    def test_09_igtf_with_cleared_code_raises(self):
        journal = self._create_journal("20")
        with self.assertRaises(ValidationError):
            journal.write({"payment_method": False})

    def test_10_write_on_multiple_journals_with_one_invalid_raises(self):
        valid = self._create_journal("20", code="TIGT1")
        invalid = self._create_journal("01", is_igtf=False, code="TIGT2")
        with self.assertRaises(ValidationError):
            (valid | invalid).write({"is_igtf": True})
