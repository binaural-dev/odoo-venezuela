"""Fill pos_order.foreign_currency_inverse_rate on databases that were already in 20.0.

Odoo does not run migrations/19.0.1.36.0 when the installed version is already 20.0, so this
script does the same there. It only fills orders without a value: a database that comes from
19.0 has them filled, and a later change of the company's foreign currency must not rewrite
the rate of past orders.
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
           AND o.foreign_currency_inverse_rate IS NULL
        """
    )
    cr.execute(
        """
        UPDATE pos_order
           SET foreign_currency_inverse_rate = 0
         WHERE foreign_currency_inverse_rate IS NULL
        """
    )
