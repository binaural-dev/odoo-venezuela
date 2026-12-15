"""La columna "Total USD" (foreign_total_billed) de los asientos que no son factura.

El campo solo se calculaba para facturas: pagos, cierres del PdV y asientos diversos
quedaban con 0 aunque sus lineas tuvieran monto en moneda alterna (ticket #16650). Para
un asiento se usa la suma de `foreign_debit` de sus lineas, el mismo criterio con el que
Odoo calcula `amount_total` (suma del debe).
"""

from odoo.tests import TransactionCase, tagged

from .common_tz_boundary import CARACAS_DAY, TzBoundaryMixin


@tagged("post_install", "-at_install", "l10n_ve_accountant_entry_foreign_total")
class TestEntryForeignTotal(TzBoundaryMixin, TransactionCase):
    def setUp(self):
        super().setUp()
        self._setup_tz_boundary()
        self.journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].sudo().create(
            {"name": "Entry total", "code": "ETOT", "type": "general", "company_id": self.company.id}
        )
        accounts = self.env["account.account"].search(
            [("company_ids", "in", self.company.id), ("account_type", "!=", "off_balance")],
            limit=2,
        )
        self.account_debit, self.account_credit = accounts[0], accounts[1]

    def _create_entry(self, amount):
        return self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": self.journal.id,
                "date": CARACAS_DAY,
                "line_ids": [
                    (0, 0, {"account_id": self.account_debit.id, "debit": amount, "credit": 0.0}),
                    (0, 0, {"account_id": self.account_credit.id, "debit": 0.0, "credit": amount}),
                ],
            }
        )

    def test_entry_total_is_sum_of_foreign_debit(self):
        """4.000 Bs a tasa 40 son 100,00 USD."""
        move = self._create_entry(4000.0)
        self.assertAlmostEqual(move.foreign_total_billed, 100.0, places=2)
        self.assertAlmostEqual(
            move.foreign_total_billed, sum(move.line_ids.mapped("foreign_debit")), places=2
        )

    def test_entry_total_recomputes_when_lines_change(self):
        """Al editar las lineas a 8.000 Bs el total pasa a 200,00 USD."""
        move = self._create_entry(4000.0)
        self.assertAlmostEqual(move.foreign_total_billed, 100.0, places=2)
        move.write(
            {
                "line_ids": [
                    (1, move.line_ids[0].id, {"debit": 8000.0}),
                    (1, move.line_ids[1].id, {"credit": 8000.0}),
                ]
            }
        )
        self.assertAlmostEqual(move.foreign_total_billed, 200.0, places=2)

    def test_entry_without_amounts_is_zero(self):
        move = self.env["account.move"].create(
            {"move_type": "entry", "journal_id": self.journal.id, "date": CARACAS_DAY}
        )
        self.assertEqual(move.foreign_total_billed, 0)
