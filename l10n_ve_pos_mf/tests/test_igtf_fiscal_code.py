# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos_mf")
class TestIgtfFiscalCode(TransactionCase):
    """Con IGTF activo, el "Código en Maquina fiscal" del método de pago debe
    estar entre 20 y 24 (únicos códigos con los que el driver fiscal emite el
    IGTF)."""

    def setUp(self):
        super().setUp()
        if "apply_igtf" not in self.env["pos.payment.method"]._fields:
            self.skipTest("l10n_ve_pos_igtf no está instalado: no existe apply_igtf.")
        self.method_model = self.env["pos.payment.method"]

    def _create_method(self, code, apply_igtf=True):
        return self.method_model.create(
            {
                "name": "Método IGTF test %s" % code,
                "apply_igtf": apply_igtf,
                "code_fiscal_printer": code,
            }
        )

    def test_01_igtf_with_code_01_raises(self):
        with self.assertRaises(ValidationError):
            self._create_method("01")

    def test_02_igtf_with_code_20_passes(self):
        method = self._create_method("20")
        self.assertEqual(method.code_fiscal_printer, "20")

    def test_03_igtf_with_code_24_passes(self):
        method = self._create_method("24")
        self.assertEqual(method.code_fiscal_printer, "24")

    def test_04_igtf_with_non_numeric_code_raises(self):
        with self.assertRaises(ValidationError):
            self._create_method("2A")

    def test_05_igtf_disabled_with_code_01_passes(self):
        method = self._create_method("01", apply_igtf=False)
        self.assertEqual(method.code_fiscal_printer, "01")

    def test_06_write_invalid_code_on_igtf_method_raises(self):
        method = self._create_method("20")
        with self.assertRaises(ValidationError):
            method.write({"code_fiscal_printer": "01"})

    def test_07_enabling_igtf_with_code_01_raises(self):
        method = self._create_method("01", apply_igtf=False)
        with self.assertRaises(ValidationError):
            method.write({"apply_igtf": True})

    def test_08_igtf_with_empty_code_raises(self):
        with self.assertRaises(ValidationError):
            self._create_method("")

    def test_09_igtf_with_cleared_code_raises(self):
        method = self._create_method("20")
        with self.assertRaises(ValidationError):
            method.write({"code_fiscal_printer": False})

    def test_10_write_on_multiple_methods_with_one_invalid_raises(self):
        valid = self._create_method("20")
        invalid = self._create_method("01", apply_igtf=False)
        with self.assertRaises(ValidationError):
            (valid | invalid).write({"apply_igtf": True})
