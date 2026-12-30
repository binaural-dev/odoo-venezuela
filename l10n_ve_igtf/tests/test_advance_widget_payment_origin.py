"""El widget «Anticipos» de la factura solo ofrece líneas que nacen de un pago (ticket 16874).

Un asiento manual con una cuenta marcada como anticipo y el contacto de la factura no es un anticipo:
la factura lo listaba y «Agregar» no cruzaba nada ni avisaba.
"""
from odoo import Command
from odoo.tests import tagged

from . import test_igtf_rounding_account as _ra

_Base = _ra.TestIgtfRoundingAccount


@tagged("post_install", "-at_install", "l10n_ve_igtf_advance_widget_origin")
class TestAdvanceWidgetPaymentOrigin(_Base):

    # Only the fixtures are inherited, not the rounding tests.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def _manual_entry(self, side, advance_account):
        """Asiento manual (sin pago) con el contacto y la cuenta de anticipo, como el de Tesorería."""
        sale = side == "ven"
        journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.env.company.id)], limit=1)
        bank = self.env["account.account"].search(
            [("account_type", "=", "asset_cash"), ("company_ids", "in", self.env.company.id)], limit=1)
        adv_vals = {"account_id": advance_account.id, "partner_id": self.partner.id}
        bank_vals = {"account_id": bank.id, "partner_id": self.partner.id}
        amount = 6000.0
        adv_vals.update({"credit": amount} if sale else {"debit": amount})
        bank_vals.update({"debit": amount} if sale else {"credit": amount})
        move = self.env["account.move"].create({
            "move_type": "entry", "journal_id": journal.id, "date": self.d_invoice,
            "line_ids": [Command.create(adv_vals), Command.create(bank_vals)],
        })
        move.action_post()
        return move.line_ids.filtered(lambda l: l.account_id == advance_account)

    def _offered_line_ids(self, invoice):
        invoice = self.env["account.move"].browse(invoice.id)
        widget = invoice.invoice_outstanding_credits_debits_widget_advance_payment
        return [c["id"] for c in (widget or {}).get("content", [])]

    def test_manual_entry_on_advance_account_is_not_offered(self):
        for side in ("ven", "com"):
            with self.subTest(side=side), self.env.cr.savepoint():
                payment = self._advance(side, "USD", self.currency_usd, self.d_invoice, 100.0)
                advance_line = payment.move_id.line_ids.filtered(lambda l: l.account_id.is_advance_account)
                manual = self._manual_entry(side, advance_line.account_id)
                invoice = self._invoice_bs(side, 100000.0, self.d_pay1)
                offered = self._offered_line_ids(invoice)
                self.assertIn(advance_line.id, offered, "el anticipo real se sigue ofreciendo")
                self.assertNotIn(manual.id, offered, "el asiento manual no es un anticipo")
