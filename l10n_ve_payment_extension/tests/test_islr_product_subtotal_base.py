import random

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from .test_withholding_common_VEF import RetentionTestCommon

SERVICE = 500000.0
GOODS = 100000.0
WHOLE = SERVICE + GOODS
# (percentage of the base subject to withholding, withholding percentage)
CONFIGS = ((90.0, 3.0), (100.0, 5.5))


@tagged("post_install", "-at_install", "islr_product_subtotal_base")
class TestIslrProductSubtotalBase(RetentionTestCommon):
    """Ticket #16445: islr_prioritize_product_subtotal_base decides the base
    proposed for an invoice mixing goods with a single ISLR service, on
    customer and supplier invoices alike. Every document and retention is built
    with `Form`, the way the user does it.

    The `foreign_*` amounts of retention lines are not used and are not
    checked on purpose."""

    def setUp(self):
        super().setUp()
        self.today = fields.Date.today()
        self.company.partner_id.write({
            "type_person_id": self.env.ref(
                "l10n_ve_payment_extension.type_person_l10n_ve_payment_extension"
            ).id,
            "withholding_type_id": self.env.ref(
                "l10n_ve_payment_extension.account_withholding_type_75"
            ).id,
            "taxpayer_type": "formal",
        })
        # A second ISLR concept of its own: the ones of the common fixture are
        # not always registered on a fresh database.
        concept = self.env["payment.concept"].create({"name": "Concept 16445", "status": True})
        self.product_other_service = self.env["product.product"].create({
            "name": "Other ISLR service",
            "type": "service",
            "payment_concept": concept.id,
            "property_account_income_id": self.acc_income.id,
            "taxes_id": [Command.set(self.tax_iva_exent.ids)],
            "supplier_taxes_id": [Command.set(self.tax_iva_exent_purchase.ids)],
        })

    # ------------------------------------------------------------------ helpers
    def _set_option(self, enabled):
        with Form(self.env["res.config.settings"].with_company(self.company)) as settings:
            settings.islr_prioritize_product_subtotal_base = enabled
        settings.save().execute()
        self.assertEqual(self.company.islr_prioritize_product_subtotal_base, enabled)

    def _invoice(self, move_type, lines=None, currency=None, journal=None):
        is_supplier = move_type.startswith("in_")
        journal = journal or (self.purchase_journal if is_supplier else self.sale_journal)
        lines = lines or [(self.product_islr_one, SERVICE), (self.product_iva, GOODS)]
        with Form(self.env["account.move"].with_context(
            default_move_type=move_type, default_journal_id=journal.id,
        )) as form:
            form.partner_id = self.partner_pnr_75
            form.invoice_date = self.today
            form.currency_id = currency or self.currency_vef
            if is_supplier:
                form.correlative = str(random.randint(10**13, 10**14 - 1))
        move = form.save()
        with Form(move) as form:
            for product, price in lines:
                with form.invoice_line_ids.new() as line:
                    line.product_id = product
                    line.quantity = 1
                    line.price_unit = price
        return form.save()

    def _alert_wizard(self, move):
        """The 'Confirm' button of a customer document opens an alert wizard."""
        action = move.action_post()
        self.assertEqual(action["res_model"], "move.action.post.alert.wizard")
        return Form(
            self.env[action["res_model"]].with_context(action["context"])
        ).save()

    def _post(self, move):
        if move.move_type.startswith("out_"):
            self._alert_wizard(move).action_confirm()
        else:
            move.action_post()
        self.assertEqual(move.state, "posted")
        return move

    def _retention_view(self):
        return "l10n_ve_payment_extension.view_retention_islr_form_l10n_ve_payment_extension"

    def _on_post(self, move_type, **kwargs):
        """'Generate ISLR retention' checkbox, then confirm the invoice."""
        move = self._invoice(move_type, **kwargs)
        with Form(move) as form:
            form.generate_islr_retention = True
        move = self._post(form.save())
        return move.retention_islr_line_ids.retention_id

    def _from_button(self, move_type, **kwargs):
        """'ISLR retention' button of the posted invoice."""
        move = self._post(self._invoice(move_type, **kwargs))
        action = move.action_create_islr_from_invoice()
        with Form(
            self.env["account.retention"].with_context(action["context"]),
            view=self._retention_view(),
        ) as form:
            if move_type.startswith("out_"):
                form.number = "%014d" % random.randint(1, 10**14 - 1)
        return form.save()

    def _from_menu(self, move_type, **kwargs):
        """Retention menu: pick the partner, add the invoice and the concept."""
        move = self._post(self._invoice(move_type, **kwargs))
        with Form(
            self.env["account.retention"].with_context(
                default_type=move_type, default_type_retention="islr"
            ),
            view=self._retention_view(),
        ) as form:
            form.partner_id = self.partner_pnr_75
            form.date_accounting = self.today
            if move_type.startswith("out_"):
                form.number = "%014d" % random.randint(1, 10**14 - 1)
            with form.retention_line_ids.new() as line:
                line.move_id = move
                line.payment_concept_id = self.concept_one
        return form.save()

    def _assert_line(self, line, base):
        tax_base = self.islr_concept_line.percentage_tax_base / 100.0
        fee = self.islr_tariff.percentage / 100.0
        self.assertAlmostEqual(line.invoice_amount, base, places=2)
        self.assertAlmostEqual(line.retention_amount, base * tax_base * fee, places=2)

    def _check_flow(self, flow):
        for tax_base, fee in CONFIGS:
            self.islr_concept_line.percentage_tax_base = tax_base
            self.islr_tariff.percentage = fee
            for move_type in ("out_invoice", "in_invoice"):
                for enabled, base in ((False, WHOLE), (True, SERVICE)):
                    with self.subTest(
                        move_type=move_type, enabled=enabled, tax_base=tax_base, fee=fee
                    ):
                        self._set_option(enabled)
                        retention = flow(move_type)
                        self.assertEqual(len(retention.retention_line_ids), 1)
                        self._assert_line(retention.retention_line_ids, base)

    # ------------------------------------------------------------------ tests
    def test_retention_generated_on_post(self):
        self._check_flow(self._on_post)

    def test_retention_from_invoice_button(self):
        self._check_flow(self._from_button)

    def test_retention_from_menu(self):
        self._check_flow(self._from_menu)

    def test_cancelling_the_confirmation_wizard_creates_no_retention(self):
        for move_type in ("out_invoice", "out_refund"):
            for checkbox in ("generate_islr_retention", "generate_iva_retention"):
                with self.subTest(move_type=move_type, checkbox=checkbox):
                    move = self._invoice(move_type)
                    with Form(move) as form:
                        setattr(form, checkbox, True)
                    move = form.save()
                    lines = self.env["account.retention.line"]
                    domain = [("move_id", "=", move.id)]

                    wizard = self._alert_wizard(move)
                    self.assertEqual(move.state, "draft")
                    self.assertFalse(lines.search(domain), "Created before confirming")

                    wizard.action_cancel()
                    self.assertEqual(move.state, "draft")
                    self.assertFalse(lines.search(domain))

                    self._alert_wizard(move).action_confirm()
                    self.assertEqual(move.state, "posted")
                    self.assertEqual(len(lines.search(domain).retention_id), 1)

    def test_base_can_be_edited_to_the_other_criterion(self):
        """The option only proposes: both criteria are accepted by hand."""
        for move_type in ("out_invoice", "in_invoice"):
            for enabled, other in ((False, SERVICE), (True, WHOLE)):
                with self.subTest(move_type=move_type, enabled=enabled):
                    self._set_option(enabled)
                    retention = self._from_menu(move_type)
                    with Form(retention, view=self._retention_view()) as form:
                        with form.retention_line_ids.edit(0) as line:
                            line.invoice_amount = other
                    retention = form.save()
                    self._assert_line(retention.retention_line_ids, other)
                    retention.action_post()
                    self.assertEqual(retention.state, "emitted")

    def test_base_above_the_whole_invoice_is_rejected(self):
        self._set_option(True)
        for move_type in ("out_invoice", "in_invoice"):
            with self.subTest(move_type=move_type):
                retention = self._from_menu(move_type)
                with Form(retention, view=self._retention_view()) as form:
                    with form.retention_line_ids.edit(0) as line:
                        line.invoice_amount = WHOLE + 1.0
                with self.assertRaises(ValidationError):
                    form.save().action_post()

    def test_several_services_ignore_the_option(self):
        lines = [
            (self.product_islr_one, SERVICE),
            (self.product_other_service, 200000.0),
            (self.product_iva, GOODS),
        ]
        for move_type in ("out_invoice", "in_invoice"):
            for enabled in (False, True):
                with self.subTest(move_type=move_type, enabled=enabled):
                    self._set_option(enabled)
                    move = self._post(self._invoice(move_type, lines=lines))
                    amounts = sorted(c[1] for c in move._get_payment_concepts_from_invoice())
                    self.assertEqual(amounts, [200000.0, SERVICE])

    def test_supplier_credit_note(self):
        for enabled, base in ((False, WHOLE), (True, SERVICE)):
            with self.subTest(enabled=enabled):
                self._set_option(enabled)
                retention = self._from_menu("in_refund")
                self._assert_line(retention.retention_line_ids, base)

    def test_customer_credit_note(self):
        for enabled, base in ((False, WHOLE), (True, SERVICE)):
            with self.subTest(enabled=enabled):
                self._set_option(enabled)
                retention = self._from_menu("out_refund")
                self._assert_line(retention.retention_line_ids, base)

    def test_foreign_currency_customer_invoice(self):
        journal = self.Journal.create({
            "name": "USD sales 16445", "type": "sale", "code": "S164",
            "company_id": self.company.id,
        })
        lines = [(self.product_islr_one, 1000.0), (self.product_iva, 200.0)]
        for enabled, base in ((False, 1200.0), (True, 1000.0)):
            with self.subTest(enabled=enabled):
                self._set_option(enabled)
                retention = self._from_menu(
                    "out_invoice", lines=lines, currency=self.currency_usd, journal=journal
                )
                self._assert_line(retention.retention_line_ids, base * self.rate)

    def test_option_of_another_company_is_not_applied(self):
        other = self.env["res.company"].create({"name": "Independent company 16445"})
        other.islr_prioritize_product_subtotal_base = True
        self._set_option(False)
        for move_type in ("out_invoice", "in_invoice"):
            with self.subTest(move_type=move_type):
                # The active company has the option on; the document's one does not.
                move = self._post(self._invoice(move_type))
                move = move.with_company(other)
                self.assertAlmostEqual(
                    move._get_payment_concepts_from_invoice()[0][1], WHOLE, places=2
                )
