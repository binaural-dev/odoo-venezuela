from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common_currency import CurrencyFixtureCommon


@tagged("l10n_ve_igtf", "-at_install", "post_install")
class TestAdvanceManualEntry(CurrencyFixtureCommon):
    """Anticipo a proveedor registrado por asiento manual (débito a la cuenta de anticipo, crédito al
    banco, sin `account.payment`), ticket 16874: el widget de Anticipos de la factura lo lista, pero el
    cruce necesita el pago de anticipo. Al presionar Agregar debe avisar en vez de no hacer nada."""

    def setUp(self):
        super().setUp()
        self.advance_account = self.env["account.account"].create({
            "name": "Anticipo Proveedor (prueba asiento manual)", "code": "1107ADV",
            "account_type": "asset_current", "is_advance_account": True, "reconcile": True,
            "company_ids": [Command.set([self.company.id])],
        })
        bank_journal = self.bank["VEF"]
        self.manual_advance = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": bank_journal.id,
            "date": "2026-08-01",
            "ref": "CAJA CHICA PLANTA",
            "line_ids": [
                Command.create({"account_id": self.advance_account.id, "debit": 100.0, "credit": 0.0,
                                "partner_id": self.partner.id}),
                Command.create({"account_id": bank_journal.default_account_id.id, "debit": 0.0,
                                "credit": 100.0, "partner_id": self.partner.id}),
            ],
        })
        self.manual_advance.action_post()
        self.advance_line = self.manual_advance.line_ids.filtered(
            lambda l: l.account_id == self.advance_account
        )

    def test_manual_entry_advance_warns_instead_of_doing_nothing(self):
        bill = self._invoice("2026-08-01", 50.0, move_type="in_invoice")
        widget = bill.invoice_outstanding_credits_debits_widget_advance_payment
        self.assertIn(self.advance_line.id, [c["id"] for c in (widget or {}).get("content", [])],
                      "El asiento manual en la cuenta de anticipo se lista en Anticipos.")

        with self.assertRaisesRegex(UserError, "advance payment"):
            bill.js_assign_outstanding_line(self.advance_line.id)

        self.assertEqual(bill.payment_state, "not_paid")
        self.assertFalse(self.advance_line.reconciled)
