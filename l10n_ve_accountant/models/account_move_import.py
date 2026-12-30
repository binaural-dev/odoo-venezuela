from odoo import _, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare, format_date


class _ImportRateBatchError(Exception):
    """Raised on a batch of several records so ``load()`` retries them one by
    one: each record then gets its own message attached to its rows. It is not
    a ``UserError`` on purpose, so ``load()`` does not show it as a global
    message on the rows of the first record."""


class AccountMove(models.Model):
    _inherit = "account.move"

    def _load_records(self, data_list, update=False):
        """Check the rates of the invoices loaded by the import wizard.

        ``invoice_currency_rate`` is editable, so the wizard offers it as the
        "Currency Rate" column. A value that is not a rate registered for the
        invoice date breaks the document's amounts (ticket 16898: a VEF
        invoice imported with 349,9272 showed its base in USD on the tax
        totals and on the VAT withholding). For every imported invoice:

        - the invoice currency (when it is not the company currency) and the
          company's alternate currency must have a rate registered for the
          rate date (``invoice_date``);
        - in the company currency, a given rate must be 1;
        - in another currency, a given rate must be the one registered for
          that date, and so must its inverse (both at the "Tasa" precision),
          whichever currency is the company's.

        Any failure is an error on the rows of that record, which makes the
        whole import (and its test run) fail. An empty cell in the column is
        taken as "not given": the rate is computed as usual instead of
        storing 0.

        Only applies to the import wizard (``import_file`` in the context):
        data files and other callers of ``load()`` are not affected.
        """
        if not self.env.context.get("import_file"):
            return super()._load_records(data_list, update=update)

        rate_given = []
        for data in data_list:
            values = data["values"]
            if "invoice_currency_rate" in values and not values["invoice_currency_rate"]:
                del values["invoice_currency_rate"]
            rate_given.append("invoice_currency_rate" in values)

        records = super()._load_records(data_list, update=update)

        errors = [
            move._get_import_rate_errors(given)
            for move, given in zip(records, rate_given)
        ]
        failed = [messages for messages in errors if messages]
        if failed:
            if len(data_list) > 1:
                raise _ImportRateBatchError()
            raise ValidationError("\n".join(failed[0]))
        return records

    def _get_import_rate_errors(self, rate_given):
        """Messages describing why the rate of this imported invoice is not a
        registered one; empty when it is valid. See ``_load_records``."""
        self.ensure_one()
        if not self.is_invoice(include_receipts=True):
            return []

        messages = []
        company = self.company_id
        company_currency = company.currency_id
        rate_date = self._get_invoice_currency_rate_date()
        Rate = self.env["res.currency.rate"].with_company(company)

        currencies = (self.currency_id | company.foreign_currency_id) - company_currency
        rates = {}
        for currency in currencies:
            rates[currency] = Rate.compute_rate(
                currency.id, rate_date, raise_if_not_found=False
            )
            if not rates[currency]:
                messages.append(_(
                    "There is no rate registered for %(currency)s on %(date)s "
                    "(invoice date). Register it before importing.",
                    currency=currency.name,
                    date=format_date(self.env, rate_date),
                ))

        if not rate_given:
            return messages

        rate = self.invoice_currency_rate
        if self.currency_id == company_currency:
            if float_compare(rate, 1.0, precision_digits=10):
                messages.append(_(
                    "The Currency Rate (%(rate)s) must be 1 for accounting "
                    "records in the company currency (%(currency)s). Leave "
                    "the column empty or set it to 1.",
                    rate=rate,
                    currency=company_currency.name,
                ))
        elif rates.get(self.currency_id):
            # ``invoice_currency_rate`` is the registered ``company_rate``
            # (``foreign_inverse_rate``) and its inverse is
            # ``inverse_company_rate`` (``foreign_rate``). One of the two is
            # below 1 (0,002858 for a VEF invoice in a USD company), where
            # the 6 decimals of "Tasa" let through rates about 0,06 Bs off:
            # both directions are compared, so the larger one is exact.
            registered = rates[self.currency_id]
            precision = self.env["decimal.precision"].precision_get("Tasa")
            if (
                rate <= 0
                or float_compare(
                    rate, registered["foreign_inverse_rate"], precision_digits=precision
                )
                or float_compare(
                    1 / rate, registered["foreign_rate"], precision_digits=precision
                )
            ):
                messages.append(_(
                    "The Currency Rate (%(rate)s) does not match the rate "
                    "registered for %(currency)s on %(date)s: %(expected)s "
                    "(1 %(currency)s = %(inverse)s %(company_currency)s). "
                    "Leave the column empty to use the registered rate.",
                    rate=rate,
                    currency=self.currency_id.name,
                    date=format_date(self.env, rate_date),
                    expected=registered["foreign_inverse_rate"],
                    inverse=registered["foreign_rate"],
                    company_currency=company_currency.name,
                ))
        return messages
