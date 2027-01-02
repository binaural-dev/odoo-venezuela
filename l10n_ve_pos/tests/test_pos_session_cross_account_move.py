"""Cross-account clearing move tests (transitoria -> banco/caja real).

Verifies the cruce automatico in ``pos_session.py``: ``_validate_cross_move``
(single entry point for both granularities), ``_is_cross_move_eligible``,
``_get_cross_transitory_account``, ``_line_vals_move_cross_incoming`` /
``_line_vals_move_cross_outgoing``, ``_create_cross_move_for`` and
``_create_cross_move``.

Spec: ``openspec/changes/l10n-ve-pos-cross-move-by-split-transactions/specs/pos-cross-account-move/spec.md``
Spec (venta en efectivo entre transitorias, ticket 15219):
``openspec/changes/cruce-venta-efectivo-entre-transitorias/specs/l10n_ve_pos/spec.md``
Spec (fecha del cruce en el dia del usuario, ticket 16145):
``openspec/specs/l10n_ve_pos/spec.md``
Spec (linea de extracto conciliada con su cruce, tarea 86801):
``openspec/specs/l10n_ve_pos/spec.md``
"""

from datetime import date
from unittest.mock import patch

from odoo import Command, fields
from odoo.addons.l10n_ve_pos.models.pos_session import PosSession as VePosSession
from odoo.addons.point_of_sale.models.pos_config import PosConfig as CorePosConfig
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import SQL

from .test_pos_method_merge_end_migration import _load
from .test_pos_session_accounting_common import TestPosSessionAccountingBase


