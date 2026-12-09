from odoo import _, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date, formatLang


class PaymentDateCheckMixin(models.AbstractModel):
    """Single place for the "a payment cannot be dated after today" rule
    (ticket #15682), shared by `account.payment` and
    `account.payment.register`."""

    _name = "l10n_ve.payment.date.check.mixin"
    _description = "Payment future date check"

    def _l10n_ve_allows_future_payment_date(self):
        """Hook: return True to exempt the records in `self` from the rule
        (e.g. a controlled exception for post-dated payments)."""
        return False

    def _l10n_ve_check_payment_date_not_in_future(self, date_field):
        """Raise if the `date_field` of any record in `self` is later than
        today in the user's timezone (`context_today`, never UTC)."""
        today = fields.Date.context_today(self)
        for record in self:
            value = record[date_field]
            if not value or value <= today or record._l10n_ve_allows_future_payment_date():
                continue
            raise ValidationError(
                _(
                    "The payment date (%(date)s) cannot be later than today (%(today)s).",
                    date=format_date(self.env, value),
                    today=format_date(self.env, today),
                )
            )

    # --- TA-88008: fecha en que Odoo publicará el pago -------------------------------------------
    def _l10n_ve_locked_posting(self, date, journal, company):
        """`(fecha_contable, fechas_de_bloqueo)` con la misma regla de `account.move._post`:
        si `date` cae en un período bloqueado PARA ESTE USUARIO (las excepciones
        de bloqueo cuentan, el bloqueo definitivo no tiene excepción), la fecha
        pasa a la de `_get_accounting_date`; si no, queda igual."""
        if not date or not journal:
            return date, []
        move = self.env["account.move"].new({
            "move_type": "entry",
            "journal_id": journal.id,
            "company_id": company.id,
            "date": date,
        })
        lock_dates = move._get_violated_lock_dates(date, False)
        if not lock_dates:
            return date, []
        return move._get_accounting_date(date, False, lock_dates=lock_dates), lock_dates

    def _l10n_ve_lock_message(self, date, posting_date, lock_dates, amount, currency, company,
                              show_company_amount=True):
        """Aviso con la fecha de bloqueo, la fecha contable y el monto. Los montos en
        moneda de la compañía conservan la tasa de la fecha del pago: Odoo solo cambia
        la fecha contable."""
        if not lock_dates:
            return False
        amount_text = formatLang(self.env, amount, currency_obj=currency)
        if show_company_amount and currency and currency != company.currency_id:
            company_amount = currency._convert(amount, company.currency_id, company, date)
            amount_text = _(
                "%(amount)s (%(company_amount)s at the rate of %(date)s)",
                amount=amount_text,
                company_amount=formatLang(self.env, company_amount, currency_obj=company.currency_id),
                date=format_date(self.env, date),
            )
        return _(
            "The period is locked (%(lock_dates)s): the payment will be posted on %(posting)s, "
            "not on %(date)s, for %(amount)s.",
            lock_dates=self.env["res.company"]._format_lock_dates(lock_dates),
            posting=format_date(self.env, posting_date),
            date=format_date(self.env, date),
            amount=amount_text,
        )
