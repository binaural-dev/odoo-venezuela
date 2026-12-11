import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

BATCH_SIZE = 1000


def _stale_lines_domain(company):
    """Reconciled lines of the company, outside locked periods, whose stored foreign
    residual is not zero. Same period rule as the other data migrations:
    only moves strictly after `tax_lock_date` / `fiscalyear_lock_date` are touched."""
    domain = [
        ('company_id', '=', company.id),
        ('parent_state', '=', 'posted'),
        ('reconciled', '=', True),
        '|',
        ('foreign_amount_residual', '!=', 0.0),
        ('foreign_amount_residual_currency', '!=', 0.0),
    ]
    if company.tax_lock_date:
        domain.append(('date', '>', company.tax_lock_date))
    if company.fiscalyear_lock_date:
        domain.append(('date', '>', company.fiscalyear_lock_date))
    return domain


def migrate(cr, version):
    """Zero the foreign residual of lines that are already fully reconciled (ticket 15971).

    `AccountMoveLine._compute_foreign_amount_residual` now returns 0 for a reconciled
    line, but a stored computed field is not recomputed when only its compute changes,
    so invoices paid before the update (typically at a different rate than the
    invoice) keep a leftover `foreign_amount_residual(_currency)`. The ORM compute
    itself is re-run on those lines, so this step can never disagree with the model.
    Not reconciled lines keep their value (the compute is unchanged for them) and
    locked periods are never touched.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    Line = env['account.move.line']
    fields_to_compute = [
        Line._fields['foreign_amount_residual'],
        Line._fields['foreign_amount_residual_currency'],
    ]
    companies = env['res.company'].search([('currency_foreign_id', '!=', False)])
    for company in companies:
        line_ids = Line.with_context(active_test=False).search(_stale_lines_domain(company)).ids
        _logger.info("foreign_amount_residual of reconciled lines for %s: %s to recompute",
                     company.name, len(line_ids))
        for start in range(0, len(line_ids), BATCH_SIZE):
            lines = Line.browse(line_ids[start:start + BATCH_SIZE])
            for field in fields_to_compute:
                env.add_to_compute(field, lines)
            env.flush_all()
            env.invalidate_all()

        # NULL residuals: the ORM reads NULL as 0.0, sees no change against the
        # compute result (0.0 for a reconciled line) and skips the write, so they
        # are set to 0.0 directly -- the exact value the compute gives them.
        query = """UPDATE account_move_line
                      SET foreign_amount_residual = 0.0,
                          foreign_amount_residual_currency = 0.0
                    WHERE company_id = %s
                      AND parent_state = 'posted'
                      AND reconciled
                      AND (foreign_amount_residual IS NULL
                           OR foreign_amount_residual_currency IS NULL)"""
        params = [company.id]
        for lock_date in (company.tax_lock_date, company.fiscalyear_lock_date):
            if lock_date:
                query += " AND date > %s"
                params.append(lock_date)
        cr.execute(query, params)
        _logger.info("NULL foreign_amount_residual of reconciled lines for %s: %s zeroed",
                     company.name, cr.rowcount)
        env.invalidate_all()
