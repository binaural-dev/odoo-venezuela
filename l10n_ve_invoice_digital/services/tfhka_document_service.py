import json
import logging
import re

from psycopg2.errors import UniqueViolation

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero, html2plaintext

from ..utils import status_message
from .tfhka_client import TFHKA_ENDPOINTS
from .tfhka_service_base import TfhkaDataError

_logger = logging.getLogger(__name__)

# Monedas que Odoo puede tener configuradas para el bolívar.
VES_CURRENCY_NAMES = ("VEF", "VES")

# Grupos de impuestos que TFHKA reporta como exentos.
EXEMPT_TAX_GROUPS = ("Exento", "IVA 0%")

# Antigüedad máxima (en días, respecto a hoy) con la que una factura puede
# digitalizarse. Pasado este límite se rechaza localmente en vez de dejar
# que TFHKA emita un documento fiscal con una fecha arbitrariamente atrasada
# (HD-15696).
TFHKA_MAX_INVOICE_AGE_DAYS = 45

# Mapeo de grupo de impuesto de Odoo -> código/alícuota de TFHKA.
TFHKA_TAX_CODE = {
    "IVA 8%": "R",
    "IVA 16%": "G",
    "IVA 31%": "A",
    "Exento": "E",
    "IVA 0%": "E",
}
TFHKA_TAX_RATE = {
    "IVA 8%": "8.0",
    "IVA 16%": "16.0",
    "IVA 31%": "31.0",
    "Exento": "0.0",
    "IVA 0%": "0.0",
    "3.0 %": "3.0",
}


