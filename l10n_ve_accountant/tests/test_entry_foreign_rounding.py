"""Asientos que no son factura cuadran tambien en la moneda alterna.

Cada linea convierte sus Bs a la tasa y redondea por su cuenta, asi que el debe y el
haber en USD podian diferir en uno o mas centimos aunque el asiento cuadre en Bs
(ticket #16410, grupo D; ticket del portal de MAXCAM #662). El resto del redondeo va
a la linea convertida mas grande.

Tasa del dia en el escenario: 40 Bs/USD.
"""

from odoo.tests import TransactionCase, tagged

from .common_tz_boundary import CARACAS_DAY, TzBoundaryMixin


@tagged("post_install", "-at_install", "l10n_ve_accountant_entry_foreign_rounding")
class TestEntryForeignRounding(TzBoundaryMixin, TransactionCase):
    def setUp(self):
        super().setUp()
        self._setup_tz_boundary()
        self.journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].sudo().create(
            {"name": "Entry rounding", "code": "EROU", "type": "general", "company_id": self.company.id}
        )
        accounts = self.env["account.account"].search(
            [("company_ids", "in", self.company.id), ("account_type", "!=", "off_balance")],
            limit=2,
        )
        self.account_debit, self.account_credit = accounts[0], accounts[1]
        self.usd = self.company.foreign_currency_id

    def _line(self, account, debit=0.0, credit=0.0, **extra):
        return (0, 0, {"account_id": account.id, "debit": debit, "credit": credit, **extra})

    def _create_entry(self, lines):
        return self.env["account.move"].create(
            {"move_type": "entry", "journal_id": self.journal.id, "date": CARACAS_DAY, "line_ids": lines}
        )

    def _foreign_totals(self, move):
        return (
            self.usd.round(sum(move.line_ids.mapped("foreign_debit"))),
            self.usd.round(sum(move.line_ids.mapped("foreign_credit"))),
        )

    def _rounding_entry(self):
        """3 x 10,21 Bs = 3 x 0,26 USD (0,78) contra 30,63 Bs = 0,77 USD: un centimo."""
        return self._create_entry(
            [
                self._line(self.account_debit, debit=10.21),
                self._line(self.account_debit, debit=10.21),
                self._line(self.account_debit, debit=10.21),
                self._line(self.account_credit, credit=30.63),
            ]
        )

    def test_rounding_remainder_balances_the_entry(self):
        move = self._rounding_entry()
        debit, credit = self._foreign_totals(move)
        self.assertEqual(debit, credit)
        self.assertTrue(self.usd.is_zero(sum(move.line_ids.mapped("foreign_balance"))))

    def test_remainder_goes_to_the_largest_line(self):
        move = self._rounding_entry()
        small = move.line_ids.filtered(lambda l: l.debit)
        large = move.line_ids.filtered(lambda l: l.credit)
        # Las lineas chicas conservan su conversion; la grande absorbe el centimo.
        self.assertEqual(small.mapped("foreign_debit"), [0.26, 0.26, 0.26])
        self.assertAlmostEqual(large.foreign_credit, 0.78, places=2)

    def test_balanced_entry_is_not_changed(self):
        """4.000 Bs a 40 son 100,00 USD en ambas lineas: no hay resto que repartir."""
        move = self._create_entry(
            [self._line(self.account_debit, debit=4000.0), self._line(self.account_credit, credit=4000.0)]
        )
        self.assertEqual(move.line_ids.mapped("foreign_debit"), [100.0, 0.0])
        self.assertEqual(move.line_ids.mapped("foreign_credit"), [0.0, 100.0])

    def test_rebalances_after_editing_the_lines(self):
        move = self._create_entry(
            [self._line(self.account_debit, debit=4000.0), self._line(self.account_credit, credit=4000.0)]
        )
        move.write(
            {
                "line_ids": [
                    (1, move.line_ids[0].id, {"debit": 10.21}),
                    (1, move.line_ids[1].id, {"credit": 30.63}),
                    self._line(self.account_debit, debit=10.21),
                    self._line(self.account_debit, debit=10.21),
                ]
            }
        )
        debit, credit = self._foreign_totals(move)
        self.assertEqual(debit, credit)

    def test_balances_against_lines_with_a_fixed_amount(self):
        """Como un cobro repartido entre facturas: el haber trae su USD fijo (ajuste) y el
        banco se convierte. 0,26 + 0,51 = 0,77 contra 3 x 0,26 = 0,78: el centimo va al
        debito convertido, no a las lineas fijas."""
        move = self._create_entry(
            [
                self._line(self.account_debit, debit=10.21),
                self._line(self.account_debit, debit=10.21),
                self._line(self.account_debit, debit=10.21),
                self._line(self.account_credit, credit=10.21, foreign_credit_adjustment=0.26),
                self._line(self.account_credit, credit=20.42, foreign_credit_adjustment=0.51),
            ]
        )
        debit, credit = self._foreign_totals(move)
        self.assertEqual(credit, 0.77)
        self.assertEqual(debit, 0.77)
        self.assertEqual(move.line_ids.filtered(lambda l: l.credit).mapped("foreign_credit"), [0.26, 0.51])

    def test_real_difference_against_fixed_lines_is_kept(self):
        """Si las lineas fijas vienen de otra tasa (aqui 1,00 USD por 30,63 Bs) la diferencia
        no es de redondeo: no se esconde en la linea convertida."""
        move = self._create_entry(
            [
                self._line(self.account_debit, debit=30.63),
                self._line(self.account_credit, credit=30.63, foreign_credit_adjustment=1.0),
            ]
        )
        self.assertAlmostEqual(move.line_ids.filtered(lambda l: l.debit).foreign_debit, 0.77, places=2)

    def test_manual_adjustment_is_kept(self):
        """Una linea con ajuste manual en USD no se toca; el resto se reparte entre las demas."""
        move = self._rounding_entry()
        adjusted = move.line_ids.filtered(lambda l: l.debit)[0]
        adjusted.foreign_debit_adjustment = 0.30
        self.assertAlmostEqual(adjusted.foreign_debit, 0.30, places=2)
