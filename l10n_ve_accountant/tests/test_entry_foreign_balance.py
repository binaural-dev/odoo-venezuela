"""Asientos que no son factura cuadran también en la moneda alterna.

Cada línea convertía sus Bs a la tasa y redondeaba por su cuenta: la suma de las líneas redondeadas
podía diferir en uno o más céntimos de la suma redondeada, y el asiento cuadraba en Bs pero no en la
moneda alterna (ticket #16410, grupo D). El resto del redondeo se reparte de a una unidad entre las
líneas a las que el redondeo les quitó más (mayor resto). Nunca toca las líneas de banco o caja, CxC,
CxP ni las cuentas que se concilian contra el diario o el pago: en un pago lo absorbe la diferencia
(write-off), aunque su cuenta esté marcada como conciliable, como en el plan venezolano (ticket #16986).
"""
import random

from odoo import fields
from odoo.tests import Form, TransactionCase, tagged

from .common_rates import set_rate
from .common_tz_boundary import CARACAS_DAY, TzBoundaryMixin


@tagged("post_install", "-at_install", "l10n_ve_accountant_entry_foreign_balance")
class TestEntryForeignBalance(TzBoundaryMixin, TransactionCase):
    def setUp(self):
        super().setUp()
        self._setup_tz_boundary()
        self.journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1
        ) or self.env["account.journal"].sudo().create(
            {"name": "Entry balance", "code": "EBAL", "type": "general", "company_id": self.company.id}
        )
        Account = self.env["account.account"]
        company_domain = [("company_ids", "in", self.company.id)]
        # cuentas que pueden absorber el redondeo: ni banco/caja ni CxC/CxP
        accounts = Account.search(company_domain + [
            ("reconcile", "=", False),
            ("account_type", "not in", ("off_balance", "asset_cash", "asset_receivable", "liability_payable")),
        ], limit=2)
        self.account_debit, self.account_credit = accounts[0], accounts[1]
        self.account_receivable = Account.search(
            company_domain + [("account_type", "=", "asset_receivable")], limit=1)
        self.account_bank = Account.search(company_domain + [("account_type", "=", "asset_cash")], limit=1)
        self.usd = self.company.foreign_currency_id
        # como en el plan venezolano (l10n_ve): gasto, ingreso y diferencial cambiario conciliables
        company_ids = [(6, 0, self.company.ids)]
        self.account_loss_ve = Account.create({
            "name": "Pérdida en diferencial cambiario (VE)", "code": "9113906",
            "account_type": "expense", "reconcile": True, "company_ids": company_ids,
        })
        self.account_gain_ve = Account.create({
            "name": "Ganancia en diferencial cambiario (VE)", "code": "9212903",
            "account_type": "income_other", "reconcile": True, "company_ids": company_ids,
        })

    def _line(self, account, debit=0.0, credit=0.0, **extra):
        return (0, 0, {"account_id": account.id, "debit": debit, "credit": credit, **extra})

    def _entry(self, lines):
        return self.env["account.move"].create(
            {"move_type": "entry", "journal_id": self.journal.id, "date": CARACAS_DAY, "line_ids": lines}
        )

    def _totals(self, move):
        return (
            self.usd.round(sum(move.line_ids.mapped("foreign_debit"))),
            self.usd.round(sum(move.line_ids.mapped("foreign_credit"))),
        )

    def _set_day_rate(self, rate):
        self.env["res.currency.rate"].sudo().search(
            [("currency_id", "=", self.usd.id), ("company_id", "=", self.company.id), ("name", "=", CARACAS_DAY)]
        ).unlink()
        set_rate(self.env, self.usd, CARACAS_DAY, self.company, rate)

    # a 40 Bs/USD: 10,21 Bs = 0,25525 USD (0,26) y 30,63 Bs = 0,76575 USD (0,77)
    def _classic(self):
        return self._entry([
            self._line(self.account_debit, debit=10.21),
            self._line(self.account_debit, debit=10.21),
            self._line(self.account_debit, debit=10.21),
            self._line(self.account_credit, credit=30.63),
        ])

    def test_remainder_balances_the_entry(self):
        debit, credit = self._totals(self._classic())
        self.assertEqual(debit, credit)

    def test_only_one_line_moves_one_unit(self):
        move = self._classic()
        debits = sorted(move.line_ids.filtered("debit").mapped("foreign_debit"))
        # 0,26 + 0,26 + 0,26 = 0,78 contra 0,77: una de las tres líneas queda en 0,25
        self.assertEqual(debits, [0.25, 0.26, 0.26])
        self.assertEqual(move.line_ids.filtered("credit").foreign_credit, 0.77)

    def test_balanced_entry_is_not_changed(self):
        move = self._entry([
            self._line(self.account_debit, debit=4000.0), self._line(self.account_credit, credit=4000.0)])
        self.assertEqual(move.line_ids.mapped("foreign_debit"), [100.0, 0.0])
        self.assertEqual(move.line_ids.mapped("foreign_credit"), [0.0, 100.0])

    def test_company_currency_amounts_do_not_change(self):
        move = self._classic()
        self.assertEqual(sorted(move.line_ids.mapped("debit")), [0.0, 10.21, 10.21, 10.21])
        self.assertEqual(move.line_ids.mapped("credit").count(30.63), 1)

    def test_rebalances_after_editing_the_lines(self):
        move = self._entry([
            self._line(self.account_debit, debit=4000.0), self._line(self.account_credit, credit=4000.0)])
        move.write({"line_ids": [
            (1, move.line_ids[0].id, {"debit": 10.21}),
            (1, move.line_ids[1].id, {"credit": 30.63}),
            self._line(self.account_debit, debit=10.21),
            self._line(self.account_debit, debit=10.21),
        ]})
        debit, credit = self._totals(move)
        self.assertEqual(debit, credit)

    def test_editing_one_pair_of_lines_rebalances_the_rest(self):
        """Al cambiar dos líneas se recalculan todas las del asiento: el reparto no queda viejo."""
        move = self._classic()
        debit_line = move.line_ids.filtered("debit")[0]
        credit_line = move.line_ids.filtered("credit")
        move.write({"line_ids": [
            (1, debit_line.id, {"debit": 10.22}), (1, credit_line.id, {"credit": 30.64})]})
        debit, credit = self._totals(move)
        self.assertEqual(debit, credit)

    def test_real_difference_against_an_alternate_currency_line_stays_visible(self):
        """Una línea en la moneda alterna conserva su monto: si viene de otra tasa, la diferencia es real
        (la cubre el asiento de diferencia de cambio) y no se esconde moviendo las demás. Con dos líneas
        en Bs ninguna toma el monto de la otra (con una sola, el cálculo existente la iguala)."""
        move = self._entry([
            self._line(self.account_debit, debit=1800.0),
            self._line(self.account_debit, debit=1800.0),
            self._line(self.account_credit, credit=3600.0, currency_id=self.usd.id, amount_currency=-100.0),
        ])
        debit, credit = self._totals(move)
        self.assertEqual((debit, credit), (90.0, 100.0))

    def test_manual_adjustment_is_kept(self):
        move = self._classic()
        adjusted = move.line_ids.filtered("debit")[0]
        adjusted.foreign_debit_adjustment = 0.30
        self.assertAlmostEqual(adjusted.foreign_debit, 0.30, places=2)

    def test_random_entries_balance_and_no_line_moves_more_than_a_unit(self):
        rng = random.Random(16410)
        for _ in range(60):
            rate = round(rng.uniform(30, 1100), 4)
            self._set_day_rate(rate)
            total = rng.randint(2000, 4000000)  # céntimos
            n_debit, n_credit = rng.choice([(1, 3), (2, 2), (3, 1), (3, 3), (1, 5), (4, 4), (2, 6)])

            def split(n):
                cuts = sorted(rng.sample(range(1, total), n - 1)) if n > 1 else []
                return [(b - a) / 100.0 for a, b in zip([0] + cuts, cuts + [total])]

            lines = [self._line(self.account_debit, debit=bs) for bs in split(n_debit)]
            lines += [self._line(self.account_credit, credit=bs) for bs in split(n_credit)]
            move = self._entry(lines)
            with self.subTest(rate=rate, lines=len(lines)):
                debit, credit = self._totals(move)
                self.assertEqual(debit, credit)
                for line in move.line_ids:
                    simple = self.usd.round((line.debit - line.credit) / rate)
                    self.assertLessEqual(abs((line.foreign_debit - line.foreign_credit) - simple), 0.0100001)

    def test_recompute_is_idempotent(self):
        """Recalcular como lo hace el ORM al cambiar el debe o el haber deja los mismos valores."""
        move = self._classic()
        before = [(l.id, l.foreign_debit, l.foreign_credit) for l in move.line_ids]
        for _ in range(2):
            move.line_ids.modified(["debit", "credit"])
            move.line_ids.flush_recordset()
        move.line_ids.invalidate_recordset()
        self.assertEqual(before, [(l.id, l.foreign_debit, l.foreign_credit) for l in move.line_ids])

    def test_removing_a_manual_adjustment_rebalances_the_entry(self):
        """Quitar el ajuste manual de una línea recalcula todo el asiento: antes solo esa línea volvía
        a su propio redondeo y el asiento quedaba un céntimo descuadrado otra vez."""
        move = self._classic()
        low = move.line_ids.filtered(lambda l: l.foreign_debit == 0.25)
        with Form(low) as line_form:
            line_form.foreign_debit_adjustment = 0.25
        with Form(low) as line_form:
            line_form.foreign_debit_adjustment = 0.0
        debit, credit = self._totals(move)
        self.assertEqual(debit, credit)

    def test_line_not_recalculated_keeps_its_value(self):
        """Una línea con `not_foreign_recalculate` conserva su monto aunque cambien sus hermanas: los
        ajustes y la marca de las demás ahora recalculan todo el asiento, pero esa línea no entra al
        reparto del redondeo."""
        move = self._classic()
        fixed = move.line_ids.filtered("credit")
        fixed.write({"not_foreign_recalculate": True, "foreign_credit": 0.99})
        debit_line = move.line_ids.filtered("debit")[0]
        with Form(debit_line) as line_form:
            line_form.foreign_debit_adjustment = 0.30
        self.assertEqual(fixed.foreign_credit, 0.99)
        with Form(debit_line) as line_form:
            line_form.foreign_debit_adjustment = 0.0
        self.assertEqual(fixed.foreign_credit, 0.99)
        move.line_ids.filtered("debit")[1].not_foreign_recalculate = True
        move.line_ids.flush_recordset()
        move.line_ids.invalidate_recordset()
        self.assertEqual(fixed.foreign_credit, 0.99)

    def test_bank_and_receivable_keep_their_conversion(self):
        """El banco y la CxC conservan su conversión: el céntimo va a la otra línea (la diferencia).

        A 40 Bs/USD: banco 10,30 (0,2575 -> 0,26), diferencia 10,29 (0,25725 -> 0,26) contra CxC
        20,59 (0,51475 -> 0,51). La CxC es la que más perdió al redondear, pero no se toca."""
        move = self._entry([
            self._line(self.account_bank, debit=10.30),
            self._line(self.account_debit, debit=10.29),
            self._line(self.account_receivable, credit=20.59),
        ])
        by_account = {l.account_id: l for l in move.line_ids}
        self.assertEqual(by_account[self.account_bank].foreign_debit, 0.26)
        self.assertEqual(by_account[self.account_receivable].foreign_credit, 0.51)
        self.assertEqual(by_account[self.account_debit].foreign_debit, 0.25)
        debit, credit = self._totals(move)
        self.assertEqual(debit, credit)

    def test_without_a_line_that_can_absorb_it_nothing_moves(self):
        """Si todas las líneas son de banco o conciliables, ninguna se mueve (queda como antes)."""
        move = self._entry([
            self._line(self.account_bank, debit=10.22),
            self._line(self.account_bank, debit=10.22),
            self._line(self.account_receivable, credit=20.44),
        ])
        self.assertEqual(sorted(move.line_ids.mapped("foreign_debit")), [0.0, 0.26, 0.26])
        self.assertEqual(move.line_ids.filtered("credit").foreign_credit, 0.51)

    def _pay_with_write_off(self, invoice_amount, paid_amount, write_off_account):
        """Factura en Bs de `invoice_amount` pagada con `paid_amount` desde el asistente, con la
        diferencia cancelada contra `write_off_account`. Devuelve (factura, pago, asientos de
        diferencia en cambio nuevos)."""
        self._set_day_rate(40.0)
        # el asistente abre con la fecha de hoy antes de pasar a CARACAS_DAY
        set_rate(self.env, self.usd, fields.Date.today(), self.company, 40.0)
        partner = self.env["res.partner"].create({"name": "Cliente redondeo"})
        product = self.env["product.product"].create({"name": "Servicio redondeo", "type": "service"})
        sale_journal = self.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", self.company.id)], limit=1)
        bank_journal = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.company.id),
             ("currency_id", "in", (False, self.company.currency_id.id))], limit=1)
        income = self.env["account.account"].search(
            [("company_ids", "in", self.company.id), ("account_type", "=", "income")], limit=1)
        # IVA exento: l10n_ve_invoice, si está instalado, no deja confirmar líneas sin impuesto
        exempt_tax = self.env["account.tax"].create({
            "name": "Exento redondeo", "amount": 0.0, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": self.company.id,
        })
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": partner.id, "journal_id": sale_journal.id,
            "currency_id": self.company.currency_id.id, "invoice_date": CARACAS_DAY,
            "invoice_date_display": CARACAS_DAY, "date": CARACAS_DAY,
            "invoice_line_ids": [(0, 0, {
                "product_id": product.id, "quantity": 1.0, "price_unit": invoice_amount,
                "account_id": income.id, "tax_ids": [(6, 0, exempt_tax.ids)]})],
        })
        invoice.with_context(move_action_post_alert=True).action_post()
        exchange_journal = self.company.currency_exchange_journal_id
        exchange_moves = self.env["account.move"].search_count([("journal_id", "=", exchange_journal.id)])

        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = bank_journal
            pay_form.save()
            pay_form.payment_date = CARACAS_DAY
            pay_form.save()
            pay_form.amount = paid_amount
            pay_form.save()
            pay_form.payment_difference_handling = "reconcile"
            pay_form.writeoff_account_id = write_off_account
            pay_form.save()
        payment = pay_form.record._create_payments()
        new_exchange_moves = self.env["account.move"].search_count(
            [("journal_id", "=", exchange_journal.id)]) - exchange_moves
        return invoice, payment, new_exchange_moves

    def _payment_lines(self, payment):
        """(banco, CxC, diferencia) del asiento del pago, por cuenta. No usa `_seek_for_lines`:
        l10n_ve_igtf lo redefine y, con la diferencia en una cuenta de activo corriente, la toma
        como contrapartida."""
        lines = payment.move_id.line_ids
        liquidity = lines.filtered(lambda l: l.account_id == payment.outstanding_account_id)
        counterpart = lines.filtered(lambda l: l.account_id == payment.destination_account_id)
        return liquidity, counterpart, lines - liquidity - counterpart

    def test_write_off_payment_absorbs_the_cent_without_exchange_difference(self):
        """Pago en Bs con diferencia cancelada: el write-off absorbe el céntimo, el banco y la CxC
        conservan su conversión y al conciliar con la factura no nace un asiento de diferencia en
        cambio de un céntimo."""
        invoice, payment, new_exchange_moves = self._pay_with_write_off(20.59, 10.30, self.account_debit)
        liquidity, counterpart, writeoff = self._payment_lines(payment)
        self.assertEqual(liquidity.foreign_debit, 0.26)
        self.assertEqual(counterpart.foreign_credit, 0.51)
        self.assertEqual(writeoff.foreign_debit, 0.25)
        debit, credit = self._totals(payment.move_id)
        self.assertEqual(debit, credit)
        self.assertEqual(invoice.payment_state, "paid")
        self.assertEqual(new_exchange_moves, 0)

    def test_write_off_on_a_reconcilable_loss_account_absorbs_the_cent(self):
        """Ticket #16986: la cuenta de pérdida en diferencial del plan venezolano es conciliable.
        Antes ninguna línea del pago podía absorber el céntimo y quedaba 0,52 contra 0,51.

        A 40 Bs/USD: banco 10,30 (0,26), pérdida 10,29 (0,25725 -> 0,26) contra CxC 20,59 (0,51)."""
        invoice, payment, new_exchange_moves = self._pay_with_write_off(20.59, 10.30, self.account_loss_ve)
        liquidity, counterpart, writeoff = self._payment_lines(payment)
        self.assertEqual(writeoff.account_id, self.account_loss_ve)
        self.assertEqual(liquidity.foreign_debit, 0.26)
        self.assertEqual(counterpart.foreign_credit, 0.51)
        self.assertEqual(writeoff.foreign_debit, 0.25)
        debit, credit = self._totals(payment.move_id)
        self.assertEqual(debit, credit)
        self.assertEqual(invoice.payment_state, "paid")
        self.assertEqual(new_exchange_moves, 0)

    def test_write_off_on_a_reconcilable_gain_account_returns_the_cent(self):
        """Pago de más con la ganancia en diferencial conciliable (plan venezolano).

        A 40 Bs/USD: banco 31,01 (0,77525 -> 0,78) contra CxC 20,59 (0,51475 -> 0,51) y ganancia
        10,42 (0,2605 -> 0,26): 0,78 contra 0,77. La ganancia toma el céntimo (0,27)."""
        invoice, payment, new_exchange_moves = self._pay_with_write_off(20.59, 31.01, self.account_gain_ve)
        liquidity, counterpart, writeoff = self._payment_lines(payment)
        self.assertEqual(writeoff.account_id, self.account_gain_ve)
        self.assertEqual(liquidity.foreign_debit, 0.78)
        self.assertEqual(counterpart.foreign_credit, 0.51)
        self.assertEqual(writeoff.foreign_credit, 0.27)
        debit, credit = self._totals(payment.move_id)
        self.assertEqual(debit, credit)
        self.assertEqual(invoice.payment_state, "paid")
        self.assertEqual(new_exchange_moves, 0)

    def test_reconcilable_expense_accounts_absorb_in_a_journal_entry(self):
        """Asiento manual con cuentas conciliables de gasto e ingreso (plan venezolano): cuadra igual."""
        self._set_day_rate(40.0)
        move = self._entry([
            self._line(self.account_loss_ve, debit=10.21),
            self._line(self.account_loss_ve, debit=10.21),
            self._line(self.account_loss_ve, debit=10.21),
            self._line(self.account_gain_ve, credit=30.63),
        ])
        debit, credit = self._totals(move)
        self.assertEqual(debit, credit)
