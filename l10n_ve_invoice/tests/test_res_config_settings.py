from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_invoice")
class TestResConfigSettings(TransactionCase):
    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.company_a = self.company
        self.company_b = self.env["res.company"].create(
            {"name": "Compañía B ta 90479"}
        )
        (self.company_a | self.company_b).write(
            {"group_sales_invoicing_series": False}
        )
        sequence = self.env["ir.sequence"].with_context(active_test=False)
        self.series_a = sequence.create(
            {
                "name": "Serie A ta 90479",
                "code": "series.invoice.correlative",
                "company_id": self.company_a.id,
                "active": False,
            }
        )
        self.series_b = sequence.create(
            {
                "name": "Serie B ta 90479",
                "code": "series.invoice.correlative",
                "company_id": self.company_b.id,
                "active": False,
            }
        )
        self.series_shared = sequence.create(
            {
                "name": "Serie compartida ta 90479",
                "code": "series.invoice.correlative",
                "company_id": False,
                "active": False,
            }
        )
        self.archived_correlative = sequence.create(
            {
                "name": "Número de control archivado ta 90479",
                "code": "invoice.correlative",
                "company_id": self.company_a.id,
                "active": False,
            }
        )
        self.other_sequence = sequence.create(
            {
                "name": "Otra secuencia ta 90479",
                "code": "test.90479.other",
                "company_id": self.company_a.id,
                "active": False,
            }
        )
        self.scenario = (
            self.series_a
            | self.series_b
            | self.series_shared
            | self.archived_correlative
            | self.other_sequence
        )

    def _save_settings(self, company, value):
        config = (
            self.env["res.config.settings"]
            .with_company(company)
            .create({"group_sales_invoicing_series": value})
        )
        config.execute()
        self.scenario.invalidate_recordset(["active"])

    def _save_settings_form(self, company, value):
        form = Form(self.env["res.config.settings"].with_company(company))
        form.group_sales_invoicing_series = value
        form.save().execute()
        self.scenario.invalidate_recordset(["active"])

    def _scenario_states(self):
        self.scenario.invalidate_recordset(["active"])
        return {seq.id: seq.active for seq in self.scenario}

    def test_max_product_invoice_propagates(self):
        config = self.env["res.config.settings"].create(
            {"max_product_invoice": 42}
        )
        config.flush_recordset()
        self.assertEqual(self.company.max_product_invoice, 42)
        self.assertEqual(config.max_product_invoice, 42)

    def test_group_sales_invoicing_series_propagates(self):
        config = self.env["res.config.settings"].create(
            {"group_sales_invoicing_series": True}
        )
        config.flush_recordset()
        self.assertTrue(self.company.group_sales_invoicing_series)

    def test_show_total_on_usd_invoice_propagates(self):
        self.company.show_total_on_usd_invoice = False
        config = self.env["res.config.settings"].create(
            {"show_total_on_usd_invoice": True}
        )
        config.flush_recordset()
        self.assertTrue(self.company.show_total_on_usd_invoice)

    def test_show_tag_on_usd_invoice_propagates(self):
        self.company.show_tag_on_usd_invoice = False
        config = self.env["res.config.settings"].create(
            {"show_tag_on_usd_invoice": True}
        )
        config.flush_recordset()
        self.assertTrue(self.company.show_tag_on_usd_invoice)

    def test_auto_select_debit_note_journal_propagates(self):
        config = self.env["res.config.settings"].create(
            {"auto_select_debit_note_journal": True}
        )
        config.flush_recordset()
        self.assertTrue(self.company.auto_select_debit_note_journal)

    def test_auto_select_debit_note_journal_default_on_new_company(self):
        company = self.env["res.company"].create({"name": "Compañía nueva ta 85429"})
        self.assertTrue(company.auto_select_debit_note_journal)

    def test_block_invoice_display_date_propagates(self):
        config = self.env["res.config.settings"].create(
            {"block_invoice_display_date_upper_than_date": True}
        )
        config.flush_recordset()
        self.assertTrue(self.company.block_invoice_display_date_upper_than_date)

    def test_settings_save_activates_company_series_sequences(self):
        self._save_settings(self.company_a, True)

        self.assertTrue(self.series_a.active)
        self.assertTrue(self.series_shared.active)

    def test_settings_save_deactivates_company_series_sequences(self):
        self.company_a.write({"group_sales_invoicing_series": True})
        self.assertTrue(self.series_a.active)
        self.assertTrue(self.series_shared.active)

        self._save_settings(self.company_a, False)

        self.assertFalse(self.series_a.active)
        self.assertFalse(self.series_shared.active)

    def test_settings_onchange_does_not_touch_sequences(self):
        """Changing the option in Settings without saving writes nothing."""
        states = self._scenario_states()
        form = Form(self.env["res.config.settings"].with_company(self.company_a))
        self.assertEqual(self._scenario_states(), states)
        form.group_sales_invoicing_series = True
        self.assertEqual(self._scenario_states(), states)
        form.group_sales_invoicing_series = False
        self.assertEqual(self._scenario_states(), states)

        # CRT case: the company already uses series when Settings is opened.
        self.company_a.write({"group_sales_invoicing_series": True})
        self.series_a.active = False
        states = self._scenario_states()
        form = Form(self.env["res.config.settings"].with_company(self.company_a))
        self.assertEqual(self._scenario_states(), states)
        form.group_sales_invoicing_series = False
        self.assertEqual(self._scenario_states(), states)
        form.group_sales_invoicing_series = True
        self.assertEqual(self._scenario_states(), states)

    def test_archived_invoice_correlative_stays_archived(self):
        self._save_settings_form(self.company_a, True)

        self.assertTrue(self.series_a.active)
        self.assertFalse(self.archived_correlative.active)
        self.assertFalse(self.other_sequence.active)

    def test_enabling_series_does_not_touch_other_company(self):
        self._save_settings(self.company_a, True)
        self.assertTrue(self.series_a.active)
        self.assertFalse(self.series_b.active)

        self.company_a.write({"group_sales_invoicing_series": False})
        self.company_a.write({"group_sales_invoicing_series": True})
        self.assertTrue(self.series_a.active)
        self.assertFalse(self.series_b.active)

        self.company_a.write({"group_sales_invoicing_series": False})
        self.assertFalse(self.series_a.active)
        self._save_settings(self.company_b, True)
        self.assertTrue(self.series_b.active)
        self.assertFalse(self.series_a.active)

    def test_saving_without_change_keeps_manually_archived_series(self):
        # Enable it through Settings so the implied group matches the company,
        # as it happens in a real database.
        self._save_settings(self.company_a, True)
        self.series_a.active = False

        self._save_settings_form(self.company_a, True)
        self.assertFalse(self.series_a.active)

        self._save_settings(self.company_a, True)
        self.assertFalse(self.series_a.active)

    def test_shared_series_follows_last_change(self):
        """Sequences without company follow the last company that changes."""
        self.company_b.write({"group_sales_invoicing_series": True})
        self.series_shared.active = False

        self._save_settings(self.company_a, True)
        self.assertTrue(self.series_a.active)
        self.assertTrue(self.series_shared.active)

        self._save_settings(self.company_b, False)
        self.assertFalse(self.series_b.active)
        self.assertFalse(self.series_shared.active)
        self.assertTrue(self.series_a.active)
