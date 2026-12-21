from datetime import date

from odoo.tests import TransactionCase, tagged
from odoo.tools import BinaryBytes

from .common_rates import set_rate

USD_RATE = 349.9272

IMPORT_OPTIONS = {
    "import_skip_records": [],
    "import_set_empty_fields": [],
    "fallback_values": {},
    "name_create_enabled_fields": {},
    "encoding": "utf-8",
    "separator": ",",
    "quoting": '"',
    "date_format": "%Y-%m-%d",
    "datetime_format": "",
    "float_thousand_separator": "",
    "float_decimal_separator": ".",
    "advanced": True,
    "has_headers": True,
    "keep_matches": False,
    "limit": 2000,
    "skip": 0,
    "tracking_disable": True,
}


class ImportInvoiceRateCase(TransactionCase):
    """Shared setup of the import tests of ticket 16898: the main company in
    ``COMPANY_CURRENCY`` with ``FOREIGN_CURRENCY`` as its alternate currency,
    the USD rate of ``day`` (349,9272 Bs per USD), a sale tax and a service
    product. Each subclass picks the pair of currencies; this class has no
    tests of its own."""

    COMPANY_CURRENCY = "base.VEF"
    FOREIGN_CURRENCY = "base.USD"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("base.main_company")
        cls.env.user.write(
            {"company_ids": [(4, cls.company.id)], "company_id": cls.company.id}
        )
        cls.currency_vef = cls.env.ref("base.VEF")
        cls.currency_usd = cls.env.ref("base.USD")
        cls.currency_eur = cls.env.ref("base.EUR")
        (cls.currency_vef | cls.currency_usd | cls.currency_eur).active = True
        currencies = {
            "currency_id": cls.env.ref(cls.COMPANY_CURRENCY).id,
            "foreign_currency_id": cls.env.ref(cls.FOREIGN_CURRENCY).id,
        }
        if (cls.company.currency_id.id, cls.company.foreign_currency_id.id) != (
            currencies["currency_id"],
            currencies["foreign_currency_id"],
        ):
            cls.company.write(currencies)

        cls.day = date(2026, 1, 22)
        cls.day_without_rate = date(2026, 1, 23)
        cls.env["res.currency.rate"].search(
            [("name", "in", (cls.day, cls.day_without_rate))]
        ).unlink()
        # set_rate takes the company currency per unit of the rated currency
        if cls.company.currency_id == cls.currency_vef:
            set_rate(cls.env, cls.currency_usd, cls.day, cls.company, USD_RATE)
        else:
            set_rate(cls.env, cls.currency_vef, cls.day, cls.company, 1 / USD_RATE)

        cls.partner = cls.env["res.partner"].create({"name": "Cliente Importacion 16898"})
        tax_group = cls.env["account.tax.group"].create(
            {"name": "IVA 16898", "company_id": cls.company.id}
        )
        cls.tax = cls.env["account.tax"].create(
            {
                "name": "IVA 16 importacion 16898",
                "amount": 16.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "company_id": cls.company.id,
                "tax_group_id": tax_group.id,
            }
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Servicio 16898", "type": "service", "taxes_id": [(6, 0, cls.tax.ids)]}
        )
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.company.id)], limit=1
        )

    # -- helpers -----------------------------------------------------------

    def _row(self, currency, invoice_date, rate=None, price=447210.0):
        row = [
            "out_invoice",
            self.partner.name,
            self.journal.name,
            invoice_date.isoformat(),
            currency.name,
            self.product.name,
            "Servicio 16898",
            "1",
            repr(price),
            self.tax.name,
        ]
        if rate is not None:
            row.append(rate)
        return row

    def _import(self, rows, with_rate=True, dryrun=False):
        fields = [
            "move_type",
            "partner_id",
            "journal_id",
            "invoice_date",
            "currency_id",
            "invoice_line_ids/product_id",
            "invoice_line_ids/name",
            "invoice_line_ids/quantity",
            "invoice_line_ids/price_unit",
            "invoice_line_ids/tax_ids",
        ]
        if with_rate:
            fields.append("invoice_currency_rate")
        lines = [",".join(fields)] + [",".join(row) for row in rows]
        wizard = self.env["base_import.import"].create(
            {
                "res_model": "account.move",
                "file": BinaryBytes("\n".join(lines).encode()),
                "file_type": "text/csv",
            }
        )
        return wizard.execute_import(fields, fields, dict(IMPORT_OPTIONS), dryrun=dryrun)

    def _imported_moves(self):
        return self.env["account.move"].search([("partner_id", "=", self.partner.id)])

    def _assert_blocked(self, result, text):
        errors = [m for m in result["messages"] if m["type"] == "error"]
        self.assertTrue(errors, "the import must fail")
        self.assertTrue(
            any(text in m["message"] for m in errors),
            f"no error mentions {text!r}: {[m['message'] for m in errors]}",
        )
        self.assertFalse(result["ids"])
        self.assertFalse(self._imported_moves(), "nothing may be imported")
        return errors

    def _assert_imported(self, result):
        self.assertFalse(
            [m for m in result["messages"] if m["type"] == "error"],
            result["messages"],
        )
        moves = self.env["account.move"].browse(result["ids"])
        self.assertTrue(moves)
        return moves


