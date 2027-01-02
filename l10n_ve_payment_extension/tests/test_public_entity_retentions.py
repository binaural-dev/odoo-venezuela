from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .test_withholding_common_VEF import RetentionTestCommon

FORM_VIEW = (
    "l10n_ve_payment_extension.view_retention_public_entity_form_l10n_ve_payment_extension"
)

# Payment order of a public entity paying four invoices of one contract
# (advance 50%, social responsibility 3%). For each invoice: taxable base
# and exempt amount, and what the entity withheld: stamp tax (1x1000 on the
# taxable base minus the amortized advance) and social responsibility.
PAYMENT_ORDER = [
    # (taxable base, exempt, stamp tax, social responsibility)
    (34948774.76, 0.01, 17474.39, 1048463.24),
    (35328356.78, 0.01, 17664.18, 1059850.70),
    (38400356.45, 0.00, 19200.18, 1152010.69),
    (94324959.86, 0.00, 47162.48, 2829748.80),
]
PAYMENT_ORDER_STAMP_TOTAL = 101501.23
PAYMENT_ORDER_SOCIAL_RESP_TOTAL = 6090073.43


@tagged("post_install", "-at_install", "l10n_ve_payment_extension", "public_entity")
class TestPublicEntityRetentions(RetentionTestCommon):
    def setUp(self):
        super().setUp()
        self.account_stamp = self.get_or_create_account(
            "6101", "expense", "Impuesto 1x1000"
        )
        self.account_social_resp = self.get_or_create_account(
            "6102", "expense", "Aporte Compromiso de Responsabilidad Social"
        )
        self.stamp_journal = self._retention_journal("TF1000", self.account_stamp)
        self.social_resp_journal = self._retention_journal(
            "RS", self.account_social_resp
        )
        self.company.write({
            "stamp_customer_retention_journal_id": self.stamp_journal.id,
            "social_resp_customer_retention_journal_id": self.social_resp_journal.id,
            "stamp_default_rate": 1.0,
            "stamp_default_base": "base_minus_advance",
            "social_resp_default_rate": 3.0,
        })
        self.entity = self.env["res.partner"].create({
            "name": "Ente Público",
            "vat": "G200003030",
            "property_account_receivable_id": self.acc_receivable.id,
            "property_account_payable_id": self.acc_payable.id,
            "taxpayer_type": "formal",
            "type_person_id": self.env.ref(
                "l10n_ve_payment_extension.type_person_l10n_ve_payment_extension"
            ).id,
            "is_public_entity": True,
            "is_stamp_agent": True,
            "withholds_social_resp": True,
            "contract_advance_percentage": 50.0,
        })

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _retention_journal(self, code, account):
        """Retention journal configured as the user does it: a bank journal
        marked as public entity retention journal whose account is
        `account` (the expense of the withheld tax); the payment methods take
        that account."""
        return self.Journal.create({
            "name": f"Retenciones {code} Clientes",
            "code": code,
            "type": "bank",
            "is_public_entity_retention": True,
            "currency_id": self.currency_vef.id,
            "company_id": self.company.id,
            "default_account_id": account.id,
        })

    def _invoice(
        self, taxable_base, exempt=0.0, partner=None, post=True, move_type="out_invoice",
        currency=None, journal=None,
    ):
        with Form(self.env["account.move"].with_context(
            default_move_type=move_type,
            default_journal_id=(journal or self.sale_journal).id,
        )) as form:
            form.partner_id = partner or self.entity
            form.invoice_date = fields.Date.today()
            form.currency_id = currency or self.currency_vef
        invoice = form.save()
        # Header first and lines afterwards, like the other tests of the module.
        with Form(invoice) as form:
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product_iva
                line.quantity = 1
                line.price_unit = taxable_base
            if exempt:
                with form.invoice_line_ids.new() as line:
                    line.product_id = self.product
                    line.quantity = 1
                    line.price_unit = exempt
        invoice = form.save()
        if post:
            invoice.with_context(move_action_post_alert=True).action_post()
        return invoice

    def _retention_form(self, type_retention, invoices, number="OP-0001"):
        """Voucher created from its menu, adding the invoices as lines, as
        the user does."""
        action = self.env.ref(
            f"l10n_ve_payment_extension.action_retention_{type_retention}_client"
        ).read()[0]
        ctx = safe_eval(action["context"])
        with Form(self.env["account.retention"].with_context(ctx), view=FORM_VIEW) as form:
            form.partner_id = self.entity
            if number:
                form.number = number
            for invoice in invoices:
                with form.retention_line_ids.new() as line:
                    line.move_id = invoice
        return form.save()

    def _payment_order_invoices(self):
        return [self._invoice(base, exempt) for base, exempt, _s, _r in PAYMENT_ORDER]

    # ------------------------------------------------------------------
    # Configuration limits
    # ------------------------------------------------------------------

    def test_01_company_default_limits(self):
        for rate in (0.0, 1.01):
            with self.assertRaises(ValidationError):
                self.company.stamp_default_rate = rate
        for rate in (0.99, 5.01):
            with self.assertRaises(ValidationError):
                self.company.social_resp_default_rate = rate
        self.company.write({"stamp_default_rate": 0.5, "social_resp_default_rate": 5.0})

    def test_02_contact_takes_company_defaults_and_validates(self):
        self.company.write({"stamp_default_rate": 0.8, "social_resp_default_rate": 2.0})
        partner = self.env["res.partner"].create({
            "name": "Otro Ente",
            "is_public_entity": True,
            "is_stamp_agent": True,
            "withholds_social_resp": True,
        })
        self.assertEqual(partner.stamp_rate, 0.8)
        self.assertEqual(partner.stamp_base, "base_minus_advance")
        self.assertEqual(partner.social_resp_rate, 2.0)

        with self.assertRaises(ValidationError):
            partner.stamp_rate = 1.5
        with self.assertRaises(ValidationError):
            partner.social_resp_rate = 0.5
        with self.assertRaises(ValidationError):
            partner.contract_advance_percentage = 100.01
        with self.assertRaises(ValidationError):
            partner.contract_advance_percentage = -1

        # A retention the contact does not apply is not validated.
        partner.write({"withholds_social_resp": False})
        partner.social_resp_rate = 9.0
        partner.contract_advance_percentage = 100.0

    # ------------------------------------------------------------------
    # Invoice values
    # ------------------------------------------------------------------

    def test_03_invoice_copies_contact_values(self):
        invoice = self._invoice(34948774.76, 0.01, post=False)
        self.assertTrue(invoice.applies_stamp_retention)
        self.assertTrue(invoice.applies_social_resp_retention)
        self.assertEqual(invoice.stamp_rate, 1.0)
        self.assertEqual(invoice.stamp_base, "base_minus_advance")
        self.assertEqual(invoice.social_resp_rate, 3.0)
        # 50% of the taxable base: the exempt amount is not part of it.
        self.assertAlmostEqual(invoice.advance_amortized_amount, 17474387.38, places=2)
        self.assertAlmostEqual(invoice._get_public_entity_taxable_base()[0], 34948774.76, places=2)

        invoice.action_post()
        # Changing the contact does not change invoices already made.
        self.entity.write({"contract_advance_percentage": 30.0, "social_resp_rate": 4.0})
        self.assertAlmostEqual(invoice.advance_amortized_amount, 17474387.38, places=2)
        self.assertEqual(invoice.social_resp_rate, 3.0)

    def test_04_invoice_limits(self):
        invoice = self._invoice(1000.0, post=False)
        with self.assertRaises(ValidationError):
            invoice.advance_amortized_amount = 1000.01
        with self.assertRaises(ValidationError):
            invoice.stamp_rate = 2.0
        with self.assertRaises(ValidationError):
            invoice.social_resp_rate = 6.0
        invoice.write({"advance_amortized_amount": 1000.0, "stamp_rate": 0.5, "social_resp_rate": 1.0})

    def test_05_regular_customer_does_not_apply(self):
        invoice = self._invoice(1000.0, partner=self.partner_pnr_75, post=False)
        self.assertFalse(invoice.applies_stamp_retention)
        self.assertFalse(invoice.applies_social_resp_retention)
        self.assertFalse(invoice.advance_amortized_amount)
        self.assertFalse(invoice.stamp_rate)

    # ------------------------------------------------------------------
    # Payment order: amounts match the entity voucher to the cent
    # ------------------------------------------------------------------

    def test_06_payment_order_amounts_match_the_voucher(self):
        invoices = self._payment_order_invoices()
        stamp = self._retention_form("stamp", invoices)
        social_resp = self._retention_form("social_resp", invoices)

        for invoice, (base, _exempt, stamp_amount, social_resp_amount) in zip(
            invoices, PAYMENT_ORDER
        ):
            stamp_line = stamp.retention_line_ids.filtered(lambda l: l.move_id == invoice)
            social_resp_line = social_resp.retention_line_ids.filtered(
                lambda l: l.move_id == invoice
            )
            self.assertAlmostEqual(stamp_line.taxable_base_amount, base, places=2)
            self.assertAlmostEqual(stamp_line.aliquot, 1.0)
            self.assertAlmostEqual(stamp_line.retention_amount, stamp_amount, places=2)
            self.assertAlmostEqual(social_resp_line.invoice_amount, base, places=2)
            self.assertAlmostEqual(social_resp_line.aliquot, 3.0)
            self.assertAlmostEqual(
                social_resp_line.retention_amount, social_resp_amount, places=2
            )

        self.assertAlmostEqual(stamp.total_retention_amount, PAYMENT_ORDER_STAMP_TOTAL, places=2)
        self.assertAlmostEqual(
            social_resp.total_retention_amount, PAYMENT_ORDER_SOCIAL_RESP_TOTAL, places=2
        )

    def test_07_post_books_expense_against_receivable_and_settles(self):
        invoice = self._invoice(34948774.76, 0.01)
        stamp = self._retention_form("stamp", [invoice])
        social_resp = self._retention_form("social_resp", [invoice])
        (stamp | social_resp).action_post()

        self.assertEqual(stamp.state, "emitted")
        self.assertEqual(invoice.stamp_voucher_number, "OP-0001")
        self.assertEqual(invoice.social_resp_voucher_number, "OP-0001")
        self.assertTrue(invoice.has_emited_stamp_retention)
        self.assertEqual(invoice.count_social_resp_retention, 1)

        for retention, account, amount in (
            (stamp, self.account_stamp, 17474.39),
            (social_resp, self.account_social_resp, 1048463.24),
        ):
            payment = retention.payment_ids
            self.assertEqual(payment.payment_type_retention, retention.type_retention)
            lines = payment.move_id.line_ids
            debit = lines.filtered(lambda l: l.debit)
            credit = lines.filtered(lambda l: l.credit)
            self.assertEqual(debit.account_id, account)
            self.assertAlmostEqual(debit.debit, amount, places=2)
            self.assertEqual(credit.account_id, self.acc_receivable)
            self.assertAlmostEqual(credit.credit, amount, places=2)

        # What the entity pays is the rest: once received the invoice is paid.
        expected_residual = 40540578.73 - 17474.39 - 1048463.24
        self.assertAlmostEqual(invoice.amount_residual, expected_residual, places=2)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({"journal_id": self.bank_journal_sub.id})._create_payments()
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    # ------------------------------------------------------------------
    # Variants of the base and the rate
    # ------------------------------------------------------------------

    def test_08_without_advance_the_base_is_the_taxable_base(self):
        self.entity.contract_advance_percentage = 0.0
        invoice = self._invoice(2000000.0, 15.0)
        stamp = self._retention_form("stamp", [invoice])
        self.assertAlmostEqual(stamp.retention_line_ids.invoice_amount, 2000000.0, places=2)
        self.assertAlmostEqual(stamp.retention_line_ids.retention_amount, 2000.0, places=2)

    def test_09_other_rates_and_bases(self):
        self.entity.write({"social_resp_rate": 5.0, "stamp_base": "total", "stamp_rate": 0.5})
        invoice = self._invoice(100000.0, 500.0)
        social_resp = self._retention_form("social_resp", [invoice])
        self.assertAlmostEqual(social_resp.retention_line_ids.retention_amount, 5000.0, places=2)
        stamp = self._retention_form("stamp", [invoice])
        # Total = 100000 + 16% IVA + 500 exempt.
        self.assertAlmostEqual(stamp.retention_line_ids.invoice_amount, 116500.0, places=2)
        self.assertAlmostEqual(stamp.retention_line_ids.retention_amount, 58.25, places=2)

    def test_10_invoice_values_win_over_the_contact(self):
        invoice = self._invoice(100000.0, post=False)
        invoice.write({
            "stamp_base": "advance",
            "advance_amortized_amount": 30000.0,
            "social_resp_rate": 2.0,
        })
        invoice.action_post()
        stamp_vals = invoice._get_public_entity_retention_line_vals("stamp")
        self.assertAlmostEqual(stamp_vals["invoice_amount"], 30000.0, places=2)
        self.assertAlmostEqual(stamp_vals["retention_amount"], 30.0, places=2)
        social_resp_vals = invoice._get_public_entity_retention_line_vals("social_resp")
        self.assertAlmostEqual(social_resp_vals["retention_amount"], 2000.0, places=2)

    def test_10b_advance_edited_by_hand_survives_line_changes(self):
        invoice = self._invoice(100000.0, post=False)
        # Not edited: the proposal follows the taxable base.
        self.assertAlmostEqual(invoice.advance_amortized_amount, 50000.0, places=2)
        with Form(invoice) as form:
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product_iva
                line.quantity = 1
                line.price_unit = 20000.0
        self.assertAlmostEqual(invoice.advance_amortized_amount, 60000.0, places=2)

        # Edited by hand: changing the lines keeps the user's value.
        with Form(invoice) as form:
            form.advance_amortized_amount = 10000.0
        with Form(invoice) as form:
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product_iva
                line.quantity = 1
                line.price_unit = 30000.0
        self.assertAlmostEqual(invoice.advance_amortized_amount, 10000.0, places=2)
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertAlmostEqual(invoice.advance_amortized_amount, 10000.0, places=2)

    def test_11_editing_base_or_rate_recalculates_the_amount(self):
        invoice = self._invoice(100000.0)
        action = self.env.ref("l10n_ve_payment_extension.action_retention_social_resp_client").read()[0]
        with Form(
            self.env["account.retention"].with_context(safe_eval(action["context"])),
            view=FORM_VIEW,
        ) as form:
            form.partner_id = self.entity
            form.number = "OP-1"
            with form.retention_line_ids.new() as line:
                line.move_id = invoice
                line.aliquot = 4.0
                line.invoice_amount = 50000.0
        retention = form.save()
        self.assertAlmostEqual(retention.retention_line_ids.retention_amount, 2000.0, places=2)

    # ------------------------------------------------------------------
    # Life cycle
    # ------------------------------------------------------------------

    def test_12_invoice_button_creates_and_reopens_the_draft(self):
        invoice = self._invoice(100000.0)
        action = invoice.with_context(retention_type="stamp").action_create_public_entity_retention()
        retention = self.env["account.retention"].browse(action["res_id"])
        self.assertEqual(retention.type_retention, "stamp")
        self.assertEqual(retention.type, "out_invoice")
        self.assertEqual(retention.state, "draft")
        self.assertFalse(retention.number)
        self.assertEqual(retention.retention_line_ids.move_id, invoice)
        self.assertAlmostEqual(retention.retention_line_ids.retention_amount, 50.0, places=2)

        again = invoice.with_context(retention_type="stamp").action_create_public_entity_retention()
        self.assertEqual(again["res_id"], retention.id)

        # The customer gives the number: it is required to approve it.
        with self.assertRaises(UserError):
            retention.action_post()
        retention.number = "OP-2"
        retention.action_post()
        self.assertEqual(invoice.stamp_voucher_number, "OP-2")

    def test_13_button_requires_the_journal(self):
        self.company.stamp_customer_retention_journal_id = False
        invoice = self._invoice(100000.0)
        with self.assertRaises(UserError):
            invoice.with_context(retention_type="stamp").action_create_public_entity_retention()

    def test_14_cancel_restores_the_invoice(self):
        invoice = self._invoice(100000.0)
        residual = invoice.amount_residual
        retention = self._retention_form("social_resp", [invoice])
        retention.action_post()
        self.assertAlmostEqual(invoice.amount_residual, residual - 3000.0, places=2)

        retention.action_cancel()
        self.assertEqual(retention.state, "cancel")
        self.assertFalse(invoice.social_resp_voucher_number)
        self.assertAlmostEqual(invoice.amount_residual, residual, places=2)
        # The invoice can be retained again.
        self._retention_form("social_resp", [invoice], number="OP-0002").action_post()
        self.assertEqual(invoice.social_resp_voucher_number, "OP-0002")

    def test_14b_cancelling_the_invoice_cancels_its_vouchers(self):
        invoice = self._invoice(100000.0)
        stamp = self._retention_form("stamp", [invoice])
        social_resp = self._retention_form("social_resp", [invoice])
        (stamp | social_resp).action_post()
        payments = stamp.payment_ids | social_resp.payment_ids

        invoice.button_cancel()

        self.assertEqual(invoice.state, "cancel")
        self.assertEqual(stamp.state, "cancel")
        self.assertEqual(social_resp.state, "cancel")
        self.assertEqual(set(payments.mapped("state")), {"canceled"})
        self.assertFalse(payments.move_id.line_ids.filtered("reconciled"))
        self.assertFalse(invoice.stamp_voucher_number)
        self.assertFalse(invoice.social_resp_voucher_number)

    def test_14c_invoice_with_a_real_payment_cannot_be_cancelled(self):
        invoice = self._invoice(100000.0)
        stamp = self._retention_form("stamp", [invoice])
        stamp.action_post()
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({"journal_id": self.bank_journal_sub.id})._create_payments()

        with self.assertRaises(UserError):
            invoice.button_cancel()
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(stamp.state, "emitted")
        self.assertTrue(invoice.stamp_voucher_number)

    def test_14d_invoices_to_contacts_of_the_entity(self):
        office = self.env["res.partner"].create({
            "name": "Dirección de Administración",
            "type": "invoice",
            "parent_id": self.entity.id,
        })
        entity_invoice = self._invoice(100000.0)
        office_invoice = self._invoice(200000.0, partner=office)
        self.assertTrue(office_invoice.applies_social_resp_retention)

        # From the menu, in the name of the entity, with both invoices.
        retention = self._retention_form("social_resp", [entity_invoice, office_invoice])
        self.assertIn(office_invoice, retention.allowed_lines_move_ids)
        retention.action_post()
        self.assertEqual(retention.state, "emitted")
        self.assertAlmostEqual(retention.total_retention_amount, 9000.0, places=2)
        self.assertEqual(office_invoice.social_resp_voucher_number, "OP-0001")

        # From the button of an invoice to the office: the voucher is the
        # entity's.
        action = office_invoice.with_context(
            retention_type="stamp"
        ).action_create_public_entity_retention()
        stamp = self.env["account.retention"].browse(action["res_id"])
        self.assertEqual(stamp.partner_id, self.entity)
        stamp.number = "OP-0002"
        stamp.action_post()
        self.assertEqual(stamp.state, "emitted")

    def test_15_an_invoice_is_retained_once_per_type(self):
        invoice = self._invoice(100000.0)
        self._retention_form("stamp", [invoice]).action_post()
        other = self.env["account.retention"].create({
            "type_retention": "stamp",
            "type": "out_invoice",
            "partner_id": self.entity.id,
            "number": "OP-0003",
            "retention_line_ids": [
                Command.create(invoice._get_public_entity_retention_line_vals("stamp"))
            ],
        })
        with self.assertRaises(UserError):
            other.action_post()
        # Already retained: no longer offered for a new voucher.
        self.assertNotIn(invoice, other.allowed_lines_move_ids)

        duplicated = self.env["account.retention"].create({
            "type_retention": "social_resp",
            "type": "out_invoice",
            "partner_id": self.entity.id,
            "number": "OP-0004",
            "retention_line_ids": [
                Command.create(invoice._get_public_entity_retention_line_vals("social_resp")),
                Command.create(invoice._get_public_entity_retention_line_vals("social_resp")),
            ],
        })
        with self.assertRaises(ValidationError):
            duplicated.action_post()

    # ------------------------------------------------------------------
    # Printable voucher (ta 90491)
    # ------------------------------------------------------------------

    def _voucher_data(self, retention):
        return self.env[
            "report.l10n_ve_payment_extension.retention_voucher_template"
        ]._get_report_values(retention.ids)["public_entity_data"][retention.id]

    def _voucher_html(self, retention):
        content, _fmt = self.env["ir.actions.report"]._render_qweb_html(
            "l10n_ve_payment_extension.retention_voucher_template", retention.ids
        )
        return content.decode() if isinstance(content, bytes) else content

    def _assert_row(self, row, **expected):
        for key, value in expected.items():
            self.assertAlmostEqual(row[key], value, places=2, msg=key)

    def test_16_stamp_voucher_without_advance(self):
        """Invoice without advance: the stamp tax voucher has its own
        template, the entity is the withholding agent and the company the
        withheld subject, and the ISLR columns are gone."""
        self.entity.contract_advance_percentage = 0.0
        invoice = self._invoice(100000.0)
        retention = self._retention_form("stamp", [invoice])
        retention.action_post()

        action = retention.action_print_retention_voucher_pdf()
        self.assertEqual(action["type"], "ir.actions.report")

        data = self._voucher_data(retention)
        self.assertEqual(data["agent"], self.entity)
        self.assertEqual(data["subject"], self.company.partner_id)
        self.assertEqual(len(data["rows"]), 1)
        self._assert_row(
            data["rows"][0],
            invoice_total=invoice.amount_total,
            taxable_base=100000.0,
            advance=0.0,
            base=100000.0,
            rate=1.0,
            retained=100.0,
        )
        self.assertTrue(data["amount_in_words"])

        html = self._voucher_html(retention)
        self.assertIn("COMPROBANTE DE RETENCIÓN DEL IMPUESTO DE TIMBRE FISCAL (1x1000)", html)
        self.assertIn("Firma del sujeto retenido", html)
        self.assertIn("Base 1x1000", html)
        for islr_text in (
            "COMPROBANTE DE RETENCIÓN DE ISLR", "Decreto 1808", "Sustraendo",
            "Código de Retención", "Concepto",
        ):
            self.assertNotIn(islr_text, html)

    def test_16b_stamp_voucher_with_advance_and_legal_basis(self):
        """Invoice 4 of the payment order: the base 1x1000 is the taxable
        base minus the amortized advance, and the legal basis and the
        jurisdiction come from the contact."""
        legal_basis = "Ley de Timbre Fiscal del Estado Miranda"
        state = self.env["res.country.state"].search(
            [("country_id.code", "=", "VE")], limit=1
        )
        self.entity.write({"stamp_legal_basis": legal_basis, "stamp_state_id": state.id})
        base, _exempt, stamp_amount, _rs = PAYMENT_ORDER[3]
        invoice = self._invoice(base)
        retention = self._retention_form("stamp", [invoice])
        retention.action_post()

        data = self._voucher_data(retention)
        self._assert_row(
            data["rows"][0],
            invoice_total=invoice.amount_total,
            taxable_base=base,
            advance=47162479.93,
            base=47162479.93,
            retained=stamp_amount,
        )
        self.assertEqual(data["jurisdiction"], state.name)
        html = self._voucher_html(retention)
        self.assertIn(legal_basis, html)
        self.assertIn("Anticipo amortizado", html)

    def test_16c_social_resp_voucher(self):
        """Invoice 1 of the payment order: the social responsibility voucher
        shows the exempt amount, the taxable base and the percentage, with
        the roles of a public contract."""
        base, exempt, _stamp, social_resp_amount = PAYMENT_ORDER[0]
        invoice = self._invoice(base, exempt)
        retention = self._retention_form("social_resp", [invoice])
        retention.action_post()

        data = self._voucher_data(retention)
        self._assert_row(
            data["rows"][0],
            invoice_total=invoice.amount_total,
            exempt=exempt,
            taxable_base=base,
            rate=3.0,
            retained=social_resp_amount,
        )
        html = self._voucher_html(retention)
        self.assertIn("COMPROBANTE DE RETENCIÓN DEL APORTE AL COMPROMISO DE RESPONSABILIDAD SOCIAL", html)
        self.assertIn("Ley de Contrataciones Públicas", html)
        self.assertIn("Contratista (sujeto retenido)", html)
        self.assertIn("Monto exento", html)
        self.assertNotIn("Anticipo amortizado", html)
        self.assertNotIn("COMPROBANTE DE RETENCIÓN DE ISLR", html)

    def test_16d_voucher_of_an_invoice_with_municipal_retention(self):
        """The municipal retention of the same invoice does not change the
        stamp tax voucher, and several invoices give one row each and the
        totals."""
        invoices = self._payment_order_invoices()
        municipal = self.env["account.retention"].create({
            "type_retention": "municipal",
            "type": "out_invoice",
            "company_id": self.company.id,
            "partner_id": self.entity.id,
            "date": fields.Date.today(),
            "date_accounting": fields.Date.today(),
            "retention_line_ids": [Command.create({
                "move_id": invoices[0].id,
                "aliquot": 1.0,
                "invoice_amount": PAYMENT_ORDER[0][0],
                "retention_amount": 349487.75,
            })],
        })
        self.assertTrue(municipal.retention_line_ids)
        retention = self._retention_form("stamp", invoices)
        retention.action_post()

        data = self._voucher_data(retention)
        self.assertEqual(len(data["rows"]), len(PAYMENT_ORDER))
        for row, (base, _exempt, stamp_amount, _rs) in zip(data["rows"], PAYMENT_ORDER):
            self._assert_row(row, taxable_base=base, retained=stamp_amount)
        self.assertAlmostEqual(data["totals"]["retained"], PAYMENT_ORDER_STAMP_TOTAL, places=2)
        self.assertAlmostEqual(
            data["totals"]["invoice_total"], sum(inv.amount_total for inv in invoices), places=2
        )
        self.assertIn("Totales", self._voucher_html(retention))

    def test_16e_amount_in_words_uses_the_currency_labels(self):
        """The retained amount in words carries the labels of the currency,
        not the "bolívares fuertes" that Odoo writes for the VEF code."""
        self.env["res.lang"]._activate_lang("es_VE")
        self.env.ref("base.VEF").with_context(lang="es_VE").write({
            "currency_unit_label": "Bolívar",
            "currency_subunit_label": "Céntimos",
        })
        report = self.env["report.l10n_ve_payment_extension.retention_voucher_template"]
        self.assertEqual(
            report._get_amount_in_words(236.91),
            "Doscientos Treinta Y Seis Bolívar y Noventa Y Uno Céntimos",
        )

    # ------------------------------------------------------------------
    # Analysis report
    # ------------------------------------------------------------------

    def test_17_analysis_report_filters_the_new_types(self):
        invoice = self._invoice(100000.0)
        self._retention_form("stamp", [invoice], number="RPT-1").action_post()
        self._retention_form("social_resp", [invoice], number="RPT-2").action_post()
        Report = self.env["retention.line.report"]
        stamp_rows = Report.search([("type_retention", "=", "stamp"), ("voucher", "=", "RPT-1")])
        social_resp_rows = Report.search(
            [("type_retention", "=", "social_resp"), ("voucher", "=", "RPT-2")]
        )
        self.assertEqual(len(stamp_rows), 1)
        self.assertEqual(stamp_rows.aliquot, "1.00‰")
        self.assertFalse(stamp_rows.retention_percentage)
        self.assertAlmostEqual(stamp_rows.retention_amount, 50.0, places=2)
        self.assertEqual(len(social_resp_rows), 1)
        self.assertAlmostEqual(social_resp_rows.retention_amount, 3000.0, places=2)

    # ------------------------------------------------------------------
    # Only configured public entities, only invoices
    # ------------------------------------------------------------------

    def test_18_only_entities_that_withhold_the_type_and_only_invoices(self):
        stamp_only = self.entity.copy({
            "name": "Ente sin Responsabilidad Social",
            "vat": "G200003031",
            "withholds_social_resp": False,
        })
        invoice = self._invoice(100000.0, partner=stamp_only)
        line_vals = invoice._get_public_entity_retention_line_vals("social_resp")
        retention = self.env["account.retention"].create({
            "type_retention": "social_resp",
            "type": "out_invoice",
            "partner_id": stamp_only.id,
            "number": "NO-RS",
            "retention_line_ids": [Command.create(line_vals)],
        })
        with self.assertRaises(UserError):
            retention.action_post()

        stamp_only.is_public_entity = False
        stamp = self.env["account.retention"].create({
            "type_retention": "stamp",
            "type": "out_invoice",
            "partner_id": stamp_only.id,
            "number": "NO-TF",
            "retention_line_ids": [
                Command.create(invoice._get_public_entity_retention_line_vals("stamp"))
            ],
        })
        with self.assertRaises(UserError):
            stamp.action_post()

        # A credit note is not offered, and is refused if forced.
        invoice = self._invoice(100000.0)
        refund = self._invoice(100000.0, move_type="out_refund")
        with_refund = self.env["account.retention"].create({
            "type_retention": "stamp",
            "type": "out_invoice",
            "partner_id": self.entity.id,
            "number": "NC-TF",
            "retention_line_ids": [
                Command.create(
                    dict(invoice._get_public_entity_retention_line_vals("stamp"), move_id=refund.id)
                )
            ],
        })
        self.assertIn(invoice, with_refund.allowed_lines_move_ids)
        self.assertNotIn(refund, with_refund.allowed_lines_move_ids)
        with self.assertRaises(UserError):
            with_refund.action_post()

    def test_19_contact_not_public_entity_skips_the_rate_checks(self):
        self.entity.is_public_entity = False
        # Hidden values are not used, so they do not block saving.
        self.entity.write({"stamp_rate": 5.0, "social_resp_rate": 9.0})
        with self.assertRaises(ValidationError):
            self.entity.is_public_entity = True

    # ------------------------------------------------------------------
    # Full payment of one invoice of the payment order
    # ------------------------------------------------------------------

    def test_20_invoice_paid_with_iva_stamp_social_resp_advance_and_net(self):
        """Invoice 1 of the payment order, as the entity paid it: IVA
        withheld at 100%, stamp tax, social responsibility, the contract
        advance amortized and the net received. Nothing is left owing."""
        self.entity.withholding_type_id = self.env.ref(
            "l10n_ve_payment_extension.account_withholding_type_100"
        )
        invoice = self._invoice(34948774.76, 0.01, post=False)
        invoice.generate_iva_retention = True
        invoice.with_context(move_action_post_alert=True).action_post()
        self.assertAlmostEqual(invoice.amount_total, 40540578.73, places=2)

        # IVA: the draft created on posting, completed with the entity's data.
        iva = invoice.retention_iva_line_ids.retention_id.filtered(
            lambda r: r.state != "cancel"
        )
        for line in iva.retention_line_ids:
            line.retention_amount = line.iva_amount
            line.foreign_retention_amount = line.foreign_iva_amount
        iva.number = "20260100000001"
        iva.action_post()
        self.assertAlmostEqual(iva.total_retention_amount, 5591803.96, places=2)

        stamp = self._retention_form("stamp", [invoice])
        social_resp = self._retention_form("social_resp", [invoice])
        (stamp | social_resp).action_post()

        # Advance received when the contract was signed, amortized here.
        advance = self.env["account.payment"].create({
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": self.entity.id,
            "amount": 17474387.38,
            "journal_id": self.bank_journal_sub.id,
        })
        advance.action_post()
        advance_line = advance.move_id.line_ids.filtered(
            lambda l: l.account_id == invoice.line_ids.filtered(
                lambda il: il.display_type == "payment_term"
            ).account_id
        )
        invoice.js_assign_outstanding_line(advance_line.id)

        # What is left is exactly the net the entity paid.
        self.assertAlmostEqual(invoice.amount_residual, 16408449.76, places=2)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({
            "journal_id": self.bank_journal_sub.id,
            "amount": 16408449.76,
        })._create_payments()
        self.assertAlmostEqual(invoice.amount_residual, 0.0, places=2)
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    # ------------------------------------------------------------------
    # Retention journals
    # ------------------------------------------------------------------

    def test_21_expense_account_only_in_public_entity_retention_journals(self):
        journal_domain = self.Journal._fields["default_account_id"].domain
        if callable(journal_domain):
            journal_domain = journal_domain(self.Journal)

        def allowed_types(**values):
            domain = safe_eval(journal_domain, {"company_id": self.company.id, **values})
            return next(leaf[2] for leaf in domain if leaf[0] == "account_type")

        self.assertIn("expense", allowed_types(type="bank", is_public_entity_retention=True))
        self.assertNotIn("expense", allowed_types(type="bank", is_public_entity_retention=False))
        self.assertIn("asset_current", allowed_types(type="bank", is_public_entity_retention=False))

        for field_name in (
            "stamp_customer_retention_journal_id",
            "social_resp_customer_retention_journal_id",
        ):
            journals = self.Journal.search(
                safe_eval(self.company._fields[field_name].domain)
            )
            self.assertIn(self.stamp_journal, journals)
            self.assertIn(self.social_resp_journal, journals)
            self.assertNotIn(self.bank_journal_sub, journals)

        inbound = self.stamp_journal.inbound_payment_method_line_ids
        self.assertTrue(inbound)
        self.assertEqual(inbound.payment_account_id, self.account_stamp)

    def test_22_miscellaneous_journal_is_rejected_with_a_clear_message(self):
        misc_journal = self.Journal.create({
            "name": "Retención 1x1000 (varios)",
            "code": "R1X10",
            "type": "general",
            "company_id": self.company.id,
            "default_account_id": self.account_stamp.id,
        })
        self.company.stamp_customer_retention_journal_id = misc_journal
        invoice = self._invoice(100000.0)
        stamp = self._retention_form("stamp", [invoice])
        with self.assertRaisesRegex(UserError, "Bank"):
            stamp.action_post()
        self.assertEqual(stamp.state, "draft")


    # ------------------------------------------------------------------
    # Company in USD, bolivar as alternate currency
    # ------------------------------------------------------------------

    def _use_usd_company(self, rate=400.0):
        """The company keeps its books in USD and the bolivar is the
        alternate currency, at `rate` bolivars per dollar. The retention
        journals take no fixed currency."""
        today = fields.Date.today()
        Rate = self.env["res.currency.rate"]
        Rate.search([("currency_id", "in", (self.currency_usd | self.currency_vef).ids)]).unlink()
        self.company.write({
            "currency_id": self.currency_usd.id,
            "foreign_currency_id": self.currency_vef.id,
        })
        Rate.create([
            {
                "currency_id": self.currency_usd.id,
                "company_id": self.company.id,
                "name": today,
                "rate": 1.0,
            },
            {
                "currency_id": self.currency_vef.id,
                "company_id": self.company.id,
                "name": today,
                "rate": rate,
                "company_rate": rate,
                "inverse_company_rate": 1 / rate,
            },
        ])
        (self.stamp_journal | self.social_resp_journal).currency_id = False

    def test_23_usd_company_matches_the_bolivar_voucher(self):
        """Invoice 1 of the payment order in a company in USD: the vouchers
        match the bolivar amounts of the entity and the invoice closes with
        the net it pays."""
        self._use_usd_company()
        invoice = self._invoice(34948774.76, 0.01)
        stamp = self._retention_form("stamp", [invoice])
        social_resp = self._retention_form("social_resp", [invoice], number="OP-0002")

        stamp_line = stamp.retention_line_ids
        self.assertAlmostEqual(stamp_line.foreign_invoice_amount, 17474387.38, places=2)
        self.assertAlmostEqual(stamp_line.foreign_retention_amount, 17474.39, places=2)
        self.assertAlmostEqual(stamp_line.retention_amount, 43.69, places=2)
        self.assertAlmostEqual(
            social_resp.retention_line_ids.foreign_retention_amount, 1048463.24, places=2
        )

        (stamp | social_resp).action_post()
        for retention, amount in ((stamp, 17474.39), (social_resp, 1048463.24)):
            payment = retention.payment_ids
            self.assertEqual(payment.currency_id, self.currency_vef)
            self.assertAlmostEqual(payment.amount, amount, places=2)
            self.assertAlmostEqual(payment.retention_foreign_amount, amount, places=2)

        # The invoice owes exactly the net the entity pays, in bolivars.
        net = invoice.amount_total - 17474.39 - 1048463.24
        self.assertAlmostEqual(invoice.amount_residual, net, places=2)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create({
            "journal_id": self.bank_journal_sub.id,
            "amount": round(net, 2),
        })._create_payments()
        self.assertAlmostEqual(invoice.amount_residual, 0.0, places=2)
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        open_lines = self.env["account.move.line"].search([
            ("partner_id", "=", self.entity.id),
            ("account_id", "=", self.acc_receivable.id),
            ("parent_state", "=", "posted"),
            ("amount_residual_currency", "!=", 0.0),
        ])
        self.assertFalse(open_lines, "Nothing is left open in the entity's receivable")

        # Cancelling the voucher gives the bolivars back to the invoice.
        stamp.action_cancel()
        self.assertAlmostEqual(invoice.amount_residual, 17474.39, places=2)

    def test_23b_usd_company_voucher_in_bolivars(self):
        """In a company in USD the printed vouchers are in bolivars, the
        amounts of the entity."""
        self._use_usd_company()
        invoice = self._invoice(34948774.76, 0.01)
        stamp = self._retention_form("stamp", [invoice])
        social_resp = self._retention_form("social_resp", [invoice], number="OP-0002")
        (stamp | social_resp).action_post()

        self._assert_row(
            self._voucher_data(stamp)["rows"][0],
            taxable_base=34948774.76,
            advance=17474387.38,
            base=17474387.38,
            retained=17474.39,
        )
        self._assert_row(
            self._voucher_data(social_resp)["rows"][0],
            exempt=0.01,
            taxable_base=34948774.76,
            retained=1048463.24,
        )

    def test_24_usd_company_editing_the_bolivar_base(self):
        """In a company in USD the editable base is the bolivar one: changing
        it recalculates the bolivar amount and its counter-value."""
        self._use_usd_company()
        invoice = self._invoice(100000.0)
        action = self.env.ref(
            "l10n_ve_payment_extension.action_retention_social_resp_client"
        ).read()[0]
        with Form(
            self.env["account.retention"].with_context(safe_eval(action["context"])),
            view=FORM_VIEW,
        ) as form:
            form.partner_id = self.entity
            form.number = "OP-0001"
            with form.retention_line_ids.new() as line:
                line.move_id = invoice
                self.assertAlmostEqual(line.foreign_retention_amount, 3000.0, places=2)
                line.foreign_invoice_amount = 50000.0
                self.assertAlmostEqual(line.foreign_retention_amount, 1500.0, places=2)
        line = form.save().retention_line_ids
        self.assertAlmostEqual(line.foreign_retention_amount, 1500.0, places=2)
        self.assertAlmostEqual(line.retention_amount, 3.75, places=2)
        self.assertAlmostEqual(line.invoice_amount, 125.0, places=2)

    def test_25_advance_base_posted_and_reconciled(self):
        """Stamp tax on the amortized advance: the voucher is posted and its
        payment settles that part of the invoice."""
        invoice = self._invoice(100000.0, post=False)
        invoice.stamp_base = "advance"
        invoice.with_context(move_action_post_alert=True).action_post()
        residual = invoice.amount_residual

        stamp = self._retention_form("stamp", [invoice])
        line = stamp.retention_line_ids
        self.assertAlmostEqual(line.advance_amount, 50000.0, places=2)
        self.assertAlmostEqual(line.invoice_amount, 50000.0, places=2)
        self.assertAlmostEqual(line.retention_amount, 50.0, places=2)

        stamp.action_post()
        self.assertEqual(stamp.state, "emitted")
        receivable = stamp.payment_ids.move_id.line_ids.filtered(
            lambda l: l.account_id == self.acc_receivable
        )
        self.assertTrue(receivable.reconciled)
        self.assertAlmostEqual(invoice.amount_residual, residual - 50.0, places=2)

    def test_26_usd_invoice_in_a_bolivar_company(self):
        """Invoice in USD in a company in bolivars: the voucher is calculated
        on the bolivar base and its payment settles its counter-value."""
        journal = self.Journal.create({
            "name": "Diario Venta Multimoneda",
            "type": "sale",
            "code": "SVMU",
            "company_id": self.company.id,
        })
        invoice = self._invoice(1000.0, currency=self.currency_usd, journal=journal)
        base_bs = invoice._get_public_entity_taxable_base()[0]
        self.assertAlmostEqual(base_bs, 1000.0 * self.rate, places=2)
        residual_bs = abs(invoice.amount_residual_signed)

        social_resp = self._retention_form("social_resp", [invoice])
        line = social_resp.retention_line_ids
        expected_bs = round(base_bs * 3.0 / 100, 2)
        self.assertAlmostEqual(line.retention_amount, expected_bs, places=2)
        self.assertAlmostEqual(line.foreign_retention_amount, 30.0, places=2)

        social_resp.action_post()
        payment = social_resp.payment_ids
        self.assertEqual(payment.currency_id, self.currency_vef)
        self.assertAlmostEqual(payment.amount, expected_bs, places=2)
        self.assertAlmostEqual(
            abs(invoice.amount_residual_signed), residual_bs - expected_bs, places=2
        )
        self.assertAlmostEqual(invoice.amount_residual, 1160.0 - 30.0, places=2)
