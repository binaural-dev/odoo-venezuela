from odoo import fields, models


class AccountJournal(models.Model):
    """Dedicated sequence to number exchange difference Debit Notes --
    Odoo does not provide an equivalent native field for Debit Notes (as
    opposed to `refund_sequence_id`, which `od_journal_sequence` already
    offers for Credit Notes on any journal)."""
    _inherit = 'account.journal'

    l10n_ve_exchange_use_nd_nc = fields.Boolean(related='company_id.l10n_ve_exchange_use_nd_nc')

    l10n_ve_exchange_debit_note_sequence_id = fields.Many2one(
        'ir.sequence',
        string='Exchange Difference Debit Note Sequence',
        check_company=True,
        copy=False,
        help="Sequence used to number exchange difference Debit Notes, of "
             "customers (sale journal) and of vendors (purchase journal). "
             "Configure the prefix, padding, and periodicity from the "
             "sequence record itself.",
    )

    def _l10n_ve_exchange_has_refund_sequence(self, side):
        """Si el diario numera aparte sus NC, para una nota de diferencial de
        `side`. Clientes: la `refund_sequence_id` que usa
        `_compute_name_by_sequence` de este módulo. Proveedores: la de notas de
        crédito del diario (`refund_sequence`), y la `refund_sequence_id` si el
        diario numera con `od_journal_sequence`."""
        self.ensure_one()
        if side == 'vendor':
            return bool(self.refund_sequence and (self.refund_sequence_id or not self.sequence_id))
        return bool(self.refund_sequence_id)
