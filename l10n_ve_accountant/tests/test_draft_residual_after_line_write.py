from datetime import timedelta

from odoo import Command, fields
from odoo.tests import Form, TransactionCase, tagged

from .common_rates import set_rate

USD_RATE = 926.3592


@tagged("post_install", "-at_install", "l10n_ve_accountant_draft_residual")
class TestDraftResidualAfterLineWrite(TransactionCase):
    """
    Agregar una línea a un borrador en moneda foránea (compañía en VEF) no debe
    dejarlo pagado.

    En la rama de borrador, `_compute_amount` del núcleo toma
    `amount_residual` de `tax_totals`. Si `tax_totals` se calculaba leyendo
    `amount_total_signed` (campo pendiente de recalcular), el recálculo de
    `_compute_amount` ocurría DENTRO del cálculo de `tax_totals`: ahí
    `tax_totals` está protegido y se lee vacío, el total sale 0 y el borrador
    quedaba con `amount_residual = 0` y `payment_state = paid`.

    La falla no depende de ningún módulo de terceros: estas pruebas corren solo
    con `l10n_ve_accountant`. La petición llega sin caché (`_as_new_request`);
    con la caché caliente de la transacción de la prueba la falla no aparece.

    Por qué solo falla un `write` directo (botones que agregan líneas) y no la
    factura creada en el formulario, ni la que sale de una OV/OC, ni la línea
    agregada en el formulario: en un `write` suelto nadie lee los montos antes
    del flush, así que cuando `tax_totals` empieza a calcularse
    `amount_total_signed` sigue pendiente y leerlo reentra a `_compute_amount`
    con `tax_totals` protegido. En `create` (formulario, `_create_invoices` de
    ventas y compras) y en el guardado del formulario los montos ya se
    calcularon antes de que `tax_totals` arranque, y la lectura es limpia.
    """

    def setUp(self):
        super().setUp()
        usd = self.env.ref("base.USD")
        vef = self.env.ref("base.VEF")
        self.usd = usd
        # Compañía nueva: l10n_ve_rate no deja cambiar la moneda de una
        # compañía que ya tiene asientos.
        self.company = self.env["res.company"].create({
            "name": "Draft Residual Test Co",
            "currency_id": vef.id,
            "foreign_currency_id": usd.id,
            "account_fiscal_country_id": self.env.ref("base.ve").id,
            "country_id": self.env.ref("base.ve").id,
        })
        self.env.user.write({
            "company_ids": [(4, self.company.id)],
            "company_id": self.company.id,
        })
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=self.company.ids))
        today = fields.Date.today()
        for delta in range(0, 6):
            set_rate(self.env, usd, today - timedelta(days=delta), self.company, USD_RATE)
        Account = self.env["account.account"]
        receivable = Account.create({
            "name": "Receivable", "code": "120000", "account_type": "asset_receivable",
            "company_ids": [(6, 0, self.company.ids)], "reconcile": True,
        })
        payable = Account.create({
            "name": "Payable", "code": "210000", "account_type": "liability_payable",
            "company_ids": [(6, 0, self.company.ids)], "reconcile": True,
        })
        income = Account.create({
            "name": "Income", "code": "400000", "account_type": "income",
            "company_ids": [(6, 0, self.company.ids)],
        })
        self.journal = self.env["account.journal"].create({
            "name": "Sales Draft Residual", "code": "SDR", "type": "sale",
            "company_id": self.company.id,
        })
        group = self.env["account.tax.group"].create({
            "name": "IVA Draft Residual", "company_id": self.company.id,
        })
        self.tax = self.env["account.tax"].create({
            "name": "IVA 16% Draft Residual", "amount": 16, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": self.company.id,
            "tax_group_id": group.id,
            "country_id": self.env.ref("base.ve").id,
        })
        purchase_tax = self.env["account.tax"].create({
            "name": "IVA 16% compras Draft Residual", "amount": 16,
            "amount_type": "percent", "type_tax_use": "purchase",
            "company_id": self.company.id, "tax_group_id": group.id,
            "country_id": self.env.ref("base.ve").id,
        })
        self.product = self.env["product.product"].create({
            "name": "Producto Draft Residual", "list_price": 100.0,
            "property_account_income_id": income.id,
            "taxes_id": [Command.set(self.tax.ids)],
            "supplier_taxes_id": [Command.set(purchase_tax.ids)],
        })
        self.partner = self.env["res.partner"].with_company(self.company).create({
            "name": "Cliente Draft Residual",
            "property_account_receivable_id": receivable.id,
            "property_account_payable_id": payable.id,
        })
        self.today = today

    def _draft_invoice_with_form(self):
        with Form(
            self.env["account.move"].with_context(default_move_type="out_invoice")
        ) as form:
            form.partner_id = self.partner
            form.journal_id = self.journal
            form.currency_id = self.usd
            form.invoice_date = self.today
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product
                line.price_unit = 100.0
        return form.record

    def _as_new_request(self, move):
        """Una petición web nueva empieza sin la caché de la transacción."""
        self.env.flush_all()
        self.env.invalidate_all()
        return self.env["account.move"].browse(move.id)

    def _assert_still_unpaid(self, move, expected_total):
        self.env.flush_all()
        move.invalidate_recordset()
        self.assertEqual(move.state, "draft")
        self.assertAlmostEqual(move.amount_total, expected_total, places=2)
        self.assertEqual(
            move.payment_state, "not_paid",
            "Un borrador no puede quedar pagado al agregarle una línea.",
        )
        self.assertAlmostEqual(
            move.amount_residual, move.amount_total, places=2,
            msg="El residual de un borrador es su total.",
        )

    def test_line_added_from_form_keeps_draft_unpaid(self):
        move = self._draft_invoice_with_form()
        self.assertEqual(move.payment_state, "not_paid")
        move = self._as_new_request(move)

        with Form(move) as form:
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product
                line.price_unit = 50.0

        self._assert_still_unpaid(move, expected_total=174.0)

    def test_line_written_by_a_button_keeps_draft_unpaid(self):
        """Los botones que agregan líneas (p. ej. una comisión) lo hacen con
        `write` sobre el borrador, en una petición nueva."""
        move = self._draft_invoice_with_form()
        move = self._as_new_request(move)

        move.write({
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 50.0,
            })],
        })

        self._assert_still_unpaid(move, expected_total=174.0)

    def test_invoice_created_from_form_is_not_affected(self):
        """Crear la factura en el formulario (todas las líneas en un solo
        `create`) no dispara la falla, ni siquiera en una petición nueva."""
        move = self._draft_invoice_with_form()
        move = self._as_new_request(move)
        self._assert_still_unpaid(move, expected_total=116.0)

    def test_invoice_created_with_lines_like_an_order_is_not_affected(self):
        """Las facturas que salen de una OV o una OC se crean con `create` y
        todas sus líneas juntas (`_create_invoices`): tampoco dispara la falla."""
        move = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "journal_id": self.journal.id,
            "currency_id": self.usd.id,
            "invoice_date": self.today,
            "invoice_line_ids": [
                Command.create({"product_id": self.product.id, "quantity": 1, "price_unit": 100.0}),
                Command.create({"product_id": self.product.id, "quantity": 1, "price_unit": 50.0}),
            ],
        })
        move = self._as_new_request(move)
        self._assert_still_unpaid(move, expected_total=174.0)


@tagged("post_install", "-at_install", "l10n_ve_accountant_draft_residual")
class TestDraftResidualWithCreditLimit(TestDraftResidualAfterLineWrite):
    """
    Con el límite de crédito de la compañía activo, el formulario de un
    borrador de cliente calcula el aviso de crédito leyendo `tax_totals` en
    cada refresco (`_compute_partner_credit_warning`). Si nuestro cálculo de
    `tax_totals` lee montos almacenados pendientes de recalcular, el recálculo
    de `_compute_amount` ocurre dentro de `tax_totals`: el borrador se ve con
    saldo 0 y «Pagado» al agregar una línea, y el guardado escribe ese estado
    (H-05, tarea 89429).
    """

    allow_inherited_tests_method = True

    def setUp(self):
        super().setUp()
        self.company.account_use_credit_limit = True

    def test_line_added_from_form_shows_draft_unpaid(self):
        move = self._draft_invoice_with_form()
        move = self._as_new_request(move)

        with Form(move) as form:
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product
                line.price_unit = 50.0
            self.assertEqual(form.payment_state, "not_paid")
            self.assertAlmostEqual(form.amount_residual, 174.0, places=2)

        self._assert_still_unpaid(move, expected_total=174.0)
