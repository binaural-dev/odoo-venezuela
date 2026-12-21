"""Shared rules of the retentions that public entities apply when they pay:
stamp tax (1x1000) and social responsibility commitment.

The same limits are enforced on the company defaults, on the contact and on
the invoice, so a value cannot skip the rule by being overridden one level
down.
"""

from odoo import _
from odoo.exceptions import ValidationError
from odoo.tools import float_compare

PUBLIC_ENTITY_RETENTION_TYPES = ("stamp", "social_resp")

# Contact flag that says the public entity withholds each type.
PUBLIC_ENTITY_PARTNER_FLAG = {
    "stamp": "is_stamp_agent",
    "social_resp": "withholds_social_resp",
}

STAMP_BASE_SELECTION = [
    ("base_minus_advance", "Taxable base minus amortized advance"),
    ("advance", "Amortized advance"),
    ("base", "Taxable base"),
    ("total", "Invoice total"),
]

# Stamp tax rate, per thousand: the state law caps it at 1 per thousand.
STAMP_RATE_MAX = 1.0
# Social responsibility commitment, percentage set by each contract.
SOCIAL_RESP_RATE_MIN = 1.0
SOCIAL_RESP_RATE_MAX = 5.0
# Advance agreed in the contract, percentage of the taxable base.
ADVANCE_PERCENTAGE_MAX = 100.0


def check_stamp_rate(rate, where):
    """Stamp tax rate must be greater than 0 and at most 1 per thousand."""
    if float_compare(rate, 0.0, precision_digits=2) <= 0 or float_compare(
        rate, STAMP_RATE_MAX, precision_digits=2
    ) > 0:
        raise ValidationError(
            _(
                "%(where)s: the stamp tax rate must be greater than 0 and at most"
                " %(max)s per thousand.",
                where=where,
                max=STAMP_RATE_MAX,
            )
        )


def check_social_resp_rate(rate, where):
    """Social responsibility percentage must be between 1% and 5%."""
    if float_compare(rate, SOCIAL_RESP_RATE_MIN, precision_digits=2) < 0 or float_compare(
        rate, SOCIAL_RESP_RATE_MAX, precision_digits=2
    ) > 0:
        raise ValidationError(
            _(
                "%(where)s: the social responsibility percentage must be between"
                " %(min)s%% and %(max)s%%.",
                where=where,
                min=SOCIAL_RESP_RATE_MIN,
                max=SOCIAL_RESP_RATE_MAX,
            )
        )


def check_advance_percentage(percentage, where):
    """Contract advance percentage must be between 0% and 100%."""
    if float_compare(percentage, 0.0, precision_digits=2) < 0 or float_compare(
        percentage, ADVANCE_PERCENTAGE_MAX, precision_digits=2
    ) > 0:
        raise ValidationError(
            _(
                "%(where)s: the contract advance percentage must be between 0%% and"
                " %(max)s%%.",
                where=where,
                max=ADVANCE_PERCENTAGE_MAX,
            )
        )
