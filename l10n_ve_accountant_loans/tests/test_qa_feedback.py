"""Observaciones de QA (Andreina, 04/12/2026) sobre los casos A a E: cada una se reproduce
llenando formularios con Form. Con tasa de desembolso fija 700,2249 y las tasas BCV del día
cargadas, los asientos usan la tasa exacta de su día, no generan diferencial propio (lo hace la
revaluación estándar de Odoo) y no inflan nada en moneda alterna."""

from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.misc import format_date
from odoo.tests import Form, freeze_time, tagged

from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

from .common import TODAY, LoanCommon

FIXED_RATE = 700.2249


@tagged("post_install", "-at_install", "l10n_ve_accountant_loans")
class TestQaFeedback(LoanCommon):
    def _run_case(self, label, amount, currency, alternate, mode):
        foreign = currency != self.vef
        bank = self.bank_usd if foreign else self.bank_bs
        loan, _wizard = self._full_flow(
            amount,
            12,
            12,
            term_unit="months",
            currency=currency,
            alternate=alternate,
            mode=mode,
            disbursement_rate=FIXED_RATE,
            loan_values={"name": label, "disbursement_account_id": bank},
        )
        # los dos cierres siguientes los publica la publicación automática
        self._post_due("2026-12-31")
        self._post_due("2027-01-31")
        return loan, bank, foreign

    def _check_case(self, loan, bank, foreign):
        lines = loan.line_ids.sorted("date")
        # plan: con tasa fija las cuotas futuras llevan la tasa de desembolso
        if loan.installment_rate_mode == "fixed":
            self.assertEqual(lines[5].rate, FIXED_RATE)
        # asiento de asignación correcto
        assign = self._moves(loan, "assign")
        self.assertEqual(len(assign), 1)
        bank_line = assign.line_ids.filtered(lambda l: l.account_id == bank)
        if foreign:
            self.assertAlmostEqual(bank_line.debit, round(loan.amount_borrowed * FIXED_RATE, 2), 2)
            self.assertAlmostEqual(bank_line.amount_currency, loan.amount_borrowed, 2)
        else:
            self.assertAlmostEqual(bank_line.debit, loan.amount_borrowed, 2)
        # intereses: cada uno con la tasa BCV exacta de su día (no la del mes anterior)
        interests = self._moves(loan, "interest", "posted")
        self.assertEqual(len(interests), 3)
        rates = []
        for move, line in zip(interests, lines):
            rate = loan._get_table_rate(move.date, exact=True)
            rates.append(rate)
            self.assertAlmostEqual(move.loan_installment_rate, rate, 4)
            self.assertAlmostEqual(line.rate, rate, 4)  # la proyectada se reemplazó por la real
            expense = move.line_ids.filtered(lambda l: l.account_id == self.expense)
            if foreign:
                self.assertAlmostEqual(expense.debit, round(line.interest * rate, 2), 2)
                self.assertAlmostEqual(expense.amount_currency, line.interest, 2)
            else:
                self.assertAlmostEqual(expense.debit, line.interest, 2)
                self.assertAlmostEqual(expense.foreign_debit_adjustment, round(line.interest / rate, 2), 2)
        self.assertEqual(len(set(rates)), 3, "cada cuota usa la tasa de su propio día")
        # sin diferencial propio y sin cuentas de pérdida/ganancia: solo las del préstamo
        self.assertFalse(self._moves(loan, "exchange"))
        used = loan.line_ids.generated_move_ids.line_ids.account_id
        self.assertLessEqual(used, bank | self.short_term | self.long_term | self.expense)
        # moneda alterna sin inflar: el gasto alterno son los intereses y nada más
        if foreign:
            posted_interest = sum(lines[:3].mapped("interest"))
            expense_lines = interests.line_ids.filtered(lambda l: l.account_id == self.expense)
            self.assertAlmostEqual(sum(expense_lines.mapped("foreign_debit_adjustment")), posted_interest, 2)
            debt = loan.line_ids.generated_move_ids.line_ids.filtered(
                lambda l: l.account_id in (self.short_term | self.long_term) and l.move_id.state == "posted"
            )
            # deuda en divisa = lo desembolsado + los intereses causados, sin pérdida cambiaria
            self.assertAlmostEqual(-sum(debt.mapped("amount_currency")), loan.amount_borrowed + posted_interest, 2)

    # ---------------------------------------------------------------- casos A a E
    def test_case_a_bs_to_usd_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-A", 1000000, self.vef, self.usd, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_b_usd_to_bs_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-B", 10000, self.usd, self.vef, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_c_bs_to_eur_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-C", 1000000, self.vef, self.eur, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_d_eur_to_bs_fixed_rate(self):
        loan, bank, foreign = self._run_case("QA-D", 10000, self.eur, self.vef, "fixed")
        self._check_case(loan, bank, foreign)

    def test_case_e_usd_to_bs_bcv_of_the_day(self):
        loan, bank, foreign = self._run_case("QA-E", 10000, self.usd, self.vef, "bcv")
        self._check_case(loan, bank, foreign)

    # --------------------------------------------- tasas faltantes (observación 3)
    def test_two_due_installments_without_rate_block_the_confirmation_listing_both(self):
        """Antes se registraba con la tasa del mes anterior (1.º y 2.º interés con la misma)."""
        day = "2027-01-05"
        with freeze_time(day):
            loan = self._new_loan(name="dos cuotas sin tasa")
            self._compute_loan(loan, 10000, 12, 12, term_unit="months", currency=self.usd)
            rates = self.env["res.currency.rate"].search(
                [
                    ("currency_id", "=", self.usd.id),
                    ("company_id", "=", self.company.id),
                    ("name", "in", ("2026-11-30", "2026-12-31")),
                ]
            )
            self.assertEqual(len(rates), 2)
            rates.unlink()
            with self.assertRaises(UserError) as error:
                loan.action_confirm()
            message = str(error.exception)
            self.assertIn(format_date(self.env, date(2026, 11, 30)), message)
            self.assertIn(format_date(self.env, date(2026, 12, 31)), message)
            self.assertEqual(loan.state, "draft")
            self.assertFalse(loan.line_ids.generated_move_ids)
            for rate_day in ("2026-11-30", "2026-12-31"):
                set_rate(self.env, self.usd, rate_day, self.company, self.usd_rate(date.fromisoformat(rate_day)))
            loan.action_confirm()
        self.assertEqual(len(self._moves(loan, "interest", "posted")), 2)

    # -------------------------- asistente: plan completo y plan visible (mejoras visuales)
    def test_wizard_dialog_is_extra_large_and_the_preview_lists_every_installment(self):
        loan = self._new_loan(name="visual")
        action = loan.action_open_compute_wizard()
        self.assertEqual(action["context"]["dialog_size"], "extra-large")
        wizard = self.env["account.loan.compute.wizard"].browse(action["res_id"])
        for months in (12, 24):
            with freeze_time(TODAY), Form(wizard) as form:
                form.loan_currency_id = self.usd
                form.loan_amount = 10000
                form.interest_rate = 12
                form.loan_term = months
                form.term_unit = "months"
            self.assertEqual(len(wizard._get_plan_rows()), months)
            self.assertNotIn("...", wizard.preview)

    # ------------------------------- pago de cuotas (observación 2 y casos 19 y 21)
    def _bank_journal(self, account, code):
        journal = self.env["account.journal"].create(
            {
                "name": f"Banco {code}",
                "code": code,
                "type": "bank",
                "company_id": self.company.id,
                "default_account_id": account.id,
            }
        )
        # los pagos salientes pasan por la cuenta de pagos pendientes antes del extracto
        journal.outbound_payment_method_line_ids.payment_account_id = self.pending_payments
        return journal

    def test_payment_entries_for_every_installment_and_assignment_in_the_bank_journal(self):
        for label, amount, currency, alternate, bank in (
            ("PAGO-A", 1000000, self.vef, self.usd, self.bank_bs),
            ("PAGO-B", 10000, self.usd, self.vef, self.bank_usd),
            ("PAGO-C", 1000000, self.vef, self.eur, self.bank_bs),
            ("PAGO-D", 10000, self.eur, self.vef, self.bank_usd),
        ):
            with self.subTest(label), self.env.cr.savepoint():
                journal = self._bank_journal(bank, "PG" + label[-1])
                loan, _wizard = self._full_flow(
                    amount,
                    12,
                    12,
                    term_unit="months",
                    currency=currency,
                    alternate=alternate,
                    mode="fixed",
                    disbursement_rate=FIXED_RATE,
                    loan_values={"name": label, "payment_journal_id": journal},
                )
                self._post_due("2026-12-31")
                self._post_due("2027-01-31")
                foreign = currency != self.vef
                lines = loan.line_ids.sorted("date")
                # la asignación y los pagos van al diario del banco; los intereses, al del préstamo
                assign = self._moves(loan, "assign")
                payments = self._moves(loan, "payment", "posted")
                self.assertEqual(assign.journal_id, journal)
                self.assertEqual(payments.journal_id, journal)
                self.assertEqual(self._moves(loan, "interest").journal_id, self.journal)
                self.assertEqual(len(payments), 3)
                for move, line in zip(payments, lines):
                    rate = loan._get_table_rate(move.date, exact=True)
                    self.assertAlmostEqual(line.rate, rate, 4)
                    due = move.line_ids.filtered(lambda l: l.account_id == loan.short_term_account_id)
                    # el pago sale a la cuenta de pagos pendientes; el extracto la concilia después
                    paid = move.line_ids.filtered(lambda l: l.account_id == self.pending_payments)
                    self.assertTrue(paid, "el pago debe acreditar la cuenta de pagos pendientes")
                    if foreign:
                        self.assertAlmostEqual(due.debit, round(line.payment * rate, 2), 2)
                        self.assertAlmostEqual(due.amount_currency, line.payment, 2)
                        self.assertAlmostEqual(paid.amount_currency, -line.payment, 2)
                    else:
                        self.assertAlmostEqual(due.debit, line.payment, 2)
                        self.assertAlmostEqual(paid.credit, line.payment, 2)
                        self.assertAlmostEqual(due.foreign_debit_adjustment, round(line.payment / rate, 2), 2)
                    self.assertEqual(due.debit, paid.credit)
                    self.assertTrue(line.is_payment_move_posted)
                # el saldo pendiente baja por el principal pagado, no antes
                self.assertFalse(lines[3].is_payment_move_posted)
                paid_principal = sum(lines[:3].mapped("principal"))
                self.assertAlmostEqual(loan.outstanding_balance, loan.amount_borrowed - paid_principal, 2)
                # deuda en la cuenta de corto plazo = principal pendiente (intereses ya pagados)
                debt = self.env["account.move.line"].search(
                    [("account_id", "=", loan.short_term_account_id.id), ("parent_state", "=", "posted"),
                     ("move_id", "in", loan.line_ids.generated_move_ids.ids)]
                )
                if foreign:
                    self.assertAlmostEqual(-sum(debt.mapped("amount_currency")), loan.outstanding_balance, 2)

    def test_payment_entries_are_not_created_without_a_payment_journal(self):
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "sin diario"}
        )
        self.assertFalse(self._moves(loan, "payment"))

    def test_zero_interest_loan_with_payment_journal_pays_each_installment(self):
        journal = self._bank_journal(self.bank_bs, "PG0")
        loan, _wizard = self._full_flow(
            12000, 0, 12, term_unit="months", loan_values={"name": "cero", "payment_journal_id": journal}
        )
        self.assertFalse(self._moves(loan, "interest"))
        payments = self._moves(loan, "payment", "posted")
        self.assertEqual(len(payments), 1)
        self.assertAlmostEqual(payments.line_ids.filtered(lambda l: l.account_id == self.short_term).debit, 1000.0, 2)

    # ---------- diferencial cambiario: lo genera Odoo (conciliación estándar), no el módulo
    def test_standard_exchange_difference_appears_when_reconciling_a_payment_at_another_rate(self):
        """El préstamo en USD deja la deuda en divisa (amount_currency) en la cuenta de corto
        plazo; al conciliar un pago hecho a otra tasa, Odoo crea el asiento de diferencia de
        cambio estándar. El módulo no genera ningún diferencial propio."""
        self.short_term.reconcile = True
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, loan_values={"name": "dif nativo"}
        )
        interest = self._moves(loan, "interest", "posted")[0]
        due = interest.line_ids.filtered(lambda l: l.account_id == self.short_term)
        usd_interest = due.amount_currency  # negativo: haber en USD
        pay_rate = 950.0
        with freeze_time(TODAY):
            set_rate(self.env, self.usd, TODAY, self.company, pay_rate)
            move = self._pay_installment(loan, loan.line_ids.sorted("date")[0], -usd_interest, date.fromisoformat(TODAY), rate=pay_rate)
        payment = move.line_ids.filtered(lambda l: l.account_id == self.short_term)
        before = self.env["account.move"].search_count([("company_id", "=", self.company.id)])
        (due | payment).reconcile()
        exchange = self.env["account.move"].search([("journal_id", "=", self.company.currency_exchange_journal_id.id)])
        self.assertTrue(exchange, "Odoo debe crear el asiento de diferencia de cambio")
        # lo debido a la tasa de la cuota vs la del pago: USD × (950 − tasa de la cuota)
        interest_rate = interest.loan_installment_rate
        expected = abs(round(-usd_interest * (pay_rate - interest_rate), 2))
        self.assertAlmostEqual(sum(exchange.line_ids.mapped("debit")), expected, 1)
        self.assertEqual(self.env["account.move"].search_count([("company_id", "=", self.company.id)]), before + 1)
        self.assertFalse(self._moves(loan, "exchange"))

    def test_publishing_an_installment_reconciles_its_payment_against_the_debt(self):
        """Publicar la cuota amortiza la deuda: el pago queda conciliado con el interés de la
        cuota y con la asignación, y Odoo crea el diferencial realizado. Luego el extracto
        bancario concilia contra la cuenta de pagos pendientes."""
        journal = self._bank_journal(self.bank_usd, "PGR")
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv",
            loan_values={"name": "amortiza", "payment_journal_id": journal},
        )
        self.assertTrue(self.short_term.reconcile)
        payment = self._moves(loan, "payment", "posted")[0]
        pay_line = payment.line_ids.filtered(lambda l: l.account_id == self.short_term)
        self.assertTrue(pay_line.reconciled, "el pago debe quedar conciliado contra la deuda")
        interest = self._moves(loan, "interest", "posted")[0].line_ids.filtered(lambda l: l.account_id == self.short_term)
        self.assertTrue(interest.reconciled, "el interés de la cuota se paga primero")
        assign = self._moves(loan, "assign")[0].line_ids.filtered(lambda l: l.account_id == self.short_term)
        # la asignación queda parcialmente abierta por el principal aún no pagado
        self.assertFalse(assign.reconciled)
        self.assertAlmostEqual(-assign.amount_residual_currency, loan.amount_borrowed - loan.line_ids.sorted("date")[0].principal, 2)
        # diferencial realizado: principal pagado × (tasa del pago − tasa de la asignación)
        exchange = self.env["account.move"].search([("journal_id", "=", self.company.currency_exchange_journal_id.id)])
        line = loan.line_ids.sorted("date")[0]
        expected = round(line.principal * (line.rate - loan.disbursement_rate), 2)
        self.assertAlmostEqual(sum(exchange.line_ids.mapped("debit")), abs(expected), 1)
        self.assertFalse(self._moves(loan, "exchange"))
        # el pago queda esperando el extracto en la cuenta de pagos pendientes
        pending = payment.line_ids.filtered(lambda l: l.account_id == self.pending_payments)
        self.assertFalse(pending.reconciled)

    def _loan_form(self):
        form = Form(self.env["account.loan"])
        form.name = "cuenta"
        form.journal_id = self.journal
        form.long_term_account_id = self.long_term
        form.short_term_account_id = self.short_term
        form.expense_account_id = self.expense
        return form

    def test_disbursement_account_follows_the_payment_journal(self):
        """UX-06: con diario de pago, la cuenta de desembolso es la del banco de ese diario y no
        se puede cambiar; sin diario sigue siendo libre."""
        usd_journal = self._bank_journal(self.bank_usd, "UXA")
        bs_journal = self._bank_journal(self.bank_bs, "UXB")
        form = self._loan_form()
        form.disbursement_account_id = self.bank_bs  # sin diario se elige libremente
        form.payment_journal_id = usd_journal
        self.assertEqual(form.disbursement_account_id, self.bank_usd)
        with self.assertRaises(AssertionError):
            form.disbursement_account_id = self.bank_bs  # solo lectura con diario de pago
        form.payment_journal_id = bs_journal
        self.assertEqual(form.disbursement_account_id, self.bank_bs)
        loan = form.save()
        self.assertEqual(loan.disbursement_account_id, self.bank_bs)
        self.assertEqual(loan.payment_journal_account_id, self.bank_bs)

    def _unrated_eur_wizard(self):
        """Préstamo del 24/11 con alterna EUR sin tasa EUR el 30/11 (primera cuota)."""
        self.env["res.currency.rate"].search([("currency_id", "=", self.eur.id), ("name", "=", "2026-11-30")]).unlink()
        loan = self._new_loan(name="sin tasa")
        action = loan.action_open_compute_wizard()
        wizard = self.env["account.loan.compute.wizard"].browse(action["res_id"])
        with Form(wizard) as form:
            form.loan_currency_id = self.vef
            form.alternate_currency_id = self.eur
            form.loan_amount = 100000
            form.interest_rate = 1
            form.loan_term = 12
            form.term_unit = "months"
            form.start_date = date(2026, 11, 24)
            form.installment_rate_mode = "fixed"
            form.disbursement_rate = 989.719
        return wizard

    def test_preview_warns_about_missing_rates_before_applying(self):
        """UX-15: la vista previa trae el mismo aviso con el que Aplicar rechaza el plan."""
        with freeze_time(TODAY):
            wizard = self._unrated_eur_wizard()
            missing = wizard._get_missing_rate_dates(wizard._get_plan_rows())
            self.assertEqual(missing, [date(2026, 11, 30)])
            message = wizard._get_missing_rates_message(missing)
            self.assertIn("30", message)
            self.assertTrue(wizard.preview.startswith("(!) " + message))
            with self.assertRaises(ValidationError) as caught:
                wizard.action_save()
            self.assertEqual(str(caught.exception), message)
            # con la tasa cargada ya no hay aviso
            set_rate(self.env, self.eur, "2026-11-30", self.company, 1000.0)
            wizard.invalidate_recordset()
            self.assertNotIn("(!)", wizard.preview)

    def test_wizard_term_defaults_to_months(self):
        """UX-02: el plazo se captura en meses por defecto (12 = un año, no 144 cuotas)."""
        loan = self._new_loan(name="plazo")
        action = loan.action_open_compute_wizard()
        wizard = self.env["account.loan.compute.wizard"].browse(action["res_id"])
        self.assertEqual(wizard.term_unit, "months")

    def test_scheduled_entries_count_the_future_drafts(self):
        """UX-05: el aviso cuenta los borradores programados; 'Asientos registrados' solo los publicados."""
        loan, _wizard = self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv")
        drafts = loan.line_ids.generated_move_ids.filtered(lambda m: m.state == "draft")
        posted = loan.line_ids.generated_move_ids.filtered(lambda m: m.state == "posted")
        self.assertTrue(drafts)
        self.assertEqual(loan.nb_scheduled_entries, len(drafts))
        self.assertEqual(loan.nb_posted_entries, len(posted))
        draft_loan = self._new_loan(name="borrador")
        self.assertEqual(draft_loan.nb_scheduled_entries, 0)

    def test_permissions_use_the_native_accounting_groups(self):
        """Solo el Administrador de contabilidad crea y confirma préstamos; los demás grupos de
        contabilidad los leen (permisos nativos de account_loans, el módulo no define otros)."""
        loan = self._new_loan(name="permisos")
        Group = self.env.ref
        manager = self.env["res.users"].create({
            "name": "Admin conta", "login": "loan_manager",
            "group_ids": [(6, 0, [Group("base.group_user").id, Group("account.group_account_manager").id])],
        })
        reader = self.env["res.users"].create({
            "name": "Contador", "login": "loan_reader",
            "group_ids": [(6, 0, [Group("base.group_user").id, Group("account.group_account_user").id])],
        })
        loan.with_user(manager).check_access("write")
        loan.with_user(manager).check_access("create")
        loan.with_user(reader).check_access("read")
        for operation in ("write", "create", "unlink"):
            with self.assertRaises(AccessError, msg=operation):
                loan.with_user(reader).check_access(operation)

    def test_scheduled_entries_button_lists_the_drafts(self):
        loan, _wizard = self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv")
        action = loan.action_open_scheduled_entries()
        moves = self.env["account.move"].search(action["domain"])
        self.assertEqual(set(moves.mapped("state")), {"draft"})
        self.assertEqual(len(moves), loan.nb_scheduled_entries)

    def test_payment_journal_requires_the_rate_of_today_with_a_clear_message(self):
        """PB-01: con diario de pago falta la tasa de hoy -> aviso claro antes de crear nada;
        sin diario de pago se confirma igual."""
        self.env["res.currency.rate"].search([("currency_id", "=", self.usd.id), ("name", "=", "2026-11-30")]).unlink()  # "hoy" en Caracas al congelar el 01/12 UTC
        journal = self._bank_journal(self.bank_usd, "PB1")
        with self.assertRaises(UserError) as caught:
            self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv", payment="at_anniversary", loan_values={"payment_journal_id": journal})
        self.assertIn("11/30/2026", str(caught.exception))
        self.assertFalse(self.env["account.move"].search([("loan_entry_type", "=", "payment")]))
        loan, _wizard = self._full_flow(10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv", payment="at_anniversary")
        self.assertEqual(loan.state, "running")

    def test_foreign_loan_requires_accounts_with_the_loan_currency(self):
        """PB-02: la revaluación estándar solo incluye cuentas con moneda; el préstamo en divisa
        exige cuentas de corto y largo plazo con su moneda, y el de Bs no."""
        no_currency = self._new_loan(name="sin moneda")
        self._compute_loan(no_currency, 10000, 12, 12, term_unit="months", currency=self.usd)
        (no_currency.short_term_account_id | no_currency.long_term_account_id).currency_id = False
        with self.assertRaises(UserError) as caught:
            with freeze_time(TODAY):
                no_currency.action_confirm()
        self.assertIn("USD", str(caught.exception))
        self.assertIn(self.short_term.display_name, str(caught.exception))
        # con la moneda en las cuentas confirma y la revaluación estándar incluye la deuda
        loan, _wizard = self._full_flow(
            10000, 12, 12, term_unit="months", currency=self.usd, mode="bcv",
            loan_values={"disbursement_account_id": self.bank_usd},
        )
        self.assertEqual(loan.short_term_account_id.currency_id, self.usd)
        report = self.env.ref("account_reports.multicurrency_revaluation_report")
        with freeze_time("2026-12-31 16:00:00"):
            options = report.get_options({"date": {"mode": "single", "date_to": "2026-12-31", "filter": "custom"}})
            lines = report._get_lines(options)
        self.assertIn(loan.short_term_account_id.display_name, " ".join(line["name"] for line in lines))
        # un préstamo en Bs no lleva moneda en las cuentas
        bs_loan, _wizard = self._full_flow(1000000, 12, 12, term_unit="months", currency=self.vef, alternate=self.usd, mode="fixed", disbursement_rate=FIXED_RATE, loan_values={"name": "bs"})
        self.assertFalse(bs_loan.short_term_account_id.currency_id)