@tagged("post_install", "-at_install", "l10n_ve_pos", "cross_move")
class TestPosSessionCrossAccountMove(TestPosSessionAccountingBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The cross moves are dated today.
        cls._create_rate_of_day(40.0)

        # A distinct "real bank" account/journal, separate from the
        # payment methods' own transitory account (account_bank for bank
        # methods, account_cash for cash ones), so the cross move visibly
        # moves value between two different accounts instead of a
        # same-account wash.
        cls.account_real_bank = cls.env["account.account"].create(
            {
                "name": "C Real Bank",
                "code": "110001C",
                "account_type": "asset_cash",
                "company_ids": [(6, 0, [cls.company.id])],
            }
        )
        manual_in = cls.env.ref("account.account_payment_method_manual_in")
        manual_out = cls.env.ref("account.account_payment_method_manual_out")
        cls.real_bank_journal = cls.env["account.journal"].create(
            {
                "name": "C Real Bank Journal",
                "type": "bank",
                "code": "RBJC",
                "company_id": cls.company.id,
                "currency_id": cls.foreign_currency.id,
                "default_account_id": cls.account_real_bank.id,
                "inbound_payment_method_line_ids": [
                    (0, 0, {
                        "payment_method_id": manual_in.id,
                        "payment_account_id": cls.account_real_bank.id,
                    })
                ],
                "outbound_payment_method_line_ids": [
                    (0, 0, {
                        "payment_method_id": manual_out.id,
                        "payment_account_id": cls.account_real_bank.id,
                    })
                ],
            }
        )
        cls.cross_account_journal = cls.env["account.journal"].create(
            {
                "name": "C Cross Adjustment Journal",
                "type": "general",
                "code": "CAJC",
                "company_id": cls.company.id,
            }
        )

    def _configure_cross(self, method, *, cross_account_journal=True, cross_journal=True):
        """Wire up a payment method for the cross move of its payments in
        ``payment_currency``.

        The foreign currency of the payment is what arms the flow (the base
        fixture already makes every method take it), so this helper only has
        to fill in the two journals of the method's settings for that
        currency. Passing either flag as False leaves that journal empty,
        which is the "incomplete configuration" case the flow must skip in
        silence.
        """
        vals = {
            "cross_account_journal": self.cross_account_journal.id if cross_account_journal else False,
            "cross_journal": self.real_bank_journal.id if cross_journal else False,
        }
        setting = method._get_currency_settings(self.payment_currency)
        if setting:
            setting.write(vals)
        else:
            self.env["pos.payment.method.currency"].create(
                dict(vals, payment_method_id=method.id, currency_id=self.payment_currency.id)
            )

    def _cross_moves(self):
        return self.env["account.move"].search(
            [("journal_id", "=", self.cross_account_journal.id), ("company_id", "=", self.company.id)]
        )

    def _real_statement_lines(self):
        return self.env["account.bank.statement.line"].search(
            [("journal_id", "=", self.real_bank_journal.id)], order="id"
        )

    def _new_session(self):
        return self.env["pos.session"].create(
            {
                "config_id": self.config.id,
                "user_id": self.env.ref("base.user_admin").id,
            }
        )

    def _session_cash_journal(self, session):
        """Journal of the session's cash method, the only one that gets the cash
        in/out of the core (``cash_journal_id`` in Odoo 19)."""
        return session.payment_method_ids.filtered(lambda m: m.type == "cash")[:1].journal_id

    def _cross_sales(self, session):
        """Cross the sales of ``session`` with the ``_validate_cross_move`` of
        this module, whatever is installed on top of it.

        The register of the fixture works in the alternate currency and its
        cash method takes the company one. There ``binaural_pos_close`` has a
        drawer whose cash out already takes the sales to the real journal, so
        they do not cross, and ``binaural_pos_multicurrency`` crosses its own
        conversion of each payment. Both have their own tests.
        """
        VePosSession._validate_cross_move(session)

    def _legs(self, move, transitory_account, real_account=None):
        """Split a cross move into (real-account leg, transitory leg).

        ``real_account`` defaults to ``account_real_bank`` (every
        ``use_suspense=False`` caller: ventas). The ``use_suspense=True``
        tests pass the journal's own suspense account instead -- see
        ``_configure_use_suspense_accounts``.
        """
        real_account = real_account or self.account_real_bank
        real_leg = move.line_ids.filtered(lambda l: l.account_id == real_account)
        transitory_leg = move.line_ids.filtered(lambda l: l.account_id == transitory_account)
        self.assertTrue(real_leg, "debe haber una linea sobre la cuenta real")
        self.assertTrue(transitory_leg, "debe haber una linea sobre la cuenta transitoria")
        return real_leg, transitory_leg

    def _configure_use_suspense_accounts(self, method):
        """Wire up dedicated suspense accounts for a ``use_suspense=True`` move.

        Both legs need one: the origin journal's (``method.journal_id``,
        cleared) and ``real_bank_journal``'s (credited/debited in place of
        its confirmed liquidity account). Without the second, ``_get_cross_real_account``
        resolves an empty recordset and ``account.move.create`` fails on a
        null ``account_id`` -- this is what ``binaural_pos_close`` configures
        implicitly via `cross_journal` in production.
        """
        suspense_origin = self.env["account.account"].create(
            {
                "name": f"C Suspense {method.name}",
                "code": f"19{method.id:04d}C",
                "account_type": "asset_current",
                "company_ids": [(6, 0, [self.company.id])],
            }
        )
        suspense_real = self.env["account.account"].create(
            {
                "name": f"C Real Bank Suspense {method.name}",
                "code": f"18{method.id:04d}C",
                "account_type": "asset_current",
                "company_ids": [(6, 0, [self.company.id])],
            }
        )
        method.journal_id.suspense_account_id = suspense_origin.id
        self.real_bank_journal.suspense_account_id = suspense_real.id
        return suspense_origin, suspense_real

    # ------------------------------------------------------------------
    # Granularidad: split_transactions decide cuantos asientos se crean
    # ------------------------------------------------------------------
    def test_split_method_creates_one_move_per_payment(self):
        """split_transactions=True -> un asiento por cada pago."""
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        for i, amount in enumerate((58.0, 42.0, 25.0)):
            self._create_paid_order(
                session,
                method=self.split_bank_method,
                amount=amount,
                tax_amount=8.0,
                foreign_rate=36.5,
                name=f"OL/CROSS/SPLIT-{i}",
            )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 3, "split: un asiento por cada uno de los 3 pagos")
        self.assertEqual(
            sorted(moves.mapped(lambda m: sum(m.line_ids.mapped("debit")))),
            [25.0, 42.0, 58.0],
            "cada asiento lleva el importe de su propio pago",
        )

    def test_combine_method_creates_one_move_per_session(self):
        """split_transactions=False -> UN solo asiento, neteando los pagos.

        Este es el caso que reproducia el bug reportado: el metodo combine
        recibia un asiento agregado desde ``_create_combine_account_payment``
        MAS uno por pago desde ``_validate_cross_move``, que no filtraba por
        ``split_transactions``. Con 3 pagos se creaban 4 asientos y activar o
        no "Identificar cliente" no cambiaba nada.
        """
        self._configure_cross(self.combined_bank_method)
        session = self._new_session().with_company(self.company)
        for i, amount in enumerate((58.0, 42.0, 25.0)):
            self._create_paid_order(
                session,
                method=self.combined_bank_method,
                amount=amount,
                tax_amount=8.0,
                foreign_rate=36.5,
                name=f"OL/CROSS/COMBINE-{i}",
            )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1, "combine: un unico asiento por metodo/sesion")
        real_leg, transitory_leg = self._legs(
            moves, self.combined_bank_method.outstanding_account_id
        )
        self.assertAlmostEqual(real_leg.debit, 125.0, places=2, msg="58 + 42 + 25")
        self.assertAlmostEqual(transitory_leg.credit, 125.0, places=2)

    def test_combine_and_split_methods_coexist_in_one_session(self):
        """Cada metodo aplica su propia granularidad en la misma sesion."""
        self._configure_cross(self.combined_bank_method)
        self._configure_cross(self.split_cash_method)
        # La venta en efectivo cruza transitoria contra transitoria, asi que
        # el metodo cash necesita las dos cuentas configuradas para ser
        # elegible -- ver ``_cross_move_uses_suspense``.
        cash_suspense, _cross_suspense = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        session = self._new_session().with_company(self.company)
        for i in range(2):
            self._create_paid_order(
                session,
                method=self.combined_bank_method,
                amount=50.0,
                tax_amount=8.0,
                name=f"OL/CROSS/MIX-BANK-{i}",
            )
            self._create_paid_order(
                session,
                method=self.split_cash_method,
                amount=30.0,
                tax_amount=4.0,
                name=f"OL/CROSS/MIX-CASH-{i}",
            )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(
            len(moves), 3, "1 asiento del metodo combine + 2 del metodo split"
        )
        # El metodo bank vacia account_bank (su outstanding); el cash, que no
        # esta en el diario de caja de la sesion, la cuenta de su propio diario
        # (tarea 86801). Contar por esa cuenta separa las dos granularidades.
        bank_moves = moves.filtered(
            lambda m: self.account_bank in m.line_ids.account_id
        )
        cash_moves = moves.filtered(
            lambda m: self.split_cash_method.journal_id.default_account_id in m.line_ids.account_id
        )
        self.assertEqual(len(bank_moves), 1, "combine: los 2 pagos bank en un solo asiento")
        self.assertEqual(len(cash_moves), 2, "split: un asiento por cada pago cash")
        self.assertAlmostEqual(
            sum(bank_moves.line_ids.mapped("debit")), 100.0, places=2, msg="50 + 50"
        )

    # ------------------------------------------------------------------
    # Direccion del asiento (signo)
    # ------------------------------------------------------------------
    def test_split_outgoing_refund(self):
        """Pago split saliente (amount<0) crea el cruce espejo."""
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        order = self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=-30.0,
            tax_amount=-4.0,
            foreign_rate=36.5,
            name="OL/CROSS/SPLIT-OUT",
        )
        payment = order.payment_ids[0]

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves.state, "posted")
        real_leg, transitory_leg = self._legs(
            moves, self.split_bank_method.outstanding_account_id
        )
        # Espejo del caso entrante: se acredita la cuenta real y se debita
        # la transitoria, en magnitudes absolutas.
        self.assertAlmostEqual(real_leg.credit, abs(payment.amount), places=2)
        self.assertAlmostEqual(real_leg.foreign_credit, abs(payment.foreign_amount), places=2)
        self.assertAlmostEqual(transitory_leg.debit, abs(payment.amount), places=2)
        self.assertAlmostEqual(transitory_leg.foreign_debit, abs(payment.foreign_amount), places=2)

    def test_combine_net_negative_uses_outgoing_branch(self):
        """Combine con mas devoluciones que ventas: UN asiento con la pata de
        entradas y la de salidas (tarea 86066).

        La ruta combine legacy solo tenia rama entrante; despues un neto
        negativo salia por la rama espejo con un solo par de lineas. Ahora el
        asiento lleva una pata por direccion (venta 40 entrante, devolucion
        100 saliente) y el neto que pasa a la cuenta real sigue siendo -60.
        """
        self._configure_cross(self.combined_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.combined_bank_method,
            amount=40.0,
            tax_amount=8.0,
            name="OL/CROSS/NET-NEG-SALE",
        )
        self._create_paid_order(
            session,
            method=self.combined_bank_method,
            amount=-100.0,
            tax_amount=-8.0,
            name="OL/CROSS/NET-NEG-REFUND",
        )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1, "un asiento por metodo y sesion")
        real_legs, transitory_legs = self._legs(
            moves, self.combined_bank_method.outstanding_account_id
        )
        self.assertEqual(sorted(real_legs.mapped("balance")), [-100.0, 40.0])
        self.assertEqual(sorted(transitory_legs.mapped("balance")), [-40.0, 100.0])
        self.assertAlmostEqual(sum(real_legs.mapped("balance")), -60.0, places=2, msg="40 - 100")
        self.assertAlmostEqual(sum(transitory_legs.mapped("balance")), 60.0, places=2)

    def test_combine_opposite_sign_nets_cross_each_leg_on_its_own(self):
        """Venta y devolucion a tasas distintas en la misma sesion (tarea
        86066, hallazgo 6): venta de 40 a 50 (2.000 en la alterna) y
        devolucion de 60 a 10 (-600): neto -20 en la moneda de la caja y
        +1.400 en la alterna. Con un solo par de lineas, la linea del diario
        real (en la alterna) quedaba con saldo y ``amount_currency`` de signos
        opuestos y ``account_move_line_check_amount_currency_balance_sign``
        rechazaba el cierre. Cada pata tiene signos coherentes."""
        self._configure_cross(self.combined_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session, method=self.combined_bank_method, amount=40.0, tax_amount=0.0,
            foreign_rate=50.0, name="OL/CROSS/OPP-SALE",
        )
        self._create_paid_order(
            session, method=self.combined_bank_method, amount=-60.0, tax_amount=0.0,
            foreign_rate=10.0, name="OL/CROSS/OPP-REFUND",
        )

        session._validate_cross_move()

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        self.assertEqual(len(move.line_ids), 4)
        for line in move.line_ids:
            self.assertGreaterEqual(line.amount_currency * line.balance, 0.0)
        real_legs, _transitory_legs = self._legs(
            move, self.combined_bank_method.outstanding_account_id
        )
        self.assertEqual(real_legs.currency_id, self.foreign_currency)
        self.assertAlmostEqual(sum(real_legs.mapped("balance")), -20.0, places=2)
        self.assertAlmostEqual(sum(real_legs.mapped("amount_currency")), 1400.0, places=2)

    def test_combine_zero_net_in_the_pos_currency_still_crosses_the_foreign_amount(self):
        """Neto cero en la moneda de la caja con alterna de diferencia (venta
        y devolucion de 40 a tasas distintas): antes no se creaba el cruce y
        esa alterna nunca pasaba al diario real."""
        self._configure_cross(self.combined_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session, method=self.combined_bank_method, amount=40.0, tax_amount=0.0,
            foreign_rate=50.0, name="OL/CROSS/ZERO-SALE",
        )
        self._create_paid_order(
            session, method=self.combined_bank_method, amount=-40.0, tax_amount=0.0,
            foreign_rate=10.0, name="OL/CROSS/ZERO-REFUND",
        )

        session._validate_cross_move()

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        real_legs, _transitory_legs = self._legs(
            move, self.combined_bank_method.outstanding_account_id
        )
        self.assertAlmostEqual(sum(real_legs.mapped("balance")), 0.0, places=2)
        self.assertAlmostEqual(sum(real_legs.mapped("amount_currency")), 1600.0, places=2)

    def test_combine_net_zero_creates_nothing(self):
        """Combine cuyo neto es cero, en la moneda de la caja y en la alterna
        (venta y devolucion a la misma tasa), no crea asiento: no hay nada que
        cruzar."""
        self._configure_cross(self.combined_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.combined_bank_method,
            amount=58.0,
            tax_amount=8.0,
            name="OL/CROSS/NET-ZERO-SALE",
        )
        self._create_paid_order(
            session,
            method=self.combined_bank_method,
            amount=-58.0,
            tax_amount=-8.0,
            name="OL/CROSS/NET-ZERO-REFUND",
        )

        session._validate_cross_move()

        self.assertEqual(len(self._cross_moves()), 0)

    # ------------------------------------------------------------------
    # Cuenta transitoria segun el tipo de metodo
    # ------------------------------------------------------------------
    def test_bank_method_drains_outstanding_account(self):
        """Metodo bank: la pata transitoria es su outstanding_account_id."""
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        order = self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=58.0,
            tax_amount=8.0,
            foreign_rate=36.5,
            name="OL/CROSS/BANK-IN",
        )
        payment = order.payment_ids[0]

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves.state, "posted", "el cruce se publica al crearse")
        real_leg, transitory_leg = self._legs(moves, self.account_bank)
        self.assertEqual(
            self.split_bank_method.outstanding_account_id,
            self.account_bank,
            "fixture: el metodo bank si tiene outstanding_account_id",
        )
        self.assertAlmostEqual(real_leg.debit, payment.amount, places=2)
        self.assertAlmostEqual(real_leg.foreign_debit, payment.foreign_amount, places=2)
        self.assertTrue(real_leg.not_foreign_recalculate)
        self.assertAlmostEqual(transitory_leg.credit, payment.amount, places=2)
        self.assertAlmostEqual(transitory_leg.foreign_credit, payment.foreign_amount, places=2)
        self.assertTrue(transitory_leg.not_foreign_recalculate)

    def test_cash_sale_moves_between_both_suspense_accounts(self):
        """Venta en efectivo en el diario de caja de la sesion: transitoria del
        metodo -> transitoria del cruce.

        El efectivo de la sesion sale de la cuenta de ese diario por la SALIDA
        DE EFECTIVO que el cajero registra al cerrar: el ``try_cash_in_out``
        nativo (solo en el diario de caja) acredita su ``default_account_id``
        y deja el importe en el debe de su ``suspense_account_id``. El cruce de
        la venta se arma como esa salida: acredita la transitoria del metodo y
        debita la del diario afectado (ticket 15219, sentido corregido en la
        tarea 86801).
        """
        method = self.combined_cash_method
        self.assertFalse(
            method.outstanding_account_id,
            "fixture must mirror production: cash methods never have outstanding_account_id",
        )
        self._configure_cross(method)
        suspense_origin, suspense_cross = self._configure_use_suspense_accounts(method)
        session = self._new_session().with_company(self.company)
        self.assertEqual(self._session_cash_journal(session), method.journal_id)
        order = self._create_paid_order(
            session,
            method=method,
            amount=58.0,
            tax_amount=8.0,
            foreign_rate=36.5,
            name="OL/CROSS/CASH",
        )
        payment = order.payment_ids[0]

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1)

        origin_leg = moves.line_ids.filtered(
            lambda l: l.account_id == suspense_origin
        )
        cross_leg = moves.line_ids.filtered(lambda l: l.account_id == suspense_cross)
        self.assertTrue(origin_leg, "falta la pata de la transitoria del diario del metodo")
        self.assertTrue(cross_leg, "falta la pata de la transitoria del diario afectado")

        self.assertAlmostEqual(origin_leg.credit, payment.amount, places=2)
        self.assertAlmostEqual(origin_leg.foreign_credit, payment.foreign_amount, places=2)
        self.assertAlmostEqual(origin_leg.debit, 0.0, places=2)
        self.assertTrue(origin_leg.not_foreign_recalculate)

        self.assertAlmostEqual(cross_leg.debit, payment.amount, places=2)
        self.assertAlmostEqual(cross_leg.foreign_debit, payment.foreign_amount, places=2)
        self.assertAlmostEqual(cross_leg.credit, 0.0, places=2)
        self.assertTrue(cross_leg.not_foreign_recalculate)

        self.assertFalse(
            moves.line_ids.filtered(lambda l: l.account_id == self.account_cash),
            "la cuenta del diario del metodo la limpia la salida de efectivo, "
            "no el cruce",
        )
        self.assertFalse(
            moves.line_ids.filtered(lambda l: l.account_id == self.account_real_bank),
            "la liquidez real del diario afectado no entra en el cruce de la venta",
        )
        self.assertFalse(
            moves.line_ids.filtered(lambda l: l.account_id == self.account_pos_receivable),
            "la POS receivable ya quedo saldada por el statement line nativo: "
            "el cruce no debe tocarla",
        )

    def test_cash_sale_net_negative_mirrors_the_entry(self):
        """Neto negativo en efectivo: el asiento entre transitorias se invierte.

        Desde la tarea 86066 el asiento combinado lleva una pata de entradas
        (venta 40) y otra de salidas (devolucion 100), cada una invertida por
        ``use_suspense``; el neto que mueve cada cuenta es el mismo de antes."""
        self._configure_cross(self.combined_cash_method)
        suspense_origin, suspense_cross = self._configure_use_suspense_accounts(
            self.combined_cash_method
        )
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.combined_cash_method,
            amount=40.0,
            tax_amount=8.0,
            name="OL/CROSS/CASH-NET-NEG-SALE",
        )
        self._create_paid_order(
            session,
            method=self.combined_cash_method,
            amount=-100.0,
            tax_amount=-8.0,
            name="OL/CROSS/CASH-NET-NEG-REFUND",
        )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1)
        origin_leg = moves.line_ids.filtered(
            lambda l: l.account_id == suspense_origin
        )
        cross_leg = moves.line_ids.filtered(lambda l: l.account_id == suspense_cross)
        self.assertEqual(sorted(origin_leg.mapped("balance")), [-40.0, 100.0])
        self.assertEqual(sorted(cross_leg.mapped("balance")), [-100.0, 40.0])
        self.assertAlmostEqual(sum(origin_leg.mapped("balance")), 60.0, places=2, msg="100 - 40")
        self.assertAlmostEqual(sum(cross_leg.mapped("balance")), -60.0, places=2)
        self.assertGreater(
            sum(origin_leg.mapped("foreign_debit")) - sum(origin_leg.mapped("foreign_credit")),
            0.0,
            "el alterno tambien se invierte",
        )
        self.assertGreater(
            sum(cross_leg.mapped("foreign_credit")) - sum(cross_leg.mapped("foreign_debit")), 0.0
        )
        self.assertFalse(
            moves.line_ids.filtered(
                lambda l: l.account_id in (self.account_cash, self.account_real_bank)
            ),
            "tampoco en el espejo entran la cuenta del diario ni la liquidez real",
        )

    def test_cash_sale_skipped_when_journal_has_no_suspense_account(self):
        """Sin Cuenta transitoria en el diario, el metodo cash se omite con un aviso en el log.

        Es la misma degradacion que ya aplicaba a un metodo sin diarios de
        cruce: configuracion incompleta, no error. El cierre de sesion no
        puede caerse por esto.
        """
        self._configure_cross(self.split_cash_method)
        self.assertFalse(
            self.split_cash_method.journal_id.suspense_account_id,
            "fixture: el diario de caja no trae suspense",
        )
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_cash_method,
            amount=58.0,
            tax_amount=8.0,
            name="OL/CROSS/CASH-NO-SUSPENSE",
        )

        with self.assertLogs("odoo.addons.l10n_ve_pos.models.pos_session", "WARNING"):
            session._validate_cross_move()

        self.assertEqual(len(self._cross_moves()), 0)

    def test_cash_sale_skipped_when_cross_journal_has_no_suspense_account(self):
        """Falta la transitoria del DESTINO: se omite, no revienta el cierre.

        Es el lado que no cubria el guard original. Sin el, la pata destino
        sale con ``account_id = False`` y el insert viola
        ``account_move_line_check_accountable_required_fields`` dentro de
        ``action_pos_session_close``, tumbando el cierre de la sesion.
        """
        self._configure_cross(self.split_cash_method)
        suspense_origin = self.env["account.account"].create(
            {
                "name": "C Only Origin Suspense",
                "code": "197777C",
                "account_type": "asset_current",
                "company_ids": [(6, 0, [self.company.id])],
            }
        )
        self.split_cash_method.journal_id.suspense_account_id = suspense_origin.id
        self.assertFalse(
            self.real_bank_journal.suspense_account_id,
            "fixture: el diario afectado se queda sin transitoria a proposito",
        )
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_cash_method,
            amount=58.0,
            tax_amount=8.0,
            name="OL/CROSS/CASH-NO-DEST-SUSPENSE",
        )

        with self.assertLogs("odoo.addons.l10n_ve_pos.models.pos_session", "WARNING"):
            session._validate_cross_move()

        self.assertEqual(len(self._cross_moves()), 0)

    def test_cash_sale_emits_the_move_even_when_both_suspense_accounts_match(self):
        """Las dos transitorias en la misma cuenta: el asiento se emite igual.

        Es la configuracion POR DEFECTO de Odoo --
        ``account_journal._compute_suspense_account_id`` cae en
        ``company.account_journal_suspense_account_id`` y el plan contable se
        la asigna a todo diario cash/bank. En el diario de caja de la sesion el
        asiento queda sin efecto contable, y eso es lo buscado: delata la
        configuracion incompleta en vez de esconderla, igual que ya hace el
        cruce del cash in/out. Decision del ticket 15219. Sin linea de extracto:
        no se sabe cual pata es la del diario real.

        Desde el ticket 15399 esa configuracion ya no se puede guardar
        (``pos.payment.method.currency._check_distinct_suspense_accounts``): la prueba
        iguala las transitorias por SQL, como un metodo guardado antes.
        """
        method = self.combined_cash_method
        self._configure_cross(method)
        shared_suspense = self.env["account.account"].create(
            {
                "name": "C Shared Suspense",
                "code": "196666C",
                "account_type": "asset_current",
                "company_ids": [(6, 0, [self.company.id])],
            }
        )
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE account_journal SET suspense_account_id = %s WHERE id IN %s",
            (
                shared_suspense.id,
                (method.journal_id.id, self.real_bank_journal.id),
            ),
        )
        self.env.invalidate_all()
        session = self._new_session().with_company(self.company)
        order = self._create_paid_order(
            session,
            method=method,
            amount=58.0,
            tax_amount=8.0,
            foreign_rate=36.5,
            name="OL/CROSS/CASH-SHARED-SUSPENSE",
        )
        payment = order.payment_ids[0]

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1, "el asiento se crea aunque no mueva nada")
        legs = moves.line_ids.filtered(lambda l: l.account_id == shared_suspense)
        self.assertEqual(len(legs), 2, "las dos patas caen en la misma cuenta")
        self.assertAlmostEqual(sum(legs.mapped("debit")), payment.amount, places=2)
        self.assertAlmostEqual(sum(legs.mapped("credit")), payment.amount, places=2)
        self.assertFalse(
            self._real_statement_lines(),
            "sin una transitoria por diario no se sabe cual pata es la del diario "
            "real: no se crea su linea de extracto",
        )

    def test_use_suspense_incoming_uses_both_suspense_accounts(self):
        """``use_suspense=True``, entrada: ninguna pata usa las cuentas de
        ``use_suspense=False`` (``default_account_id`` / ``payment_account_id``
        de ``cross_journal``) -- ambas caen en el ``suspense_account_id`` de
        su propio diario.

        Usado por ``binaural_pos_close.try_cash_in_out``: ese flujo nunca fija
        ``counterpart_account_id`` en su linea de extracto, asi que la nativa
        cae en ``journal_id.suspense_account_id``, no en ``default_account_id``
        -- ese es el saldo que este modo debe drenar. Se llama directo a
        ``_create_cross_move_for`` con importes planos, sin pasar por
        ``try_cash_in_out`` (vive en otro modulo).
        """
        suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        self._configure_cross(self.split_cash_method)
        session = self._new_session().with_company(self.company)

        move = session._create_cross_move_for(
            self.split_cash_method,
            self.payment_currency,
            amount=58.0,
            foreign_amount=58.0 * 36.5,
            foreign_rate=36.5,
            partner=self.env["res.partner"],
            date=fields.Datetime.now(),
            ref="use_suspense incoming",
            use_suspense=True,
        )

        self.assertEqual(move.state, "posted")
        real_leg, transitory_leg = self._legs(
            move, suspense_origin, real_account=suspense_real
        )
        self.assertFalse(
            move.line_ids.filtered(lambda l: l.account_id == self.account_cash),
            "default_account_id no debe aparecer: ese saldo ya lo drena el "
            "cruce use_suspense=False (ventas), este es un saldo distinto",
        )
        self.assertFalse(
            move.line_ids.filtered(lambda l: l.account_id == self.account_real_bank),
            "tampoco la cuenta de liquidez confirmada de cross_journal",
        )
        # Polaridad invertida respecto a use_suspense=False: suspense_account_id
        # recibe siempre el lado nativo opuesto a default_account_id para el
        # mismo movimiento, asi que limpiarla debita la transitoria (no la
        # acredita) y acredita la real (no la debita).
        self.assertAlmostEqual(transitory_leg.debit, 58.0, places=2)
        self.assertAlmostEqual(transitory_leg.foreign_debit, 58.0 * 36.5, places=2)
        self.assertAlmostEqual(real_leg.credit, 58.0, places=2)
        self.assertAlmostEqual(real_leg.foreign_credit, 58.0 * 36.5, places=2)

    def test_use_suspense_outgoing_mirrors_incoming(self):
        """``use_suspense=True``, salida (``amount<0``): espejo exacto de la
        entrada -- se debita la real y se acredita la transitoria."""
        suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        self._configure_cross(self.split_cash_method)
        session = self._new_session().with_company(self.company)

        move = session._create_cross_move_for(
            self.split_cash_method,
            self.payment_currency,
            amount=-25.0,
            foreign_amount=-25.0 * 36.5,
            foreign_rate=36.5,
            partner=self.env["res.partner"],
            date=fields.Datetime.now(),
            ref="use_suspense outgoing",
            use_suspense=True,
        )

        real_leg, transitory_leg = self._legs(
            move, suspense_origin, real_account=suspense_real
        )
        self.assertAlmostEqual(transitory_leg.credit, 25.0, places=2)
        self.assertAlmostEqual(real_leg.debit, 25.0, places=2)

    def test_use_suspense_eligibility_requires_both_suspense_accounts(self):
        """``_is_cross_move_eligible(..., use_suspense=True)`` exige la
        ``suspense_account_id`` de LOS DOS diarios -- el del metodo y el
        ``cross_journal`` --, mientras que a ``use_suspense=False`` (cruce de
        banco, diferencias de cierre) le basta con ``default_account_id``
        resuelto."""
        self._configure_cross(self.split_cash_method)
        session = self._new_session().with_company(self.company)

        self.assertFalse(
            self.split_cash_method.journal_id.suspense_account_id,
            "fixture: sin configurar todavia",
        )
        self.assertTrue(
            session._is_cross_move_eligible(self.split_cash_method, self.payment_currency),
            "use_suspense=False (cruce de banco, diferencias) ya es elegible "
            "con default_account_id resuelto",
        )
        self.assertFalse(
            session._is_cross_move_eligible(self.split_cash_method, self.payment_currency, use_suspense=True),
            "use_suspense=True no es elegible sin suspense_account_id en el diario",
        )

        suspense_origin = self.env["account.account"].create(
            {
                "name": "C Eligibility Suspense",
                "code": "199999C",
                "account_type": "asset_current",
                "company_ids": [(6, 0, [self.company.id])],
            }
        )
        self.split_cash_method.journal_id.suspense_account_id = suspense_origin.id
        self.assertFalse(
            session._is_cross_move_eligible(self.split_cash_method, self.payment_currency, use_suspense=True),
            "con el origen configurado pero el destino vacio sigue sin ser "
            "elegible: esa pata saldria con account_id = False y tumbaria el "
            "cierre de la sesion",
        )

        suspense_destination = self.env["account.account"].create(
            {
                "name": "C Eligibility Suspense Destination",
                "code": "198888C",
                "account_type": "asset_current",
                "company_ids": [(6, 0, [self.company.id])],
            }
        )
        self.real_bank_journal.suspense_account_id = suspense_destination.id
        self.assertTrue(
            session._is_cross_move_eligible(self.split_cash_method, self.payment_currency, use_suspense=True),
            "con las dos transitorias configuradas si es elegible",
        )

    # ------------------------------------------------------------------
    # Elegibilidad
    # ------------------------------------------------------------------
    def test_no_cross_move_when_not_foreign_currency(self):
        """A payment made in the currency of the order is not crossed, even
        when its method has the cross journals for a foreign currency."""
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=58.0,
            tax_amount=8.0,
            name="OL/CROSS/NOT-FOREIGN",
            payment_currency=False,
        )

        session._validate_cross_move()

        self.assertEqual(len(self._cross_moves()), 0)

    def test_no_cross_move_when_journal_missing(self):
        """Falta un diario de cruce: no crea nada ni rompe."""
        for missing in ("cross_account_journal", "cross_journal"):
            with self.subTest(missing=missing):
                # Odoo bloquea escribir sobre un pos.payment.method mientras
                # tenga una sesion abierta -- configurar ANTES de abrir la
                # sesion de esta iteracion.
                self._configure_cross(
                    self.split_bank_method,
                    cross_account_journal=(missing != "cross_account_journal"),
                    cross_journal=(missing != "cross_journal"),
                )
                session = self._new_session().with_company(self.company)
                self._create_paid_order(
                    session,
                    method=self.split_bank_method,
                    amount=58.0,
                    tax_amount=8.0,
                    name=f"OL/CROSS/MISSING-{missing}",
                )

                session._validate_cross_move()

                self.assertEqual(len(self._cross_moves()), 0)

                # Liberar la sesion (sin pasar por el cierre real) para que
                # la siguiente iteracion pueda reconfigurar el metodo y abrir
                # una sesion nueva sobre el mismo pos.config.
                session.write({"state": "closed"})

    def test_pay_later_method_is_not_eligible(self):
        """Un metodo pay_later nunca cruza: no hay transitoria que vaciar.

        El guard no es redundante: un pay_later no tiene ``journal_id``, asi
        que ``_get_cross_transitory_account`` caeria en el fallback de la POS
        receivable y lo daria por elegible sin este chequeo explicito.
        """
        pay_later_method = self.env["pos.payment.method"].create(
            {
                "name": "C Pay Later",
                "type": "pay_later",
                "split_transactions": False,
                "company_id": self.company.id,
                "journal_id": False,
                "currency_ids": [Command.set(self.payment_currency.ids)],
            }
        )
        self.env["pos.payment.method.currency"].create(
            {
                "payment_method_id": pay_later_method.id,
                "currency_id": self.payment_currency.id,
                "cross_account_journal": self.cross_account_journal.id,
                "cross_journal": self.real_bank_journal.id,
            }
        )
        self.assertEqual(pay_later_method.type, "pay_later")
        session = self._new_session().with_company(self.company)

        self.assertFalse(session._is_cross_move_eligible(pay_later_method, self.payment_currency))
        self.assertTrue(
            session._get_cross_transitory_account(pay_later_method),
            "el fallback si resuelve una cuenta: lo que excluye al metodo es el tipo",
        )

    # ------------------------------------------------------------------
    # Regresiones ya cubiertas antes de este refactor
    # ------------------------------------------------------------------
    def test_cross_move_name_takes_journal_sequence_on_post(self):
        """El asiento toma la secuencia de `cross_account_journal` al publicarse.

        Antes del fix, `name` se fijaba con un literal en el ``create()`` del
        ``account.move`` -- eso bloquea para siempre la asignacion nativa de
        secuencia (``_compute_name``/``_set_next_sequence`` solo corren cuando
        ``name`` esta vacio o es '/'). El texto descriptivo va en ``ref``,
        dejando ``name`` libre para que Odoo lo asigne al publicar, que desde
        la tarea 86801 ocurre al crear el cruce.
        """
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=58.0,
            tax_amount=8.0,
            foreign_rate=36.5,
            name="OL/CROSS/SEQUENCE",
        )

        session._validate_cross_move()

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        self.assertEqual(move.state, "posted")
        self.assertTrue(
            move.name and move.name != "/",
            "al publicar, Odoo debe asignar la secuencia del diario cross_account_journal",
        )
        self.assertTrue(
            move.ref.startswith(session.name),
            "el texto descriptivo vive en ref, no en name",
        )
        self.assertNotEqual(move.name, move.ref, "name NO debe quedar congelado con el texto")

    # ------------------------------------------------------------------
    # Trazabilidad: distinguir los borradores entre si
    # ------------------------------------------------------------------
    def test_split_refs_identify_each_payment_of_the_same_order(self):
        """Dos pagos del MISMO metodo en la MISMA orden dan refs distintos.

        Con granularidad split cada pago genera su propio borrador, todos con
        la misma fecha, mismo diario y (si los importes coinciden) mismo
        importe. Si el ref se quedara en el nombre de la orden, una orden
        pagada en dos partes con el mismo metodo produciria dos borradores
        identicos e inauditables -- por eso el ref baja hasta el pago.
        """
        self._configure_cross(self.split_cash_method)
        self._configure_use_suspense_accounts(self.split_cash_method)
        session = self._new_session().with_company(self.company)
        order = self._create_paid_order(
            session,
            method=self.split_cash_method,
            amount=50.0,
            tax_amount=8.0,
            foreign_rate=36.5,
            name="OL/CROSS/TWO-PAYMENTS",
        )
        # Segundo pago del mismo metodo sobre la misma orden, mismo importe:
        # el peor caso para distinguirlos.
        order.add_payment(
            {
                "name": "",
                "pos_order_id": order.id,
                "amount": 50.0,
                "payment_method_id": self.split_cash_method.id,
                "payment_date": order.date_order,
                "foreign_rate": 36.5,
                "foreign_amount": 50.0 * 36.5,
                "foreign_currency_id": self.payment_currency.id,
                "amount_currency": 50.0 * 36.5,
            }
        )
        self.assertEqual(len(order.payment_ids), 2)

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 2, "un borrador por cada pago")
        refs = moves.mapped("ref")
        self.assertEqual(len(set(refs)), 2, f"los refs deben distinguirse: {refs}")
        for ref in refs:
            self.assertIn(order.name, ref, "el ref nombra la orden")

    def test_split_move_header_carries_the_partner(self):
        """El borrador split lleva el socio en la cabecera, no solo en las lineas.

        En la lista de asientos la columna Socio lee `account.move.partner_id`;
        sin esto sale vacia y el contador no puede saber de que cliente es cada
        borrador sin abrirlo.
        """
        partner = self.env["res.partner"].create(
            {"name": "C Cross Customer", "company_id": False}
        )
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=58.0,
            tax_amount=8.0,
            name="OL/CROSS/PARTNER",
            partner_id=partner.id,
        )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves.partner_id, partner)

    def test_partner_from_another_company_does_not_block_the_cross_move(self):
        """Un cliente de otra compania no debe tumbar el cierre de sesion.

        `account.move.partner_id` es check_company=True mientras que
        `account.move.line.partner_id` no lo es, y `pos.order.partner_id` no
        tiene chequeo de compania -- Odoo acepta una orden cuyo cliente es de
        otra compania. Propagarlo a la cabecera lanzaria UserError y
        bloquearia el cierre completo, a cambio de una simple mejora de
        legibilidad. En ese caso la cabecera va sin socio, pero el asiento se
        crea igual y las lineas conservan el partner.
        """
        other_company = self.env["res.company"].create({"name": "C Other Co"})
        foreign_partner = self.env["res.partner"].create(
            {"name": "C Foreign Customer", "company_id": other_company.id}
        )
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=58.0,
            tax_amount=8.0,
            name="OL/CROSS/FOREIGN-PARTNER",
            partner_id=foreign_partner.id,
        )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1, "el cruce se crea igual, no revienta")
        self.assertFalse(
            moves.partner_id, "la cabecera va sin socio para no violar check_company"
        )
        self.assertEqual(
            moves.line_ids.partner_id,
            foreign_partner,
            "las lineas si conservan el partner: no tienen check_company",
        )

    def test_combine_move_ref_names_the_session_and_has_no_partner(self):
        """El borrador combine referencia la sesion y no lleva socio.

        Agrupa pagos de varios clientes, asi que fijar uno en la cabecera
        seria enganoso -- mismo criterio que el account.payment combinado
        nativo, que tampoco lleva partner.
        """
        self._configure_cross(self.combined_bank_method)
        session = self._new_session().with_company(self.company)
        for i in range(2):
            self._create_paid_order(
                session,
                method=self.combined_bank_method,
                amount=50.0,
                tax_amount=8.0,
                name=f"OL/CROSS/COMBINE-REF-{i}",
            )

        session._validate_cross_move()

        moves = self._cross_moves()
        self.assertEqual(len(moves), 1)
        self.assertIn(session.name, moves.ref)
        self.assertFalse(moves.partner_id, "combine agrupa varios clientes: sin socio")

    # ------------------------------------------------------------------
    # Diario real, etiquetas y ventas omitidas (tarea 86801)
    # ------------------------------------------------------------------
    def test_cross_lines_take_the_session_label(self):
        """Las lineas del cruce llevan la ``ref`` como etiqueta, con la sesion y
        el metodo: es lo que muestra el tablero de conciliacion del diario real,
        donde antes todas decian "PoS Payment Method Adjustment"."""
        self._configure_cross(self.combined_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.combined_bank_method,
            amount=50.0,
            tax_amount=8.0,
            name="OL/CROSS/LABEL",
        )

        session._validate_cross_move()

        move = self._cross_moves()
        self.assertEqual(
            move.ref, f"{session.name} · Sales · {self.combined_bank_method.name}"
        )
        self.assertEqual(set(move.line_ids.mapped("name")), {move.ref})

    def test_cash_cross_creates_its_statement_line_in_the_real_journal(self):
        """Un cruce que deja el dinero en la transitoria del diario real crea su
        linea de extracto en ese diario: mismo monto (en la moneda del diario),
        misma alterna, misma etiqueta. Su contrapartida cae en esa transitoria
        con el signo contrario, asi que se concilia uno a uno con el cruce."""
        suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        suspense_real.reconcile = True
        self._configure_cross(self.split_cash_method)
        session = self._new_session().with_company(self.company)

        move = session._create_cross_move_for(
            self.split_cash_method,
            self.payment_currency,
            amount=-25.0,
            # La tasa del dia (``_create_rate_of_day``), como el cruce de una
            # entrada/salida: la linea de extracto convierte a la de su fecha.
            foreign_amount=-25.0 * 40.0,
            foreign_rate=40.0,
            partner=self.env["res.partner"],
            date=fields.Datetime.now(),
            ref="Salida",
            use_suspense=True,
        )

        real_leg, _transitory_leg = self._legs(move, suspense_origin, real_account=suspense_real)
        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertEqual(st_line.payment_ref, "Salida")
        self.assertEqual(st_line.date, move.date)
        self.assertAlmostEqual(st_line.amount, real_leg.amount_currency, places=2)
        self.assertGreater(st_line.amount, 0, "la salida de la caja entra al diario real")
        self.assertAlmostEqual(st_line.foreign_amount, 25.0 * 40.0, places=2)

        # Se concilia sola contra su cruce: la transitoria queda saldada.
        st_suspense = st_line.move_id.line_ids.filtered(lambda l: l.account_id == suspense_real)
        self.assertAlmostEqual(st_suspense.balance, -real_leg.balance, places=2)
        self.assertTrue(real_leg.reconciled)
        self.assertTrue(st_suspense.reconciled)
        self.assertEqual(st_suspense.full_reconcile_id, real_leg.full_reconcile_id)
        self.assertTrue(st_line.is_reconciled, "no queda pendiente en el tablero")
        self.assertAlmostEqual(self._balance(suspense_real), 0.0, places=2)

    def _cash_cross_out(self, foreign_rate=40.0):
        """Salida de 25 cruzada con ``use_suspense=True`` a la tasa ``foreign_rate``
        (la del día es 40)."""
        session = self._new_session().with_company(self.company)
        return session._create_cross_move_for(
            self.split_cash_method,
            self.payment_currency,
            amount=-25.0,
            foreign_amount=-25.0 * foreign_rate,
            foreign_rate=foreign_rate,
            partner=self.env["res.partner"],
            date=fields.Datetime.now(),
            ref="Salida",
            use_suspense=True,
        )

    def test_cross_moves_are_posted_by_default(self):
        """La opción de publicar los cruces viene marcada en una compañía nueva."""
        company = self.env["res.company"].create({"name": "C Compania nueva 86801"})
        self.assertTrue(company.pos_post_cross_moves)

    def _draft_cash_cross_out(self):
        """Salida cruzada con la compañía que deja los cruces en borrador."""
        _suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        suspense_real.reconcile = True
        self._configure_cross(self.split_cash_method)
        self.company.pos_post_cross_moves = False
        return self._cash_cross_out(), suspense_real

    def test_cross_left_in_draft_without_its_statement_line(self):
        """Sin "Publicar los cruces del PdV" el cruce queda en borrador, sabe de
        qué sesión y método es, y todavía no crea la línea del diario real."""
        move, _suspense_real = self._draft_cash_cross_out()

        self.assertEqual(move.state, "draft")
        self.assertEqual(move.pos_cross_payment_method_id, self.split_cash_method)
        self.assertTrue(move.pos_cross_session_id)
        self.assertFalse(self._real_statement_lines())

    def test_posting_the_draft_cross_creates_and_reconciles_its_statement_line(self):
        """Cuando contabilidad publica el borrador se crea la línea del diario
        real, conciliada contra el cruce, como si se hubiera publicado solo."""
        move, suspense_real = self._draft_cash_cross_out()

        move.action_post()

        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertEqual(st_line.pos_cross_real_move_id, move)
        self.assertEqual(st_line.payment_ref, "Salida")
        self.assertTrue(st_line.is_reconciled)
        self.assertAlmostEqual(self._balance(suspense_real), 0.0, places=2)

    def test_posting_the_cross_again_keeps_one_statement_line(self):
        """Publicado, pasado a borrador y publicado otra vez: sigue con una sola
        línea en el diario real, conciliada."""
        move, _suspense_real = self._draft_cash_cross_out()
        move.action_post()

        move.button_draft()
        move.action_post()

        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertTrue(st_line.is_reconciled)

    def test_cancelling_the_cross_removes_its_statement_line(self):
        """Cancelar un cruce publicado quita su línea del diario real: el dinero
        no se movió y el diario real no lo muestra."""
        move, suspense_real = self._draft_cash_cross_out()
        move.action_post()
        self.assertEqual(len(self._real_statement_lines()), 1)

        move.button_cancel()

        self.assertEqual(move.state, "cancel")
        self.assertFalse(self._real_statement_lines())
        self.assertFalse(move.pos_cross_real_statement_line_ids)
        self.assertAlmostEqual(self._balance(suspense_real), 0.0, places=2)

    def test_draft_cross_reposted_with_another_amount_has_one_line_with_it(self):
        """Pasado a borrador, cambiado el monto y publicado otra vez: la línea
        vieja no queda en el diario real; la nueva trae el monto nuevo y queda
        conciliada."""
        move, suspense_real = self._draft_cash_cross_out()
        move.action_post()
        old_line = self._real_statement_lines()
        old_amount = old_line.amount

        move.button_draft()
        self.assertFalse(old_line.exists(), "en borrador el cruce no deja línea")
        move.write(
            {
                "line_ids": [
                    Command.update(
                        line.id,
                        {
                            "amount_currency": line.amount_currency * 2,
                            "balance": line.balance * 2,
                            "foreign_debit": line.foreign_debit * 2,
                            "foreign_credit": line.foreign_credit * 2,
                        },
                    )
                    for line in move.line_ids
                ]
            }
        )
        move.action_post()

        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertAlmostEqual(st_line.amount, old_amount * 2, places=2)
        self.assertTrue(st_line.is_reconciled)
        self.assertAlmostEqual(self._balance(suspense_real), 0.0, places=2)

    def test_cross_line_inside_a_bank_statement_blocks_the_draft(self):
        """Si contabilidad ya metió la línea del diario real en un extracto
        válido, el cruce no se cancela: el core no deja borrar la línea de un
        extracto válido y todo se revierte."""
        move, _suspense_real = self._draft_cash_cross_out()
        move.action_post()
        st_line = self._real_statement_lines()
        self.env["account.bank.statement"].create(
            {"name": "C Extracto 86801", "line_ids": [(6, 0, st_line.ids)]}
        )

        with self.assertRaises(UserError):
            move.button_cancel()

        self.assertEqual(move.state, "posted")
        self.assertTrue(st_line.exists())

    def test_posting_the_draft_cross_from_another_current_company(self):
        """Contabilidad publica el borrador con otra compañía activa: la línea
        se crea en el diario real de la compañía del cruce, conciliada."""
        move, suspense_real = self._draft_cash_cross_out()
        other_company = self.env["res.company"].create({"name": "C Otra compania 86801"})
        self.env.user.company_ids |= other_company

        move.with_company(other_company).action_post()

        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertEqual(st_line.company_id, self.company)
        self.assertEqual(st_line.journal_id, self.real_bank_journal)
        self.assertTrue(st_line.is_reconciled)
        self.assertAlmostEqual(self._balance(suspense_real), 0.0, places=2)

    def _upgrade_from_19(self, move, plan, **method_columns):
        """Sube a 20.0 el cruce ``move``, hecho en 19.0 con un método propio de
        la moneda (``split_cash_method``): sin la moneda del cruce y con los
        diarios en el método, no en su moneda. ``plan`` son las filas
        ``(método viejo, moneda, diario real)`` de la unión en
        ``combined_cash_method``; ``method_columns``, lo que 19.0 guardaba en el
        método del cruce."""
        cr = self.env.cr
        move.pos_cross_currency_id = False
        self.split_cash_method.currency_setting_ids.unlink()
        self.env.flush_all()
        cr.execute("DROP TABLE IF EXISTS l10n_ve_pos_method_merge")
        cr.execute(
            """
            CREATE TABLE l10n_ve_pos_method_merge (
                id SERIAL PRIMARY KEY, config_id INTEGER, keeper_id INTEGER NOT NULL,
                old_id INTEGER NOT NULL, currency_id INTEGER, cross_journal INTEGER,
                cross_account_journal INTEGER, apply_igtf BOOLEAN DEFAULT FALSE,
                done BOOLEAN DEFAULT FALSE
            )
            """
        )
        for method, currency, cross_journal in plan:
            cr.execute(
                "INSERT INTO l10n_ve_pos_method_merge "
                "(config_id, keeper_id, old_id, currency_id, cross_journal, cross_account_journal) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    self.config.id,
                    self.combined_cash_method.id,
                    method.id,
                    currency.id or None,
                    cross_journal.id,
                    self.cross_account_journal.id,
                ),
            )
        cr.execute(
            "ALTER TABLE pos_payment_method "
            "ADD COLUMN IF NOT EXISTS is_foreign_currency boolean, "
            "ADD COLUMN IF NOT EXISTS tender_currency_id integer, "
            "ADD COLUMN IF NOT EXISTS cross_journal integer, "
            "ADD COLUMN IF NOT EXISTS cross_account_journal integer"
        )
        cr.execute(
            "UPDATE pos_payment_method SET is_foreign_currency = %s, tender_currency_id = %s, "
            "cross_journal = %s, cross_account_journal = %s WHERE id = %s",
            (
                method_columns.get("is_foreign_currency", False),
                method_columns.get("tender_currency_id"),
                self.real_bank_journal.id,
                self.cross_account_journal.id,
                self.split_cash_method.id,
            ),
        )
        _load("l10n_ve_pos/migrations/20.0.1.0.0/post-migrate.py", "pos_post_migrate").migrate(
            cr, "19.0.1.38.0"
        )
        self.env.invalidate_all()

    def _assert_one_reconciled_real_line(self, move, suspense_real):
        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertEqual(st_line.pos_cross_real_move_id, move)
        self.assertTrue(st_line.is_reconciled)
        self.assertAlmostEqual(self._balance(suspense_real), 0.0, places=2)

    def test_draft_cross_of_19_is_posted_with_its_statement_line(self):
        """Un cruce que subió de 19.0 en borrador pasa al método que queda, con
        su moneda, y al publicarlo crea su línea en el diario real."""
        move, suspense_real = self._draft_cash_cross_out()
        self._upgrade_from_19(
            move, [(self.split_cash_method, self.payment_currency, self.real_bank_journal)]
        )
        self.assertEqual(move.pos_cross_payment_method_id, self.combined_cash_method)
        self.assertEqual(move.pos_cross_currency_id, self.payment_currency)

        move.action_post()

        self._assert_one_reconciled_real_line(move, suspense_real)

    def test_posted_cross_of_19_gets_its_statement_line_again(self):
        """Un cruce publicado en 19.0, pasado a borrador y publicado otra vez en
        20.0 vuelve a tener su línea en el diario real."""
        move, suspense_real = self._draft_cash_cross_out()
        move.action_post()
        self._upgrade_from_19(
            move, [(self.split_cash_method, self.payment_currency, self.real_bank_journal)]
        )
        self._assert_one_reconciled_real_line(move, suspense_real)

        move.button_draft()
        self.assertFalse(self._real_statement_lines())
        move.action_post()

        self._assert_one_reconciled_real_line(move, suspense_real)

    def test_cross_of_19_in_a_third_currency_keeps_its_own_journals(self):
        """El método que cobraba en una tercera moneda se une sin moneda: su
        cruce queda en él, con los diarios que tenía."""
        euro = self.env.ref("base.EUR")
        move, suspense_real = self._draft_cash_cross_out()
        self._upgrade_from_19(
            move,
            [(self.split_cash_method, self.env["res.currency"], self.real_bank_journal)],
            tender_currency_id=euro.id,
        )
        self.assertFalse(self.split_cash_method.active)
        self.assertEqual(move.pos_cross_payment_method_id, self.split_cash_method)
        self.assertEqual(move.pos_cross_currency_id, euro)

        move.action_post()

        self._assert_one_reconciled_real_line(move, suspense_real)

    def test_cross_of_19_keeps_its_journal_when_the_merge_took_another(self):
        """Dos métodos de la misma moneda con distinto diario real: el que queda
        tiene el diario del otro, así que el cruce conserva el suyo."""
        move, suspense_real = self._draft_cash_cross_out()
        self._upgrade_from_19(
            move,
            [
                (self.split_cash_method, self.payment_currency, self.real_bank_journal),
                (self.combined_cash_method, self.payment_currency, self.bank_journal),
            ],
            is_foreign_currency=True,
        )
        self.assertEqual(move.pos_cross_payment_method_id, self.split_cash_method)

        move.action_post()

        self._assert_one_reconciled_real_line(move, suspense_real)

    def _legacy(self, move):
        """El cruce como quedaba antes de la tarea 86801: sin sesión, método ni
        moneda."""
        move.write(
            {
                "pos_cross_session_id": False,
                "pos_cross_payment_method_id": False,
                "pos_cross_currency_id": False,
            }
        )
        return move

    def test_legacy_draft_crosses_split_into_sales_and_others(self):
        """La migración 20.0.1.0.14 detecta los borradores de antes de la tarea:
        la venta en efectivo va con las ventas y, con el signo de la 15219, se
        marca; una salida va con los otros. Un borrador nuevo (con su sesión) no
        es de antes y no aparece."""
        method = self.combined_cash_method
        self._configure_cross(method)
        suspense_origin, _suspense_cross = self._configure_use_suspense_accounts(method)
        self.company.pos_post_cross_moves = False
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session, method=method, amount=58.0, tax_amount=8.0, foreign_rate=36.5,
            name="OL/CROSS/LEGACY",
        )
        self._cross_sales(session)
        sale = self._cross_moves()
        self.assertEqual(len(sale), 1)
        cash_out = session._create_cross_move_for(
            method,
            self.payment_currency,
            amount=-25.0,
            foreign_amount=-1000.0,
            foreign_rate=40.0,
            partner=self.env["res.partner"],
            date=fields.Datetime.now(),
            ref=f"{session.name} · Cash out · 25,00",
            use_suspense=True,
        )
        Move = self.env["account.move"]
        self.assertFalse(Move._l10n_ve_pos_legacy_draft_crosses(), "los nuevos no son de antes")

        self._legacy(sale | cash_out)
        found = Move._l10n_ve_pos_legacy_draft_crosses()[self.company]
        self.assertEqual(found["sales"], sale)
        self.assertEqual(found["other"], cash_out)
        self.assertFalse(found["cash_15219"], "con el signo corregido no se marca")

        # El signo de la 15219: la venta deja en el debe la transitoria del método.
        self.env.flush_all()
        self.env.cr.execute(
            """UPDATE account_move_line
                  SET debit = credit, credit = debit, balance = -balance,
                      amount_currency = -amount_currency
                WHERE move_id = %s""",
            (sale.id,),
        )
        self.env.invalidate_all()
        self.assertGreater(
            sum(sale.line_ids.filtered(lambda l: l.account_id == suspense_origin).mapped("balance")),
            0,
        )
        found = Move._l10n_ve_pos_legacy_draft_crosses()[self.company]
        self.assertEqual(found["cash_15219"], sale)

        with self.assertLogs("odoo.addons.l10n_ve_pos.models.account_move", "WARNING") as logs:
            Move._l10n_ve_pos_log_legacy_draft_crosses()
        self.assertIn(sale.ref, logs.output[0])
        self.assertIn(cash_out.ref, logs.output[0])
        self.assertEqual(sale.state, "draft", "solo los detecta")
        self.assertEqual(cash_out.state, "draft")

    def test_legacy_crosses_recognized_by_the_references_of_19(self):
        """Las referencias que creaba 19.0, escritas tal cual (no con el código
        de la tarea): ventas por pago y combinadas, entradas y salidas y
        diferencias de ``binaural_pos_close``. Un asiento ajeno en el diario de
        cruce no aparece."""
        method = self.combined_cash_method
        self._configure_cross(method)
        self._configure_use_suspense_accounts(method)
        self.company.pos_post_cross_moves = False
        session = self._new_session().with_company(self.company)
        # Los pedidos de Odoo 19 llevan `` - `` en el nombre.
        order = self._create_paid_order(
            session, method=method, amount=58.0, tax_amount=8.0, foreign_rate=36.5,
            name="Caja - Norte - 000012",
        )
        payment = order.payment_ids
        self._cross_sales(session)
        move = self._legacy(self._cross_moves())
        self.assertEqual(len(move), 1)
        line = session.env["account.bank.statement.line"].with_company(self.company).create({
            "journal_id": method.journal_id.id,
            "amount": -25.0,
            "payment_ref": f"{session.name}-out-Retiro",
            "pos_session_id": session.id,
        })
        label = "PoS Payment Method Adjustment"
        no_session = self.env["pos.session"]
        cases = [
            (f"{label} - {session.name}", (True, session)),
            (f"{label} - {order.name} - #{payment.id}", (True, session)),
            (f"{label} - {order.name} - Visa - 1234", (True, session)),
            (f"{label} - Pedido borrado - #{payment.id}", (True, no_session)),
            (f"Ajuste traducido - {order.name} - #{payment.id}", (True, session)),
            (f"{line.payment_ref} - #{line.id}", (False, session)),
            (f"Cash difference observed during the counting (Loss) - closing - {session.name}",
             (False, session)),
            ("Ajuste manual de contabilidad", None),
            ("Factura - #999999999", None),
            ("Reclasificación - enero", None),
        ]
        for ref, expected in cases:
            with self.subTest(ref=ref):
                move.ref = ref
                self.assertEqual(move._l10n_ve_pos_legacy_cross_origins().get(move), expected)
                found = self.env["account.move"]._l10n_ve_pos_legacy_draft_crosses()
                if expected is None:
                    self.assertFalse(found)
                else:
                    kind = "sales" if expected[0] else "other"
                    self.assertEqual(found[self.company][kind], move)

    def test_legacy_crosses_ignore_sessions_of_another_company(self):
        """La sesión se busca en la compañía del asiento."""
        method = self.combined_cash_method
        self._configure_cross(method)
        self._configure_use_suspense_accounts(method)
        self.company.pos_post_cross_moves = False
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session, method=method, amount=58.0, tax_amount=8.0, foreign_rate=36.5,
            name="OL/CROSS/LEGACY/COMPANY",
        )
        self._cross_sales(session)
        move = self._legacy(self._cross_moves())
        move.ref = f"Diferencia - {session.name}"
        self.assertEqual(move._l10n_ve_pos_legacy_cross_origins(), {move: (False, session)})

        other = self.env["res.company"].create({"name": "T Otra 86801"})
        self.env.cr.execute(
            "UPDATE pos_config SET company_id = %s WHERE id = %s", (other.id, session.config_id.id)
        )
        self.env.invalidate_all()
        self.assertFalse(move._l10n_ve_pos_legacy_cross_origins())

    def test_cash_cross_statement_line_left_open_without_reconcilable_transitory(self):
        """Sin "Permitir conciliación" en la transitoria del diario real la línea
        de extracto se crea igual y queda para conciliarla a mano, sin error."""
        _suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        self.assertFalse(suspense_real.reconcile)
        self._configure_cross(self.split_cash_method)

        move = self._cash_cross_out()

        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertFalse(st_line.is_reconciled)
        self.assertFalse(move.line_ids.filtered(lambda l: l.account_id == suspense_real).reconciled)

    def test_cash_cross_statement_line_left_open_when_the_rates_differ(self):
        """Un cruce a otra tasa que la del día (36,5 contra 40) no suma cero en la
        moneda de la compañía con su línea de extracto, que convierte a la de su
        fecha: no se concilia solo (crearía una diferencia en cambio) y queda para
        conciliarlo a mano."""
        _suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        suspense_real.reconcile = True
        self._configure_cross(self.split_cash_method)

        move = self._cash_cross_out(foreign_rate=36.5)

        st_line = self._real_statement_lines()
        real_leg = move.line_ids.filtered(lambda l: l.account_id == suspense_real)
        st_suspense = st_line.move_id.line_ids.filtered(lambda l: l.account_id == suspense_real)
        self.assertAlmostEqual(st_line.amount, real_leg.amount_currency, places=2)
        self.assertNotAlmostEqual(st_suspense.balance, -real_leg.balance, places=2)
        self.assertFalse(real_leg.reconciled)
        self.assertFalse(st_line.is_reconciled)

    def test_cash_cross_statement_line_not_reconciled_twice(self):
        """Una línea del cruce ya conciliada no se vuelve a conciliar: la línea de
        extracto nueva queda abierta, sin error."""
        _suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        suspense_real.reconcile = True
        self._configure_cross(self.split_cash_method)
        move = self._cash_cross_out()
        real_leg = move.line_ids.filtered(lambda l: l.account_id == suspense_real)
        self.assertTrue(real_leg.reconciled)
        extra = self.env["account.bank.statement.line"].with_company(self.company).create(
            {
                "journal_id": self.real_bank_journal.id,
                "amount": real_leg.amount_currency,
                "payment_ref": "Duplicada",
            }
        )

        session = self.env["pos.session"].search([("config_id", "=", self.config.id)], limit=1)
        session._reconcile_statement_line_with_cross(extra, real_leg)

        self.assertFalse(extra.is_reconciled)
        self.assertEqual(len(real_leg.full_reconcile_id.reconciled_line_ids), 2)

    def test_combined_cross_reconciles_each_leg_with_its_statement_line(self):
        """Un cruce combinado con una pata de entradas y otra de salidas crea una
        línea de extracto por pata y concilia cada una contra la suya."""
        _suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.combined_cash_method
        )
        suspense_real.reconcile = True
        self._configure_cross(self.combined_cash_method)
        session = self._new_session().with_company(self.company)

        move = session._create_combined_cross_move(
            self.combined_cash_method,
            self.payment_currency,
            [
                {"amount": 50.0, "foreign_amount": 50.0 * 40.0, "currency_amount": 50.0},
                {"amount": -20.0, "foreign_amount": -20.0 * 40.0, "currency_amount": -20.0},
            ],
            foreign_rate=40.0,
            date=fields.Datetime.now(),
            ref="Ventas",
            use_suspense=True,
        )

        st_lines = self._real_statement_lines()
        self.assertEqual(len(st_lines), 2)
        self.assertTrue(all(st_lines.mapped("is_reconciled")))
        for st_line in st_lines:
            st_suspense = st_line.move_id.line_ids.filtered(lambda l: l.account_id == suspense_real)
            leg = st_suspense.full_reconcile_id.reconciled_line_ids - st_suspense
            self.assertEqual(leg.move_id, move)
            self.assertAlmostEqual(leg.amount_currency, st_line.amount, places=2)
        self.assertAlmostEqual(self._balance(suspense_real), 0.0, places=2)

    def test_cash_in_and_out_get_one_statement_line_each(self):
        """Una entrada y una salida dan una linea de extracto cada una, con signos
        contrarios: el tablero no permite conciliar una linea neta contra dos
        cruces de la misma transitoria."""
        _suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        self._configure_cross(self.split_cash_method)
        session = self._new_session().with_company(self.company)
        for amount, ref in ((50.0, "Entrada"), (-70.0, "Salida")):
            session._create_cross_move_for(
                self.split_cash_method,
                self.payment_currency,
                amount=amount,
                foreign_amount=amount * 36.5,
                foreign_rate=36.5,
                partner=self.env["res.partner"],
                date=fields.Datetime.now(),
                ref=ref,
                use_suspense=True,
            )

        st_lines = self._real_statement_lines()
        self.assertEqual(st_lines.mapped("payment_ref"), ["Entrada", "Salida"])
        cross_legs = self._cross_moves().line_ids.filtered(lambda l: l.account_id == suspense_real)
        self.assertAlmostEqual(
            sum(st_lines.mapped("amount")), sum(cross_legs.mapped("amount_currency")), places=2
        )
        self.assertLess(st_lines[0].amount, 0, "la entrada sale del diario real")
        self.assertGreater(st_lines[1].amount, 0, "la salida entra al diario real")

    def test_bank_cross_creates_no_statement_line(self):
        """Un cruce de banco va a la cuenta de las lineas de pago del diario real,
        no a su transitoria: no hay linea de extracto que crear."""
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=58.0,
            tax_amount=8.0,
            name="OL/CROSS/BANK-NO-ST",
        )

        session._validate_cross_move()

        self.assertEqual(len(self._cross_moves()), 1)
        self.assertFalse(self._real_statement_lines())

    def test_sales_cross_skipped_when_the_method_does_not_cross_sales(self):
        """``_crosses_sales`` en ``False`` (un cajon que cruza cada entrada/salida,
        ``binaural_pos_close``): la venta no se cruza, ni su linea de extracto."""
        self._configure_cross(self.split_cash_method)
        self._configure_use_suspense_accounts(self.split_cash_method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session,
            method=self.split_cash_method,
            amount=20.0,
            tax_amount=4.0,
            name="OL/CROSS/NO-SALES",
        )
        session_class = type(self.env["pos.session"])

        with patch.object(session_class, "_crosses_sales", lambda self, pm: False):
            session._validate_cross_move()

        self.assertFalse(self._cross_moves())
        self.assertFalse(self._real_statement_lines())

    def _balance(self, account):
        return sum(
            self.env["account.move.line"]
            .search([("account_id", "=", account.id), ("parent_state", "=", "posted")])
            .mapped("balance")
        )

    def _journal_statement_line(self, journal, company_amount, **vals):
        """Linea de extracto de ``company_amount`` (moneda de la compania) en
        ``journal``, convertida a la moneda del diario."""
        amount = self.company.currency_id._convert(
            company_amount, journal.currency_id or self.company.currency_id, self.company,
            fields.Date.today(),
        )
        return self.env["account.bank.statement.line"].with_company(self.company).create(
            {"journal_id": journal.id, "amount": amount, "payment_ref": "E2E", **vals}
        )

    def test_cash_sale_cross_offsets_the_cash_out(self):
        """En el diario de caja de la sesion la venta se cruza como la salida que
        la lleva al diario real: acredita la transitoria del metodo, que la
        salida de efectivo del core (``try_cash_in_out``, solo en ese diario)
        deja en el debe, y debita la del ``cross_journal`` (tarea 86801)."""
        method = self.combined_cash_method
        suspense_origin, suspense_cross = self._configure_use_suspense_accounts(method)
        self._configure_cross(method)
        session = self._new_session().with_company(self.company)
        self.assertEqual(self._session_cash_journal(session), method.journal_id)
        self._create_paid_order(
            session, method=method, amount=58.0, tax_amount=8.0, foreign_rate=40.0,
            name="OL/CROSS/CASH-OUT",
        )
        # La salida de efectivo del cierre: sin contrapartida explicita, su otra
        # pata cae en la transitoria del diario (como la del core).
        self._journal_statement_line(method.journal_id, -58.0)

        self._cross_sales(session)

        self.assertAlmostEqual(self._balance(suspense_origin), 0.0, places=2)
        # La transitoria del diario real queda con el cruce y la contrapartida de
        # su linea de extracto, por conciliar; la venta ya esta en su cuenta.
        self.assertAlmostEqual(self._balance(suspense_cross), 0.0, places=2)
        self.assertAlmostEqual(self._balance(self.account_real_bank), 58.0, places=2)

    def test_cash_sale_on_another_journal_crosses_from_its_account(self):
        """Un efectivo en divisa que no es el diario de caja de la sesion no
        recibe ninguna salida: la venta queda en la cuenta de su diario (la
        debita el extracto nativo del cierre) y el cruce la saca de ahi hacia la
        transitoria del diario real, con su linea de extracto. La cuenta del
        diario y su transitoria terminan en cero (tarea 86801, segunda
        revision)."""
        method = self.split_cash_method
        suspense_origin, suspense_cross = self._configure_use_suspense_accounts(method)
        self._configure_cross(method)
        session = self._new_session().with_company(self.company)
        self.assertNotEqual(self._session_cash_journal(session), method.journal_id)
        self._create_paid_order(
            session, method=method, amount=58.0, tax_amount=8.0, foreign_rate=40.0,
            name="OL/CROSS/OTHER-JOURNAL",
        )
        # El extracto nativo del cierre: la venta debita la cuenta del diario.
        self._journal_statement_line(
            method.journal_id, 58.0, counterpart_account_id=self.account_pos_receivable.id
        )

        self._cross_sales(session)

        journal_account = method.journal_id.default_account_id
        move = self._cross_moves()
        self.assertEqual(move.line_ids.filtered(lambda l: l.account_id == journal_account).credit, 58.0)
        self.assertAlmostEqual(self._balance(journal_account), 0.0, places=2)
        self.assertAlmostEqual(self._balance(suspense_origin), 0.0, places=2)
        self.assertAlmostEqual(self._balance(suspense_cross), 0.0, places=2)
        self.assertAlmostEqual(self._balance(self.account_real_bank), 58.0, places=2)
        self.assertGreater(self._real_statement_lines().amount, 0, "la venta entra al diario real")

    def test_cash_refund_on_another_journal_leaves_the_real_journal(self):
        """Reembolso en efectivo (identificando cliente) en un diario al que no
        llegan salidas: el cruce devuelve el dinero de la cuenta del diario real
        a la del diario del metodo, con su linea de extracto negativa."""
        method = self.split_cash_method
        self._configure_use_suspense_accounts(method)
        self._configure_cross(method)
        session = self._new_session().with_company(self.company)
        self._create_paid_order(
            session, method=method, amount=-30.0, tax_amount=-4.0, foreign_rate=40.0,
            name="OL/CROSS/OTHER-JOURNAL-REFUND",
        )
        self._journal_statement_line(
            method.journal_id, -30.0, counterpart_account_id=self.account_pos_receivable.id
        )

        self._cross_sales(session)

        self.assertAlmostEqual(self._balance(method.journal_id.default_account_id), 0.0, places=2)
        self.assertAlmostEqual(self._balance(self.account_real_bank), -30.0, places=2)
        self.assertLess(self._real_statement_lines().amount, 0, "el reembolso sale del diario real")

    def test_cross_created_by_a_pos_user_without_accounting_rights(self):
        """El cajero (solo usuario del PdV) cruza sin permisos contables: el
        asiento y su linea de extracto se crean y publican en sudo, como el
        cierre nativo de la sesion, y la linea de extracto se concilia contra su
        cruce."""
        _suspense_origin, suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        suspense_real.reconcile = True
        self._configure_cross(self.split_cash_method)
        cashier = self.env["res.users"].create(
            {
                "name": "C Cajero 86801",
                "login": "c_cajero_86801",
                "company_id": self.company.id,
                "company_ids": [(6, 0, self.company.ids)],
                "group_ids": [(6, 0, [
                    self.env.ref("base.group_user").id,
                    self.env.ref("point_of_sale.group_pos_user").id,
                ])],
            }
        )
        self.assertFalse(cashier.has_group("account.group_account_invoice"))
        session = self._new_session().with_user(cashier).with_company(self.company)
        self.assertFalse(session.env.su)

        move = session._create_cross_move_for(
            self.split_cash_method,
            self.payment_currency,
            amount=-25.0,
            foreign_amount=-25.0 * 40.0,
            foreign_rate=40.0,
            partner=self.env["res.partner"],
            date=fields.Datetime.now(),
            ref="Salida cajero",
            use_suspense=True,
        )

        self.assertEqual(move.env.user, cashier, "se devuelve en el entorno de quien llama")
        self.assertEqual(move.sudo().state, "posted")
        self.assertEqual(len(self._real_statement_lines()), 1)
        real_leg = move.sudo().line_ids.filtered(lambda l: l.account_id == suspense_real)
        self.assertTrue(real_leg.reconciled)

    def test_statement_line_drops_a_partner_of_another_company(self):
        """La linea de extracto, como la cabecera del cruce, no lleva un socio de
        otra compania (``check_company``): bloquearia el cierre."""
        self._configure_use_suspense_accounts(self.split_cash_method)
        self._configure_cross(self.split_cash_method)
        other_company = self.env["res.company"].create({"name": "C Other Co 86801"})
        foreign_partner = self.env["res.partner"].create(
            {"name": "C Foreign Customer 86801", "company_id": other_company.id}
        )
        session = self._new_session().with_company(self.company)

        move = session._create_cross_move_for(
            self.split_cash_method,
            self.payment_currency,
            amount=-25.0,
            foreign_amount=-25.0 * 40.0,
            foreign_rate=40.0,
            partner=foreign_partner,
            date=fields.Datetime.now(),
            ref="Salida socio",
            use_suspense=True,
        )

        self.assertEqual(move.line_ids.partner_id, foreign_partner)
        st_line = self._real_statement_lines()
        self.assertEqual(len(st_line), 1)
        self.assertFalse(st_line.partner_id)

    def test_amount_currency_uses_configured_foreign_currency_not_hardcoded_id(self):
        """Regresion del bug `currency == 3`: usa self.foreign_currency_id, no un id fijo.

        Configura el cross_journal con la moneda de la COMPANIA (no la
        foranea) explicitamente. Si el codigo comparara contra un id
        hardcodeado en vez de contra `self.foreign_currency_id`, esta
        distincion se perderia silenciosamente.
        """
        self._configure_cross(self.split_bank_method)
        self.real_bank_journal.currency_id = self.company.currency_id
        session = self._new_session().with_company(self.company)
        order = self._create_paid_order(
            session,
            method=self.split_bank_method,
            amount=58.0,
            tax_amount=8.0,
            foreign_rate=36.5,
            name="OL/CROSS/CURRENCY",
        )
        payment = order.payment_ids[0]

        session._validate_cross_move()

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        real_bank_line = move.line_ids.filtered(
            lambda l: l.account_id == self.account_real_bank
        )
        # The line of the real account lives in the currency of the company
        # (not the foreign one): amount_currency must be payment.amount, not
        # payment.foreign_amount.
        self.assertAlmostEqual(real_bank_line.amount_currency, payment.amount, places=2)
        self.assertNotAlmostEqual(
            real_bank_line.amount_currency, payment.foreign_amount, places=2
        )

    # ------------------------------------------------------------------
    # Cash crossed to a real journal in euros (tasks 86066 and 86801)
    # ------------------------------------------------------------------
    def _configure_eur_cross(self, method):
        """Make ``method`` take euros too and cross them to
        ``real_bank_journal``, which is in euros here: neither the currency of
        the company nor the alternate one. 1 USD is 0.80 EUR today.

        Returns the currency and both suspense accounts, as
        ``_configure_use_suspense_accounts`` does."""
        eur = self.env.ref("base.EUR")
        eur.active = True
        self.env["res.currency.rate"].create(
            {
                "name": fields.Date.context_today(self.env.user),
                "currency_id": eur.id,
                "company_id": self.company.id,
                "rate": 0.8,
            }
        )
        self.real_bank_journal.currency_id = eur
        suspense_origin, suspense_real = self._configure_use_suspense_accounts(method)
        suspense_real.reconcile = True
        method.write({"currency_ids": [Command.link(eur.id)]})
        self.env["pos.payment.method.currency"].create(
            {
                "payment_method_id": method.id,
                "currency_id": eur.id,
                "cross_journal": self.real_bank_journal.id,
                "cross_account_journal": self.cross_account_journal.id,
            }
        )
        return eur, suspense_origin, suspense_real

    def _create_eur_payment(self, session, method, *, amount, euros, name):
        """Payment of an order of ``amount`` made with ``euros``."""
        order = self._create_paid_order(
            session, method=method, amount=amount, tax_amount=0.0, foreign_rate=40.0, name=name
        )
        order.payment_ids.write(
            {"foreign_currency_id": self.env.ref("base.EUR").id, "amount_currency": euros}
        )
        return order.payment_ids

    def test_cash_sale_in_euros_enters_the_real_journal_in_euros(self):
        """A cash sale in euros debits the suspense account of the real journal
        with the euros handed over, and credits the one of the method."""
        method = self.combined_cash_method
        eur, suspense_origin, suspense_real = self._configure_eur_cross(method)
        session = self._new_session().with_company(self.company)
        payment = self._create_eur_payment(
            session, method, amount=125.0, euros=100.0, name="OL/CROSS/EUR"
        )

        self._cross_sales(session)

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        self.assertEqual(move.pos_cross_currency_id, eur)
        eur_leg, origin_leg = self._legs(move, suspense_origin, real_account=suspense_real)
        self.assertEqual(eur_leg.currency_id, eur)
        self.assertAlmostEqual(eur_leg.debit, 125.0, places=2)
        self.assertAlmostEqual(eur_leg.amount_currency, 100.0, places=2)
        self.assertAlmostEqual(eur_leg.foreign_debit, payment.foreign_amount, places=2)
        self.assertAlmostEqual(origin_leg.credit, 125.0, places=2)
        self.assertAlmostEqual(origin_leg.foreign_credit, payment.foreign_amount, places=2)
        st_line = self._real_statement_lines()
        self.assertAlmostEqual(st_line.amount, 100.0, places=2)
        self.assertTrue(st_line.is_reconciled)

    def test_split_cash_sale_crosses_each_payment_with_its_euros(self):
        """Identifying the customer, each payment crosses with its own euros."""
        method = self.split_cash_method
        _eur, _suspense_origin, suspense_real = self._configure_eur_cross(method)
        session = self._new_session().with_company(self.company)
        self._create_eur_payment(session, method, amount=125.0, euros=100.0, name="OL/CROSS/EUR-1")
        self._create_eur_payment(session, method, amount=62.5, euros=50.0, name="OL/CROSS/EUR-2")

        self._cross_sales(session)

        moves = self._cross_moves()
        self.assertEqual(len(moves), 2)
        eur_legs = moves.line_ids.filtered(lambda l: l.account_id == suspense_real)
        self.assertEqual(sorted(eur_legs.mapped("amount_currency")), [50.0, 100.0])
        self.assertEqual(sorted(eur_legs.mapped("debit")), [62.5, 125.0])

    def test_cash_sale_and_refund_in_euros_cross_in_two_legs(self):
        """A sale of 20 EUR (1,000) and a refund of 25 EUR at another rate
        (-750): the nets in the currency of the register (+250) and in euros
        (-5) have opposite signs, so each one crosses on its own leg."""
        method = self.combined_cash_method
        _eur, suspense_origin, suspense_real = self._configure_eur_cross(method)
        session = self._new_session().with_company(self.company)
        self._create_eur_payment(session, method, amount=1000.0, euros=20.0, name="OL/CROSS/EUR-S")
        self._create_eur_payment(session, method, amount=-750.0, euros=-25.0, name="OL/CROSS/EUR-R")

        self._cross_sales(session)

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        self.assertEqual(len(move.line_ids), 4)
        for line in move.line_ids:
            self.assertGreaterEqual(line.amount_currency * line.balance, 0.0)
        eur_legs, origin_legs = self._legs(move, suspense_origin, real_account=suspense_real)
        self.assertEqual(sorted(eur_legs.mapped("amount_currency")), [-25.0, 20.0])
        self.assertAlmostEqual(sum(eur_legs.mapped("balance")), 250.0, places=2)
        self.assertAlmostEqual(sum(origin_legs.mapped("balance")), -250.0, places=2)

    # ------------------------------------------------------------------
    # Cuentas que necesita el cruce (TA 83148, H6)
    # ------------------------------------------------------------------
    def _clear_cross_journal_payment_accounts(self, direction):
        """Vacia la cuenta de las lineas de pago de ``real_bank_journal``.

        Se escribe por SQL: ``l10n_ve_accountant``
        (``_check_payment_account_id_required_for_bank``) ya no deja vaciarla
        por el ORM en un diario de banco. El chequeo del cruce sigue cubriendo
        las lineas que quedaron sin cuenta antes de esa restriccion o que se
        crearon en ``install_mode``; esto simula esos datos. Un diario de
        efectivo del core ya nace con estas lineas sin cuenta.
        """
        journal = self.real_bank_journal
        lines = (
            journal.inbound_payment_method_line_ids
            if direction == "inbound"
            else journal.outbound_payment_method_line_ids
        )
        self.env.flush_all()
        self.env.cr.execute(
            SQL(
                "UPDATE account_payment_method_line SET payment_account_id = NULL WHERE id IN %s",
                tuple(lines.ids),
            )
        )
        lines.invalidate_recordset(["payment_account_id"])

    def test_open_check_requires_cross_journal_payment_accounts(self):
        """Abrir la sesion exige la cuenta de las lineas de pago del
        ``cross_journal``: sin ella, la diferencia de apertura del cajon
        foraneo creaba una pata sin cuenta y la apertura reventaba con
        ``account_move_line_check_accountable_required_fields``."""
        self.config._check_cross_move_accounts()  # sin cruce configurado: nada que exigir
        self._configure_cross(self.split_bank_method)
        self.config._check_cross_move_accounts()
        for direction in ("inbound", "outbound"):
            with self.subTest(direction=direction), self.env.cr.savepoint() as savepoint:
                self._clear_cross_journal_payment_accounts(direction)
                with self.assertRaises(ValidationError) as error:
                    self.config._check_cross_move_accounts()
                message = str(error.exception)
                self.assertIn(self.split_bank_method.name, message)
                self.assertIn(self.real_bank_journal.name, message)
                cleared, kept = (
                    ("incoming", "outgoing") if direction == "inbound" else ("outgoing", "incoming")
                )
                self.assertIn(f"{cleared} payments account", message)
                self.assertNotIn(f"{kept} payments account", message)
                savepoint.rollback()

    def test_open_check_cash_method_does_not_require_payment_accounts(self):
        """La venta en efectivo cruza entre transitorias: este modulo no usa
        las lineas de pago del ``cross_journal`` de un metodo de efectivo y no
        las exige (si las usa otro modulo, como la diferencia del cajon
        foraneo de ``binaural_pos_close``, las exige el)."""
        self._configure_cross(self.split_cash_method)
        self._configure_use_suspense_accounts(self.split_cash_method)
        for direction in ("inbound", "outbound"):
            self._clear_cross_journal_payment_accounts(direction)
        self.config._check_cross_move_accounts()

    def test_open_check_requires_suspense_accounts_for_cash(self):
        """Un metodo de efectivo cruza entre las transitorias de sus dos
        diarios: abrir la sesion las exige. Un metodo de banco no las usa."""
        self._configure_cross(self.split_bank_method)
        self.config._check_cross_move_accounts()  # banco: no exige transitorias

        self._configure_cross(self.split_cash_method)
        with self.assertRaises(ValidationError) as error:
            self.config._check_cross_move_accounts()
        message = str(error.exception)
        self.assertIn(self.split_cash_method.name, message)
        self.assertIn(self.split_cash_method.journal_id.name, message)
        self.assertIn(self.real_bank_journal.name, message)

        suspense_origin, _suspense_real = self._configure_use_suspense_accounts(
            self.split_cash_method
        )
        self.config._check_cross_move_accounts()

        self.real_bank_journal.suspense_account_id = False
        with self.assertRaises(ValidationError) as error:
            self.config._check_cross_move_accounts()
        self.assertIn(self.real_bank_journal.name, str(error.exception))
        self.assertNotIn(
            self.split_cash_method.journal_id.name,
            str(error.exception),
            "solo se lista la cuenta que falta",
        )

    def test_check_before_creating_new_session_runs_cross_check(self):
        """El chequeo va en ``_check_before_creating_new_session``, junto a
        los del core (``_check_profit_loss_cash_journal``…): se ejecuta antes
        de crear la sesion, asi que el cajero ni llega al popup de apertura."""
        self._configure_cross(self.split_bank_method)
        self._clear_cross_journal_payment_accounts("inbound")
        with patch.object(CorePosConfig, "_check_before_creating_new_session", return_value=None):
            with self.assertRaises(ValidationError):
                self.config._check_before_creating_new_session()

    def test_cross_move_without_payment_account_raises_clear_error(self):
        """Red de seguridad para una sesion ya creada cuando se vacio la
        cuenta: un error legible en vez del ``CheckViolation`` de SQL."""
        self._configure_cross(self.split_bank_method)
        session = self._new_session().with_company(self.company)
        for direction, amount in (("inbound", 10.0), ("outbound", -10.0)):
            with self.subTest(direction=direction), self.env.cr.savepoint() as savepoint:
                self._clear_cross_journal_payment_accounts(direction)
                with self.assertRaises(UserError) as error:
                    session._create_cross_move_for(
                        self.split_bank_method,
                        self.payment_currency,
                        amount=amount,
                        foreign_amount=amount * 36.5,
                        foreign_rate=36.5,
                        partner=self.env["res.partner"],
                        date=fields.Datetime.now(),
                        ref="H6",
                    )
                self.assertIn(self.real_bank_journal.name, str(error.exception))
                savepoint.rollback()
        self.assertFalse(self._cross_moves())

    # ------------------------------------------------------------------
    # Cruces opcionales por compania (tarea 86801)
    # ------------------------------------------------------------------
    def test_cross_moves_are_used_by_default(self):
        company = self.env["res.company"].create({"name": "T Cruces por defecto"})
        self.assertTrue(company.pos_use_cross_moves)

    def test_company_without_cross_moves_creates_none(self):
        """Con la opcion desmarcada no cruza ningun metodo completo, sea por
        pago, por sesion o en efectivo; al marcarla cruzan los tres."""
        methods = self.split_bank_method | self.combined_bank_method | self.split_cash_method
        for method in methods:
            self._configure_cross(method)
        self._configure_use_suspense_accounts(self.split_cash_method)
        session = self._new_session().with_company(self.company)
        for method in methods:
            self._create_paid_order(
                session, method=method, amount=58.0, tax_amount=8.0, foreign_rate=36.5,
                name=f"OL/CROSS/OFF-{method.id}",
            )

        self.company.pos_use_cross_moves = False
        session._validate_cross_move()
        self.assertFalse(self._cross_moves())
        self.assertFalse(self._real_statement_lines())

        self.company.pos_use_cross_moves = True
        session._validate_cross_move()
        self.assertEqual(self._cross_moves().pos_cross_payment_method_id, methods)

    def test_cross_moves_option_is_per_company(self):
        """Lo que decide es la compania de la sesion, no la activa."""
        self._configure_cross(self.split_bank_method)
        session = self._new_session()
        other = self.env["res.company"].create({"name": "T Otra", "pos_use_cross_moves": False})
        self.env.user.company_ids |= other

        payment = (self.split_bank_method, self.payment_currency)
        self.assertTrue(session.with_company(other)._is_cross_move_eligible(*payment))
        self.company.pos_use_cross_moves = False
        other.pos_use_cross_moves = True
        self.assertFalse(session.with_company(other)._is_cross_move_eligible(*payment))

    def test_open_check_requires_nothing_without_cross_moves(self):
        self._configure_cross(self.split_bank_method)
        self._clear_cross_journal_payment_accounts("inbound")
        with self.assertRaises(ValidationError):
            self.config._check_cross_move_accounts()
        self.company.pos_use_cross_moves = False
        self.config._check_cross_move_accounts()

    def test_draft_cross_is_still_posted_after_disabling_the_option(self):
        """Un cruce que quedo en borrador antes de desmarcar la opcion crea su
        linea en el diario real cuando contabilidad lo publica."""
        move, _suspense_real = self._draft_cash_cross_out()
        self.company.pos_use_cross_moves = False
        move.action_post()
        self.assertEqual(len(self._real_statement_lines()), 1)

    # ------------------------------------------------------------------
    # Fecha del cruce: el dia del usuario, no el dia UTC (ticket 16145)
    # ------------------------------------------------------------------
    # 2026-03-11 00:30 UTC == 2026-03-10 20:30 en Caracas (UTC-4): el servidor
    # ya esta en el dia siguiente, que todavia no tiene tasa.
    NIGHT_UTC = "2026-03-11 00:30:00"
    CARACAS_DAY = date(2026, 3, 10)

    def _night_session(self, method):
        """Sesion de un cajero en Caracas con una venta en ``method`` y tasa
        cargada solo para el dia local: el dia UTC no la tiene."""
        self.env["res.currency.rate"].create(
            {
                "name": self.CARACAS_DAY,
                "currency_id": self.foreign_currency.id,
                "company_id": self.company.id,
                "rate": 40.0,
            }
        )
        self._configure_cross(method)
        self._configure_use_suspense_accounts(method)
        session = (
            self._new_session()
            .with_company(self.company)
            .with_context(tz="America/Caracas")
        )
        self._create_paid_order(
            session,
            method=method,
            amount=58.0,
            tax_amount=8.0,
            foreign_rate=36.5,
            name="OL/CROSS/NIGHT",
        )
        return session

    def test_combine_cross_move_closed_at_night_takes_the_user_day(self):
        """Cierre a las 8:30 pm de Caracas: el cruce queda del dia local.

        El metodo agrupado se fecha con ``stop_at``, que es un Datetime en
        UTC. ``account.move.date`` es Date y lo truncaba con ``.date()`` al
        dia UTC (el siguiente): ``l10n_ve_accountant`` pedia la tasa de ese
        dia, que no existe, y el cierre se detenia con "No hay una tasa
        asignada para USD al <manana>" (Nova, sesion AV. VICTORIA/00029).
        """
        session = self._night_session(self.combined_cash_method)
        session.stop_at = self.NIGHT_UTC

        self._cross_sales(session)

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        self.assertEqual(
            move.date,
            self.CARACAS_DAY,
            "el cruce del cierre va en el dia del cajero, no en el dia UTC",
        )

    def test_split_cross_move_paid_at_night_takes_the_user_day(self):
        """Pago registrado a las 8:30 pm de Caracas en un metodo con
        "Identificar cliente": su cruce, fechado con el ``create_date`` del
        pago (UTC), tambien queda del dia local."""
        session = self._night_session(self.split_cash_method)
        payment = session.order_ids.payment_ids
        self.env.cr.execute(
            SQL(
                "UPDATE pos_payment SET create_date = %s WHERE id = %s",
                self.NIGHT_UTC,
                payment.id,
            )
        )
        payment.invalidate_recordset(["create_date"])

        session._validate_cross_move()

        move = self._cross_moves()
        self.assertEqual(len(move), 1)
        self.assertEqual(move.date, self.CARACAS_DAY)
