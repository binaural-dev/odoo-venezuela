from odoo.tests import tagged

from odoo.addons.l10n_ve_accountant.tests.test_draft_residual_after_line_write import (
    TestDraftResidualAfterLineWrite,
)


@tagged("post_install", "-at_install", "l10n_ve_igtf_draft_residual")
class TestDraftResidualWithIgtf(TestDraftResidualAfterLineWrite):
    """Con l10n_ve_igtf instalado, agregar una linea a un borrador en moneda
    foranea no debe dejarlo pagado.

    El override de `_get_tax_totals_summary` de IGTF leia `bi_igtf`,
    `payment_state`, `amount_total` y `amount_total_signed` dentro de
    `tax_totals`, que `_compute_amount` lee en borrador: el calculo reentraba
    con `tax_totals` protegido y el residual quedaba en 0. Son las pruebas de
    l10n_ve_accountant, que corren sin IGTF y por eso no lo cubren."""

    allow_inherited_tests_method = True
