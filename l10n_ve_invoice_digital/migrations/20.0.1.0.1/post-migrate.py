import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Asigna ``digital_invoice_provider = 'tfhka'`` a los diarios digitales
    existentes de compañías TFHKA.

    Antes de este cambio TFHKA y otras imprentas (p. ej. Unidigital) compartían
    ``account_journal.digital_invoice`` sin saber de quién era cada diario.
    Se omiten los diarios que parecen de Unidigital (``unidigital_serie_id``
    asignado, si ese módulo está instalado): esos deben quedar sin proveedor
    hasta que ``binaural_unidigital`` asigne el suyo.
    """
    if not version:
        return

    cr.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'account_journal' AND column_name = 'unidigital_serie_id'
        """
    )
    skip_unidigital = (
        "AND aj.unidigital_serie_id IS NULL" if cr.fetchone() else ""
    )
    cr.execute(
        f"""
        UPDATE account_journal aj
        SET digital_invoice_provider = 'tfhka'
        FROM res_company rc
        WHERE aj.company_id = rc.id
          AND aj.digital_invoice = true
          AND aj.digital_invoice_provider IS NULL
          AND rc.invoice_digital_tfhka = true
          {skip_unidigital}
        """
    )
    _logger.info(
        "l10n_ve_invoice_digital: %s diario(s) digital(es) asignado(s) a TFHKA.",
        cr.rowcount,
    )
