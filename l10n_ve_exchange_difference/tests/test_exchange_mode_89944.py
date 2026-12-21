from lxml import etree

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools.misc import format_date

from .common import ExchangeNoteCommon

RECEIVABLE_PAYABLE = ("asset_receivable", "liability_payable")


@tagged("l10n_ve_exchange_difference", "-at_install", "post_install")
class TestExchangeMode89944(ExchangeNoteCommon):
    """TA-89944: al pagar (asistente «Pagar») o al aplicar un pago pendiente
    («Agregar»), el usuario elige si el diferencial cambiario se registra con
    nota de débito/crédito o con el asiento automático, en clientes y en
    proveedores.

    Tasas del fixture: 40 Bs/USD el 2026-01-01 y el 2026-01-15, 36 Bs/USD el
    2026-08-01. Un documento de 100 USD vale 4.000 Bs a 40 y 3.600 Bs a 36: el
    diferencial es de 400 Bs."""

    _correlative = 0

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Fechas a las que Odoo puede mover la nota (fin de mes del cruce, o del primer mes abierto
        # después de un bloqueo al 30/09): la tasa se busca solo para la fecha exacta.
        existing = set(cls.usd.rate_ids.mapped("name"))
        cls.usd.write({"rate_ids": [
            Command.create({"name": day, "company_rate": 1 / cls.rate_payment_date})
            for day in map(fields.Date.to_date, ("2026-01-31", "2026-08-31", "2026-10-01", "2026-10-31", "2026-12-31"))
            if day not in existing
        ]})
        # EUR para tener los dos diferenciales a la vez: 100 EUR valen 5.000 Bs (125 USD) el 01/01 y
        # 4.000 Bs (111,11 USD) el 01/08. Nativo: 1.000 Bs; alterno: 13,89 USD.
        cls.eur = cls.env.ref("base.EUR")
        cls.eur.write({"active": True, "rate_ids": [
            Command.create({"name": day, "company_rate": 1 / rate})
            for day, rate in (("2026-01-01", 50.0), ("2026-08-01", 40.0), ("2026-08-31", 40.0),
                              ("2026-10-01", 40.0), ("2026-10-31", 40.0), ("2026-12-31", 40.0),
                              (fields.Date.today(), 40.0))
        ]})
        eur_account = cls.env["account.account"].create({
            "name": "Banco EUR 89944", "code": "BEUR89944", "account_type": "asset_cash", "currency_id": cls.eur.id,
        })
        methods = {}
        for direction in ("in", "out"):
            methods["%sbound_payment_method_line_ids" % direction] = [Command.clear(), Command.create({
                "name": "Manual",
                "payment_method_id": cls.env.ref("account.account_payment_method_manual_%s" % direction).id,
                "payment_account_id": eur_account.id,
            })]
        cls.eur_bank_journal = cls.env["account.journal"].create({
            "name": "Banco EUR 89944", "type": "bank", "code": "BE899", "currency_id": cls.eur.id,
            "company_id": cls.company.id, "default_account_id": eur_account.id, **methods,
        })
        # La NC de diferencial de proveedor exige la secuencia de notas de crédito del diario de compras.
        if not cls.purchase_journal.refund_sequence_id:
            cls.purchase_journal.write({
                "refund_sequence": True,
                "refund_sequence_id": cls.env["ir.sequence"].create({
                    "name": "NC Compras Prueba 89944",
                    "code": "l10n.ve.exchange.purchase.refund.test",
                    "company_id": cls.company.id,
                    "prefix": "NCPROV/%(year)s/",
                    "padding": 4,
                }).id,
            })
        # La ND de diferencial de proveedor va al diario de compras «Débito», numerada con su secuencia
        # propia de diferencial (como en clientes) y con su secuencia de NC para la reversión; nunca al
        # diario de compras de la factura.
        cls.vendor_debit_note_sequence = cls.env["ir.sequence"].create({
            "name": "ND diferencial proveedores 89944",
            "code": "l10n.ve.exchange.vendor.debit.note.test",
            "company_id": cls.company.id,
            "prefix": "NDDIFP/%(year)s/",
            "padding": 4,
        })
        cls.vendor_debit_journal = cls.env["account.journal"].create({
            "name": "ND Proveedores 89944",
            "type": "purchase",
            "code": "NDP89",
            "company_id": cls.company.id,
            "is_debit": True,
            "refund_sequence": True,
            "l10n_ve_exchange_debit_note_sequence_id": cls.vendor_debit_note_sequence.id,
        })

    # --- Helpers -----------------------------------------------------------------------------

    def _create_bill(self, invoice_date, price=100.0):
        TestExchangeMode89944._correlative += 1
        with Form(self.env["account.move"].with_context(default_move_type="in_invoice")) as bill_form:
            bill_form.partner_id = self.partner
            bill_form.invoice_date = invoice_date
            bill_form.journal_id = self.purchase_journal
            bill_form.currency_id = self.usd
            bill_form.correlative = "00-89944-%04d" % TestExchangeMode89944._correlative
            # El número del proveedor solo se ve (y se exige) mientras el diario muestra la vista
            # previa de la secuencia (l10n_ve_invoice).
            if not bill_form._get_modifier("name", "invisible"):
                bill_form.name = "FAC-89944-%04d" % TestExchangeMode89944._correlative
        bill = bill_form.save()
        with Form(bill) as bill_edit:
            with bill_edit.invoice_line_ids.new() as line:
                line.product_id = self.sale_product
                line.quantity = 1
                line.price_unit = price
        return bill_edit.save()

    def _post(self, moves):
        drafts = moves.filtered(lambda m: m.state == "draft")
        if drafts:
            drafts.with_context(move_action_post_alert=True).action_post()
        return moves

    def _payment_wizard(self, moves, payment_date, amount=None, group_payment=None):
        self._post(moves)
        with Form.from_action(self.env, moves.action_register_payment()) as pay_form:
            pay_form.journal_id = self.usd_bank_journal
            pay_form.payment_date = payment_date
            if amount is not None:
                pay_form.amount = amount
            if group_payment is not None:
                pay_form.group_payment = group_payment
        return pay_form.record

    def _create_payments_reviewed(self, wizard, mode=None, correlative=None):
        """Como el botón «Crear pago»: con diferencial se reabre el asistente con la
        revisión, se elige cómo registrarlo y se confirma (dos veces si se cambió)."""
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        for _attempt in range(3):
            if not (isinstance(result, dict) and result.get("res_model") == wizard._name):
                return result
            with Form(wizard) as review:
                if mode and review.l10n_ve_exchange_mode != mode:
                    review.l10n_ve_exchange_mode = mode
                if correlative and not review._get_modifier("l10n_ve_exchange_note_correlative", "invisible"):
                    review.l10n_ve_exchange_note_correlative = correlative
                review.l10n_ve_review_acknowledged = True
            result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.fail("La revisión del pago no terminó.")

    def _pay(self, moves, payment_date, mode=None, amount=None, group_payment=None, correlative=None):
        wizard = self._payment_wizard(moves, payment_date, amount=amount, group_payment=group_payment)
        self._create_payments_reviewed(wizard, mode, correlative)
        self.env.invalidate_all()

    def _notes(self, invoice):
        return self.env["account.move"].search([
            ("l10n_ve_exchange_invoice_id", "=", invoice.id),
            ("l10n_ve_exchange_original_id", "=", False),
            ("move_type", "!=", "entry"),
        ])

    def _rp_line(self, invoice):
        return invoice.line_ids.filtered(lambda l: l.account_type in RECEIVABLE_PAYABLE)

    def _exchange_entries(self, invoice):
        line = self._rp_line(invoice)
        partials = line.matched_debit_ids | line.matched_credit_ids
        counterparts = partials.debit_move_id | partials.credit_move_id
        partials |= counterparts.matched_debit_ids | counterparts.matched_credit_ids
        return partials.exchange_move_id

    def _assert_closed(self, invoice):
        line = self._rp_line(invoice)
        self.assertTrue(line.reconciled, "La CxC/CxP de %s debió quedar conciliada." % invoice.name)
        self.assertTrue(self.company.currency_id.is_zero(line.amount_residual), "Residual en Bs distinto de 0.")
        self.assertTrue(self.usd.is_zero(line.amount_residual_currency), "Residual en USD distinto de 0.")
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def _assert_note(self, invoice, move_type, amount, account):
        notes = self._notes(invoice)
        self.assertEqual(len(notes), 1, "Debió emitirse una sola nota.")
        self.assertEqual(notes.move_type, move_type)
        self.assertEqual(notes.state, "posted")
        self.assertEqual(notes.currency_id, self.company.currency_id)
        self.assertAlmostEqual(notes.amount_total, amount, places=2)
        for line in notes.line_ids:
            self.assertFalse(line.foreign_debit or line.foreign_credit, "La nota va con 0 en USD.")
        self.assertEqual(notes.invoice_line_ids.account_id, account)
        self.assertFalse(self._exchange_entries(invoice), "Con nota no debe haber asiento automático.")
        return notes

    def _set_document_date(self, move, document_date):
        """Fecha del documento (`invoice_date_display`, la fiscal); `invoice_date` es la de la tasa."""
        with Form(move) as move_form:
            move_form.invoice_date_display = document_date
        return move

    def _native_accounting_date(self, move_type, journal, base_date):
        """Fecha que Odoo le daría en este momento a un documento de `move_type` en `journal` con
        fecha `base_date` (`_get_accounting_date`: período bloqueado y secuencia del diario). Se
        calcula antes de pagar: después, la nota ya cuenta en la secuencia del diario."""
        product = self.company.l10n_ve_exchange_note_product_id
        taxes = product.supplier_taxes_id if move_type.startswith("in_") else product.taxes_id
        temp = self.env["account.move"].new({
            "move_type": move_type, "journal_id": journal.id, "company_id": self.company.id,
        })
        return temp._get_accounting_date(fields.Date.to_date(base_date), bool(taxes))

    def _assert_entry(self, invoice):
        self.assertFalse(self._notes(invoice), "Con asiento contable no debe emitirse ninguna nota.")
        self.assertTrue(self._exchange_entries(invoice), "Debió crearse el asiento automático de diferencial.")

    # --- Valor por defecto y disponibilidad ----------------------------------------------------

    def test_default_comes_from_each_setting(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        bill = self._post(self._create_bill("2026-01-01"))
        self.assertTrue(self.company.l10n_ve_exchange_use_nd_nc)
        self.assertFalse(self.company.l10n_ve_exchange_use_nd_nc_vendor)
        self.assertEqual(self._payment_wizard(invoice, "2026-08-01").l10n_ve_exchange_mode, "note")
        self.assertEqual(self._payment_wizard(bill, "2026-08-01").l10n_ve_exchange_mode, "entry")

        self.company.write({"l10n_ve_exchange_use_nd_nc": False, "l10n_ve_exchange_use_nd_nc_vendor": True})
        self.assertEqual(self._payment_wizard(invoice, "2026-08-01").l10n_ve_exchange_mode, "entry")
        wizard = self._payment_wizard(bill, "2026-08-01")
        self.assertEqual(wizard.l10n_ve_exchange_mode, "note")
        self.assertTrue(wizard.l10n_ve_exchange_note_available)

    def test_partner_not_allowed_offers_only_entry(self):
        self.company.l10n_ve_exchange_validate_partner_note = True
        self.partner.with_company(self.company).l10n_ve_exchange_allow_note = False
        invoice = self._create_invoice("2026-01-01")
        wizard = self._payment_wizard(invoice, "2026-08-01")
        self.assertFalse(wizard.l10n_ve_exchange_note_available)
        self.assertEqual(wizard.l10n_ve_exchange_mode, "entry")
        self._create_payments_reviewed(wizard)
        self.env.invalidate_all()
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_note_unavailable_without_product(self):
        self.company.write({"l10n_ve_exchange_use_nd_nc": False})
        self.company.l10n_ve_exchange_note_product_id = False
        wizard = self._payment_wizard(self._create_bill("2026-01-01"), "2026-08-01")
        self.assertFalse(wizard.l10n_ve_exchange_note_available)
        self.assertEqual(wizard.l10n_ve_exchange_mode, "entry")

    # --- Clientes ------------------------------------------------------------------------------

    def test_customer_loss_note_is_credit_note(self):
        invoice = self._create_invoice("2026-01-01")
        self._pay(invoice, "2026-08-01", mode="note")
        self._assert_note(invoice, "out_refund", 400.0, self.acc_exchange_loss)
        self._assert_closed(invoice)

    def test_customer_gain_note_is_debit_note(self):
        invoice = self._create_invoice("2026-08-01")
        self._pay(invoice, "2026-01-15", mode="note")
        note = self._assert_note(invoice, "out_invoice", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.debit_origin_id, invoice)
        self.assertEqual(note.journal_id, self.debit_note_journal)
        self._assert_closed(invoice)

    def test_customer_loss_entry(self):
        invoice = self._create_invoice("2026-01-01")
        self._pay(invoice, "2026-08-01", mode="entry")
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_customer_gain_entry(self):
        invoice = self._create_invoice("2026-08-01")
        self._pay(invoice, "2026-01-15", mode="entry")
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_customer_note_chosen_with_setting_off(self):
        self.company.l10n_ve_exchange_use_nd_nc = False
        invoice = self._create_invoice("2026-01-01")
        self._pay(invoice, "2026-08-01", mode="note")
        self._assert_note(invoice, "out_refund", 400.0, self.acc_exchange_loss)
        self._assert_closed(invoice)

    def test_customer_current_flow_without_choice(self):
        """El flujo actual (sin pasar por el campo, solo con el ajuste) no cambia."""
        invoice = self._post(self._create_invoice("2026-01-01"))
        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.usd_bank_journal
            pay_form.payment_date = "2026-08-01"
        pay_form.record.action_create_payments()
        self.env.invalidate_all()
        self._assert_note(invoice, "out_refund", 400.0, self.acc_exchange_loss)
        self._assert_closed(invoice)

    # --- Proveedores ---------------------------------------------------------------------------

    def test_vendor_gain_note_is_credit_note(self):
        bill = self._set_document_date(self._create_bill("2026-01-01"), "2026-01-01")
        expected_date = self._native_accounting_date("in_refund", bill.journal_id, "2026-08-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.reversed_entry_id, bill)
        self.assertEqual(note.journal_id, bill.journal_id)
        self.assertEqual(str(note.invoice_date_display), "2026-08-01", "La nota lleva la fecha del cruce (la más reciente).")
        self.assertEqual(note.date, expected_date)
        self.assertTrue(note.name.startswith("NCPROV/"), "La NC se numera con la secuencia de notas de crédito.")
        self._assert_closed(bill)

    def test_vendor_loss_note_is_debit_note(self):
        bill = self._create_bill("2026-08-01")
        self._pay(bill, "2026-01-15", mode="note")
        note = self._assert_note(bill, "in_invoice", 400.0, self.acc_exchange_loss)
        self.assertEqual(note.debit_origin_id, bill)
        self.assertEqual(note.journal_id, self.vendor_debit_journal,
                         "La ND de proveedor va al diario de compras «Débito», no al de la factura.")
        self.assertNotEqual(note.journal_id, bill.journal_id)
        self.assertTrue(note.name.startswith("NDDIFP/2026/"),
                        "La ND de proveedor se numera con la secuencia propia de diferencial: %s" % note.name)
        self._assert_closed(bill)

    def test_vendor_debit_note_requires_its_exchange_sequence(self):
        """Sin la secuencia propia de diferencial en el diario de compras «Débito»: la revisión no ofrece
        la nota, los ajustes no se guardan y el error dice qué falta."""
        self.vendor_debit_journal.l10n_ve_exchange_debit_note_sequence_id = False
        bill = self._create_bill("2026-08-01")
        self.assertFalse(self._payment_wizard(bill, "2026-01-15").l10n_ve_exchange_note_available)
        with self.assertRaisesRegex(UserError, "Exchange Difference Debit Note sequence"):
            self.company._l10n_ve_exchange_check_debit_journal("vendor")
        self.company.l10n_ve_exchange_use_nd_nc_vendor = False
        settings_form = Form(self.env["res.config.settings"].with_company(self.company))
        settings_form.l10n_ve_exchange_use_nd_nc_vendor = True
        with self.assertRaises(ValidationError) as error:
            settings_form.save().execute()
        self.assertIn("Exchange Difference Debit Note sequence", str(error.exception))

    def test_vendor_gain_credit_note_stays_in_bill_journal(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.journal_id, bill.journal_id, "La NC queda en el diario de la factura, con su secuencia de NC.")
        self._assert_closed(bill)

    def test_customer_debit_note_uses_sale_debit_journal_not_purchase(self):
        """Cada lado toma el diario «Débito» de su tipo: la ND de cliente nunca va al de compras."""
        invoice = self._post(self._create_invoice("2026-08-01"))
        self._pay(invoice, "2026-01-15", mode="note")
        note = self._assert_note(invoice, "out_invoice", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.journal_id, self.debit_note_journal)
        self.assertEqual(note.journal_id.type, "sale")

    def test_vendor_debit_note_without_purchase_debit_journal(self):
        """Sin diario de compras «Débito» (un diario de ventas «Débito» no sirve): la revisión no
        ofrece la nota y el pago registra el asiento. Si algún camino la pidiera igual, la creación falla
        con el error que dice qué falta."""
        self.vendor_debit_journal.active = False
        self.assertTrue(self.debit_note_journal.is_debit)
        bill = self._create_bill("2026-08-01")
        wizard = self._payment_wizard(bill, "2026-01-15")
        self.assertFalse(wizard.l10n_ve_exchange_note_available)
        self.assertEqual(wizard.l10n_ve_exchange_mode, "entry")
        with self.assertRaisesRegex(UserError, "purchase journal with 'Is Debit'"):
            self.company._l10n_ve_exchange_check_debit_journal("vendor")
        self._pay(bill, "2026-01-15")
        self.assertFalse(self._notes(bill))
        self._assert_entry(bill)
        self._assert_closed(bill)

    def test_vendor_setting_requires_purchase_debit_journal(self):
        """Al guardar los ajustes con la nota de proveedor activa se valida el diario de ND de compras y
        su secuencia de NC."""
        self.vendor_debit_journal.active = False
        def save_with_vendor_note():
            self.assertFalse(self.company.l10n_ve_exchange_use_nd_nc_vendor)
            settings_form = Form(self.env["res.config.settings"].with_company(self.company))
            settings_form.l10n_ve_exchange_use_nd_nc_vendor = True
            settings_form.save().execute()

        # `assertRaises` (no `assertRaisesRegex`): el de Odoo abre un savepoint y deshace lo escrito.
        with self.assertRaises(ValidationError) as error:
            save_with_vendor_note()
        self.assertIn("purchase journal with 'Is Debit'", str(error.exception))
        self.vendor_debit_journal.write({"active": True, "refund_sequence": False})
        with self.assertRaises(ValidationError) as error:
            save_with_vendor_note()
        self.assertIn("Refund Sequence", str(error.exception))
        self.vendor_debit_journal.refund_sequence = True
        save_with_vendor_note()
        self.assertTrue(self.company.l10n_ve_exchange_use_nd_nc_vendor)

    def test_vendor_debit_note_journal_requires_refund_sequence(self):
        self.vendor_debit_journal.refund_sequence = False
        bill = self._create_bill("2026-08-01")
        self.assertFalse(self._payment_wizard(bill, "2026-01-15").l10n_ve_exchange_note_available)
        with self.assertRaisesRegex(UserError, "Refund Sequence"):
            self.company._l10n_ve_exchange_check_debit_journal("vendor")

    def test_vendor_gain_entry(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="entry")
        self._assert_entry(bill)
        self._assert_closed(bill)

    def test_vendor_loss_entry(self):
        bill = self._create_bill("2026-08-01")
        self._pay(bill, "2026-01-15", mode="entry")
        self._assert_entry(bill)
        self._assert_closed(bill)

    # --- Fecha de la nota: la del diferencial nativo -----------------------------------------------

    def test_customer_note_never_before_invoice(self):
        """Pago anterior a la factura: como el asiento de diferencial, la nota va con la fecha más
        reciente del cruce (la de la factura)."""
        invoice = self._set_document_date(self._create_invoice("2026-08-01"), "2026-08-01")
        self._pay(invoice, "2026-01-15", mode="note")
        note = self._assert_note(invoice, "out_invoice", 400.0, self.acc_exchange_gain)
        self.assertEqual(str(note.invoice_date_display), "2026-08-01")
        self.assertEqual(str(note.date), "2026-08-01")

    def test_vendor_note_never_before_bill(self):
        """Caso 4 de QA: factura de proveedor posterior al pago. La nota no queda antes de su factura."""
        bill = self._set_document_date(self._create_bill("2026-08-01"), "2026-08-01")
        expected_date = self._native_accounting_date("in_invoice", self.vendor_debit_journal, "2026-08-01")
        self._pay(bill, "2026-01-15", mode="note")
        note = self._assert_note(bill, "in_invoice", 400.0, self.acc_exchange_loss)
        self.assertEqual(str(note.invoice_date_display), "2026-08-01")
        self.assertEqual(note.date, expected_date)
        self.assertGreaterEqual(str(note.date), "2026-08-01")
        self._assert_closed(bill)

    def test_customer_note_moved_by_sale_lock_date(self):
        invoice = self._post(self._set_document_date(self._create_invoice("2026-01-01"), "2026-01-01"))
        self.company.sale_lock_date = "2026-09-30"
        expected_date = self._native_accounting_date("out_refund", invoice.journal_id, "2026-08-01")
        self._pay(invoice, "2026-08-01", mode="note")
        note = self._assert_note(invoice, "out_refund", 400.0, self.acc_exchange_loss)
        self.assertGreater(str(note.date), "2026-09-30", "La nota no puede quedar en el período bloqueado.")
        self.assertEqual(note.date, expected_date)
        self.assertEqual(note.invoice_date_display, note.date, "En clientes la fecha de la nota es la contable.")
        self._assert_closed(invoice)

    def test_vendor_note_moved_by_purchase_lock_date(self):
        """La revisión avisa que la nota se mueve por el bloqueo del diario de compras."""
        bill = self._post(self._set_document_date(self._create_bill("2026-01-01"), "2026-01-01"))
        self.company.purchase_lock_date = "2026-09-30"
        expected_date = self._native_accounting_date("in_refund", bill.journal_id, "2026-08-01")
        self.company.l10n_ve_exchange_use_nd_nc_vendor = True  # la nota es el valor por defecto
        wizard = self._payment_wizard(bill, "2026-08-01")
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        shown_message = wizard.l10n_ve_review_date_message or ""
        self._create_payments_reviewed(wizard, "note")
        self.env.invalidate_all()
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertGreater(str(note.date), "2026-09-30", "La nota no puede quedar en el período bloqueado.")
        self.assertEqual(note.date, expected_date)
        self.assertEqual(str(note.invoice_date_display), "2026-08-01", "La fecha del proveedor no se mueve.")
        self.assertIn(bill.journal_id.display_name, shown_message)
        self.assertIn(format_date(self.env, note.date), shown_message)
        self._assert_closed(bill)

    # --- La revisión anuncia lo que se crea ------------------------------------------------------

    def _eur_document(self, move_type):
        """Factura de cliente o de proveedor de 100 EUR del 01/01, publicada."""
        is_vendor = move_type == "in_invoice"
        with Form(self.env["account.move"].with_context(default_move_type=move_type)) as move_form:
            move_form.partner_id = self.partner
            move_form.invoice_date = "2026-01-01"
            move_form.journal_id = self.purchase_journal if is_vendor else self.sale_journal
            move_form.currency_id = self.eur
            if is_vendor:
                TestExchangeMode89944._correlative += 1
                move_form.correlative = "00-89944-E%03d" % TestExchangeMode89944._correlative
                if not move_form._get_modifier("name", "invisible"):
                    move_form.name = "FAC-89944-E%03d" % TestExchangeMode89944._correlative
        move = move_form.save()
        with Form(move) as move_form:
            with move_form.invoice_line_ids.new() as line:
                line.product_id = self.sale_product
                line.quantity = 1
                line.price_unit = 100.0
        return self._post(self._set_document_date(move, "2026-01-01"))

    def _review_and_pay(self, document, mode):
        """Paga 100 EUR el 01/08 por la revisión: devuelve lo que anunció la revisión."""
        with Form.from_action(self.env, document.action_register_payment()) as pay_form:
            pay_form.journal_id = self.eur_bank_journal
            pay_form.payment_date = "2026-08-01"
        wizard = pay_form.record
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        if wizard.l10n_ve_exchange_mode != mode:
            with Form(wizard) as review:
                review.l10n_ve_exchange_mode = mode
            wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        shown = {
            "native": wizard.l10n_ve_exchange_native,
            "foreign": wizard.l10n_ve_exchange_foreign,
            "date": wizard.l10n_ve_exchange_date,
            "journal": wizard.l10n_ve_exchange_journal_id,
            "message": wizard.l10n_ve_exchange_message or "",
            "shifts": wizard.l10n_ve_review_date_message or "",
        }
        self._create_payments_reviewed(wizard, mode)
        self.env.invalidate_all()
        return shown

    def _exchange_amounts(self, entry):
        accounts = self.company.income_currency_exchange_account_id | self.company.expense_currency_exchange_account_id
        lines = entry.line_ids.filtered(lambda l: l.account_id in accounts)
        return (sum(lines.mapped("credit")) - sum(lines.mapped("debit")),
                sum(lines.mapped("foreign_credit")) - sum(lines.mapped("foreign_debit")))

    def _assert_review_matches_note(self, document, shown, sign):
        """Con nota: la revisión muestra el monto, la fecha y el diario de la nota, que lleva solo el
        nativo. El alterno sale aparte, en un asiento cuyo diario y fecha avisa el mensaje."""
        note = self._notes(document)
        self.assertEqual(len(note), 1)
        self.assertFalse(sum(note.line_ids.mapped("foreign_debit")) or sum(note.line_ids.mapped("foreign_credit")),
                         "La nota no lleva el diferencial alterno.")
        self.assertAlmostEqual(note.amount_total_signed, sign * 1000.0, places=2)
        self.assertAlmostEqual(shown["native"], note.amount_total_signed, places=2)
        self.assertEqual(shown["date"], note.date)
        self.assertEqual(shown["journal"], note.journal_id)
        entry = self._exchange_entries(document)
        self.assertEqual(len(entry), 1, "El diferencial alterno va en su propio asiento.")
        native, foreign = self._exchange_amounts(entry)
        self.assertAlmostEqual(native, 0.0, places=2, msg="El asiento alterno no repite el nativo de la nota.")
        self.assertAlmostEqual(foreign, sign * 13.89, places=2)
        self.assertAlmostEqual(shown["foreign"], foreign, places=2)
        self.assertIn(entry.journal_id.display_name, shown["message"])
        self.assertIn(format_date(self.env, entry.date), shown["message"])
        return note

    def _assert_review_matches_entry(self, document, shown, sign):
        self.assertFalse(self._notes(document))
        entry = self._exchange_entries(document)
        self.assertEqual(len(entry), 1)
        native, foreign = self._exchange_amounts(entry)
        self.assertAlmostEqual(native, sign * 1000.0, places=2)
        self.assertAlmostEqual(shown["native"], native, places=2)
        self.assertAlmostEqual(shown["foreign"], foreign, places=2)
        self.assertEqual(shown["date"], entry.date)
        self.assertEqual(shown["journal"], entry.journal_id)
        self.assertNotIn("recorded apart", shown["message"])

    def test_review_matches_customer_note(self):
        invoice = self._eur_document("out_invoice")
        self._assert_review_matches_note(invoice, self._review_and_pay(invoice, "note"), -1)
        self._assert_closed(invoice)

    def test_review_matches_customer_note_moved_by_lock(self):
        invoice = self._eur_document("out_invoice")
        self.company.sale_lock_date = "2026-09-30"
        shown = self._review_and_pay(invoice, "note")
        note = self._assert_review_matches_note(invoice, shown, -1)
        self.assertGreater(str(note.date), "2026-09-30")
        self.assertIn(note.journal_id.display_name, shown["shifts"])
        self.assertIn(format_date(self.env, note.date), shown["shifts"])

    def test_review_matches_customer_entry(self):
        invoice = self._eur_document("out_invoice")
        self._assert_review_matches_entry(invoice, self._review_and_pay(invoice, "entry"), -1)

    def test_review_matches_vendor_note(self):
        bill = self._eur_document("in_invoice")
        shown = self._review_and_pay(bill, "note")
        note = self._assert_review_matches_note(bill, shown, 1)
        if note.date != note.invoice_date_display:
            self.assertIn(format_date(self.env, note.date), shown["shifts"])
        self._assert_closed(bill)

    def test_review_matches_vendor_note_moved_by_lock(self):
        bill = self._eur_document("in_invoice")
        self.company.purchase_lock_date = "2026-09-30"
        shown = self._review_and_pay(bill, "note")
        note = self._assert_review_matches_note(bill, shown, 1)
        self.assertGreater(str(note.date), "2026-09-30")
        self.assertIn(note.journal_id.display_name, shown["shifts"])
        self.assertIn(format_date(self.env, note.date), shown["shifts"])

    def test_review_matches_vendor_entry(self):
        bill = self._eur_document("in_invoice")
        self._assert_review_matches_entry(bill, self._review_and_pay(bill, "entry"), 1)

    def test_vendor_credit_note_requires_refund_sequence(self):
        self.purchase_journal.refund_sequence_id = False
        bill = self._create_bill("2026-01-01")
        with self.assertRaisesRegex(UserError, "Refund Sequence"):
            self._pay(bill, "2026-08-01", mode="note")
        self.assertFalse(self._notes(bill))
        self.assertEqual(bill.payment_state, "not_paid")

    def test_vendor_note_number_completed_after_posting(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        with Form(note) as note_form:
            note_form.name = "NC-PROV-0001"
        self.assertEqual(note.name, "NC-PROV-0001")
        self.assertEqual(note.state, "posted")
        self.assertFalse(note.correlative)
        self._assert_closed(bill)

    def test_vendor_note_form_correlative_readonly_and_not_required_while_pending(self):
        """El número de control visible del formulario es de solo lectura una vez publicada y no se exige
        mientras está pendiente: si se exigiera, el navegador bloquearía el botón del asistente. `Form`
        no sirve aquí porque el campo también está, oculto, en la cabecera."""
        arch = etree.fromstring(self.env["account.move"].get_view(view_type="form")["arch"])
        nodes = [node for node in arch.iter("field")
                 if node.get("name") == "correlative" and node.get("invisible") != "1"]
        self.assertEqual(len(nodes), 1)
        self.assertIn("state == 'posted'", nodes[0].get("readonly"))
        self.assertIn("not l10n_ve_exchange_correlative_pending", nodes[0].get("required"))

    def test_vendor_note_reversed_when_unreconciled(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        payment_line = (self._rp_line(bill).matched_debit_ids.debit_move_id).filtered(
            lambda l: l.move_id != note)
        payment_line.move_id.line_ids.remove_move_reconcile()
        self.env.invalidate_all()
        self.assertTrue(note.reversal_move_ids, "Al desconciliar el pago, la nota de proveedor se revierte.")
        self.assertEqual(note.reversal_move_ids.move_type, "in_invoice")
        self.assertTrue(note.reversal_move_ids.l10n_ve_exchange_diff_entry)
        self.assertEqual(note.reversal_move_ids.journal_id, self.vendor_debit_journal,
                         "La reversión de la NC es una ND: va al diario de compras «Débito».")

    def test_vendor_debit_note_reversed_in_its_journal(self):
        bill = self._create_bill("2026-08-01")
        self._pay(bill, "2026-01-15", mode="note")
        note = self._notes(bill)
        self.assertEqual(note.journal_id, self.vendor_debit_journal)
        payment_line = (self._rp_line(bill).matched_debit_ids.debit_move_id).filtered(
            lambda l: l.move_id != note)
        payment_line.move_id.line_ids.remove_move_reconcile()
        self.env.invalidate_all()
        reversal = note.reversal_move_ids
        self.assertEqual(reversal.move_type, "in_refund")
        self.assertEqual(reversal.journal_id, self.vendor_debit_journal)

    # --- Pagos parciales, lote y sin diferencial -------------------------------------------------

    def test_partial_payments_at_different_rates(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note", amount=50.0)
        self._pay(bill, "2026-08-01", mode="note", amount=50.0)
        notes = self._notes(bill)
        self.assertEqual(len(notes), 2, "Una nota por cada pago parcial.")
        self.assertAlmostEqual(sum(notes.mapped("amount_total")), 400.0, places=2)
        self._assert_closed(bill)

    def test_batch_payment_one_choice_for_all(self):
        bills = self._create_bill("2026-01-01") | self._create_bill("2026-01-01")
        self._pay(bills, "2026-08-01", mode="note", group_payment=False)
        for bill in bills:
            self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
            self._assert_closed(bill)

    def test_no_exchange_difference_pays_directly(self):
        invoice = self._post(self._create_invoice("2026-08-01"))
        wizard = self._payment_wizard(invoice, "2026-08-01")
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.env.invalidate_all()
        self.assertFalse(isinstance(result, dict) and result.get("res_model") == wizard._name)
        self.assertFalse(wizard.l10n_ve_review_needed)
        self.assertFalse(self._notes(invoice))
        self.assertFalse(self._exchange_entries(invoice))
        self._assert_closed(invoice)

    # --- Revisión del asistente de pago (TA-88008) -----------------------------------------------

    def test_review_shows_choice_and_recalculates_when_changed(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        wizard = self._payment_wizard(invoice, "2026-08-01")
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result["res_model"], wizard._name, "Con diferencial se reabre el asistente.")
        self.assertEqual(wizard.l10n_ve_exchange_mode_shown, "note")
        self.assertEqual(wizard.l10n_ve_exchange_document, "Debit/credit note")
        self.assertFalse(self._notes(invoice), "Nada se guarda antes de confirmar.")

        with Form(wizard) as review:
            review.l10n_ve_exchange_mode = "entry"
            review.l10n_ve_review_acknowledged = True
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result["res_model"], wizard._name, "Otra opción: se vuelve a mostrar.")
        self.assertFalse(wizard.l10n_ve_review_changed)
        self.assertEqual(wizard.l10n_ve_exchange_mode_shown, "entry")
        self.assertEqual(wizard.l10n_ve_exchange_document, "Journal entry")
        self.assertAlmostEqual(abs(wizard.l10n_ve_exchange_native), 400.0, places=2)
        self.assertFalse(self._exchange_entries(invoice) or self._notes(invoice))

        with Form(wizard) as review:
            review.l10n_ve_review_acknowledged = True
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.env.invalidate_all()
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_review_cancel_saves_nothing(self):
        bill = self._post(self._create_bill("2026-01-01"))
        wizard = self._payment_wizard(bill, "2026-08-01")
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result["res_model"], wizard._name)
        self.env.invalidate_all()
        self.assertFalse(self._notes(bill))
        self.assertFalse(self.env["account.payment"].search([("partner_id", "=", self.partner.id)]))
        self.assertEqual(bill.payment_state, "not_paid")

    # --- «Agregar» con un pago pendiente --------------------------------------------------------

    def _outstanding_payment(self, payment_type, partner_type, payment_date):
        payment = self.env["account.payment"].create({
            "payment_type": payment_type,
            "partner_type": partner_type,
            "partner_id": self.partner.id,
            "amount": 100.0,
            "currency_id": self.usd.id,
            "journal_id": self.usd_bank_journal.id,
            "date": payment_date,
        })
        payment.action_post()
        return payment.move_id.line_ids.filtered(lambda l: l.account_type in RECEIVABLE_PAYABLE)

    def _add_reviewed(self, invoice, line, mode, correlative=None):
        result = invoice.l10n_ve_assign_outstanding_reviewed(line.id)
        self.assertEqual(result["res_model"], "l10n_ve.exchange.review.wizard")
        wizard = self.env["l10n_ve.exchange.review.wizard"].browse(result["res_id"])
        with Form(wizard) as review:
            if wizard.exchange_mode != mode:
                review.exchange_mode = mode
            if correlative:
                review.exchange_note_correlative = correlative
            review.acknowledged = True
        result = wizard.action_apply()
        if isinstance(result, dict) and result.get("res_model") == wizard._name:
            wizard = wizard.browse(result["res_id"])
            self.assertEqual(wizard.exchange_mode_shown, mode)
            self.assertEqual(wizard.exchange_note_correlative or None, correlative,
                             "Al volver a mostrarse se conserva el número de control cargado.")
            with Form(wizard) as review:
                review.acknowledged = True
            wizard.action_apply()
        self.env.invalidate_all()

    def test_add_outstanding_vendor_payment_with_note(self):
        bill = self._post(self._create_bill("2026-01-01"))
        line = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        self._add_reviewed(bill, line, "note")
        self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self._assert_closed(bill)

    def test_add_outstanding_customer_payment_with_entry(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        self._add_reviewed(invoice, line, "entry")
        self._assert_entry(invoice)
        self._assert_closed(invoice)

    def test_add_review_cancel_saves_nothing(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        line = self._outstanding_payment("inbound", "customer", "2026-08-01")
        result = invoice.l10n_ve_assign_outstanding_reviewed(line.id)
        self.assertEqual(result["res_model"], "l10n_ve.exchange.review.wizard")
        self.env.invalidate_all()
        self.assertFalse(line.reconciled)
        self.assertFalse(self._notes(invoice))

    # --- Número de control de la nota de proveedor ------------------------------------------------

    def test_vendor_note_correlative_from_payment_review(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note", correlative=" 00-NC-7001 ")
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7001")
        self.assertFalse(note.l10n_ve_exchange_correlative_pending)
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 0, "Sin aviso en la factura.")
        self._assert_closed(bill)

    def test_vendor_note_without_correlative_assigned_from_bill(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        self.assertFalse(note.correlative)
        self.assertTrue(note.l10n_ve_exchange_correlative_pending, "La nota muestra el botón.")
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 1, "La factura muestra el aviso.")

        action = bill.action_l10n_ve_exchange_assign_correlative()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual(wizard.line_ids.note_id, note)
        with Form(wizard) as wizard_form:
            with wizard_form.line_ids.edit(0) as line:
                line.correlative = "00-NC-7002"
        wizard.action_assign()
        self.env.invalidate_all()
        self.assertEqual(note.correlative, "00-NC-7002")
        self.assertEqual(note.state, "posted")
        self.assertFalse(note.l10n_ve_exchange_correlative_pending, "Asignado: sin botón en la nota.")
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 0, "Asignado: sin aviso en la factura.")
        with self.assertRaises(UserError):
            bill.action_l10n_ve_exchange_assign_correlative()

    def test_vendor_note_correlative_assigned_from_note_button(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        note = self._notes(bill)
        action = note.action_l10n_ve_exchange_assign_correlative()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual(wizard.line_ids.note_id, note)
        with Form(wizard) as wizard_form:
            with wizard_form.line_ids.edit(0) as line:
                line.correlative = "00-NC-7003"
        wizard.action_assign()
        self.env.invalidate_all()
        self.assertEqual(note.correlative, "00-NC-7003")
        self.assertFalse(note.l10n_ve_exchange_correlative_pending)

    def test_correlative_wizard_requires_a_value(self):
        bill = self._create_bill("2026-01-01")
        self._pay(bill, "2026-08-01", mode="note")
        action = bill.action_l10n_ve_exchange_assign_correlative()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        with self.assertRaises(UserError):
            wizard.action_assign()
        self.assertTrue(self._notes(bill).l10n_ve_exchange_correlative_pending)

    def test_correlative_only_offered_for_one_vendor_bill_with_note(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        self.assertFalse(self._payment_wizard(invoice, "2026-08-01").l10n_ve_exchange_correlative_allowed,
                         "En clientes el número de control lo da la compañía.")
        bills = self._create_bill("2026-01-01") | self._create_bill("2026-01-01")
        self.assertFalse(self._payment_wizard(bills, "2026-08-01", group_payment=False)
                         .l10n_ve_exchange_correlative_allowed, "Con varias facturas no se sabe a qué nota va.")

        bill = self._create_bill("2026-01-01")
        wizard = self._payment_wizard(bill, "2026-08-01")
        self.assertTrue(wizard.l10n_ve_exchange_correlative_allowed)
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        with Form(wizard) as review:
            review.l10n_ve_exchange_mode = "entry"
            self.assertTrue(review._get_modifier("l10n_ve_exchange_note_correlative", "invisible"),
                            "Con asiento contable no se pide.")
            review.l10n_ve_exchange_mode = "note"
            self.assertFalse(review._get_modifier("l10n_ve_exchange_note_correlative", "invisible"))
        # Cargado y luego cambiado a asiento: no se asigna a nada.
        self.assertFalse(self._notes(bill))

    def test_add_outstanding_vendor_payment_with_correlative(self):
        self.company.l10n_ve_exchange_use_nd_nc_vendor = False
        bill = self._post(self._create_bill("2026-01-01"))
        line = self._outstanding_payment("outbound", "supplier", "2026-08-01")
        self._add_reviewed(bill, line, "note", correlative="00-NC-7004")
        note = self._assert_note(bill, "in_refund", 400.0, self.acc_exchange_gain)
        self.assertEqual(note.correlative, "00-NC-7004")
        self.assertEqual(bill.l10n_ve_exchange_pending_note_count, 0)
        self._assert_closed(bill)

    # --- Review #1783: numbers, reversal with a credit note, debit journal and taxes ------------

    def _control_sequence(self):
        return self.env["ir.sequence"].sudo().search(
            [("code", "=", "invoice.correlative"), ("company_id", "=", self.company.id)],
            order="id", limit=1)

    def _number_counters(self):
        self.env.invalidate_all()
        control = self._control_sequence()
        return (control.number_next_actual if control else 0, self.debit_note_sequence.number_next_actual)

    def _numbers_used(self, invoice_date, pay_date, switch=False):
        """Control numbers and debit note numbers taken by a payment that goes through the review,
        optionally switching Note -> Entry -> Note before confirming."""
        invoice = self._post(self._create_invoice(invoice_date))
        control_before, debit_before = self._number_counters()
        wizard = self._payment_wizard(invoice, pay_date)
        if switch:
            result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
            self.assertEqual(result["res_model"], wizard._name)
            for mode in ("entry", "note"):
                with Form(wizard) as review:
                    review.l10n_ve_exchange_mode = mode
                    review.l10n_ve_review_acknowledged = True
                wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self._create_payments_reviewed(wizard, "note")
        self.env.invalidate_all()
        note = self._notes(invoice)
        self.assertEqual(len(note), 1)
        self.assertFalse(note.name.startswith("PREVIEW/"), "The kept note has its real number.")
        self.assertTrue(note.correlative, "The kept note has its control number.")
        control_after, debit_after = self._number_counters()
        return note, control_after - control_before, debit_after - debit_before

    def test_review_takes_one_control_number_for_credit_note(self):
        note, control, debit = self._numbers_used("2026-01-01", "2026-08-01")
        self.assertEqual(note.move_type, "out_refund")
        self.assertEqual((control, debit), (1, 0), "The rehearsal leaves no gap in the control numbers.")

    def test_review_takes_one_number_each_for_debit_note(self):
        note, control, debit = self._numbers_used("2026-08-01", "2026-01-15")
        self.assertEqual(note.move_type, "out_invoice")
        self.assertEqual((control, debit), (1, 1), "No gap in control numbers nor in debit note numbers.")

    def test_review_switching_option_takes_one_number_each(self):
        _note, control, debit = self._numbers_used("2026-08-01", "2026-01-15", switch=True)
        self.assertEqual((control, debit), (1, 1), "Each rehearsal is rolled back without taking numbers.")

    def _credit_note(self, move_type, refund_date, journal):
        TestExchangeMode89944._correlative += 1
        with Form(self.env["account.move"].with_context(default_move_type=move_type)) as form:
            form.partner_id = self.partner
            form.invoice_date = refund_date
            form.journal_id = journal
            form.currency_id = self.usd
            if move_type == "in_refund":
                form.correlative = "00-NC-89944-%04d" % TestExchangeMode89944._correlative
                if not form._get_modifier("name", "invisible"):
                    form.name = "NC-89944-%04d" % TestExchangeMode89944._correlative
        refund = form.save()
        with Form(refund) as form:
            with form.invoice_line_ids.new() as line:
                line.product_id = self.sale_product
                line.quantity = 1
                line.price_unit = 100.0
        return self._post(form.save())

    def _apply_credit_note_and_unreconcile(self, document, refund):
        line = self._rp_line(refund)
        self._add_reviewed(document, line, "note")
        note = self._notes(document) | self._notes(refund)
        self.assertEqual(len(note), 1, "Applying the credit note issues one exchange note.")
        line.remove_move_reconcile()
        self.env.invalidate_all()
        return note

    def test_vendor_credit_note_unreconciled_reverses_exchange_note(self):
        """Vendor side: the credit note is the debit of the payable, but the exchange note was
        created with the bill as its invoice; it must still be found and reversed."""
        bill = self._post(self._create_bill("2026-01-01"))
        refund = self._credit_note("in_refund", "2026-08-01", self.purchase_journal)
        note = self._apply_credit_note_and_unreconcile(bill, refund)
        self.assertTrue(note.reversal_move_ids, "Removing the credit note reverses the exchange note.")

    def test_customer_credit_note_unreconciled_reverses_exchange_note(self):
        invoice = self._post(self._create_invoice("2026-01-01"))
        refund = self._credit_note("out_refund", "2026-08-01", self.sale_journal)
        note = self._apply_credit_note_and_unreconcile(invoice, refund)
        self.assertTrue(note.reversal_move_ids, "Removing the credit note reverses the exchange note.")

    def test_customer_debit_journal_without_refund_sequence_offers_only_entry(self):
        """Without the refund sequence the debit note could be issued but never reversed."""
        self.company.l10n_ve_exchange_use_nd_nc = False
        self.debit_note_journal.refund_sequence_id = False
        invoice = self._post(self._create_invoice("2026-08-01"))
        wizard = self._payment_wizard(invoice, "2026-01-15")
        self.assertFalse(wizard.l10n_ve_exchange_note_available)
        self.assertEqual(wizard.l10n_ve_exchange_mode, "entry")
        with self.assertRaisesRegex(UserError, "Refund Sequence"):
            self.company._l10n_ve_exchange_check_debit_journal("customer")

    def _purchase_vat(self):
        return self.env["account.tax"].create({
            "name": "IVA 16% compras 89944", "amount": 16, "amount_type": "percent",
            "type_tax_use": "purchase", "company_id": self.company.id,
            "tax_group_id": self.exent_tax_group.id,
        })

    def test_note_product_with_purchase_vat_is_rejected(self):
        """A purchase VAT on the note product would turn a 400 Bs vendor note into 464 Bs."""
        vat = self._purchase_vat()
        with Form(self.note_product) as product_form:
            product_form.supplier_taxes_id.clear()
            product_form.supplier_taxes_id.add(vat)
        # Saving the settings again checks the product.
        with self.assertRaisesRegex(ValidationError, "purchase Exempt tax"):
            self.company.exent_aliquot_purchase = self.exent_purchase
            self.company.flush_recordset()
        # Edited after the settings were saved: the note is not offered as an option, and with the
        # vendor setting on (note by default) the payment stops with a clear error, saving nothing.
        bill = self._post(self._create_bill("2026-08-01"))
        self.assertFalse(self._payment_wizard(bill, "2026-01-15").l10n_ve_exchange_note_available)
        self.company.l10n_ve_exchange_use_nd_nc_vendor = True
        with self.assertRaisesRegex(UserError, "purchase Exempt tax"):
            self._pay(bill, "2026-01-15", mode="note")
        self.assertFalse(self._notes(bill))
        self.assertEqual(bill.payment_state, "not_paid")

    def test_alternate_only_difference_offers_no_note(self):
        """Task 89206: a non-indexed Bs. payment of a USD invoice leaves no difference in Bs.,
        only the alternate one, which is always a journal entry. The review shows the
        difference but not «Record exchange difference as», even with the note as the
        company's default, and no note is created."""
        self.company.indexaxion_payment_mode = "to_agreed"
        self.company.l10n_ve_exchange_use_nd_nc = True
        invoice = self._post(self._create_invoice("2026-01-01"))
        invoice_bs = abs(invoice.amount_residual_signed)

        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.vef_bank_journal
            pay_form.currency_id = self.company.currency_id
            pay_form.payment_date = "2026-08-01"
            pay_form.indexed_default = False
            self.assertAlmostEqual(pay_form.amount, invoice_bs, places=2)
        wizard = pay_form.record
        self.assertEqual(wizard.l10n_ve_exchange_mode, "note")

        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result.get("res_model"), wizard._name, "The alternate difference is reviewed.")
        with Form(wizard) as review:
            self.assertTrue(review.l10n_ve_exchange_message)
            self.assertFalse(review.l10n_ve_exchange_native)
            self.assertTrue(review.l10n_ve_exchange_foreign)
            self.assertEqual(review.l10n_ve_exchange_document, "Journal entry")
            self.assertTrue(review._get_modifier("l10n_ve_exchange_mode", "invisible"))
            review.l10n_ve_review_acknowledged = True
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()

        self.env.invalidate_all()
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertFalse(self._notes(invoice))
        alternate_entries = self.env["account.move"].search([
            ("l10n_ve_exchange_foreign_diff_entry", "=", True),
            ("line_ids.partner_id", "=", invoice.partner_id.id),
            ("state", "=", "posted"),
        ])
        self.assertTrue(alternate_entries)
        self.assertEqual(set(alternate_entries.mapped("move_type")), {"entry"})

    def test_bs_difference_offers_the_note(self):
        """The same invoice paid in Bs. indexed has a difference in Bs.: the review offers
        «Record exchange difference as»."""
        self.company.indexaxion_payment_mode = "to_agreed"
        self.company.l10n_ve_exchange_use_nd_nc = True
        invoice = self._post(self._create_invoice("2026-01-01"))

        with Form.from_action(self.env, invoice.action_register_payment()) as pay_form:
            pay_form.journal_id = self.vef_bank_journal
            pay_form.currency_id = self.company.currency_id
            pay_form.payment_date = "2026-08-01"
            self.assertTrue(pay_form.indexed_default)
        wizard = pay_form.record
        result = wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.assertEqual(result.get("res_model"), wizard._name)
        with Form(wizard) as review:
            self.assertTrue(review.l10n_ve_exchange_native)
            self.assertFalse(review._get_modifier("l10n_ve_exchange_mode", "invisible"))
            review.l10n_ve_review_acknowledged = True
        wizard.with_context(l10n_ve_payment_review=True).action_create_payments()
        self.env.invalidate_all()
        self.assertTrue(self._notes(invoice))
