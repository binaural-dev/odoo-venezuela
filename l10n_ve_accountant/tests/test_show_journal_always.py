from odoo import fields
from odoo.tests import Form, TransactionCase, tagged

from .common_rates import set_rate


@tagged("post_install", "-at_install", "l10n_ve_accountant_show_journal")
class TestShowJournalAlways(TransactionCase):
    """El diario de la factura se muestra siempre, aunque la compañía tenga un solo diario de ese tipo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        currency_vef = cls.env.ref("base.VEF")
        currency_usd = cls.env.ref("base.USD")
        country_ve = cls.env.ref("base.ve")

        # Compañía nueva: sin plan de cuentas ni diarios, así cada prueba deja un solo diario del tipo.
        cls.company = cls.env["res.company"].create({
            "name": "Show Journal Test Co",
            "currency_id": currency_vef.id,
            "foreign_currency_id": currency_usd.id,
            "account_fiscal_country_id": country_ve.id,
            "country_id": country_ve.id,
        })
        cls.env.user.write({"company_ids": [(4, cls.company.id)], "company_id": cls.company.id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[cls.company.id]))

        set_rate(cls.env, currency_usd, fields.Date.today(), cls.company, 40.0)

        account_receivable = cls.env["account.account"].create({
            "name": "Receivable",
            "code": "120000",
            "account_type": "asset_receivable",
            "company_ids": [(6, 0, cls.company.ids)],
            "reconcile": True,
        })
        account_payable = cls.env["account.account"].create({
            "name": "Payable",
            "code": "210000",
            "account_type": "liability_payable",
            "company_ids": [(6, 0, cls.company.ids)],
            "reconcile": True,
        })
        cls.partner = cls.env["res.partner"].create({
            "name": "Show Journal Partner",
            "country_id": country_ve.id,
            "property_account_receivable_id": account_receivable.id,
            "property_account_payable_id": account_payable.id,
        })

    def _keep_single_journal(self, journal_type):
        """Deja un solo diario del tipo en la compañía: lo crea si no hay y archiva los demás."""
        journals = self.env["account.journal"].search(
            [("company_id", "=", self.company.id), ("type", "=", journal_type)]
        )
        if not journals:
            journals = self.env["account.journal"].create({
                "name": f"Diario {journal_type} (prueba)",
                "code": journal_type[:2].upper() + "SJ",
                "type": journal_type,
                "company_id": self.company.id,
            })
        journals[1:].action_archive()
        self.assertEqual(
            len(self.env["account.journal"].search([("company_id", "=", self.company.id), ("type", "=", journal_type)])),
            1,
        )
        return journals[:1]

    def test_new_invoice_shows_the_only_journal(self):
        journal = self._keep_single_journal("sale")
        form = Form(self.env["account.move"].with_context(default_move_type="out_invoice"))
        self.assertTrue(form.show_journal)
        form.journal_id = journal  # un Form no puede escribir un campo invisible

    def test_saved_invoice_shows_the_only_journal(self):
        """Una factura ya guardada (con id real) tampoco oculta el diario."""
        self._keep_single_journal("purchase")
        form = Form(self.env["account.move"].with_context(default_move_type="in_invoice"))
        form.partner_id = self.partner
        move = form.save()
        self.assertTrue(move.id)
        self.assertTrue(move.show_journal)
