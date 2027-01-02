def post_init_hook(env):
    """Loans that existed before the module keep the standard flow: installing it computes an
    alternate currency for them, which would turn their entries into multicurrency ones.

    Written in SQL because the ORM forbids changing the currencies of a computed plan.
    """
    env.cr.execute("UPDATE account_loan SET alternate_currency_id = NULL WHERE state != 'draft'")
    env["account.loan"].invalidate_model()
