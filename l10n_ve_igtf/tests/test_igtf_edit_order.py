"""The amount proposed by the wizard with an IGTF journal does not depend on the edit order.

Case C05 of the exchange difference matrix. The user picks journal, currency and
date in any order; as long as no amount is typed, the wizard must
propose the same (principal, IGTF and total) for the same final combination, and must not
be flagged as "amount typed by the user". All with `Form`.
"""
from odoo.tests import Form, tagged

from . import test_igtf_principal_matrix as _pm
from .form_helpers import disable_inherited_tests

# Referenced by module so the loader does not pick up the base class twice.
_Base = _pm.TestIgtfPrincipalMatrix


@tagged("post_install", "-at_install", "l10n_ve_igtf_edit_order")
@disable_inherited_tests
class TestIgtfEditOrder(_Base):


    def _proposal(self, invoice, steps):
        """Opens the wizard, applies the changes in that order and returns what is proposed."""
        with Form.from_action(self.env, invoice.action_register_payment()) as form:
            for field, value in steps:
                setattr(form, field, value)
                form.save()
            return {
                "moneda": form.currency_id.name,
                "fecha": str(form.payment_date),
                "total": form.amount,
                "igtf": form.igtf_to_show,
                "importe": form.amount_without_difference,
                "escrito_por_usuario": bool(form.custom_user_amount),
            }

    def test_proposal_does_not_depend_on_edit_order(self):
        cases = [
            ("ven", self.currency_usd, "EUR-IGTF", self.currency_eur),
            ("ven", self.currency_eur, "USD-IGTF", self.currency_usd),
            ("ven", self.currency_vef, "USD-IGTF", self.currency_usd),
            ("com", self.currency_usd, "EUR-IGTF", self.currency_eur),
        ]
        for side, inv_cur, journal_key, pay_cur in cases:
            with self.subTest(side=side, factura=inv_cur.name, diario=journal_key):
                invoice = self._invoice(side, inv_cur, date=self.d_invoice)
                journal = self.journals[journal_key]
                d = self.d_pay1
                orders = {
                    "fecha, diario, moneda": [("payment_date", d), ("journal_id", journal), ("currency_id", pay_cur)],
                    "diario, moneda, fecha": [("journal_id", journal), ("currency_id", pay_cur), ("payment_date", d)],
                    "diario, fecha, moneda": [("journal_id", journal), ("payment_date", d), ("currency_id", pay_cur)],
                    "diario, moneda, otra fecha y vuelta": [
                        ("journal_id", journal), ("currency_id", pay_cur),
                        ("payment_date", self.d_pay2), ("payment_date", d)],
                }
                results = {name: self._proposal(invoice, steps) for name, steps in orders.items()}
                reference = results["fecha, diario, moneda"]
                self.assertFalse(reference["escrito_por_usuario"])
                for name, result in results.items():
                    self.assertEqual(
                        result, reference,
                        f"El orden «{name}» propone distinto que «fecha, diario, moneda»")