@tagged("post_install", "-at_install", "l10n_ve_accountant_import_rate")
class TestImportInvoiceCurrencyRate(ImportInvoiceRateCase):
    """Ticket 16898: the import wizard must not accept a rate on an invoice
    that is not the one registered for its date. A VEF invoice imported with
    "Currency Rate" = 349,9272 showed a base of 1.278,01 instead of 447.210,00
    on its tax totals and on its VAT withholding."""

    # -- company currency --------------------------------------------------

    def test_company_currency_rate_other_than_one_blocks(self):
        """The ticket case: a VEF invoice with the USD rate in the column."""
        result = self._import([self._row(self.currency_vef, self.day, str(USD_RATE))])
        self._assert_blocked(result, "must be 1")

    def test_company_currency_rate_one_is_imported(self):
        move = self._assert_imported(
            self._import([self._row(self.currency_vef, self.day, "1")])
        )
        self.assertEqual(move.invoice_currency_rate, 1.0)
        self.assertAlmostEqual(move.tax_totals["base_amount"], 447210.0, places=2)

    def test_company_currency_empty_cell_uses_computed_rate(self):
        """An empty cell is "not given": the rate is computed, not stored as 0."""
        move = self._assert_imported(
            self._import([self._row(self.currency_vef, self.day, "")])
        )
        self.assertEqual(move.invoice_currency_rate, 1.0)
        self.assertAlmostEqual(move.tax_totals["base_amount"], 447210.0, places=2)
        self.assertAlmostEqual(move.tax_totals["total_amount"], 518763.6, places=2)

    def test_company_currency_without_column_is_imported(self):
        move = self._assert_imported(
            self._import([self._row(self.currency_vef, self.day)], with_rate=False)
        )
        self.assertEqual(move.invoice_currency_rate, 1.0)
        self.assertAlmostEqual(move.tax_totals["base_amount"], 447210.0, places=2)

    # -- registered rates --------------------------------------------------

    def test_missing_alternate_rate_blocks(self):
        """No USD rate on the invoice date: the import stops."""
        result = self._import(
            [self._row(self.currency_vef, self.day_without_rate)], with_rate=False
        )
        self._assert_blocked(result, "USD")

    def test_missing_invoice_currency_rate_blocks(self):
        """A EUR invoice whose date has a USD rate but no EUR rate: core would
        silently take the last earlier EUR rate."""
        set_rate(self.env, self.currency_eur, date(2026, 1, 1), self.company, 380.0)
        result = self._import(
            [self._row(self.currency_eur, self.day, price=1000.0)], with_rate=False
        )
        self._assert_blocked(result, "There is no rate registered for EUR")

    # -- foreign currency --------------------------------------------------

    def test_foreign_currency_inverted_rate_blocks(self):
        """349,9272 is VEF per USD; the field holds USD per VEF."""
        result = self._import(
            [self._row(self.currency_usd, self.day, str(USD_RATE), price=1278.01)]
        )
        self._assert_blocked(result, "does not match the rate registered for USD")

    def test_foreign_currency_other_rate_blocks(self):
        result = self._import(
            [self._row(self.currency_usd, self.day, repr(1 / 300.0), price=1278.01)]
        )
        self._assert_blocked(result, "does not match the rate registered for USD")

    def test_foreign_currency_registered_rate_is_imported(self):
        move = self._assert_imported(
            self._import(
                [self._row(self.currency_usd, self.day, repr(1 / USD_RATE), price=1278.01)]
            )
        )
        self.assertAlmostEqual(move.invoice_currency_rate, 1 / USD_RATE, places=12)

    def test_foreign_currency_without_column_uses_registered_rate(self):
        move = self._assert_imported(
            self._import(
                [self._row(self.currency_usd, self.day, price=1278.01)], with_rate=False
            )
        )
        self.assertAlmostEqual(move.invoice_currency_rate, 1 / USD_RATE, places=12)

    # -- wizard behaviour --------------------------------------------------

    def test_test_run_reports_the_row_of_the_wrong_record(self):
        """The "Test" button shows the error on the rows of the failing
        record only, and the good record is not imported either."""
        result = self._import(
            [
                self._row(self.currency_vef, self.day, "1"),
                self._row(self.currency_vef, self.day, str(USD_RATE)),
            ],
            dryrun=True,
        )
        errors = self._assert_blocked(result, "must be 1")
        self.assertEqual(len(errors), 1, [m["message"] for m in errors])
        self.assertEqual(errors[0]["record"], 1)
        self.assertEqual(errors[0]["rows"]["from"], 1)

    # -- fields offered by the wizard --------------------------------------

    def _importable_paths(self):
        tree = self.env["base_import.import"].get_fields_tree("account.move")
        paths = {field["name"] for field in tree}
        for field in tree:
            if field["name"] in ("invoice_line_ids", "line_ids"):
                paths |= {f"{field['name']}/{sub['name']}" for sub in field["fields"]}
        return paths

    def test_alternate_currency_fields_are_not_offered(self):
        """Computed alternate-currency fields and technical rate flags are
        not offered: an imported value contradicts the native amounts (a
        line with foreign_price 999 put the alternate base at 999 instead of
        1.278,01) or freezes their recomputation."""
        paths = self._importable_paths()
        hidden = [
            "foreign_currency_id",
            "manually_set_rate",
            "last_foreign_rate",
            "l10n_ve_exchange_foreign_diff_entry",
            "l10n_ve_exchange_foreign_source_move_id",
            "l10n_ve_exchange_foreign_payment_move_id",
        ]
        for lines in ("invoice_line_ids", "line_ids"):
            hidden += [
                f"{lines}/foreign_price",
                f"{lines}/foreign_balance",
                f"{lines}/not_foreign_recalculate",
            ]
        offered = sorted(set(hidden) & paths)
        self.assertFalse(offered, f"the wizard still offers {offered}")
        self.assertFalse(
            [p for p in paths if p.split("/")[-1].startswith("foreign_")
             and not p.endswith(("_adjustment"))],
            "no computed foreign_ field may be offered",
        )

    def test_native_and_adjustment_fields_are_still_offered(self):
        """The rate of the invoice (checked on import) and the manual
        alternate adjustments the journal items form lets edit stay."""
        paths = self._importable_paths()
        for path in (
            "invoice_currency_rate",
            "invoice_date",
            "currency_id",
            "invoice_line_ids/price_unit",
            "line_ids/foreign_debit_adjustment",
            "line_ids/foreign_credit_adjustment",
        ):
            self.assertIn(path, paths)

    def test_other_models_keep_their_fields(self):
        """Only invoices and their lines are filtered."""
        tree = self.env["base_import.import"].get_fields_tree("res.company")
        self.assertIn("foreign_currency_id", {field["name"] for field in tree})

    def test_hidden_column_is_left_unmapped(self):
        """A file with a foreign_price column: the wizard does not map it,
        so the alternate price follows the native one."""
        fields = [
            "partner_id", "journal_id", "invoice_date", "currency_id",
            "invoice_line_ids/product_id", "invoice_line_ids/name",
            "invoice_line_ids/quantity", "invoice_line_ids/price_unit",
            "invoice_line_ids/tax_ids", "invoice_line_ids/foreign_price",
        ]
        row = [
            self.partner.name, self.journal.name, self.day.isoformat(),
            self.currency_vef.name, self.product.name, "Servicio 16898", "1",
            "447210", self.tax.name, "999",
        ]
        wizard = self.env["base_import.import"].create(
            {
                "res_model": "account.move",
                "file": BinaryBytes((",".join(fields) + "\n" + ",".join(row)).encode()),
                "file_type": "text/csv",
            }
        )
        preview = wizard.parse_preview({"has_headers": True, "separator": ",", "quoting": '"'})
        self.assertNotIn(["invoice_line_ids", "foreign_price"], list(preview["matches"].values()))

    def test_load_outside_the_wizard_is_not_checked(self):
        """Only the import wizard (``import_file`` context) is checked."""
        result = self.env["account.move"].load(
            ["move_type", "partner_id", "journal_id", "invoice_date",
             "currency_id", "invoice_currency_rate"],
            [["out_invoice", self.partner.name, self.journal.name,
              self.day.isoformat(), self.currency_vef.name, "1.5"]],
        )
        self.assertTrue(result["ids"], result["messages"])


