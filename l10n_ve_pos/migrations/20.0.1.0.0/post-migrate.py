"""Apply the plan written by ``pre-migrate.py`` (ADR-023).

For every register with several cash payment methods: the one whose tender
currency is the register currency (else the first one that is not in a foreign
currency) survives as "the cash method" and takes the
currencies of the others in ``currency_ids``; its cross journals by currency
become ``pos.payment.method.currency`` records; the payments of the old
methods move to it with the currency they were made in; the old methods are
archived and leave the register.

Foreign bank methods (Zelle) keep their identity: they only gain the currency
and its cross journals.

A 19 payment of a foreign method knew only its alternate amount
(``foreign_amount``, in the foreign currency of the company). When the method
was in that currency (USD) it is what the customer handed over, so it becomes
``amount_currency``. Odoo 19 valued a method in any other currency (EUR) in the
alternate currency too, so the euros are not recorded anywhere: they are
re-derived from the local amount with the rate of that currency on the day of
the payment. Payments of the method in Bs keep the local amount only, as in
Odoo 19. In a register in another currency the Bs handed over are the company
currency: they are derived from the rate of the order here, and
``binaural_pos_multicurrency`` replaces them with the exact ``tender_amount``
of Odoo 19.

The cross moves of Odoo 19 follow the payments (``_carry_crosses``): in Odoo 20
the real journal of a cross comes from its method and its currency, which Odoo 19
did not record.

The plan table stays for ``l10n_ve_pos_igtf`` (``apply_igtf`` of each merged
method and currency) and ``l10n_ve_pos_mf`` (fiscal printer code); ``end-migrate.py``
drops it once every module has been updated.
"""
import logging

_logger = logging.getLogger(__name__)


