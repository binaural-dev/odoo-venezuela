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

    Después saca de la cola de TFHKA las facturas de diarios de otra imprenta.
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

    # Facturas de otra imprenta que ya estaban en la cola: se enviarían a TFHKA
    # o, en error, detendrían su diario. Corre después de asignar los diarios:
    # uno digital que siga sin ser de TFHKA es de otra imprenta. Se deja fuera
    # la que quedó en 'processing' con una emisión exitosa en el log: TFHKA ya
    # la emitió y el cron la recupera como digitalizada.
    cr.execute(
        """
        UPDATE account_move am
        SET tfhka_digitalization_state = 'not_applicable',
            tfhka_digitalization_error = NULL
        FROM account_journal aj
        WHERE am.journal_id = aj.id
          AND aj.digital_invoice = true
          AND aj.digital_invoice_provider IS DISTINCT FROM 'tfhka'
          AND am.is_digitalized IS NOT TRUE
          AND am.tfhka_digitalization_state IN ('queued', 'processing', 'error', 'data_error')
          AND NOT (
                am.tfhka_digitalization_state = 'processing'
                AND EXISTS (
                    SELECT 1 FROM tfhka_api_log log
                    WHERE log.res_model = 'account.move'
                      AND log.res_id = am.id
                      AND log.endpoint = '/Emision'
                      AND log.success = true
                )
          )
        """
    )
    _logger.info(
        "l10n_ve_invoice_digital: %s factura(s) de otra imprenta retirada(s) de la cola de TFHKA.",
        cr.rowcount,
    )
