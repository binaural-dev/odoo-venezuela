"""Shared test scaffolding for Slice C1 (accumulators) and Slice C2 (move
creation) of the l10n_ve_pos Odoo 17 → Odoo 19 migration.

Both slices share the same VES-as-foreign environment, payment methods, and
chart of accounts setup. The class extracted here is intentionally lean: it
builds ONE VEF foreign-currency company, ONE POS config with TWO cash methods
(slotted C1) and TWO bank methods (slotted C2), so each slice only needs to
add its own scenarios on top.

Spec: ``openspec/changes/l10n-ve-pos-migration-plan/specs/pos-odoo19-session-accounting/spec.md``
Doc:   ``.../specs/pos-odoo19-session-accounting/key-map.md``
"""

from odoo import Command, fields
from odoo.tests import TransactionCase


class TestPosSessionAccountingBase(TransactionCase):
    """Lean Odoo 19 environment shared by Slice C1 + C2 test classes.

    Public attributes (set up once in ``setUpClass``):

    - ``company``               — VEF foreign-currency company (currency=USD)
    - ``foreign_currency``      — VEF (used as the "foreign" currency)
    - ``account_receivable``    — generic asset_receivable (C1/C2 cash)
    - ``account_income``        — generic income account
    - ``account_cash``          — generic asset_cash (cash journal default)
    - ``account_bank``          — generic asset_cash (bank journal default)
    - ``account_pos_receivable``— POS-default receivable (bank journal uses this)
    - ``exchange_journal``      — company exchange difference journal
    - ``account_exchange_gain`` / ``account_exchange_loss`` — company exchange
      difference accounts
    - ``cash_journal``          — combined cash journal (VEF)
    - ``split_cash_journal``    — split cash journal (VEF)
    - ``bank_journal``          — bank journal (VEF, with inbound payment method line)
    - ``invoice_journal``       — sale/invoice journal (VEF)
    - ``sale_journal``          — sale journal (VEF)
    - ``combined_cash_method``  — pos.payment.method cash, no split (combine bucket)
    - ``split_cash_method``     — pos.payment.method cash, split_transactions=True (split bucket)
    - ``combined_bank_method``  — pos.payment.method bank, no split (combine bucket)
    - ``split_bank_method``     — pos.payment.method bank, split_transactions=True (split bucket)
    - ``tax`` / ``tax_group``   — single sale tax for order lines
    - ``product_category``      — category for the test product
    - ``product``               — single test product
    - ``config``                — POS config (foreign-currency, all four methods)

    The company carries the exchange difference journal and accounts that its
    chart of accounts would set: ``l10n_ve_accountant`` keeps "Use Alternate
    Currency Exchange Difference" on by default and refuses to reconcile an
    alternate currency difference without them.
    """

    # Company and foreign currency of the fixture, by name: by default the
    # company in USD with VEF as foreign currency. A subclass can swap them
    # (the real setup, a company in Bs with USD as foreign currency).
    company_currency_name = "USD"
    foreign_currency_name = "VEF"
    # Whether the journals and the POS config work in the alternate currency
    # (default) or in the company currency (a company in Bs, as in production).
    sales_in_foreign = True

    @classmethod
    def _journal_currency_id(cls):
        """Currency of the journals and the POS config: the alternate one, or
        none (the company currency) when ``sales_in_foreign`` is off."""
        return cls.foreign_currency.id if cls.sales_in_foreign else False

    @classmethod
    def _get_fixture_currency(cls, name):
        currency = (
            cls.env["res.currency"]
            .with_context(active_test=False)
            .search([("name", "=", name)], limit=1)
        )
        if currency and not currency.active:
            currency.active = True
        return currency

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company_currency = cls._get_fixture_currency(cls.company_currency_name)
        cls.company = cls.env["res.company"].create(
            {
                "name": "Test VE Slice C Co",
                "currency_id": company_currency.id,
                "country_id": cls.env.ref("base.ve").id,
            }
        )

        cls.foreign_currency = cls._get_fixture_currency(cls.foreign_currency_name)
        cls.company.write({"foreign_currency_id": cls.foreign_currency.id})
        # The register works in the alternate currency (``sales_in_foreign``) or
        # in the company currency, and takes payments in the other one: that is
        # a foreign currency for the order, whatever the names.
        cls.payment_currency = (
            company_currency if cls.sales_in_foreign else cls.foreign_currency
        )

        Account = cls.env["account.account"]
        cls.account_receivable = Account.create(
            {
                "name": "C Receivable",
                "code": "120000C",
                "account_type": "asset_receivable",
                "company_ids": [(6, 0, [cls.company.id])],
                "reconcile": True,
            }
        )
        cls.account_pos_receivable = Account.create(
            {
                "name": "C POS Receivable",
                "code": "120001C",
                "account_type": "asset_receivable",
                "company_ids": [(6, 0, [cls.company.id])],
                "reconcile": True,
            }
        )
        cls.company.write(
            {"account_default_pos_receivable_account_id": cls.account_pos_receivable.id}
        )
        cls.account_income = Account.create(
            {
                "name": "C Income",
                "code": "400000C",
                "account_type": "income",
                "company_ids": [(6, 0, [cls.company.id])],
            }
        )
        cls.account_exchange_gain = Account.create(
            {
                "name": "C Exchange Gain",
                "code": "770000C",
                "account_type": "income_other",
                "company_ids": [(6, 0, [cls.company.id])],
            }
        )
        cls.account_exchange_loss = Account.create(
            {
                "name": "C Exchange Loss",
                "code": "870000C",
                "account_type": "expense",
                "company_ids": [(6, 0, [cls.company.id])],
            }
        )
        cls.exchange_journal = cls.env["account.journal"].create(
            {
                "name": "C Exchange Difference",
                "type": "general",
                "code": "CEXCH",
                "company_id": cls.company.id,
            }
        )
        cls.company.write(
            {
                "currency_exchange_journal_id": cls.exchange_journal.id,
                "income_currency_exchange_account_id": cls.account_exchange_gain.id,
                "expense_currency_exchange_account_id": cls.account_exchange_loss.id,
            }
        )
        # The company's partner must point at the test receivable account,
        # otherwise ``_find_accounting_partner(company.partner_id)`` returns
        # an account that doesn't belong to the test company and the
        # Odoo 19 ``_check_company`` on ``account.move.line.create`` raises
        # ``UserError`` in C2 tests.
        # ``property_account_receivable_id`` is a company-dependent field:
        # the write MUST happen under the test company context so the value
        # is stored for that company's scope.
        cls.company.partner_id.with_company(cls.company).write(
            {
                "property_account_receivable_id": cls.account_receivable.id,
                "property_account_payable_id": cls.account_receivable.id,
            }
        )
        cls.account_cash = Account.create(
            {
                "name": "C Cash",
                "code": "100000C",
                "account_type": "asset_cash",
                "company_ids": [(6, 0, [cls.company.id])],
            }
        )
        cls.account_bank = Account.create(
            {
                "name": "C Bank",
                "code": "110000C",
                "account_type": "asset_cash",
                "company_ids": [(6, 0, [cls.company.id])],
            }
        )

        # --- Cash journals (C1 accumulators) ---
        cls.cash_journal = cls.env["account.journal"].create(
            {
                "name": "C Cash Journal",
                "type": "cash",
                "code": "CSC",
                "company_id": cls.company.id,
                "currency_id": cls._journal_currency_id(),
                "default_account_id": cls.account_cash.id,
            }
        )
        cls.split_cash_journal = cls.env["account.journal"].create(
            {
                "name": "C Split Cash Journal",
                "type": "cash",
                "code": "SCC",
                "company_id": cls.company.id,
                "currency_id": cls._journal_currency_id(),
                "default_account_id": cls.account_cash.id,
            }
        )
        cls.combined_cash_method = cls.env["pos.payment.method"].create(
            {
                "name": "C Combined Cash",
                "type": "cash",
                "split_transactions": False,
                "company_id": cls.company.id,
                "journal_id": cls.cash_journal.id,
            }
        )
        cls._accept_foreign_currency(cls.combined_cash_method)
        cls.split_cash_method = cls.env["pos.payment.method"].create(
            {
                "name": "C Split Cash",
                "type": "cash",
                "split_transactions": True,
                "company_id": cls.company.id,
                "journal_id": cls.split_cash_journal.id,
            }
        )
        cls._accept_foreign_currency(cls.split_cash_method)

        # --- Bank journal (C2 split + combine) ---
        # A bank journal in Odoo 19 must have BOTH inbound and outbound
        # payment method lines with ``payment_account_id`` set — the
        # ``l10n_ve_accountant`` constraint
        # (``_check_payment_method_line_accounts``) raises otherwise.
        manual_in = cls.env.ref("account.account_payment_method_manual_in")
        manual_out = cls.env.ref("account.account_payment_method_manual_out")
        cls.bank_journal = cls.env["account.journal"].create(
            {
                "name": "C Bank Journal",
                "type": "bank",
                "code": "BJC",
                "company_id": cls.company.id,
                "currency_id": cls._journal_currency_id(),
                "default_account_id": cls.account_bank.id,
                "inbound_payment_method_line_ids": [
                    (
                        0,
                        0,
                        {
                            "payment_method_id": manual_in.id,
                            "payment_account_id": cls.account_bank.id,
                        },
                    )
                ],
                "outbound_payment_method_line_ids": [
                    (
                        0,
                        0,
                        {
                            "payment_method_id": manual_out.id,
                            "payment_account_id": cls.account_bank.id,
                        },
                    )
                ],
            }
        )
        cls.combined_bank_method = cls.env["pos.payment.method"].create(
            {
                "name": "C Combined Bank",
                "type": "bank",
                "split_transactions": False,
                "company_id": cls.company.id,
                "journal_id": cls.bank_journal.id,
                "outstanding_account_id": cls.account_bank.id,
            }
        )
        cls._accept_foreign_currency(cls.combined_bank_method)
        cls.split_bank_method = cls.env["pos.payment.method"].create(
            {
                "name": "C Split Bank",
                "type": "bank",
                "split_transactions": True,
                "company_id": cls.company.id,
                "journal_id": cls.bank_journal.id,
                "outstanding_account_id": cls.account_bank.id,
            }
        )
        cls._accept_foreign_currency(cls.split_bank_method)

        # --- Tax + product (needed for any order) ---
        cls.tax_group = cls.env["account.tax.group"].create(
            {"name": "C Tax Group", "company_id": cls.company.id}
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "C Tax",
                "amount": 16.0,
                "type_tax_use": "sale",
                "tax_group_id": cls.tax_group.id,
                "company_id": cls.company.id,
            }
        )
        # TI-15065: l10n_ve_accountant rejects products created without a
        # single sale AND purchase tax unless the company carries default
        # fiscal configuration. Give this isolated test company its defaults
        # so the scaffolding products stay fiscally consistent.
        cls.purchase_tax = cls.env["account.tax"].create(
            {
                "name": "C Purchase Tax",
                "amount": 16.0,
                "type_tax_use": "purchase",
                "tax_group_id": cls.tax_group.id,
                "company_id": cls.company.id,
            }
        )
        cls.company.write(
            {
                "account_sale_tax_id": cls.tax.id,
                "account_purchase_tax_id": cls.purchase_tax.id,
            }
        )
        cls.product_category = cls.env["product.category"].create(
            {
                "name": "C Category",
                "property_account_income_categ_id": cls.account_income.id,
                "property_account_expense_categ_id": cls.account_income.id,
            }
        )
        # ``l10n_ve_stock`` rejects creating a product in a company other than
        # ``env.company`` (no superuser bypass), so create it from the test
        # company.
        cls.product = cls.env["product.product"].with_company(cls.company).create(
            {
                "name": "C Product",
                "lst_price": 100.0,
                "standard_price": 50.0,
                "available_in_pos": True,
                "company_id": cls.company.id,
                "categ_id": cls.product_category.id,
                "taxes_id": [(6, 0, cls.tax.ids)],
                # l10n_ve_accountant.ProductTemplate._enforce_single_tax_vals_create
                # requires exactly one tax in BOTH taxes_id and
                # supplier_taxes_id (this test company has no default
                # purchase tax configured). This product is only ever sold
                # via POS in these tests, never purchased, so reusing the
                # same tax record here is enough to satisfy the constraint.
                "supplier_taxes_id": [(6, 0, cls.purchase_tax.ids)],
            }
        )
        cls.product.with_company(cls.company).write(
            {"property_account_income_id": cls.account_income.id}
        )

        # --- POS sale + invoice journals + config ---
        cls.sale_journal = cls.env["account.journal"].create(
            {
                "name": "C Sale Journal",
                "type": "sale",
                "code": "SJC",
                "company_id": cls.company.id,
                "currency_id": cls._journal_currency_id(),
            }
        )
        cls.invoice_journal = cls.env["account.journal"].create(
            {
                "name": "C Invoice Journal",
                "type": "sale",
                "code": "IJC",
                "company_id": cls.company.id,
                "currency_id": cls._journal_currency_id(),
            }
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "C Config",
                "company_id": cls.company.id,
                "default_partner_id": cls.company.partner_id.id,
                "currency_id": cls._journal_currency_id(),
                "closing_journal_id": cls.sale_journal.id,
                "journal_id": cls.invoice_journal.id,
                "payment_method_ids": [
                    (
                        6,
                        0,
                        [
                            cls.combined_cash_method.id,
                            cls.combined_bank_method.id,
                            cls.split_bank_method.id,
                        ],
                    )
                ],
            }
        )
        cls._link_extra_cash_method(cls.config, cls.split_cash_method)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @classmethod
    def _accept_foreign_currency(cls, method):
        """The method takes payments in ``payment_currency``, other than the
        currency of the order."""
        method.write({"currency_ids": [Command.set(cls.payment_currency.ids)]})

    @classmethod
    def _link_extra_cash_method(cls, config, method):
        """Odoo 20 allows one cash payment method per config. The cross move
        works per payment method and never reads the config, so these tests
        link a second cash method straight in the relation table to exercise
        it next to the first one."""
        cls.env.cr.execute(
            "INSERT INTO pos_config_pos_payment_method_rel "
            "(pos_config_id, pos_payment_method_id) VALUES (%s, %s)",
            (config.id, method.id),
        )
        config.invalidate_recordset(["payment_method_ids"])
        method.invalidate_recordset(["config_ids"])

    @classmethod
    def _create_rate_of_day(cls, rate):
        """VEF rate dated the user's today, the date of the moves these tests create.

        ``l10n_ve_rate`` only accepts the rate of the move's exact date, so a
        test that creates moves without one stops on "There is no rate
        assigned". Pass a value different from the sale rate, so the moves
        that keep the order's rate are still told apart from the day's one.

        The user's day, not the UTC one (``fields.Date.today()``): the core
        and the cross move date their moves with ``context_today``, so in a
        database whose user has a time zone (America/Caracas) the two days
        differ from 8 pm on and the moves would not find this rate.
        """
        cls.env["res.currency.rate"].create(
            {
                "name": fields.Date.context_today(cls.env.user),
                "currency_id": cls.foreign_currency.id,
                "company_id": cls.company.id,
                "rate": rate,
            }
        )

    @classmethod
    def _create_paid_order(
        cls,
        session,
        *,
        method,
        amount=116.0,
        tax_amount=16.0,
        foreign_rate=36.5,
        invoiced=False,
        name="OL/C",
        partner_id=None,
        payment_currency=True,
    ):
        """Create a single paid order with one line and one payment.

        ``method`` is a ``pos.payment.method`` (combined cash, split cash,
        combined bank, split bank). The order is flipped to ``paid`` so
        ``_get_closed_orders()`` picks it up.

        ``partner_id`` defaults to the company's partner (the C2
        move-creation chain calls ``_find_accounting_partner`` on the
        payment's partner; without a partner the C2 chain raises
        ``AttributeError``). C1 tests ignore the partner (accumulators
        don't read it), so defaulting to the company partner is safe
        for both slices.
        """
        if partner_id is None:
            partner_id = cls.company.partner_id.id
        order = cls.env["pos.order"].create(
            {
                "company_id": cls.company.id,
                "session_id": session.id,
                "partner_id": partner_id,
                "pricelist_id": cls.company.partner_id.property_product_pricelist.id,
                "foreign_amount_total": amount,
                "foreign_currency_rate": foreign_rate,
                "lines": [
                    Command.create(
                        {
                            "name": name,
                            "product_id": cls.product.id,
                            "price_unit": amount - tax_amount,
                            "discount": 0.0,
                            "qty": 1.0,
                            "price_subtotal": amount - tax_amount,
                            "price_subtotal_incl": amount,
                            "tax_ids": [(6, 0, cls.tax.ids)],
                            "foreign_price": (amount - tax_amount) * foreign_rate,
                        }
                    )
                ],
                "amount_total": amount,
                "amount_tax": tax_amount,
                "amount_paid": 0.0,
                "amount_return": 0.0,
            }
        )
        payment_vals = {
            "name": f"{name}/P",
            "pos_order_id": order.id,
            "amount": amount,
            "payment_method_id": method.id,
            "payment_date": order.date_order,
            "foreign_rate": foreign_rate,
            "foreign_amount": amount * foreign_rate,
        }
        if payment_currency and cls.payment_currency in method.currency_ids:
            payment_vals.update(
                {
                    "foreign_currency_id": cls.payment_currency.id,
                    "amount_currency": amount * foreign_rate,
                }
            )
        order.add_payment(payment_vals)
        if invoiced:
            # Draft invoice (must not be posted) to flip ``is_invoiced`` without
            # tripping ``pos.payment._check_amount`` (which blocks edits on
            # posted orders).
            invoice = cls.env["account.move"].create(
                {
                    "move_type": "out_invoice",
                    "journal_id": cls.invoice_journal.id,
                    "partner_id": cls.company.partner_id.id,
                }
            )
            order.write({"account_move": invoice.id})
        order.write({"state": "paid"})
        return order