def _carry_crosses(cr):
    """Give the cross moves of Odoo 19 the method and the currency that lead to
    their real journal (``pos.payment.method.currency``). Without them, posting a
    draft, or posting again a cross that went back to draft, leaves the real
    journal without its statement line.

    A cross of a merged method moves to the surviving one, if its settings for
    that currency kept the journal the cross was made with. The rest stay in
    their own method, which gets the settings with its own journals: two old
    methods of the same currency with different journals, a method collected in
    a third currency (``tender_currency_id``) and a method that was in no
    register. Only for methods out of every register: nothing changes in the
    ones that still take payments.
    """
    cr.execute(
        """
        UPDATE account_move move
           SET pos_cross_payment_method_id = plan.keeper_id,
               pos_cross_currency_id = plan.currency_id
          FROM (
                SELECT DISTINCT ON (old_id) old_id, keeper_id, currency_id, cross_journal
                  FROM l10n_ve_pos_method_merge
                 WHERE currency_id IS NOT NULL
                 ORDER BY old_id, id
               ) plan
          JOIN pos_payment_method_currency setting
            ON setting.payment_method_id = plan.keeper_id
           AND setting.currency_id = plan.currency_id
         WHERE move.pos_cross_payment_method_id = plan.old_id
           AND move.pos_cross_currency_id IS NULL
           AND setting.cross_journal IS NOT DISTINCT FROM plan.cross_journal
        """
    )
    carried = cr.rowcount
    cr.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'pos_payment_method'"
    )
    columns = {row[0] for row in cr.fetchall()}
    if {"is_foreign_currency", "cross_journal", "cross_account_journal"} <= columns:
        tender = "method.tender_currency_id" if "tender_currency_id" in columns else "NULL"
        cr.execute(
            f"""
            SELECT method.id,
                   COALESCE({tender}, journal.currency_id,
                            CASE WHEN method.is_foreign_currency
                                 THEN company.foreign_currency_id
                                 ELSE company.currency_id END),
                   method.cross_journal, method.cross_account_journal, method.company_id
              FROM pos_payment_method method
              JOIN account_journal journal ON journal.id = method.cross_journal
              JOIN res_company company ON company.id = journal.company_id
             WHERE EXISTS (
                   SELECT 1 FROM account_move move
                    WHERE move.pos_cross_payment_method_id = method.id
                      AND move.pos_cross_currency_id IS NULL)
               AND NOT EXISTS (
                   SELECT 1 FROM pos_config_pos_payment_method_rel rel
                    WHERE rel.pos_payment_method_id = method.id)
            """
        )
        for method, currency, cross, cross_account, company in cr.fetchall():
            cr.execute(
                """
                INSERT INTO pos_payment_method_res_currency_rel
                    (pos_payment_method_id, res_currency_id)
                VALUES (%s, %s) ON CONFLICT DO NOTHING
                """,
                (method, currency),
            )
            cr.execute(
                """
                INSERT INTO pos_payment_method_currency
                    (payment_method_id, currency_id, company_id, cross_journal,
                     cross_account_journal, create_uid, write_uid, create_date,
                     write_date)
                VALUES (%s, %s, %s, %s, %s, 1, 1, now(), now())
                ON CONFLICT (payment_method_id, currency_id) DO NOTHING
                """,
                (method, currency, company, cross, cross_account),
            )
            cr.execute(
                "UPDATE account_move SET pos_cross_currency_id = %s "
                "WHERE pos_cross_payment_method_id = %s AND pos_cross_currency_id IS NULL",
                (currency, method),
            )
            carried += cr.rowcount
    _logger.info("l10n_ve_pos: %s cross moves carried to their currency settings", carried)


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT to_regclass('l10n_ve_pos_method_merge')")
    if not cr.fetchone()[0]:
        return
    cr.execute(
        """
        SELECT id, config_id, keeper_id, old_id, currency_id, cross_journal,
               cross_account_journal
          FROM l10n_ve_pos_method_merge
         WHERE NOT done
         ORDER BY id
        """
    )
    plan = cr.fetchall()
    if not plan:
        return
    cr.execute(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'account_payment' AND column_name = 'pos_payment_method_id'"
    )
    has_account_payment = bool(cr.fetchone())
    for plan_id, config_id, keeper, old, currency, cross, cross_account in plan:
        merged = keeper != old
        if currency:
            cr.execute(
                """
                INSERT INTO pos_payment_method_res_currency_rel
                    (pos_payment_method_id, res_currency_id)
                VALUES (%s, %s) ON CONFLICT DO NOTHING
                """,
                (keeper, currency),
            )
            cr.execute(
                """
                INSERT INTO pos_payment_method_currency
                    (payment_method_id, currency_id, company_id, cross_journal,
                     cross_account_journal, create_uid, write_uid, create_date,
                     write_date)
                SELECT %s, %s, m.company_id, %s, %s, 1, 1, now(), now()
                  FROM pos_payment_method m WHERE m.id = %s
                ON CONFLICT (payment_method_id, currency_id) DO UPDATE
                   SET cross_journal = COALESCE(EXCLUDED.cross_journal, pos_payment_method_currency.cross_journal),
                       cross_account_journal = COALESCE(EXCLUDED.cross_account_journal, pos_payment_method_currency.cross_account_journal)
                """,
                (keeper, currency, cross, cross_account, keeper),
            )
            cr.execute(
                """
                SELECT company.foreign_currency_id = %s
                  FROM pos_payment_method method
                  JOIN res_company company ON company.id = method.company_id
                 WHERE method.id = %s
                """,
                (currency, keeper),
            )
            is_alternate = bool((cr.fetchone() or [False])[0])
            cr.execute(
                """
                SELECT company.currency_id = %s
                  FROM pos_payment_method method
                  JOIN res_company company ON company.id = method.company_id
                 WHERE method.id = %s
                """,
                (currency, keeper),
            )
            is_company = bool((cr.fetchone() or [False])[0])
            cr.execute(
                """
                UPDATE pos_payment payment
                   SET payment_method_id = %(keeper)s,
                       foreign_currency_id = %(currency)s,
                       amount_currency = CASE WHEN %(is_alternate)s
                           THEN payment.foreign_amount
                           WHEN %(is_company)s
                           THEN ROUND((payment.amount / NULLIF((
                               SELECT pos_order.currency_rate FROM pos_order
                                WHERE pos_order.id = payment.pos_order_id), 0))::numeric, 2)
                           ELSE ROUND((payment.amount * COALESCE((
                               SELECT rate.rate
                                 FROM res_currency_rate rate
                                WHERE rate.currency_id = %(currency)s
                                  AND rate.company_id = payment.company_id
                                  AND rate.name <= payment.payment_date::date
                                ORDER BY rate.name DESC
                                LIMIT 1), 0))::numeric, 2)
                       END
                 WHERE payment.payment_method_id = %(old)s
                   AND payment.foreign_currency_id IS NULL
                """,
                {
                    "keeper": keeper,
                    "currency": currency,
                    "old": old,
                    "is_alternate": is_alternate,
                    "is_company": is_company,
                },
            )
        elif merged:
            cr.execute(
                "UPDATE pos_payment SET payment_method_id = %s WHERE payment_method_id = %s",
                (keeper, old),
            )
        if merged:
            if has_account_payment:
                cr.execute(
                    "UPDATE account_payment SET pos_payment_method_id = %s "
                    "WHERE pos_payment_method_id = %s",
                    (keeper, old),
                )
            cr.execute(
                "DELETE FROM pos_config_pos_payment_method_rel "
                "WHERE pos_payment_method_id = %s",
                (old,),
            )
            cr.execute(
                "UPDATE pos_payment_method SET active = FALSE WHERE id = %s", (old,)
            )
        cr.execute(
            "INSERT INTO pos_config_pos_payment_method_rel "
            "(pos_config_id, pos_payment_method_id) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING",
            (config_id, keeper),
        )
        cr.execute("UPDATE l10n_ve_pos_method_merge SET done = TRUE WHERE id = %s", (plan_id,))
    _carry_crosses(cr)
    _logger.info("l10n_ve_pos: merged %s cash/foreign payment method entries", len(plan))
