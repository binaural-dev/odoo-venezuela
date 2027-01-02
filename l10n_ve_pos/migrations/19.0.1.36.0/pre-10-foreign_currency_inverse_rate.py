"""Fill pos_order.foreign_currency_inverse_rate with SQL before the ORM sees the field.

The column is created here, so the ORM does not recompute every existing order one by one
on update. Same rule as PosOrder._compute_foreign_currency_inverse_rate: inverted when the
company's foreign currency is USD, as is otherwise.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        "ALTER TABLE pos_order ADD COLUMN IF NOT EXISTS foreign_currency_inverse_rate numeric"
    )
    cr.execute(
        """
        UPDATE pos_order o
           SET foreign_currency_inverse_rate = ROUND((
                CASE WHEN c.foreign_currency_id = usd.res_id
                     THEN 1 / o.foreign_currency_rate
                     ELSE o.foreign_currency_rate
                END)::numeric, 4)
          FROM res_company c
          LEFT JOIN ir_model_data usd
                 ON usd.module = 'base' AND usd.name = 'USD' AND usd.model = 'res.currency'
         WHERE c.id = o.company_id
           AND COALESCE(o.foreign_currency_rate, 0) <> 0
        """
    )
    cr.execute(
        """
        UPDATE pos_order
           SET foreign_currency_inverse_rate = 0
         WHERE foreign_currency_inverse_rate IS NULL
        """
    )
