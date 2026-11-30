from datetime import timedelta

from odoo.tests import Form, tagged

from . import test_igtf_same_date_payment_balance as _same_date
from .form_helpers import set_payment_amount

# Se referencia por módulo (no se importa la clase) para que el cargador de
# pruebas no la recoja también desde este archivo y la corra dos veces.
_Fixtures = _same_date.TestIgtfSameDatePaymentBalance


@tagged("post_install", "-at_install", "l10n_ve_igtf_partial_cap")
class TestIgtfPartialPaymentsCap(_Fixtures):
    """Tope de IGTF de una factura en divisa con pagos parciales (con `Form`)."""

    # Esta clase solo hereda las fixtures: sin esto correría de nuevo las
    # pruebas de la matriz del mismo día.
    for _name in dir(_Fixtures):
        if _name.startswith("test_"):
            locals()[_name] = None
    del _name

    def _open(self, invoice, journal_key, currency, amount=None):
        with Form.from_action(self.env, invoice.action_register_payment()) as form:
            form.journal_id = self.journals[journal_key]
            form.save()
            form.currency_id = currency
            form.save()
            form.payment_date = self.payment_date
            form.save()
            proposed = (form.amount, form.igtf_to_show)
            if amount is not None:
                set_payment_amount(form, amount)
                form.save()
        return form.record, proposed

    def _set_rates(self, invoice_date):
        self._set_rate(self.currency_usd, invoice_date, 855.6625)
        self._set_rate(self.currency_usd, self.payment_date, 857.0058)
        self._set_rate(self.currency_eur, invoice_date, 976.900911)
        self._set_rate(self.currency_eur, self.payment_date, 978.1)

    def test_foreign_invoice_cap_does_not_mix_units(self):
        """`igtf_top_aply` y `alter_bi_igtf` están en Bs.; el IGTF de una
        factura en USD no se recorta contra ese residual (podía quedar
        negativo si lo cobrado en Bs. superaba el tope por diferencia de
        tasas)."""
        self._set_rates(self.payment_date - timedelta(days=3))
        invoice = self._document(
            "ven", self.currency_usd, "incl", invoice_date=self.payment_date - timedelta(days=3),
        )
        wizard, _proposed = self._open(invoice, "USD-IGTF", self.currency_usd, 412.0)
        wizard._create_payments()
        invoice.invalidate_recordset()
        # cobrado en Bs. un poco por encima del tope en Bs. (otras tasas)
        invoice.alter_bi_igtf = invoice.igtf_top_aply + 5.0
        igtf = self.env["l10n_ve_igtf.utils"].calculate_igtf_for_payment(
            invoice, 600.0, self.currency_usd, self.payment_date,
        )
        self.assertAlmostEqual(igtf, 18.0, places=2)
