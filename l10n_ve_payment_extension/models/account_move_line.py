from odoo import api, fields, models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _get_foreign_rate_date(self):
        
        self.ensure_one()
        payment = self.move_id.origin_payment_id
        if payment:
            # Misma regla que el importe alterno del pago
            # (`account.payment._compute_foreign_amount`).
            rate_date = payment._get_retention_foreign_rate_date()
            if rate_date:
                return rate_date
        return super()._get_foreign_rate_date()

    ciu_id = fields.Many2one(
        "economic.activity", string="CIU", compute="_compute_ciu_id", store=True, readonly=False
    )

    @api.depends("product_id.ciu_ids")
    def _compute_ciu_id(self):
        for line in self:
            if not line.product_id or line.ciu_id or not line.product_id.ciu_ids:
                continue
            line.ciu_id = line.product_id.ciu_ids[0]

    def _prepare_reconciliation_single_partial(
        self, debit_values, credit_values, shadowed_aml_values=None, **kwargs
    ):
        """Odoo 20 reconciles in company currency whenever `no_exchange_difference`
        is set, so the partial of a retention paid in the document currency lost the
        exact amount (the debit side was rebuilt from the company-currency balance).
        A retention reconciliation keeps the document currency, as in Odoo 19, and
        still skips the exchange difference through the non recursive key."""
        if self.env.context.get("l10n_ve_exchange_is_retention_reconcile"):
            self = self.with_context(
                no_exchange_difference=False, no_exchange_difference_no_recursive=True
            )
        return super()._prepare_reconciliation_single_partial(
            debit_values, credit_values, shadowed_aml_values=shadowed_aml_values, **kwargs
        )

    @api.model
    def _prepare_reconciliation_amls(self, values_list, shadowed_aml_values=None):
        # 1. Dejar que Odoo ejecute el bucle while True original
        all_results, fully_reconciled_aml_ids = super()._prepare_reconciliation_amls(
            values_list, 
            shadowed_aml_values=shadowed_aml_values
        )

        # 2. Interceptamos solo si pasamos nuestro flag en el contexto
        if self.env.context.get('no_exchange_difference') and self.env.context.get('group_in_single_partial'):
            if len(all_results) > 1:
                # Tomamos la estructura del primer parcial como base
                base_result = all_results[0]
                first_partial = base_result['partial_values']

                # Sumamos los importes de todos los parciales generados en el bucle
                total_amount = sum(r['partial_values']['amount'] for r in all_results if r.get('partial_values'))
                total_debit_curr = sum(r['partial_values']['debit_amount_currency'] for r in all_results if r.get('partial_values'))
                total_credit_curr = sum(r['partial_values']['credit_amount_currency'] for r in all_results if r.get('partial_values'))

                # Actualizamos los valores consolidados en el primer registro
                first_partial['amount'] = total_amount
                first_partial['debit_amount_currency'] = total_debit_curr
                first_partial['credit_amount_currency'] = total_credit_curr

                # Eliminamos los valores de diferencia de cambio si sobrevivió alguno
                base_result.pop('exchange_values', None)

                # Reemplazamos la lista con únicamente el resultado consolidado
                all_results = [base_result]

        return all_results, fully_reconciled_aml_ids
