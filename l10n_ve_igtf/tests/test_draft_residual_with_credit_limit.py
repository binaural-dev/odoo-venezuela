from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests import test_draft_residual_after_line_write as base


@tagged("post_install", "-at_install", "l10n_ve_igtf_draft_residual")
class TestDraftResidualWithCreditLimitAndIgtf(base.TestDraftResidualWithCreditLimit):
    """
    El mismo borrador con `l10n_ve_igtf` instalado: su resumen de impuestos
    tampoco puede leer `bi_igtf`, `payment_state` ni los montos del borrador
    (H-05, tarea 89429).
    """

    allow_inherited_tests_method = True
