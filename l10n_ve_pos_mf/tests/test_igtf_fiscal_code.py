# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

# Escenarios: openspec/changes/fix-ti-14332-igtf-fiscal-code-range/specs/l10n_ve_pos_mf/spec.md


@tagged("post_install", "-at_install", "l10n_ve_pos_mf")
class TestIgtfFiscalCode(TransactionCase):
    """Con IGTF activo, el "Código en Maquina fiscal" del método de pago debe
    ser uno de 20, 21, 22, 23 o 24 (únicos códigos con los que el driver
    fiscal emite el IGTF).

    Requiere `l10n_ve_pos_igtf` instalado (campo `apply_igtf`); si no, se
    omite. El caso sin ese módulo lo cubre `TestIgtfFiscalCodeWithoutIgtf`."""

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
        """Scenario: Código fuera del rango con IGTF activo."""
        with self.assertRaises(ValidationError):
            self._create_method("01")

    def test_02_igtf_with_code_20_passes(self):
        """Scenario: Código límite inferior con IGTF activo (20)."""
        method = self._create_method("20")
        self.assertEqual(method.code_fiscal_printer, "20")

    def test_03_igtf_with_code_24_passes(self):
        """Scenario: Código límite superior con IGTF activo (24)."""
        method = self._create_method("24")
        self.assertEqual(method.code_fiscal_printer, "24")

    def test_04_igtf_with_non_numeric_code_raises(self):
        """Scenario: Código no numérico con IGTF activo."""
        with self.assertRaises(ValidationError):
            self._create_method("2A")

    def test_05_igtf_disabled_with_code_01_passes(self):
        """Scenario: IGTF inactivo."""
        method = self._create_method("01", apply_igtf=False)
        self.assertEqual(method.code_fiscal_printer, "01")

    def test_06_write_invalid_code_on_igtf_method_raises(self):
        """Scenario: Cambio a un código inválido en un método de pago IGTF válido."""
        method = self._create_method("20")
        with self.assertRaises(ValidationError):
            method.write({"code_fiscal_printer": "01"})

    def test_07_enabling_igtf_with_code_01_raises(self):
        """Scenario: Activar IGTF en un método de pago con código inválido."""
        method = self._create_method("01", apply_igtf=False)
        with self.assertRaises(ValidationError):
            method.write({"apply_igtf": True})

    def test_08_igtf_with_empty_code_raises(self):
        """Scenario: Código vacío con IGTF activo."""
        with self.assertRaises(ValidationError):
            self._create_method("")

    def test_09_igtf_with_cleared_code_raises(self):
        """Scenario: Borrar el código de un método de pago IGTF válido."""
        method = self._create_method("20")
        with self.assertRaises(ValidationError):
            method.write({"code_fiscal_printer": False})

    def test_10_write_on_multiple_methods_with_one_invalid_raises(self):
        """Scenario: Escritura de varios métodos de pago con uno inválido."""
        valid = self._create_method("20")
        invalid = self._create_method("01", apply_igtf=False)
        with self.assertRaises(ValidationError):
            (valid | invalid).write({"apply_igtf": True})

    def test_11_igtf_with_non_ascii_digits_raises(self):
        """Scenario: Dígitos Unicode no ASCII con IGTF activo.

        "٢٠" (dígitos arábigo-índicos) cumple `isdecimal()` e `int()` lo
        convierte en 20, pero la máquina fiscal no lo entiende."""
        with self.assertRaises(ValidationError):
            self._create_method("٢٠")


@tagged("post_install", "-at_install", "l10n_ve_pos_mf")
class TestIgtfFiscalCodeWithoutIgtf(TransactionCase):
    """Sin `l10n_ve_pos_igtf` instalado no existe `apply_igtf` y no se valida
    nada."""

    def test_12_without_igtf_module_no_validation(self):
        """Scenario: Módulo IGTF ausente: sin validación."""
        method_model = self.env["pos.payment.method"]
        if "apply_igtf" in method_model._fields:
            self.skipTest("l10n_ve_pos_igtf instalado: el caso no aplica.")
        for code in ("01", ""):
            method = method_model.create(
                {
                    "name": "Método sin IGTF test %s" % (code or "vacío"),
                    "code_fiscal_printer": code,
                }
            )
            self.assertEqual(method.code_fiscal_printer or "", code)
