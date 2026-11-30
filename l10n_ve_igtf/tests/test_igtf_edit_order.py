"""El monto que propone el asistente con un diario de IGTF no depende del orden de edición.

Caso C05 de la matriz de diferencial cambiario. El usuario elige diario, moneda y
fecha en el orden que quiera; mientras no escriba un importe, el asistente debe
proponer lo mismo (importe, IGTF y total) para la misma combinación final, y no
debe quedar marcado como «monto escrito por el usuario». Todo con `Form`.
"""
from odoo.tests import Form, tagged

from . import test_igtf_principal_matrix as _pm

# Se referencia por módulo para que el cargador no recoja la clase base dos veces.
_Base = _pm.TestIgtfPrincipalMatrix


@tagged("post_install", "-at_install", "l10n_ve_igtf_edit_order")
class TestIgtfEditOrder(_Base):

    # Solo se heredan las fixtures, no las pruebas de la matriz.
    for _n in dir(_Base):
        if _n.startswith("test_"):
            locals()[_n] = None
    del _n

    def _proposal(self, invoice, steps):
        """Abre el asistente, aplica los cambios en ese orden y devuelve lo propuesto."""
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