class TestPosSessionClosingBase(TestPosSessionAccountingBase):
    """Fixture to close a session end to end in Odoo 20: one config with one
    cash and one bank payment method, the only combination the core admits."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_rate_of_day(1.0)
        cash_journal = cls.env["account.journal"].create(
            {
                "name": "C Close Cash Journal",
                "type": "cash",
                "code": "CCLS",
                "company_id": cls.company.id,
                "currency_id": cls.foreign_currency.id,
                "default_account_id": cls.account_cash.id,
                "profit_account_id": cls.account_exchange_gain.id,
                "loss_account_id": cls.account_exchange_loss.id,
            }
        )
        cls.cash_method = cls.env["pos.payment.method"].create(
            {
                "name": "C Close Cash",
                "type": "cash",
                "company_id": cls.company.id,
                "journal_id": cash_journal.id,
            }
        )
        cls.bank_method = cls.env["pos.payment.method"].create(
            {
                "name": "C Close Bank",
                "type": "bank",
                "company_id": cls.company.id,
                "journal_id": cls.bank_journal.id,
                "outstanding_account_id": cls.account_bank.id,
            }
        )
        cls.close_config = cls.env["pos.config"].create(
            {
                "name": "C Close Config",
                "company_id": cls.company.id,
                "default_partner_id": cls.company.partner_id.id,
                "currency_id": cls.foreign_currency.id,
                "closing_journal_id": cls.sale_journal.id,
                "journal_id": cls.invoice_journal.id,
                "payment_method_ids": [
                    Command.set([cls.cash_method.id, cls.bank_method.id])
                ],
            }
        )

    def _open_session(self):
        session = self.env["pos.session"].create(
            {
                "config_id": self.close_config.id,
                "user_id": self.env.ref("base.user_admin").id,
            }
        )
        session.with_company(self.company).set_opening_control(0, "")
        return session.with_company(self.company)

    def _close(self, session, counted):
        result = session.close_session_from_ui({self.cash_method.id: counted})
        self.assertTrue(result["status"], result)
        return session