@tagged("post_install", "-at_install", "l10n_ve_accountant_import_rate")
class TestImportInvoiceCurrencyRateUsdCompany(ImportInvoiceRateCase):
    """A company kept in USD with Bs as its alternate currency. A VEF invoice
    holds 349,9272 (Bs per USD) as its rate, and the inverse, 0,002858, is
    below 1: compared alone at the 6 decimals of "Tasa" it let through rates
    about 0,06 Bs off the registered one."""

    COMPANY_CURRENCY = "base.USD"
    FOREIGN_CURRENCY = "base.VEF"

    def test_registered_rate_is_imported(self):
        move = self._assert_imported(
            self._import([self._row(self.currency_vef, self.day, repr(USD_RATE))])
        )
        self.assertAlmostEqual(move.invoice_currency_rate, USD_RATE, places=6)
        self.assertAlmostEqual(move.amount_untaxed, 447210.0, places=2)

    def test_rate_close_to_the_registered_one_blocks(self):
        """349,90 instead of 349,9272: both inverses round to 0,002858."""
        result = self._import([self._row(self.currency_vef, self.day, "349.9")])
        self._assert_blocked(result, "does not match the rate registered for VEF")

    def test_inverted_rate_blocks(self):
        """0,002858 is USD per Bs; the field holds Bs per USD here."""
        result = self._import(
            [self._row(self.currency_vef, self.day, repr(1 / USD_RATE))]
        )
        self._assert_blocked(result, "does not match the rate registered for VEF")

    def test_without_column_uses_registered_rate(self):
        move = self._assert_imported(
            self._import([self._row(self.currency_vef, self.day)], with_rate=False)
        )
        self.assertAlmostEqual(move.invoice_currency_rate, USD_RATE, places=6)

    def test_company_currency_rate_other_than_one_blocks(self):
        """A USD invoice in a USD company with the Bs rate in the column."""
        result = self._import(
            [self._row(self.currency_usd, self.day, str(USD_RATE), price=1278.01)]
        )
        self._assert_blocked(result, "must be 1")