class TfhkaDocumentService(models.AbstractModel):
    """Arma y envía los documentos de venta (factura/NC/ND) a TFHKA.

    Paralelo a ``unidigital.document.service``: métodos ``_prepare_*``/``_get_*``
    que construyen cada sección del payload a partir de la factura, un
    ``_prepare_document_payload`` que compone todo y un ``send_document`` que
    orquesta el envío. El transporte HTTP lo hace ``tfhka.api.client``
    (``emit`` / ``query_numbering`` / ``get_last_document_number``), al que la
    compañía se pasa explícita. Extensible vía los hooks
    ``_prepare_extra_header_values`` (se mezcla en ``encabezado``) y
    ``_prepare_extra_payload_values`` (se mezcla en la raíz de
    ``documentoElectronico``).
    """

    _name = "tfhka.document.service"
    _inherit = "tfhka.service.base"
    _description = "TFHKA Document Service"

    # ------------------------------------------------------------------
    # Tipo de documento / serie
    # ------------------------------------------------------------------

    def _get_document_type(self, invoice):
        document_type = ""
        if invoice.move_type == "out_invoice":
            document_type = "03" if invoice.debit_origin_id else "01"
        elif invoice.move_type == "out_refund" and invoice.reversed_entry_id:
            document_type = "02"
        return document_type

    def _get_series(self, invoice):
        series = ""
        if invoice.company_id.group_sales_invoicing_series and invoice.journal_id.series_correlative_sequence_id:
            if invoice.journal_id.sequence_id and invoice.journal_id.sequence_id.prefix:
                series = re.sub(r'[^a-zA-Z0-9]', '', invoice.journal_id.sequence_id.prefix)
            else:
                raise TfhkaDataError(_("The selected series is not configured"))
        return series

    # ------------------------------------------------------------------
    # Orquestación
    # ------------------------------------------------------------------

    def send_document(self, invoice):
        invoice.ensure_one()
        if not invoice.company_id.invoice_digital_tfhka:
            return

        document_type = self._get_document_type(invoice)
        if not document_type:
            return

        series = self._get_series(invoice)

        company = invoice.company_id
        client = self.env["tfhka.api.client"]

        client.query_numbering(company, series, origin=invoice)

        registered, last = self._resolve_unconfirmed_emission(invoice, document_type, series)
        if registered:
            return

        # Secuencia: si la factura pertenece a un lote (tfhka.batch.service ya
        # reservó su número vía /AsignarNumeraciones), se usa ese número tal
        # cual -- no se vuelve a preguntar "último + 1", porque eso rompería
        # el rango reservado si otra factura de la misma serie se procesó
        # entre medio. Fuera de un lote, el comportamiento es el de siempre:
        # en modo "pago primero" se usa el correlativo local de Odoo; en el
        # modo normal SIEMPRE se ADOPTA el correlativo de The Factory (último
        # + 1) y luego se sincroniza el diario.
        if invoice.tfhka_batch_document_number:
            document_number = invoice.tfhka_batch_document_number
        elif company.digitalization_with_payment_tfhka:
            document_number = invoice.sequence_number
        else:
            if last is None:
                last = client.get_last_document_number(company, document_type, series, origin=invoice)
            try:
                last = int(last)
            except (ValueError, TypeError):
                last = 0
            # last == 0 significa que la imprenta no devolvió un número (serie
            # sin documentos previos o 203+validaciones) -- no asumir que el
            # siguiente es el 1, sino respetar el correlativo que Odoo ya le
            # asignó a esta factura. Si ya se envió sin respuesta, se repite ese
            # mismo número: TFHKA rechaza un duplicado, no un número nuevo.
            document_number = last + 1 if last else (
                invoice.tfhka_sent_number or invoice.sequence_number or 1
            )

        document_number = str(document_number)

        return self.generate_document_data(invoice, document_number, document_type, series)

    def generate_document_data(self, invoice, document_number, document_type, series):
        currency_context = self._get_currency_context(invoice)

        document_identification = self._prepare_identification(
            invoice, document_type, document_number, series, currency_context
        )
        seller = self._get_seller(invoice)
        buyer = self._get_fiscal_party(invoice)
        totals, foreign_totals = self._prepare_totals(invoice, currency_context)
        details_items = self._prepare_detail_lines(invoice, currency_context)
        additional_information = self._prepare_additional_information(invoice)
        dispatch_guide_reference = self._get_dispatch_guide_reference(invoice)
        additional_flags = self._prepare_additional_flags(invoice)

        payload = {
            "documentoElectronico": {
                "encabezado": {
                    "identificacionDocumento": document_identification,
                    "comprador": buyer,
                    "totales": totals,
                },
                "detallesItems": details_items,
            }
        }

        if seller:
            payload["documentoElectronico"]["encabezado"]["vendedor"] = seller
        if foreign_totals:
            payload["documentoElectronico"]["encabezado"]["totalesOtraMoneda"] = foreign_totals
        if additional_flags:
            payload["documentoElectronico"]["encabezado"]["banderasAdicionales"] = additional_flags
        payload["documentoElectronico"]["encabezado"].update(
            self._prepare_extra_header_values(invoice, currency_context)
        )
        if additional_information:
            payload["documentoElectronico"]["infoAdicional"] = additional_information
        if dispatch_guide_reference:
            payload["documentoElectronico"]["FacturaGuia"] = dispatch_guide_reference

        payload["documentoElectronico"].update(self._prepare_extra_payload_values(invoice))
        _logger.info("Payload: %s", payload)
        response = self._emit_once(invoice, payload, document_number, document_type, series)

        if response:
            self._register_success(invoice, response, document_number)
            return

    def _register_success(self, invoice, response, document_number):
        # Atómico: o queda registrado completo o no queda nada.
        with invoice.env.cr.savepoint():
            document_number = self._get_issued_number(invoice, response, document_number)
            invoice.is_digitalized = True
            invoice.tfhka_document_number = str(document_number) if document_number else False
            invoice.message_post(
                body=status_message(_("Document successfully digitized"), "success"),
                message_type='comment',
            )
            num_control_tfhka = response.get("resultado").get("numeroControl")
            invoice.correlative = num_control_tfhka

            # Sincronización de secuencia: si se adoptó el correlativo de The Factory
            # (modo normal) y difiere del de Odoo, se avanza el diario y se renombra
            # la factura al número asignado por The Factory.
            company = invoice.company_id
            if (
                not company.digitalization_with_payment_tfhka
                and str(invoice.sequence_number) != str(document_number)
            ):
                try:
                    # Savepoint propio: si falla, la transacción sigue usable y el
                    # documento, ya emitido, queda registrado.
                    with invoice.env.cr.savepoint():
                        number = int(document_number)
                        self._rename_to_factory_number(invoice, self._get_document_name(invoice, number))
                        self._sync_journal_sequence(invoice, number)
                except Exception as error:
                    _logger.error("No se pudo sincronizar la secuencia del diario TFHKA: %s", error)
                    invoice.message_post(
                        body=_(
                            "Issued by TFHKA with number %(number)s, but the document could not be "
                            "renamed in Odoo: %(error)s"
                        ) % {"number": document_number, "error": error},
                    )

        self._send_digitalization_email(invoice)

    def _send_digitalization_email(self, invoice):
        """Envía el aviso de documento digitalizado (plantilla propia de
        Odoo), con el PDF ya digitalizado adjunto -- obtenido en el momento,
        nunca guardado en el propio documento.

        Se salta si ``notify_email_tfhka`` está activo: en ese caso ya le
        pedimos a The Factory HKA que notifique al cliente
        (``"notificar": "Si"`` en el payload, ver
        ``tfhka.service.base._get_fiscal_party``), así que mandar este
        también duplicaría el correo.

        Se llama desde dentro del cron de la cola de digitalización (ver
        ``tfhka.digitalization.mixin._tfhka_process_digitalization``): un
        fallo aquí (SMTP no configurado, plantilla borrada, el PDF no se pudo
        descargar, etc.) nunca debe hacer que ese método marque el documento
        como 'error' -- la digitalización en sí ya fue exitosa en este punto,
        así que cualquier problema de envío queda solo registrado en el
        chatter, sin propagar la excepción.
        """
        if invoice.company_id.notify_email_tfhka:
            return

        template = self.env.ref(
            "l10n_ve_invoice_digital.mail_template_tfhka_digitalization_notification",
            raise_if_not_found=False,
        )
        if not template:
            return

        email_values = {"tfhka_digitalization_email": True}
        attachment = self._fetch_digitalized_document(invoice)
        if attachment:
            email_values["attachments"] = [attachment]

        try:
            # force_send=False: solo crea el mail.mail (queda en 'outgoing',
            # sin scheduled_date) en vez de enviarlo de una vez -- lo despacha
            # el cron nativo "Mail: Email Queue Manager"
            # (mail.ir_cron_mail_scheduler_action), respetando su frecuencia y
            # batch_size configurados en vez de saturar el servidor SMTP con
            # un envío síncrono por cada documento que el cron de TFHKA
            # digitaliza.
            template.send_mail(invoice.id, force_send=False, email_values=email_values)
        except Exception as error:
            _logger.error(
                "TFHKA: no se pudo enviar el correo de digitalización para %s #%s: %s",
                invoice._name, invoice.id, error,
            )
            invoice.message_post(
                body=_("Could not send the digitalization notification email: %s") % error,
            )

    def _fetch_digitalized_document(self, invoice):
        """POST /DescargaArchivo -- trae el PDF ya digitalizado (campo
        ``archivo``, base64) para adjuntarlo al correo de aviso. Devuelve
        ``(nombre_archivo, contenido_base64)`` o ``None`` si falla: un fallo
        aquí no debe impedir que el correo se mande (se manda sin adjunto),
        ya que la digitalización en sí ya fue exitosa.
        """
        try:
            document_type = self._get_document_type(invoice)
            series = self._get_series(invoice)
            document_number = invoice._get_tfhka_document_number()
            response = self.env["tfhka.api.client"].download_document(
                invoice.company_id, document_type, document_number, series=series, origin=invoice,
            )
            archivo = response.get("archivo") if response else None
            if not archivo:
                return None
            return (f"{document_number}.pdf", archivo.encode())
        except Exception as error:
            _logger.error(
                "TFHKA: no se pudo descargar el documento digitalizado para %s #%s: %s",
                invoice._name, invoice.id, error,
            )
            return None

    def _rename_to_factory_number(self, invoice, name):
        """Pone a ``invoice`` el nombre del número que asignó TFHKA.

        Con diarios que comparten numeración, ese nombre puede tenerlo otro
        documento del mismo diario que aún espera por TFHKA. Como ese recibirá
        su número al emitirse, se intercambian los nombres. A un documento
        confirmado que no está en la cola (p. ej. anterior a la imprenta
        digital) nunca se le cambia el número. Si el índice único de la base
        no admite repetirlo (según la versión de ``l10n_ve_accountant`` puede
        admitirlo entre clientes distintos), se levanta ``UserError`` y el
        número emitido queda solo en ``tfhka_document_number``.
        """
        holder = invoice.search([
            ("journal_id", "=", invoice.journal_id.id),
            ("name", "=", name),
            ("id", "!=", invoice.id),
            ("state", "!=", "cancel"),
        ]).filtered(
            lambda move: move.state == "draft"
            or (not move.is_digitalized and move.tfhka_digitalization_state in ("queued", "error", "data_error"))
        ).sorted(lambda move: (move.state != "posted", move.partner_id != invoice.partner_id))[:1]
        previous = invoice.name
        if holder:
            holder.name = "%s-%s" % (name, holder.id)
            holder.flush_recordset(["name"])
        try:
            invoice.name = name
            invoice.flush_recordset(["name"])
        except UniqueViolation as error:
            raise UserError(
                _("%(name)s is already the number of another confirmed document.") % {"name": name}
            ) from error
        if not holder:
            return
        holder.name = previous
        holder.flush_recordset(["name"])
        holder.message_post(
            body=_(
                "Renamed from %(old)s to %(new)s: TFHKA assigned %(old)s to another document. "
                "This one will take its number when it is issued."
            ) % {"old": name, "new": previous},
        )

    def _sync_journal_sequence(self, invoice, number):
        """Deja la secuencia en el número que sigue al de TFHKA, sin volver
        sobre números que ya usa algún documento: una factura recuperada tarde
        puede tener un número menor que otras ya registradas."""
        highest = invoice.search([
            ("journal_id", "in", invoice._tfhka_sibling_sequence_journals().ids),
            ("sequence_prefix", "=", invoice.sequence_prefix),
        ], order="sequence_number desc", limit=1)
        field = self._get_sequence_field(invoice)
        invoice.journal_id.sudo().write({field: max(number, highest.sequence_number) + 1})

    def _get_sequence_field(self, invoice):
        if invoice.move_type == "out_refund":
            return "refund_sequence_number_next"
        return "sequence_number_next"

    def _get_document_name(self, invoice, number):
        journal = invoice.journal_id
        sequence = (
            journal.refund_sequence_id
            if invoice.move_type == "out_refund" and journal.refund_sequence_id
            else journal.sequence_id
        )
        # get_next_char interpola prefijo y sufijo (p. ej. %(range_year)s) y
        # aplica el padding real de la secuencia -- no avanza el contador, solo
        # formatea el número que ya se decidió adoptar de The Factory.
        return sequence.get_next_char(number)

    def _prepare_extra_payload_values(self, invoice):
        """Hook de extensión: valores extra del payload. Por defecto vacío."""
        return {}

    def _prepare_extra_header_values(self, invoice, ctx):
        """Hook de extensión: valores extra para encabezado. Por defecto vacío."""
        return {}

    def _prepare_additional_flags(self, invoice):
        """Prepara la sección de banderas adicionales del encabezado (sección 5.1.8).

        Devuelve un diccionario con las banderas adicionales del documento:
        * ``esLote``: Boolean indicando si forma parte de una emisión por lotes.
          Solo es ``True`` cuando la factura fue asignada a un lote por
          ``tfhka.batch.service`` (``tfhka_batch_ref`` poblado); una factura
          digitalizada individualmente sigue reportando ``False``.
        """
        return {
            "esLote": bool(invoice.tfhka_batch_ref),
        }

    # ------------------------------------------------------------------
    # Contexto de moneda
    # ------------------------------------------------------------------

    def _get_document_foreign_currency(self, invoice):
        """Divisa en juego para esta factura, o un recordset vacío si no hay.

        ``account_invoice_pricelist`` fuerza ``currency_id`` a la moneda de la
        tarifa, así que la moneda de la factura ES la de la tarifa. Se cae a
        ``_get_pricelist_currency`` (misma cadena que usa el modelo para el
        dominio de ``line_currency_id``) para registros sin tarifa.

        Fallback final: ``line_currency_id``. Cubre el modo pago-primero donde
        la tarifa está en la moneda base pero el usuario eligió una divisa en
        el selector (activado por un pago en divisa conciliado). En ese caso ni
        ``currency_id`` ni ``_get_pricelist_currency`` difieren de la base, así
        que la única fuente de verdad es la elección explícita del campo.
        """
        base_currency = invoice.company_id.currency_id
        if invoice.currency_id and invoice.currency_id != base_currency:
            return invoice.currency_id
        pricelist_currency = invoice._get_pricelist_currency()
        if pricelist_currency and pricelist_currency != base_currency:
            return pricelist_currency
        # Modo pago-primero: tarifa en moneda base, divisa viene de line_currency_id.
        if invoice.line_currency_id and invoice.line_currency_id != base_currency:
            return invoice.line_currency_id
        return self.env["res.currency"]

    def _get_currency_context(self, invoice):
        """Resuelve en qué moneda va cada bloque del documento.

        Devuelve:

        * ``document_currency``: moneda del encabezado (``moneda``) y de
          ``detallesItems``. With ``multi_currency_invoice`` enabled it's the
          chosen ``line_currency_id``; without the flag it's ALWAYS the
          bolívar, regardless of the invoice's or the pricelist's currency --
          ``multi_currency_invoice`` is the sole switch for whether the
          document reports more than one currency.
        * ``totals_currency``: moneda del bloque ``totales``. SIEMPRE el bolívar
          (la moneda base de la compañía), porque el SENIAT exige los totales
          del documento en moneda nacional independientemente de la moneda de
          emisión.
        * ``alt_currency``: moneda del bloque ``totalesOtraMoneda``. SIEMPRE la
          divisa (la moneda distinta del bolívar que interviene en el
          documento); vacío cuando el documento es solo en bolívares y por lo
          tanto no hay segunda moneda que reportar.
        * ``rate``: bolívares por unidad de divisa, el ``tipoCambio``.

        Se equipara la moneda base de la compañía con el bolívar, igual que el
        resto del servicio (``totalIGTF_VES``, ``_convert_amount``): en una
        compañía venezolana ``company_id.currency_id`` es VES/VEF.
        """
        invoice.ensure_one()
        base_currency = invoice.company_id.currency_id
        foreign_currency = self._get_document_foreign_currency(invoice)
        empty_currency = self.env["res.currency"]

        if invoice.multi_currency_invoice:
            if not foreign_currency:
                raise TfhkaDataError(
                    _(
                        "This invoice is flagged as multi-currency but its pricelist is "
                        "in the company base currency (%(currency)s), so there is no "
                        "second currency to report."
                    )
                    % {"currency": base_currency.name}
                )
            if not invoice.line_currency_id:
                raise TfhkaDataError(
                    _(
                        "This invoice is flagged as multi-currency but no 'Line Currency' "
                        "has been selected."
                    )
                )
            document_currency = invoice.line_currency_id
        else:
            # Without multi-currency, the document is digitalized entirely
            # in the base currency (VES), regardless of the invoice's or the
            # pricelist's currency -- same criterion as
            # unidigital.document_service (the design precedent TFHKA
            # replicated): multi_currency_invoice is the sole switch for
            # whether the document reports more than one currency.
            document_currency = base_currency

        # totales -> bolívares; totalesOtraMoneda -> la divisa. No depende de
        # cuál sea la moneda del encabezado.
        #
        # Fallback: sin divisa detectada arriba (currency_id/tarifa/línea
        # coinciden con la base) pero la compañía SÍ es bolívares y la
        # factura trae su propio foreign_currency_id con una tasa real
        # (foreign_rate distinto de cero, poblado en toda factura VE con
        # conversión), esa es la divisa a reportar en totalesOtraMoneda. Solo
        # aplica con base bolívares: en compañías con base en divisa (USD)
        # ese mismo campo es la moneda "oficial" de reporte, no una segunda
        # moneda puntual de este documento.
        divisa_currency = foreign_currency
        if (
            not divisa_currency
            and base_currency.name in VES_CURRENCY_NAMES
            and invoice.foreign_currency_id
            and invoice.foreign_currency_id != base_currency
            and invoice.foreign_rate
        ):
            divisa_currency = invoice.foreign_currency_id

        totals_currency = base_currency
        alt_currency = (
            divisa_currency
            if self._should_report_foreign_totals(invoice, divisa_currency)
            else empty_currency
        )

        rate = (
            self._resolve_foreign_rate(invoice, divisa_currency)
            if divisa_currency
            else 1.0
        )

        self._check_currency_codes(document_currency | totals_currency | alt_currency)

        return {
            "multi_currency": bool(alt_currency),
            "document_currency": document_currency,
            "totals_currency": totals_currency,
            "alt_currency": alt_currency,
            "foreign_currency": divisa_currency,
            "rate": rate,
        }

    def _resolve_foreign_rate(self, invoice, foreign_currency):
        """Bolívares que vale una unidad de ``foreign_currency`` en esta factura.

        Si coincide con la moneda extranjera de la compañía O con la propia
        de la factura (``invoice.foreign_currency_id``, que puede diferir de
        la de la compañía) se reutiliza ``invoice.foreign_rate``, que ya
        respeta la tasa fijada a mano para ESTE documento. Para cualquier
        otra divisa (p. ej. EUR con la compañía en USD) se busca en la tabla
        de tasas a la fecha del documento, igual que hace
        ``binaural_unidigital._resolve_foreign_rate``.
        """
        company = invoice.company_id
        if foreign_currency == invoice.foreign_currency_id or (
            company.foreign_currency_id and foreign_currency == company.foreign_currency_id
        ):
            return invoice.foreign_rate or 1.0

        rate_date = invoice.invoice_date_display or invoice.invoice_date or invoice.date or fields.Date.today()
        rate_values = (
            self.env["res.currency.rate"]
            .with_company(company)
            .compute_rate(foreign_currency.id, rate_date)
        )
        rate = rate_values.get("foreign_rate")
        if not rate:
            raise TfhkaDataError(
                _(
                    "No %(currency)s exchange rate found for %(date)s. Please configure "
                    "the currency rate before digitalizing this document."
                )
                % {"currency": foreign_currency.name, "date": rate_date}
            )
        return rate

    def _check_currency_codes(self, currencies):
        """Exige ``code_tfhka`` en toda moneda que vaya a viajar en el payload.

        Sin esto el documento sale con ``"moneda": false`` y The Factory lo
        rechaza sin explicar por qué; el campo se carga a mano en la ficha de la
        moneda y solo el bolívar viene sembrado.
        """
        missing = currencies.filtered(lambda currency: not currency.code_tfhka)
        if missing:
            raise TfhkaDataError(
                _(
                    "The currency %(currencies)s has no 'Code TFHKA' configured. Set it "
                    "in Accounting > Configuration > Currencies before digitalizing this "
                    "document."
                )
                % {"currencies": ", ".join(missing.mapped("name"))}
            )

    def _convert_amount(self, invoice, amount, from_currency, to_currency, rate):
        """Convierte entre la moneda base y una divisa usando ``rate``.

        ``rate`` son bolívares por unidad de divisa, la misma convención que
        ``foreign_rate`` y ``res.currency.rate.compute_rate``.
        """
        if not amount or from_currency == to_currency:
            return amount
        base_currency = invoice.company_id.currency_id
        if to_currency == base_currency:
            return amount * rate
        if from_currency == base_currency:
            return amount / rate if rate else amount
        return amount

    def _get_amount_in_currency(self, invoice, currency, ctx, amount, source_currency=None):
        """Lleva un importe de la moneda de la factura a ``currency``."""
        source_currency = source_currency or invoice.currency_id
        return self._convert_amount(invoice, amount, source_currency, currency, ctx["rate"])

    def _get_tax_totals_keys(self, invoice, currency):
        """Sufijos de ``tax_totals`` que expresan los importes en ``currency``.

        ``tax_totals`` publica tres juegos de claves y con ellos se cubre todo
        caso real sin convertir a mano:

        * ``*_amount_currency``          -> moneda de la factura (= tarifa)
        * ``base_amount``/``tax_amount`` -> moneda de la compañía (VES)
        * ``*_amount_foreign_currency``  -> ``move.foreign_currency_id``

        Devuelve ``None`` si ninguno aplica; el llamador convierte con la tasa.
        """
        if currency == invoice.currency_id:
            return "base_amount_currency", "tax_amount_currency", "total_amount_currency"
        if currency == invoice.company_id.currency_id:
            return "base_amount", "tax_amount", "total_amount"
        if currency == invoice.foreign_currency_id:
            return (
                "base_amount_foreign_currency",
                "tax_amount_foreign_currency",
                "total_amount_foreign_currency",
            )
        return None

    # ------------------------------------------------------------------
    # Secciones del payload
    # ------------------------------------------------------------------

    def _get_emission_datetime(self, record):
        """Ancla la emisión a la fecha/hora de la factura
        (``invoice_date_display_datetime``, ver ``l10n_ve_invoice``) en vez
        del momento real de la digitalización -- la digitalización es
        asíncrona (cola + cron, ver ``tfhka.digitalization.mixin``) y usar
        "ahora" hacía que, si corría después de medianoche respecto a la
        factura, TFHKA rechazara el documento por vencimiento y la tasa
        (que sí sale de la fecha de la factura) dejara de corresponder con la
        fecha del documento digitalizado (HD-15696).
        """
        if not record.invoice_date_display_datetime:
            raise TfhkaDataError(_("The invoice date is not defined."))
        return self._localize(record.invoice_date_display_datetime, record)

    def _prepare_identification(self, invoice, document_type, document_number, series, ctx=None):
        # Recordset vacío: el for de abajo ya devuelve None sin iterar, pero
        # _get_currency_context exige ensure_one() y rompería antes de llegar
        # ahí. Se salta el cómputo de ctx en ese caso puntual.
        ctx = ctx or (self._get_currency_context(invoice) if invoice else None)
        for record in invoice:
            now_local = self._get_emission_datetime(record)
            emission_time = now_local.strftime("%I:%M:%S %p").lower()
            emission_date = now_local.date()

            real_today = self._localize(fields.Datetime.now(), record).date()
            if (real_today - emission_date).days > TFHKA_MAX_INVOICE_AGE_DAYS:
                raise TfhkaDataError(
                    _(
                        "Cannot digitalize: the invoice date is more than "
                        "%(days)s days old."
                    )
                    % {"days": TFHKA_MAX_INVOICE_AGE_DAYS}
                )

            due_date_obj = record.invoice_date_due

            if due_date_obj:
                if due_date_obj >= emission_date:
                    due_date = due_date_obj.strftime("%d/%m/%Y")
                else:
                    raise TfhkaDataError(_("The expiration date cannot be less than the digitization date."))
            else:
                due_date = emission_date.strftime("%d/%m/%Y")

            emission_date = emission_date.strftime("%d/%m/%Y")
            affected_invoice_number = ""
            affected_invoice_date = ""
            affected_invoice_amount = ""
            affected_invoice_comment = record.ref if record.debit_origin_id or record.reversed_entry_id else ""
            affected_invoice_series = ""

            if record.debit_origin_id:
                affected_invoice_number = record.debit_origin_id._get_tfhka_document_number()

                affected_invoice_date = record.debit_origin_id.invoice_date.strftime("%d/%m/%Y") if record.debit_origin_id.invoice_date else ""

                if record.debit_origin_id.journal_id.series_correlative_sequence_id:
                    affected_invoice_series = record.debit_origin_id.journal_id.sequence_id.prefix if record.debit_origin_id.journal_id.sequence_id.prefix else ""

                affected_invoice_amount = self._get_affected_document_amount(
                    record.debit_origin_id, ctx
                )

                if record.ref and ',' in record.ref:
                    affected_invoice_comment = record.ref.split(',', 1)[1].strip()

            if record.reversed_entry_id:
                affected_invoice_number = record.reversed_entry_id._get_tfhka_document_number()

                affected_invoice_date = record.reversed_entry_id.invoice_date.strftime("%d/%m/%Y") if record.reversed_entry_id.invoice_date else ""

                if record.reversed_entry_id.journal_id.series_correlative_sequence_id:
                    affected_invoice_series = record.reversed_entry_id.journal_id.sequence_id.prefix if record.reversed_entry_id.journal_id.sequence_id.prefix else ""

                affected_invoice_amount = self._get_affected_document_amount(
                    record.reversed_entry_id, ctx
                )

                if record.ref and ',' in record.ref:
                    affected_invoice_comment = record.ref.split(',', 1)[1].strip()

            # O19: invoice_date_display es la fecha fiscal del documento
            # (invoice_date quedó reservada al cálculo de la tasa de cambio).
            if not record.invoice_date_display:
                raise TfhkaDataError(_("The invoice date is not defined."))

            # La moneda del encabezado es la del contexto, sin literales: cubre
            # VES, USD, EUR o cualquier otra moneda con code_tfhka cargado.
            currency_tfhka = ctx["document_currency"].code_tfhka

            return {
                "tipoDocumento": document_type,
                "numeroDocumento": document_number,
                "numeroPlanillaImportacion": "",
                "numeroExpedienteImportacion": "",
                "serieFacturaAfectada": affected_invoice_series,
                "numeroFacturaAfectada": affected_invoice_number,
                "fechaFacturaAfectada": affected_invoice_date,
                "montoFacturaAfectada": affected_invoice_amount,
                "comentarioFacturaAfectada": affected_invoice_comment,
                "regimenEspTributacion": "",
                "fechaEmision": emission_date,
                "fechaVencimiento": due_date,
                "horaEmision": emission_time,
                "tipoDePago": self._get_payment_type(invoice),
                "serie": series,
                "sucursal": "",
                "tipoDeVenta": "Interna",
                "moneda": currency_tfhka,
                "transaccionId": "",
                "urlPdf": ""
            }

    def _get_affected_document_amount(self, affected_document, ctx):
        """``montoFacturaAfectada`` de una NC/ND, en la moneda del documento.

        Es el total que se envió a la imprenta con el documento afectado. Sin
        ese registro se toma de su estado actual:

        Si el documento afectado tiene IGTF cobrado (``apply_igtf``), se toma
        su total CON IGTF, que es lo que el cliente pagó. Si no, su total sin
        más: ``l10n_ve_igtf`` publica ``amount_total_igtf`` también sin pagos
        en divisa, con un IGTF *sugerido* sobre todo el total, y la NC/ND
        reportaba un monto 3 % mayor que la factura (tarea 90430). Es el
        mismo criterio que ``_get_igtf_block``. 17.0 elegía la clave según la
        moneda de la compañía, con lo que una factura en divisa reportaba el
        monto afectado en bolívares.
        """
        document_currency = ctx["document_currency"]
        header = self._get_sent_header(affected_document)
        if header:
            totals, source_currency = self._get_sent_totals(header, affected_document, document_currency)
            amount = self._get_amount_in_currency(
                affected_document, document_currency, ctx,
                float(totals["totalAPagar"]), source_currency=source_currency,
            )
            return str(round(abs(amount), 2))

        tax_totals = affected_document.tax_totals or {}
        apply_igtf = (tax_totals.get("igtf") or {}).get("apply_igtf")

        if document_currency == affected_document.company_id.currency_id:
            amount = tax_totals.get("foreign_amount_total_igtf") if apply_igtf else None
            if amount is None:
                amount = affected_document.amount_total_signed
        else:
            amount = tax_totals.get("amount_total_igtf") if apply_igtf else None
            if amount is None:
                amount = affected_document.amount_total
            if document_currency != affected_document.currency_id:
                amount = self._get_amount_in_currency(
                    affected_document, document_currency, ctx, amount
                )

        return str(round(abs(amount), 2))

    # ------------------------------------------------------------------
    # Lectura de tax_totals (estructura Odoo 19)
    # ------------------------------------------------------------------

    def _get_tax_groups(self, invoice):
        """Lista plana de grupos de impuestos de ``tax_totals``.

        O19 reemplazó ``groups_by_subtotal['Subtotal']`` por ``subtotals``, una
        lista de cubetas de subtotal donde cada una lleva sus ``tax_groups``.
        Se aplanan porque TFHKA reporta un único nivel de impuestos.
        """
        tax_totals = invoice.tax_totals or {}
        groups = []
        for subtotal in tax_totals.get("subtotals", []):
            groups.extend(subtotal.get("tax_groups", []))
        return groups

    def _get_discount_amount(self, invoice, currency, ctx):
        """Descuento GLOBAL del documento, expresado en ``currency``.

        No es el % por línea (``line.discount``): eso es el descuento de cada
        línea de producto, no un descuento global. Las líneas de descuento
        global que reconoce Odoo (asistente "Discount" -> "Global
        Discount"/"Fixed Amount", ``sale_discount_product_id``, POS, loyalty,
        ``display_type == 'discount'``) llegan vía el hook
        ``_get_discount_lines()`` -- el mismo que ya usa ``l10n_ve_invoice``
        para reconocer líneas de precio negativo legítimas.
        """
        discount_lines = invoice.invoice_line_ids._get_discount_lines()
        total = sum(discount_lines.mapped("price_subtotal"))
        return self._get_amount_in_currency(invoice, currency, ctx, -total)

    def _get_fully_refunded_invoice(self, invoice):
        """Factura que esta nota de crédito devuelve completa, o vacío.

        La NC total devuelve también el IGTF y las formas de pago de la
        factura. En una parcial no hay criterio definido para repartirlos.
        """
        if invoice.move_type == "out_refund":
            origin = invoice.reversed_entry_id
            if (
                origin.move_type == "out_invoice"
                and origin.currency_id == invoice.currency_id
                and not origin.currency_id.compare_amounts(origin.amount_total, invoice.amount_total)
            ):
                return origin
        return self.env["account.move"]

    def _get_sent_header(self, invoice):
        """``encabezado`` con el que se envió ``invoice`` a TFHKA, o ``{}`` si
        no se ha enviado o su registro ya se purgó (ver ``tfhka.api.log``).

        Lo que informó la factura puede no coincidir con su estado actual: el
        cobro en divisas pudo llegar después de enviarla, y revertirla con
        «Revertir y crear factura» rompe la conciliación con sus pagos.
        """
        if not invoice.is_digitalized:
            return {}
        # El último envío: después de emitida, una factura no se reenvía. No se
        # filtra por ``success``: si la respuesta se perdió, la factura queda
        # registrada al consultar a TFHKA y su envío sigue marcado como fallido.
        log = self.env["tfhka.api.log"].sudo().search(
            [
                ("res_model", "=", invoice._name),
                ("res_id", "=", invoice.id),
                ("endpoint", "=", TFHKA_ENDPOINTS["emision"]),
                ("request_payload", "!=", False),
            ],
            order="id desc",
            limit=1,
        )
        if not log:
            return {}
        return json.loads(log.request_payload).get("documentoElectronico", {}).get("encabezado", {})

    def _get_sent_totals(self, header, origin, currency):
        """Bloque de totales de ``header`` del que sale un monto en
        ``currency``, y la moneda en que está expresado."""
        base_currency = origin.company_id.currency_id
        foreign_totals = header.get("totalesOtraMoneda") or {}
        if currency != base_currency and foreign_totals.get("moneda") == currency.code_tfhka:
            return foreign_totals, currency
        return header.get("totales") or {}, base_currency

    def _get_refunded_igtf(self, origin, currency, ctx):
        """Base e importe de IGTF que informó la factura ``origin``."""
        header = self._get_sent_header(origin)
        if not header:
            return self._get_igtf_block(origin, currency, ctx)

        totals, source_currency = self._get_sent_totals(header, origin, currency)
        igtf = next(
            (tax for tax in totals.get("impuestosSubtotal") or [] if tax.get("codigoTotalImp") == "IGTF"),
            {},
        )
        return tuple(
            currency.round(
                self._get_amount_in_currency(
                    origin, currency, ctx, float(igtf.get(key) or 0.0), source_currency=source_currency
                )
            )
            for key in ("baseImponibleImp", "valorTotalImp")
        )

    def _get_payment_forms(self, invoice, ctx):
        """Bloque ``formasPago``: el de la factura en una NC total; en el resto,
        y si la factura no lo llevó, el propio cuando el usuario activó
        "Mostrar cuadro de pago"."""
        origin = self._get_fully_refunded_invoice(invoice)
        if origin:
            header = self._get_sent_header(origin)
            if header:
                payment_forms = (header.get("totales") or {}).get("formasPago")
            else:
                payment_forms = origin.show_payment_box and self._prepare_payments(
                    origin, ctx, skip_uncoded_non_collections=True
                )
            if payment_forms:
                return payment_forms
        return self._prepare_payments(invoice, ctx) if invoice.show_payment_box else False

    def _get_igtf_block(self, invoice, currency, ctx):
        """Base e importe de IGTF expresados en ``currency``.

        En una NC total son los de la factura: el IGTF se cobra con el pago, y
        la nota no tiene uno propio.

        ``l10n_ve_igtf`` publica el IGTF en dos monedas: las claves ``igtf_*``
        van en la moneda de la factura y las ``foreign_igtf_*`` en la moneda de
        la COMPAÑÍA (no en ``company.foreign_currency_id``, pese al nombre; ver
        ``l10n_ve_igtf/models/account_tax.py``). Con eso se cubren las dos caras
        del documento sin recalcular nada a partir de proporciones.
        """
        origin = self._get_fully_refunded_invoice(invoice)
        if origin:
            return self._get_refunded_igtf(origin, currency, ctx)

        igtf = (invoice.tax_totals or {}).get("igtf") or {}
        if not igtf.get("apply_igtf"):
            return 0.0, 0.0

        if currency == invoice.company_id.currency_id:
            return (
                currency.round(igtf.get("foreign_igtf_base_amount", 0.0) or 0.0),
                currency.round(igtf.get("foreign_igtf_amount", 0.0) or 0.0),
            )

        base = igtf.get("igtf_base_amount", 0.0) or 0.0
        amount = igtf.get("igtf_amount", 0.0) or 0.0
        if currency == invoice.currency_id:
            return currency.round(base), currency.round(amount)
        return (
            currency.round(self._get_amount_in_currency(invoice, currency, ctx, base)),
            currency.round(self._get_amount_in_currency(invoice, currency, ctx, amount)),
        )

    def _should_report_foreign_totals(self, invoice, foreign_currency=None):
        """Criterion for attaching the ``totalesOtraMoneda`` block: requires
        ``multi_currency_invoice`` enabled (the document must explicitly ask
        for multi-currency) AND a currency other than the base one to be
        associated with the invoice. It used to be enough to have just the
        latter -- that's why the block was sent even with the check
        disabled, with no way to suppress it.
        """
        if not invoice.multi_currency_invoice:
            return False
        if foreign_currency is None:
            foreign_currency = self._get_document_foreign_currency(invoice)
        return bool(foreign_currency) and foreign_currency != invoice.company_id.currency_id

    def _build_amounts(self, invoice, currency, ctx):
        """Bloque de totales expresado en ``currency``.

        Se leen del ``tax_totals`` las claves que ya vienen en esa moneda
        (ver ``_get_tax_totals_keys``); si ninguna aplica se convierte desde la
        moneda de la factura con la tasa del contexto.
        """
        tax_totals = invoice.tax_totals or {}
        groups = self._get_tax_groups(invoice)

        keys = self._get_tax_totals_keys(invoice, currency)
        needs_conversion = keys is None
        if needs_conversion:
            keys = ("base_amount_currency", "tax_amount_currency", "total_amount_currency")
        base_key, tax_key, total_key = keys

        exempt_base = sum(
            group.get(base_key, 0.0) for group in groups
            if group.get("group_name") in EXEMPT_TAX_GROUPS
        )
        taxed_base = sum(
            group.get(base_key, 0.0) for group in groups
            if group.get("group_name") not in EXEMPT_TAX_GROUPS
        )
        total_tax = sum(group.get(tax_key, 0.0) for group in groups)
        total_with_tax = tax_totals.get(total_key, 0.0) or 0.0

        if needs_conversion:
            exempt_base = self._get_amount_in_currency(invoice, currency, ctx, exempt_base)
            taxed_base = self._get_amount_in_currency(invoice, currency, ctx, taxed_base)
            total_tax = self._get_amount_in_currency(invoice, currency, ctx, total_tax)
            total_with_tax = self._get_amount_in_currency(invoice, currency, ctx, total_with_tax)

        # untaxed ya queda neto del descuento global (su línea participa de
        # estas sumas via `groups`, igual que en producción) -- se calcula
        # ANTES de sanear montoGravadoTotal/montoExentoTotal para no
        # alterarlo. Cuando el descuento cae en una clasificación (exento/
        # gravado) sin suficiente monto propio para absorberlo, ese bucket
        # queda negativo -- TFHKA rechaza cualquier campo negativo (código
        # 203) aunque el neto sea correcto. Se traslada el sobrante al otro
        # bucket (la suma sigue dando `untaxed`) y como último resort se
        # pisa en 0 -- igual que el impuesto negativo aislado que ya se
        # omite en _prepare_tax_subtotals.
        untaxed = taxed_base + exempt_base
        precision = currency.rounding
        if float_compare(exempt_base, 0.0, precision_rounding=precision) < 0:
            taxed_base += exempt_base
            exempt_base = 0.0
        elif float_compare(taxed_base, 0.0, precision_rounding=precision) < 0:
            exempt_base += taxed_base
            taxed_base = 0.0
        if float_compare(exempt_base, 0.0, precision_rounding=precision) < 0:
            exempt_base = 0.0
        if float_compare(taxed_base, 0.0, precision_rounding=precision) < 0:
            taxed_base = 0.0
        if float_compare(total_tax, 0.0, precision_rounding=precision) < 0:
            total_tax = 0.0

        discount = self._get_discount_amount(invoice, currency, ctx)

        _igtf_base, igtf_amount = self._get_igtf_block(invoice, currency, ctx)

        result = {
            "montoGravadoTotal": str(round(taxed_base, 2)),
            "montoExentoTotal": str(round(exempt_base, 2)),
            "subtotal": str(round(untaxed, 2)),
            "totalAPagar": str(round(total_with_tax + igtf_amount, 2)),
            "totalIVA": str(round(total_tax, 2)),
            "montoTotalConIVA": str(round(total_with_tax, 2)),
        }
        if not float_is_zero(discount, precision_rounding=precision):
            result["subtotalAntesDescuento"] = str(round(untaxed + discount, 2))
            result["totalDescuento"] = str(abs(round(discount, 2)))
        return result

    def _prepare_totals(self, invoice, ctx=None):
        ctx = ctx or self._get_currency_context(invoice)
        totals, foreign_totals = {}, False
        for record in invoice:
            # El bloque ``totales`` va en bolívares (moneda base) sin importar la
            # moneda del encabezado; ``totalesOtraMoneda`` lleva la divisa.
            totals_currency = ctx["totals_currency"]
            alt_currency = ctx["alt_currency"]

            # IGTF de cada bloque en SU moneda: sumar el de un bloque al total
            # del otro descuadra totalAPagar. Como ``totales`` ya está en
            # bolívares, totalIGTF y totalIGTF_VES coinciden en ese bloque.
            _b, igtf_ves = self._get_igtf_block(record, totals_currency, ctx)

            amounts = self._build_amounts(record, totals_currency, ctx)
            taxes_subtotal = self._prepare_tax_subtotals(
                record, totals_currency, ctx, include_igtf=True
            )

            if alt_currency:
                _b, igtf_alt = self._get_igtf_block(record, alt_currency, ctx)
                amounts_foreign = self._build_amounts(record, alt_currency, ctx)
                taxes_subtotal_foreign = self._prepare_tax_subtotals(
                    record, alt_currency, ctx, include_igtf=True
                )
                foreign_currency_code = alt_currency.code_tfhka
            else:
                igtf_alt = 0.0
                amounts_foreign = {}
                taxes_subtotal_foreign = []
                foreign_currency_code = None

            # nroItems debe cuadrar con detallesItems, que solo lleva líneas de
            # producto (secciones/notas quedan fuera) y tampoco cuenta las
            # líneas de descuento global, excluidas ahí por lo mismo que en
            # _prepare_detail_lines.
            item_count = len(
                record.invoice_line_ids.filtered(lambda l: l.display_type == "product")
                - record.invoice_line_ids._get_discount_lines()
            )

            totals = {
                "nroItems": str(item_count),
                "montoGravadoTotal": amounts["montoGravadoTotal"],
                "montoExentoTotal": amounts["montoExentoTotal"],
                "subtotal": amounts["subtotal"],
                "totalAPagar": amounts["totalAPagar"],
                "totalIVA": amounts["totalIVA"],
                "montoTotalConIVA": amounts["montoTotalConIVA"],
                "impuestosSubtotal": taxes_subtotal,
                "totalIGTF": str(round(igtf_ves, 2)),
                "totalIGTF_VES": str(round(igtf_ves, 2)),
            }
            if "totalDescuento" in amounts:
                totals["subtotalAntesDescuento"] = amounts["subtotalAntesDescuento"]
                totals["totalDescuento"] = amounts["totalDescuento"]
            payment_forms = self._get_payment_forms(record, ctx)
            if payment_forms:
                if len(payment_forms) > 5:
                    raise TfhkaDataError(_("The maximum number of payment methods is 5. Please check your payment methods."))
                if any(not method.get('forma') for method in payment_forms):
                    raise TfhkaDataError(_("The payment method code is not configured in the journal."))
                totals["formasPago"] = payment_forms

            if amounts_foreign:
                foreign_totals = {
                    "moneda": foreign_currency_code,
                    "tipoCambio": "{:.4f}".format(ctx["rate"]),
                    "montoGravadoTotal": amounts_foreign["montoGravadoTotal"],
                    "montoExentoTotal": amounts_foreign["montoExentoTotal"],
                    "subtotal": amounts_foreign["subtotal"],
                    "totalAPagar": amounts_foreign["totalAPagar"],
                    "totalIVA": amounts_foreign["totalIVA"],
                    "montoTotalConIVA": amounts_foreign["montoTotalConIVA"],
                    "totalIGTF": str(round(igtf_alt, 2)),
                    "totalIGTF_VES": str(round(igtf_ves, 2)),
                    "impuestosSubtotal": taxes_subtotal_foreign,
                }
                if "totalDescuento" in amounts_foreign:
                    foreign_totals["subtotalAntesDescuento"] = amounts_foreign["subtotalAntesDescuento"]
                    foreign_totals["totalDescuento"] = amounts_foreign["totalDescuento"]
            else:
                foreign_totals = False
        return totals, foreign_totals

    def _prepare_tax_subtotals(self, invoice, currency, ctx, include_igtf=False):
        """Detalle de impuestos (``impuestosSubtotal``) expresado en ``currency``.

        Devuelve una lista; en 17.0 devolvía una tupla (base, alterna) y el
        llamador decidía cuál usar según tres criterios distintos. Ahora cada
        moneda se pide por separado.
        """
        invoice.ensure_one()
        keys = self._get_tax_totals_keys(invoice, currency)
        needs_conversion = keys is None
        if needs_conversion:
            keys = ("base_amount_currency", "tax_amount_currency", "total_amount_currency")
        base_key, tax_key, _total_key = keys

        tax_subtotals = []
        for group in self._get_tax_groups(invoice):
            group_name = group.get("group_name")
            if group_name not in TFHKA_TAX_CODE:
                raise TfhkaDataError(
                    _(
                        "The tax group '%(group)s' has no TFHKA equivalent configured. "
                        "Please review the taxes applied to this document."
                    )
                    % {"group": group_name}
                )
            base_amount = group.get(base_key, 0.0)
            tax_amount = group.get(tax_key, 0.0)
            if needs_conversion:
                base_amount = self._get_amount_in_currency(invoice, currency, ctx, base_amount)
                tax_amount = self._get_amount_in_currency(invoice, currency, ctx, tax_amount)
            # Un grupo de impuesto negativo solo puede venir de una línea de
            # descuento global con un impuesto propio, distinto del de las
            # líneas reales (ver _get_discount_amount/_prepare_detail_lines):
            # ese descuento ya se reporta a nivel de documento, así que el
            # grupo se omite aquí en vez de mandarle a TFHKA una base/valor
            # negativo (rechazado con código 203). Los totales agregados
            # (montoGravadoTotal/montoExentoTotal/totalIVA) se sanean aparte
            # en _build_amounts, que traslada el mismo sobrante entre buckets
            # para no alterar el neto (subtotal).
            if (
                float_compare(base_amount, 0.0, precision_rounding=currency.rounding) < 0
                or float_compare(tax_amount, 0.0, precision_rounding=currency.rounding) < 0
            ):
                continue
            tax_subtotals.append({
                "codigoTotalImp": TFHKA_TAX_CODE[group_name],
                "alicuotaImp": TFHKA_TAX_RATE[group_name],
                "baseImponibleImp": str(round(base_amount, 2)),
                "valorTotalImp": str(round(tax_amount, 2)),
            })

        if include_igtf:
            igtf = (invoice.tax_totals or {}).get("igtf") or {}
            igtf_base, igtf_amount = self._get_igtf_block(invoice, currency, ctx)
            if igtf_amount:
                tax_subtotals.append({
                    "codigoTotalImp": "IGTF",
                    "alicuotaImp": TFHKA_TAX_RATE.get(igtf.get("name"), "3.0"),
                    "baseImponibleImp": str(round(igtf_base, 2)),
                    "valorTotalImp": str(round(igtf_amount, 2)),
                })

        return tax_subtotals

    def _prepare_detail_lines(self, invoice, ctx=None):
        ctx = ctx or self._get_currency_context(invoice)
        item_details = []
        line_number = 1
        for record in invoice:
            # Las líneas de descuento global (ver _get_discount_amount) son
            # display_type == 'product' con precio negativo -- TFHKA rechaza
            # cualquier monto negativo en detallesItems (código 203). Ese
            # descuento ya se reporta a nivel de documento (totalDescuento/
            # subtotalAntesDescuento), así que la línea se excluye aquí para
            # no duplicarlo ni enviar un ítem con montos negativos.
            discount_lines = record.invoice_line_ids._get_discount_lines()
            product_lines = record.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product'
            ) - discount_lines

            document_currency = ctx["document_currency"]
            # En bolívares (el caso sin multi_currency_invoice, el default),
            # el precio/subtotal de línea sale de company_currency_line_totals
            # -- ya reconciliado contra el balance posteado del asiento -- en
            # vez de convertir price_unit/price_subtotal con la tasa del
            # documento, que podía desviarse del monto contable real.
            use_company_currency_totals = document_currency == record.company_id.currency_id
            company_currency_totals = record.company_currency_line_totals or {}

            for line in product_lines:
                tax_mapping = {
                    0.0: "E",
                    8.0: "R",
                    16.0: "G",
                    31.0: "A",
                }
                taxes = line.tax_ids.filtered(lambda t: t.amount)
                tax_rate = taxes[0].amount if taxes else 0.0

                if use_company_currency_totals:
                    line_totals = company_currency_totals.get(str(line.id)) or {}
                    unit_price = round(line_totals.get("price_unit", 0.0), 2)
                    item_price = round(line_totals.get("subtotal", 0.0), 2)
                    discount_amount = round(line_totals.get("discount_amount", 0.0), 2)
                    unit_price_discount = (
                        round(item_price / line.quantity, 2) if line.quantity else unit_price
                    )
                    price_before_discount = round(unit_price * line.quantity, 2)
                else:
                    # Los montos de línea van en la moneda del documento. Se parte
                    # de price_unit/price_subtotal (que están en la moneda de la
                    # factura, o sea la de la tarifa) y se convierte con la tasa del
                    # contexto; NO se usa foreign_price, que siempre convierte a
                    # company.foreign_currency_id y rompería una tarifa en EUR con
                    # la compañía en USD.
                    base_price = self._get_amount_in_currency(
                        record, document_currency, ctx, line.price_unit
                    )
                    base_subtotal = self._get_amount_in_currency(
                        record, document_currency, ctx, line.price_subtotal
                    )

                    # El % real de descuento puede venir de discount (%) o de
                    # discount_fixed (monto fijo, ver l10n_ve_invoice/models/
                    # account_move_line.py) -- ambas formas conviven, se decide
                    # por lo que la línea tenga cargado, no por la configuración
                    # de la compañía: _enforce_discount_exclusivity ya garantiza
                    # que una línea nunca tiene los dos a la vez.
                    discount_ratio = (
                        line._get_exact_discount_percentage()
                        if line.discount_fixed
                        else (line.discount or 0.0)
                    )
                    discount_factor = discount_ratio / 100.0
                    unit_price = round(base_price, 2)
                    discount_unit = round(base_price * discount_factor, 2)
                    unit_price_discount = round(base_price - discount_unit, 2)
                    discount_amount = round(base_price * discount_factor * line.quantity, 2)
                    item_price = round(base_subtotal, 2)
                    price_before_discount = round(base_price * line.quantity, 2)

                vat = round(item_price * tax_rate / 100.0, 2)
                total_item_value = round(item_price + vat, 2)

                tax_code = tax_mapping.get(tax_rate)
                if tax_code is None:
                    raise TfhkaDataError(
                        _(
                            "The tax rate %(rate)s%% on product '%(product)s' is not supported "
                            "by TFHKA digitalization (allowed rates: 0, 8, 16, 31)."
                        )
                        % {"rate": tax_rate, "product": line.product_id.display_name}
                    )

                item_details.append({
                    "numeroLinea": str(line_number),
                    "codigoPLU": line.product_id.barcode or line.product_id.default_code or "",
                    "indicadorBienoServicio": "2" if line.product_id.type == 'service' else "1",
                    "descripcion": line.product_id.name or "",
                    "cantidad": str(line.quantity),
                    "precioUnitario": str(unit_price),
                    "precioUnitarioDescuento": str(unit_price_discount),
                    "descuentoMonto": str(discount_amount),
                    "precioItem": str(item_price),
                    "precioAntesDescuento": str(price_before_discount),
                    "codigoImpuesto": tax_code,
                    "tasaIVA": str(round(tax_rate, 2)),
                    "valorIVA": str(vat),
                    "valorTotalItem": str(total_item_value),
                })
                line_number += 1
        return item_details

    def _get_seller(self, invoice):
        for record in invoice:
            if "seller_id" in record._fields and record.seller_id:
                return {
                    "codigo": str(record.seller_id.id),
                    "nombre": record.seller_id.name,
                    "numCajero": ""
                }
            else:
                return False

    def _get_dispatch_guide_reference(self, invoice):
        """Referencia a la guia de despacho asociada, cuando la factura
        proviene de una (campo guide_number de l10n_ve_stock_account)."""
        for record in invoice:
            if "guide_number" in record._fields and record.guide_number:
                return {
                    "TipoDocumento": "04",
                    "NumeroDocumento": record.guide_number,
                }
            else:
                return False

    def _get_payment_type(self, invoice):
        for record in invoice:
            # nb_days sobre un recordset de varias líneas lanza excepción: un
            # término de pago con más de un plazo es perfectamente válido.
            terms = record.invoice_payment_term_id.line_ids
            if any(term.nb_days > 0 for term in terms):
                return "Crédito"
            else:
                return "Inmediato"

    def _is_collection(self, payment, entry):
        """Si lo conciliado con la factura es dinero que entró. Una retención
        no lo es: llega como un pago con ``is_retention`` o como un asiento de
        un diario que no es de banco ni de caja."""
        if payment:
            return not payment.is_retention
        return entry.journal_id.type in ("bank", "cash", "credit")

    def _prepare_payments(self, invoice, ctx=None, skip_uncoded_non_collections=False):
        """Bloque ``formasPago`` con lo conciliado con ``invoice``.

        ``skip_uncoded_non_collections`` omite lo que no es un cobro y no
        tiene código de forma de pago. Lo usa la NC total de una factura sin
        historial: después de enviarla se le pudo conciliar una retención."""
        ctx = ctx or self._get_currency_context(invoice)
        try:
            payment_data = []
            for record in invoice:
                # invoice_payments_widget es False cuando no hay nada
                # conciliado (no un dict vacío) -- .get() directo sobre eso
                # revienta.
                content_data = (record.invoice_payments_widget or {}).get("content", [])
                if content_data:
                    for item in content_data:
                        # La conciliación multi-moneda genera automáticamente
                        # un asiento de diferencia de cambio (journal
                        # "Diferencia de cambio", move_type='entry' también)
                        # -- no es una forma de pago, es un ajuste contable
                        # que el propio widget marca con is_exchange.
                        if item.get('is_exchange'):
                            continue

                        payment = self._get_payment(item.get('account_payment_id'))
                        entry = self.env['account.move']

                        if payment:
                            payment_info = self._build_payment_info(record, payment, ctx)
                        else:
                            # Sin account.payment de por medio: puede ser un
                            # asiento contable manual (move_type='entry')
                            # conciliado directo contra la factura para
                            # registrar el pago. Se excluyen otras
                            # facturas/notas de crédito conciliadas por
                            # netting -- esas no son una forma de pago.
                            entry = self._get_payment_move(item.get('move_id'))
                            if not entry:
                                continue
                            payment_info = self._build_payment_info_from_move(
                                record, entry, item
                            )

                        if (
                            skip_uncoded_non_collections
                            and not payment_info["forma"]
                            and not self._is_collection(payment, entry)
                        ):
                            continue
                        payment_data.append(payment_info)
                    return payment_data
            return False
        except Exception as e:
            _logger.error("Error processing payment methods: %s", e)
            return False

    def _get_payment(self, account_payment_id):
        return self.env['account.payment'].search([('id', '=', account_payment_id)])

    def _get_payment_move(self, move_id):
        """Asiento contable manual (move_type='entry') conciliado contra la
        factura, usado para registrar un pago sin pasar por account.payment.
        Se excluyen otras facturas/notas de crédito conciliadas (netting
        entre documentos) -- no son una forma de pago."""
        if not move_id:
            return self.env['account.move']
        return self.env['account.move'].search([
            ('id', '=', move_id), ('move_type', '=', 'entry'),
        ])

    def _build_payment_info_values(self, journal, payment_currency, date, amount, foreign_rate):
        payment_method = journal.payment_method_code if journal.payment_method_code else False

        # La moneda del pago se reporta con su propio code_tfhka, igual que el
        # resto del payload: 17.0 mandaba aquí el nombre de la moneda de Odoo,
        # que no tiene por qué coincidir con el código de The Factory.
        self._check_currency_codes(payment_currency)
        currency_code = payment_currency.code_tfhka

        if payment_currency.name in VES_CURRENCY_NAMES:
            exchange_rate = None
        else:
            # Pago en divisa: se incluye el tipo de cambio del propio pago.
            exchange_rate = "{:.4f}".format(foreign_rate)

        payment_info = {
            "descripcion": payment_method.description if payment_method else "",
            "fecha": date.strftime("%d/%m/%Y") if date else "",
            "forma": payment_method.code if payment_method else "",
            "monto": str(round(amount, 2)),
            "moneda": currency_code,
        }

        if exchange_rate:
            payment_info["tipoCambio"] = exchange_rate

        return payment_info

    def _build_payment_info(self, invoice, payment, ctx=None):
        ctx = ctx or self._get_currency_context(invoice)
        payment_currency = payment.currency_id or invoice.company_id.currency_id
        return self._build_payment_info_values(
            payment.journal_id, payment_currency, payment.date, payment.amount, payment.foreign_rate,
        )

    def _build_payment_info_from_move(self, invoice, entry, widget_item):
        payment_currency = (
            self.env['res.currency'].browse(widget_item.get('currency_id'))
            or invoice.company_id.currency_id
        )
        amount = abs(widget_item.get('amount') or 0.0)
        return self._build_payment_info_values(
            entry.journal_id, payment_currency, entry.date, amount, entry.foreign_rate,
        )

    def _prepare_additional_information(self, invoice):
        """Prepara la sección ``infoAdicional`` del documento.

        Envía un campo ``PDF`` cuyo valor es la representación en texto de
        ``{'Orservaciones': <narration en texto plano>}``. ``narration`` es un
        campo Html (p. ej. ``<p data-oe-version="2.0">...</p>``), así que se
        convierte con ``html2plaintext`` antes de mandarlo -- TFHKA no espera
        markup en este campo.
        """
        narration = html2plaintext(invoice.narration or "").strip()
        return [
            {
                "campo": "PDF",
                "valor": str({"Orservaciones": narration}),
            }
        ]
