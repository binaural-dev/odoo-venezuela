from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.test_draft_residual_after_line_write import (
    TestDraftResidualAfterLineWrite,
)


@tagged("post_install", "-at_install", "l10n_ve_igtf_draft_residual")
class TestDraftResidualWithIgtf(TestDraftResidualAfterLineWrite):
    """With l10n_ve_igtf installed, adding a line to a foreign-currency draft
    must not leave it paid.

    The IGTF override of `_get_tax_totals_summary` read `bi_igtf`,
    `payment_state`, `amount_total` and `amount_total_signed` inside
    `tax_totals`, which `_compute_amount` reads on drafts: the computation
    re-entered with `tax_totals` protected and the residual ended up at 0.
    These are the l10n_ve_accountant tests, which run without IGTF and so do
    not cover it."""

    allow_inherited_tests_method = True
