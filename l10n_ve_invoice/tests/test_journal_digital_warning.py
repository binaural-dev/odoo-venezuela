"""Tarea 90435 (HT-06, HT-08 y HT-09): el diario avisa lo que le falta para la
facturación digital, sin impedir guardarlo.

Las imprentas son módulos aparte: aquí se simula cuál diario es digital con los
dos métodos que cada una amplía."""

from contextlib import contextmanager
from unittest.mock import patch

from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestJournalDigitalWarning(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({"name": "Matriz", "vat": "J085025545"})
        cls.journal = cls._create_journal(cls.company, "Ventas digital", "VDG")
        cls.tax = cls._create_tax(cls.company)

    @classmethod
    def _create_journal(cls, company, name, code, **extra):
        return cls.env["account.journal"].create(
            {
                "name": name,
                "code": code,
                "type": "sale",
                "refund_sequence": True,
                "company_id": company.id,
                **extra,
            }
        )

    @classmethod
    def _create_tax(cls, company):
        group = cls.env["account.tax.group"].create(
            {"name": "IVA aviso", "company_id": company.id}
        )
        return cls.env["account.tax"].create(
            {
                "name": "IVA aviso",
                "amount": 16,
                "type_tax_use": "sale",
                "tax_group_id": group.id,
                "company_id": company.id,
            }
        )

    @contextmanager
    def _printer(self, journal=True, payments=False):
        """Simula una imprenta instalada que responde por los diarios."""
        model = type(self.env["account.journal"])
        with (
            patch.object(model, "_is_digital_invoice_journal", lambda self: journal),
            patch.object(model, "_reports_payments_to_printer", lambda self: payments),
        ):
            yield

    def _set_aliquots(self, company=None, tax=None):
        (company or self.company).write(
            {
                "general_aliquot_sale": (tax or self.tax).id,
                "reduced_aliquot_sale": (tax or self.tax).id,
                "extend_aliquot_sale": (tax or self.tax).id,
            }
        )

    def test_no_warning_without_a_printer(self):
        """Un diario que no es digital nunca avisa, aunque le falte todo."""
        self.journal.refund_sequence = False
        with self._printer(journal=False):
            self.assertFalse(self.journal.digital_invoice_warning)

    def test_no_warning_when_everything_is_set(self):
        self._set_aliquots()
        with self._printer():
            self.assertFalse(self.journal.digital_invoice_warning)

    def test_missing_aliquots_are_named(self):
        with self._printer():
            warning = self.journal.digital_invoice_warning
        self.assertIn("Matriz", warning)
        self.assertIn("General Aliquot, Reduced Aliquot, Extended Aliquot", warning)

    def test_hidden_aliquots_are_not_required(self):
        """Ocultas en el libro, la reducida y la extendida no hacen falta."""
        self.company.write(
            {"not_show_reduced_aliquot_sale": True, "not_show_extend_aliquot_sale": True}
        )
        with self._printer():
            warning = self.journal.digital_invoice_warning
            self.assertIn("General Aliquot", warning)
            self.assertNotIn("Reduced Aliquot", warning)
            self.assertNotIn("Extended Aliquot", warning)

            self.company.general_aliquot_sale = self.tax
            self.assertFalse(self.journal.digital_invoice_warning)

    def test_branch_uses_the_aliquots_of_its_parent(self):
        """El libro de una sucursal del mismo RIF es el de su matriz."""
        self._set_aliquots()
        branch, other = self.env["res.company"].create(
            [
                {"name": "Sucursal", "parent_id": self.company.id, "vat": "J-085025545"},
                {"name": "Otro RIF", "parent_id": self.company.id, "vat": "J999999999"},
            ]
        )
        branch_journal = self._create_journal(branch, "Ventas sucursal", "VSU")
        other_journal = self._create_journal(other, "Ventas otro RIF", "VOR")
        with self._printer():
            self.assertFalse(branch_journal.digital_invoice_warning)
            self.assertIn("Otro RIF", other_journal.digital_invoice_warning)

    def test_refund_sequence_missing(self):
        self._set_aliquots()
        with self._printer():
            self.journal.refund_sequence = False
            self.assertIn(
                "no sequence of its own", self.journal.digital_invoice_warning
            )
            self.journal.write({"refund_sequence": True, "refund_sequence_id": False})
            self.assertIn(
                "no sequence of its own", self.journal.digital_invoice_warning
            )

    def test_refund_sequence_with_the_same_name_pattern(self):
        """Mismo prefijo y sufijo: factura y nota pueden llamarse igual. Basta
        con que uno de los dos cambie."""
        self._set_aliquots()
        refund_sequence = self.journal.refund_sequence_id
        refund_sequence.prefix = self.journal.sequence_id.prefix
        with self._printer():
            self.assertIn(
                "same prefix and suffix", self.journal.digital_invoice_warning
            )
            refund_sequence.suffix = "-NC"
            self.assertFalse(self.journal.digital_invoice_warning)

    def test_new_journal_does_not_ask_for_its_refund_sequence(self):
        """La secuencia de notas de crédito se crea al guardar el diario."""
        self._set_aliquots()
        with self._printer():
            new_journal = self.env["account.journal"].new(
                {"type": "sale", "company_id": self.company.id, "refund_sequence": True}
            )
            self.assertFalse(new_journal.digital_invoice_warning)

    def test_payment_method_without_account(self):
        cash = self._create_journal(self.company, "Efectivo", "EFC", type="cash")
        line = cash.inbound_payment_method_line_ids[:1]
        line.name = "Efectivo Bs."
        cash.inbound_payment_method_line_ids.payment_account_id = False
        with self._printer(payments=False):
            self.assertFalse(cash.digital_invoice_warning)
        cash.invalidate_recordset(["digital_invoice_warning"])
        with self._printer(payments=True):
            self.assertIn("Efectivo Bs.", cash.digital_invoice_warning)
            cash.inbound_payment_method_line_ids.payment_account_id = (
                cash.default_account_id
            )
            self.assertFalse(cash.digital_invoice_warning)

    def test_warning_is_shown_in_the_form_and_does_not_block_saving(self):
        self.env.user.write({"company_ids": [(4, self.company.id)]})
        journal = self.journal.with_company(self.company)
        with self._printer():
            with Form(journal) as form:
                self.assertIn("General Aliquot", form.digital_invoice_warning)
                form.name = "Ventas digital 2"
        self.assertEqual(self.journal.name, "Ventas digital 2")

    def test_billing_user_without_settings_access_opens_the_journal(self):
        """El aviso lee la compañía, las secuencias y el asistente de los
        libros: un usuario de facturación, sin ajustes, ve el diario igual."""
        branch = self.env["res.company"].create(
            {"name": "Sucursal", "parent_id": self.company.id}
        )
        journal = self._create_journal(branch, "Ventas sucursal", "VSU")
        user = new_test_user(
            self.env,
            login="billing_90435",
            groups="account.group_account_invoice",
            company_id=branch.id,
            company_ids=[(6, 0, branch.ids)],
        )
        self.assertFalse(user.has_group("base.group_system"))
        self.env.invalidate_all()
        with self._printer():
            form = Form(journal.with_user(user).with_company(branch))
            self.assertIn("General Aliquot", form.digital_invoice_warning)
