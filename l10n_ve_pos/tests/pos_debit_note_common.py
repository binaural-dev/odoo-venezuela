from odoo import Command

from odoo.addons.l10n_ve_pos.tests.test_pos_session_accounting_common import (
    TestPosSessionAccountingBase,
)


class PosDebitNoteCommon(TestPosSessionAccountingBase):
    """Journals and register in the company currency, with debit notes enabled
    and a rate of the day different from the one of the origin invoices."""

    sales_in_foreign = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_rate_of_day(40.0)
        cls.debit_journal = cls.env["account.journal"].create(
            {
                "name": "ND PdV",
                "code": "NDPOS",
                "type": "sale",
                "is_debit": True,
                "company_id": cls.company.id,
                "default_account_id": cls.account_income.id,
            }
        )
        cls.config.write(
            {"use_debit_note": True, "debit_note_journal_id": cls.debit_journal.id}
        )
        cls.pos_session = cls.env["pos.session"].create(
            {"config_id": cls.config.id, "user_id": cls.env.ref("base.user_admin").id}
        )
        cls.partner = cls.company.partner_id

    def _order(self, **extra):
        values = {
            "company_id": self.company.id,
            "session_id": self.pos_session.id,
            "partner_id": self.partner.id,
            "pricelist_id": self.partner.property_product_pricelist.id,
            "foreign_currency_rate": 40.0,
            "foreign_amount_total": 0.0,
            "amount_total": 0.0,
            "amount_tax": 0.0,
            "amount_paid": 0.0,
            "amount_return": 0.0,
        }
        values.update(extra)
        return self.env["pos.order"].create(values)

    def _invoiced_order(self, rate=36.5):
        """Order with a posted invoice at ``rate``. It is posted with ``_post``
        as the register does: ``action_post`` opens a warning first."""
        order = self._order(foreign_currency_rate=rate)
        move = self.env["account.move"].with_company(self.company).create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "journal_id": self.invoice_journal.id,
                "foreign_rate": 1 / rate,
                "foreign_inverse_rate": rate,
                "manually_set_rate": True,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "quantity": 1,
                            "price_unit": 100.0,
                            "tax_ids": [Command.set(self.tax.ids)],
                        }
                    )
                ],
            }
        )
        move._post()
        order.account_move = move
        self.assertEqual(order.account_move, move)
        return order
