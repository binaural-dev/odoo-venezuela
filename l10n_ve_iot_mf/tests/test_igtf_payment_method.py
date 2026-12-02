# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

# Escenarios: openspec/changes/fix-ti-14332-igtf-fiscal-code-range/specs/l10n_ve_iot_mf/spec.md


@tagged("post_install", "-at_install", "l10n_ve_iot_mf")
class TestIgtfPaymentMethod(TransactionCase):
    """Con IGTF activo, el "Método de pago" del diario debe ser uno de 20, 21,
    22, 23 o 24 (únicos códigos con los que el driver fiscal emite el IGTF).

    Requiere `l10n_ve_igtf` instalado (campo `is_igtf`); si no, se omite. El
    caso sin ese módulo lo cubre `TestIgtfPaymentMethodWithoutIgtf`."""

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
        """Scenario: Código fuera del rango con IGTF activo."""
        with self.assertRaises(ValidationError):
            self._create_journal("01")

    def test_02_igtf_with_code_20_passes(self):
        """Scenario: Código límite inferior con IGTF activo (20)."""
        journal = self._create_journal("20")
        self.assertEqual(journal.payment_method, "20")

    def test_03_igtf_with_code_24_passes(self):
        """Scenario: Código límite superior con IGTF activo (24)."""
        journal = self._create_journal("24")
        self.assertEqual(journal.payment_method, "24")

    def test_04_igtf_with_non_numeric_code_raises(self):
        """Scenario: Código no numérico con IGTF activo."""
        with self.assertRaises(ValidationError):
            self._create_journal("2A")

    def test_05_igtf_disabled_with_code_01_passes(self):
        """Scenario: IGTF inactivo."""
        journal = self._create_journal("01", is_igtf=False)
        self.assertEqual(journal.payment_method, "01")

    def test_06_write_invalid_code_on_igtf_journal_raises(self):
        """Scenario: Cambio a un código inválido en un diario IGTF válido."""
        journal = self._create_journal("20")
        with self.assertRaises(ValidationError):
            journal.write({"payment_method": "01"})

    def test_07_enabling_igtf_with_code_01_raises(self):
        """Scenario: Activar IGTF en un diario con código inválido."""
        journal = self._create_journal("01", is_igtf=False)
        with self.assertRaises(ValidationError):
            journal.write({"is_igtf": True})

    def test_08_igtf_with_empty_code_raises(self):
        """Scenario: Código vacío con IGTF activo."""
        with self.assertRaises(ValidationError):
            self._create_journal("")

    def test_09_igtf_with_cleared_code_raises(self):
        """Scenario: Borrar el código de un diario IGTF válido."""
        journal = self._create_journal("20")
        with self.assertRaises(ValidationError):
            journal.write({"payment_method": False})

    def test_10_write_on_multiple_journals_with_one_invalid_raises(self):
        """Scenario: Escritura de varios diarios con uno inválido."""
        valid = self._create_journal("20", code="TIGT1")
        invalid = self._create_journal("01", is_igtf=False, code="TIGT2")
        with self.assertRaises(ValidationError):
            (valid | invalid).write({"is_igtf": True})

    def test_11_igtf_with_non_ascii_digits_raises(self):
        """Scenario: Dígitos Unicode no ASCII con IGTF activo.

        "٢٠" (dígitos arábigo-índicos) cumple `isdecimal()` e `int()` lo
        convierte en 20, pero la máquina fiscal no lo entiende."""
        with self.assertRaises(ValidationError):
            self._create_journal("٢٠")


@tagged("post_install", "-at_install", "l10n_ve_iot_mf")
class TestIgtfPaymentMethodWithoutIgtf(TransactionCase):
    """Sin `l10n_ve_igtf` instalado no existe `is_igtf` y no se valida nada."""

    def test_12_without_igtf_module_no_validation(self):
        """Scenario: Módulo IGTF ausente: sin validación."""
        journal_model = self.env["account.journal"]
        if "is_igtf" in journal_model._fields:
            self.skipTest("l10n_ve_igtf instalado: el caso no aplica.")
        for index, code in enumerate(("01", "")):
            journal = journal_model.create(
                {
                    "name": "Diario sin IGTF test %s" % index,
                    "code": "TNI%s" % index,
                    "type": "bank",
                    "payment_method": code,
                }
            )
            self.assertEqual(journal.payment_method or "", code)
