import logging
import re

from odoo import _, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

# Campo de ``infoAdicional`` donde TFHKA imprime el texto libre del usuario.
TFHKA_ADDITIONAL_INFO_FIELD = "Observaciones"


class TfhkaDocumentService(models.AbstractModel):
    """Arma y envía los documentos de venta (factura/NC/ND) a TFHKA.

    Paralelo a ``unidigital.document.service``: métodos ``_prepare_*``/``_get_*``
    que construyen cada sección del payload a partir de la factura, un
    ``_prepare_document_payload`` que compone todo y un ``send_document`` que
    orquesta el envío. El transporte HTTP lo hace ``tfhka.api.client``
    (``emit`` / ``query_numbering`` / ``get_last_document_number``), al que la
    compañía se pasa explícita. Extensible vía el hook
    ``_prepare_extra_payload_values``.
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
                raise UserError(_("The selected series is not configured"))
        return series

    # ------------------------------------------------------------------
    # Orquestación
    # ------------------------------------------------------------------

    def send_document(self, invoice):
        invoice.ensure_one()
        if not invoice.company_id.invoice_digital_tfhka:
            return

        if invoice.is_digitalized:
            raise UserError(_("The document has already been digitalized."))

        document_type = self._get_document_type(invoice)
        if not document_type:
            return

        series = self._get_series(invoice)

        company = invoice.company_id
        client = self.env["tfhka.api.client"]

        client.query_numbering(company, series, origin=invoice)

        # Secuencia: si la factura pertenece a un lote, tfhka.batch.service ya
        # reservó su número vía /AsignarNumeraciones y se usa tal cual (no se
        # vuelve a preguntar "último + 1", que rompería el rango reservado).
        # Fuera de un lote, lo de siempre: en modo "pago primero" (o con la
        # sincronización desactivada) se usa el correlativo local de Odoo; en el
        # modo normal se ADOPTA el correlativo de The Factory (último + 1) y luego
        # se sincroniza el diario.
        if invoice.tfhka_batch_document_number:
            document_number = invoice.tfhka_batch_document_number
        elif company.digitalization_with_payment_tfhka or not company.sequence_validation_tfhka:
            document_number = invoice.sequence_number
        else:
            last = client.get_last_document_number(company, document_type, series, origin=invoice)
            try:
                document_number = int(last) + 1
            except (ValueError, TypeError):
                document_number = invoice.sequence_number or 1

        document_number = str(document_number)

        return self.generate_document_data(invoice, document_number, document_type, series)

    def generate_document_data(self, invoice, document_number, document_type, series):
        document_identification = self._prepare_identification(invoice, document_type, document_number, series)
        seller = self._get_seller(invoice)
        buyer = self._get_fiscal_party(invoice)
        totals, foreign_totals = self._prepare_totals(invoice)
        details_items = self._prepare_detail_lines(invoice)
        additional_information = self._prepare_additional_information(invoice)
        dispatch_guide_reference = self._get_dispatch_guide_reference(invoice)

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
        additional_flags = self._prepare_additional_flags(invoice)
        if additional_flags:
            payload["documentoElectronico"]["encabezado"]["banderasAdicionales"] = additional_flags
        if foreign_totals:
            payload["documentoElectronico"]["encabezado"]["totalesOtraMoneda"] = foreign_totals
        if additional_information:
            payload["documentoElectronico"]["infoAdicional"] = additional_information
        if dispatch_guide_reference:
            payload["documentoElectronico"]["FacturaGuia"] = dispatch_guide_reference

        payload["documentoElectronico"].update(self._prepare_extra_payload_values(invoice))
        response = self.env["tfhka.api.client"].emit(invoice.company_id, payload, origin=invoice)

        if response:
            self._register_success(invoice, response, document_number)
            return

    def _register_success(self, invoice, response, document_number):
        invoice.is_digitalized = True
        emission_date = fields.Datetime.now().strftime("%d/%m/%Y")
        invoice.message_post(
            body=_("Document successfully digitized on %(date)s", date=emission_date),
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
            and company.sequence_validation_tfhka
            and str(invoice.sequence_number) != str(document_number)
        ):
            try:
                number = int(document_number)
                field = self._get_sequence_field(invoice)
                invoice.journal_id.sudo().write({field: number + 1})
                invoice.name = self._get_document_name(invoice, number)
            except Exception as error:
                _logger.error("No se pudo sincronizar la secuencia del diario TFHKA: %s", error)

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
        prefix = sequence.prefix or ""
        return f"{prefix}{str(number).zfill(8)}"

    def _prepare_extra_payload_values(self, invoice):
        """Hook de extensión: valores extra del payload. Por defecto vacío."""
        return {}

    def _prepare_additional_flags(self, invoice):
        """Banderas adicionales del encabezado (``banderasAdicionales``).

        ``esLote`` va en True solo cuando la factura fue asignada a un lote
        por ``tfhka.batch.service`` (``tfhka_batch_ref``). Fuera de un lote
        no se manda la sección, para no cambiar el payload que ya se envía
        hoy por cada factura."""
        if invoice.tfhka_batch_ref:
            return {"esLote": True}
        return {}

    # ------------------------------------------------------------------
    # Secciones del payload
    # ------------------------------------------------------------------

    def _prepare_identification(self, invoice, document_type, document_number, series):
        for record in invoice:
            now_local = self._get_emission_datetime(record)
            emission_time = now_local.strftime("%I:%M:%S %p").lower()
            emission_date = now_local.date()
            due_date_obj = record.invoice_date_due

            if due_date_obj:
                if due_date_obj >= emission_date:
                    due_date = due_date_obj.strftime("%d/%m/%Y")
                else:
                    raise ValidationError(_("The expiration date cannot be less than the digitization date."))
            else:
                due_date = emission_date.strftime("%d/%m/%Y")

            emission_date = emission_date.strftime("%d/%m/%Y")
            affected_invoice_number = ""
            affected_invoice_date = ""
            affected_invoice_amount = ""
            affected_invoice_comment = record.ref if record.debit_origin_id or record.reversed_entry_id else ""
            affected_invoice_series = ""

            if record.debit_origin_id:
                affected_invoice_number = str(record.debit_origin_id.sequence_number)

                affected_invoice_date = record.debit_origin_id.invoice_date.strftime("%d/%m/%Y") if record.debit_origin_id.invoice_date else ""

                if record.debit_origin_id.journal_id.series_correlative_sequence_id:
                    affected_invoice_series = record.debit_origin_id.journal_id.sequence_id.prefix if record.debit_origin_id.journal_id.sequence_id.prefix else ""

                if record.company_id.currency_id.name in ('VEF', 'VES'):
                    affected_invoice_amount = "{:.2f}".format(
                        record.debit_origin_id.currency_id.round(record.debit_origin_id.amount_total)
                    )
                else:
                    tax_totals = record.debit_origin_id.tax_totals
                    affected_invoice_amount = "{:.2f}".format(
                        record.debit_origin_id.company_id.currency_foreign_id.round(
                            tax_totals.get("foreign_amount_total_igtf", 0)
                        )
                    )

                if record.ref and ',' in record.ref:
                    affected_invoice_comment = record.ref.split(',', 1)[1].strip()

            if record.reversed_entry_id:
                affected_invoice_number = str(record.reversed_entry_id.sequence_number)

                affected_invoice_date = record.reversed_entry_id.invoice_date.strftime("%d/%m/%Y") if record.reversed_entry_id.invoice_date else ""

                if record.reversed_entry_id.journal_id.series_correlative_sequence_id:
                    affected_invoice_series = record.reversed_entry_id.journal_id.sequence_id.prefix if record.reversed_entry_id.journal_id.sequence_id.prefix else ""

                if record.company_id.currency_id.name in ('VEF', 'VES'):
                    affected_invoice_amount = "{:.2f}".format(
                        record.reversed_entry_id.currency_id.round(record.reversed_entry_id.amount_total)
                    )
                else:
                    tax_totals = record.reversed_entry_id.tax_totals
                    affected_invoice_amount = "{:.2f}".format(
                        record.reversed_entry_id.company_id.currency_foreign_id.round(
                            tax_totals.get("foreign_amount_total_igtf", 0)
                        )
                    )

                if record.ref and ',' in record.ref:
                    affected_invoice_comment = record.ref.split(',', 1)[1].strip()

            if not record.invoice_date:
                raise UserError(_("The invoice date is not defined."))

            # Multimoneda: si la factura es multimoneda con moneda de línea USD
            # (is_invoice_multi_currency_enabled), la moneda del documento es USD.
            if record.is_invoice_multi_currency_enabled():
                currency_tfhka = 'USD'
            else:
                currency_tfhka = record.company_id.currency_foreign_id.code_tfhka
                if record.company_id.currency_id.name in ('VEF', 'VES'):
                    currency_tfhka = record.company_id.currency_id.code_tfhka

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

    def _prepare_totals(self, invoice):
        for record in invoice:
            currency = record.company_id.currency_id.name
            tax_totals = record.tax_totals

            # Los campos "normales" de tax_totals (subtotal, amount_total,
            # groups_by_subtotal, igtf_amount, ...) siempre vienen en la
            # moneda de la propia compañía; los campos "foreign_*"
            # (foreign_subtotal, groups_by_foreign_subtotal,
            # foreign_igtf_amount, ...) siempre vienen en currency_foreign_id.
            # Esto es asi sin importar cual de las dos ramas de abajo aplique,
            # asi que el redondeo de cada monto usa SIEMPRE la moneda real del
            # campo del que se leyo (ver Fix 4: currency.round(), no round()
            # nativo de Python).
            local_currency = record.company_id.currency_id
            foreign_currency = record.company_id.currency_foreign_id

            igtf = tax_totals.get("igtf", {}) or {}
            if currency in ("VEF", "VES"):
                igtf_ves, igtf_ves_currency = igtf.get("igtf_amount", 0), local_currency
                igtf_foreign, igtf_foreign_currency = igtf.get("foreign_igtf_amount", 0), foreign_currency
            else:
                igtf_ves, igtf_ves_currency = igtf.get("foreign_igtf_amount", 0), foreign_currency
                igtf_foreign, igtf_foreign_currency = igtf.get("igtf_amount", 0), local_currency
            totalIGTF_VES = igtf_ves_currency.round(igtf_ves or 0)
            totalIGTF_foreign = igtf_foreign_currency.round(igtf_foreign or 0)
            amounts = {}
            amounts_foreign = {}
            multi_currency = record.multi_currency_invoice

            base_groups = self._iter_tax_groups(tax_totals, 'groups_by_subtotal')
            foreign_groups = self._iter_tax_groups(tax_totals, 'groups_by_foreign_subtotal')
            # Suma de TODOS los grupos exentos, no solo el primero que se
            # encuentre: una factura puede tener mas de un grupo con alicuota
            # 0 (p.ej. una linea "Exenta" y otra "IVA 0%" como grupos
            # fiscales distintos). Con next() se perdia el resto y
            # montoExentoTotal quedaba corto (y montoGravadoTotal, que se
            # calcula como subtotal - exempt_base, largo).
            exempt_base = sum(
                g.get('tax_group_base_amount', 0) for g in base_groups
                if self._is_exempt_group(record, g)
            )
            exempt_foreign = sum(
                g.get('tax_group_base_amount', 0) for g in foreign_groups
                if self._is_exempt_group(record, g)
            )

            if currency == "VEF" or currency == "VES":
                amounts["montoGravadoTotal"] = "{:.2f}".format(
                    local_currency.round(tax_totals.get('subtotal', 0) - exempt_base)
                )
                amounts["montoExentoTotal"] = "{:.2f}".format(local_currency.round(exempt_base))
                amounts["subtotal"] = "{:.2f}".format(local_currency.round(tax_totals.get("amount_untaxed", 0)))
                amounts["subtotalAntesDescuento"] = "{:.2f}".format(local_currency.round(tax_totals.get('subtotal', 0)))
                amounts["totalAPagar"] = "{:.2f}".format(local_currency.round(tax_totals.get("amount_total_igtf", 0)))
                amounts["totalIVA"] = local_currency.round(sum(g.get('tax_group_amount', 0) for g in base_groups))
                amounts["montoTotalConIVA"] = "{:.2f}".format(local_currency.round(tax_totals.get("amount_total", 0)))
                amounts["totalDescuento"] = "{:.2f}".format(abs(local_currency.round(tax_totals.get("discount_amount", 0))))

                taxes_subtotal, _dummy = self._prepare_tax_subtotals(record, currency)
                currency_tfhka_code = record.company_id.currency_id.code_tfhka

                # Otra moneda: es el flag de bimoneda (multi_currency_invoice)
                # y solo el flag. 'foreign_rate' NO es señal válida por sí
                # sola: viene poblado en toda factura venezolana (tasa de
                # referencia), así que usarlo como criterio hacía salir
                # bimoneda a cualquier factura (mismo bug corregido en Odoo
                # 19, commit 949ccf7, tarea 79430). No se compara contra
                # currency_id: _check_currency_id en l10n_ve_accountant ya
                # impide que una factura tenga una moneda distinta de la de
                # la compañía, así que esa comparación nunca sería cierta.
                # Los montos se LEEN de Odoo (columnas foreign_* de
                # tax_totals), no se calculan dividiendo por la tasa.
                if multi_currency:
                    amounts_foreign["montoGravadoTotal"] = "{:.2f}".format(
                        foreign_currency.round(tax_totals.get('foreign_subtotal', 0) - exempt_foreign)
                    )
                    amounts_foreign["montoExentoTotal"] = "{:.2f}".format(foreign_currency.round(exempt_foreign))
                    amounts_foreign["subtotal"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_amount_untaxed", 0)))
                    amounts_foreign["subtotalAntesDescuento"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_subtotal", 0)))
                    amounts_foreign["totalAPagar"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_amount_total_igtf", 0)))
                    amounts_foreign["totalIVA"] = foreign_currency.round(sum(g.get('tax_group_amount', 0) for g in foreign_groups))
                    amounts_foreign["montoTotalConIVA"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_amount_total", 0)))
                    amounts_foreign["totalDescuento"] = "{:.2f}".format(abs(foreign_currency.round(tax_totals.get("foreign_discount_amount", 0))))
                    taxes_subtotal, taxes_subtotal_foreign = self._prepare_tax_subtotals(record, currency, multi_currency=True)
                    foreign_currency_code = record.company_id.currency_foreign_id.code_tfhka
                else:
                    foreign_currency_code = None

                currency = currency_tfhka_code

            else:
                amounts_foreign["montoGravadoTotal"] = "{:.2f}".format(
                    local_currency.round(tax_totals.get('subtotal', 0) - exempt_base)
                )
                amounts_foreign["montoExentoTotal"] = "{:.2f}".format(local_currency.round(exempt_base))
                amounts_foreign["subtotal"] = "{:.2f}".format(local_currency.round(tax_totals.get("amount_untaxed", 0)))
                amounts_foreign["subtotalAntesDescuento"] = "{:.2f}".format(local_currency.round(tax_totals.get('subtotal', 0)))
                amounts_foreign["totalAPagar"] = "{:.2f}".format(local_currency.round(tax_totals.get("amount_total_igtf", 0)))
                amounts_foreign["totalIVA"] = local_currency.round(sum(g.get('tax_group_amount', 0) for g in base_groups))
                amounts_foreign["montoTotalConIVA"] = "{:.2f}".format(local_currency.round(tax_totals.get("amount_total", 0)))
                amounts_foreign["totalDescuento"] = "{:.2f}".format(abs(local_currency.round(tax_totals.get("discount_amount", 0))))

                amounts["montoGravadoTotal"] = "{:.2f}".format(
                    foreign_currency.round(tax_totals.get('foreign_subtotal', 0) - exempt_foreign)
                )
                amounts["montoExentoTotal"] = "{:.2f}".format(foreign_currency.round(exempt_foreign))
                amounts["subtotal"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_amount_untaxed", 0)))
                amounts["subtotalAntesDescuento"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_subtotal", 0)))
                amounts["totalAPagar"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_amount_total_igtf", 0)))
                amounts["totalIVA"] = foreign_currency.round(sum(g.get('tax_group_amount', 0) for g in foreign_groups))
                amounts["montoTotalConIVA"] = "{:.2f}".format(foreign_currency.round(tax_totals.get("foreign_amount_total", 0)))
                amounts["totalDescuento"] = "{:.2f}".format(abs(foreign_currency.round(tax_totals.get("foreign_discount_amount", 0))))

                taxes_subtotal, taxes_subtotal_foreign = self._prepare_tax_subtotals(record, currency)
                # El codigo de moneda del bloque "otra moneda"
                # (totalesOtraMoneda, armado mas abajo desde amounts_foreign)
                # es el de la moneda BASE real de la compañia: en esta rama
                # amounts_foreign se llena con los campos NO "foreign_*" de
                # tax_totals, es decir, los montos en record.company_id.currency_id
                # (local_currency), no en la misma moneda que currency
                # (que abajo pasa a ser el codigo de currency_foreign_id).
                # Antes quedaba igual a `currency`, asi que ambos bloques del
                # payload salian con el mismo codigo de moneda pero cifras
                # distintas.
                foreign_currency_code = local_currency.code_tfhka
                currency = record.company_id.currency_foreign_id.code_tfhka

            totals = {
                "nroItems": str(len(self._get_product_lines(record))),
                "montoGravadoTotal": amounts["montoGravadoTotal"],
                "montoExentoTotal": amounts["montoExentoTotal"],
                "subtotal": amounts["subtotal"],
                "subtotalAntesDescuento": amounts["subtotalAntesDescuento"],
                "totalAPagar": amounts["totalAPagar"],
                "totalIVA": "{:.2f}".format(amounts["totalIVA"]),
                "montoTotalConIVA": amounts["montoTotalConIVA"],
                "totalDescuento": amounts["totalDescuento"],
                "impuestosSubtotal": taxes_subtotal,
                "totalIGTF": "{:.2f}".format(totalIGTF_VES),
                "totalIGTF_VES": "{:.2f}".format(totalIGTF_VES),
            }
            # Cuadro de pago: el bloque formasPago solo se adjunta cuando el
            # usuario activó "Mostrar cuadro de pago" en la factura.
            if record.show_payment_box:
                payment_forms = self._prepare_payments(record)

                if payment_forms:
                    if len(payment_forms) > 5:
                        raise UserError(_("The maximum number of payment methods is 5. Please check your payment methods."))
                    if any(not method.get('forma') for method in payment_forms):
                        raise ValidationError(_("The payment method code is not configured in the journal."))
                    totals["formasPago"] = payment_forms

            if amounts_foreign:
                foreign_totals = {
                    "moneda": foreign_currency_code or currency,
                    "tipoCambio": "{:.4f}".format(record.foreign_rate),
                    "montoGravadoTotal": amounts_foreign["montoGravadoTotal"],
                    "montoExentoTotal": amounts_foreign["montoExentoTotal"],
                    "subtotal": amounts_foreign["subtotal"],
                    "subtotalAntesDescuento": amounts_foreign["subtotalAntesDescuento"],
                    "totalAPagar": amounts_foreign["totalAPagar"],
                    "totalIVA": "{:.2f}".format(amounts_foreign["totalIVA"]),
                    "montoTotalConIVA": amounts_foreign["montoTotalConIVA"],
                    "totalDescuento": amounts_foreign["totalDescuento"],
                    "totalIGTF": "{:.2f}".format(totalIGTF_foreign),
                    "totalIGTF_VES": "{:.2f}".format(totalIGTF_VES),
                    "impuestosSubtotal": taxes_subtotal_foreign,
                }
            else:
                foreign_totals = False
        return totals, foreign_totals

    def _prepare_tax_subtotals(self, invoice, currency, multi_currency=False):
        tax_subtotals = []
        tax_subtotals_foreign = []

        def tax_line_vals(record, group, currency_obj, base_key='tax_group_base_amount', amount_key='tax_group_amount'):
            # Código y alícuota se derivan del impuesto, no del nombre del grupo
            # (traducible y renombrable por el cliente). Ver
            # tfhka.service.base._get_tax_group_code_and_rate.
            code, rate = self._get_tax_group_code_and_rate(record, group)
            return {
                "codigoTotalImp": code,
                "alicuotaImp": str(rate),
                "baseImponibleImp": "{:.2f}".format(currency_obj.round(group.get(base_key) or 0.0)),
                "valorTotalImp": "{:.2f}".format(currency_obj.round(group.get(amount_key) or 0.0)),
            }

        def igtf_vals(record, igtf, currency_obj, base_key, amount_key):
            return {
                "codigoTotalImp": "IGTF",
                "alicuotaImp": str(self._get_igtf_rate(record)),
                "baseImponibleImp": "{:.2f}".format(currency_obj.round(igtf.get(base_key) or 0.0)),
                "valorTotalImp": "{:.2f}".format(currency_obj.round(igtf.get(amount_key) or 0.0)),
            }

        for record in invoice:
            # groups_by_subtotal / igtf_(base_)amount siempre estan en la
            # moneda de la compañia; groups_by_foreign_subtotal /
            # foreign_igtf_(base_)amount siempre en currency_foreign_id,
            # independientemente de cual de las ramas de abajo aplique (ver
            # el mismo criterio en _prepare_totals).
            local_currency = record.company_id.currency_id
            foreign_currency_obj = record.company_id.currency_foreign_id
            base_groups = self._iter_tax_groups(record.tax_totals, 'groups_by_subtotal')
            foreign_groups = self._iter_tax_groups(record.tax_totals, 'groups_by_foreign_subtotal')
            igtf = (record.tax_totals or {}).get('igtf', {}) or {}
            apply_igtf = igtf.get('apply_igtf')

            if currency in ("VEF", "VES") and not multi_currency:
                for group in base_groups:
                    tax_subtotals.append(tax_line_vals(record, group, local_currency))
                if apply_igtf:
                    tax_subtotals.append(
                        igtf_vals(record, igtf, local_currency, 'igtf_base_amount', 'igtf_amount')
                    )
                return tax_subtotals, tax_subtotals_foreign
            elif multi_currency:
                # Multimoneda: impuestos en la moneda base (groups_by_subtotal) y
                # en la moneda alterna (groups_by_foreign_subtotal). Ambos se LEEN
                # de Odoo; no se calcula nada dividiendo por la tasa.
                for group in base_groups:
                    tax_subtotals.append(tax_line_vals(record, group, local_currency))
                if apply_igtf:
                    tax_subtotals.append(
                        igtf_vals(record, igtf, local_currency, 'igtf_base_amount', 'igtf_amount')
                    )
                for group in foreign_groups:
                    tax_subtotals_foreign.append(tax_line_vals(record, group, foreign_currency_obj))
                if apply_igtf:
                    tax_subtotals_foreign.append(
                        igtf_vals(record, igtf, foreign_currency_obj, 'foreign_igtf_base_amount', 'foreign_igtf_amount')
                    )
                return tax_subtotals, tax_subtotals_foreign
            else:
                for group in foreign_groups:
                    tax_subtotals.append(tax_line_vals(record, group, foreign_currency_obj))
                for group in base_groups:
                    tax_subtotals_foreign.append(tax_line_vals(record, group, local_currency))
                if apply_igtf:
                    tax_subtotals_foreign.append(
                        igtf_vals(record, igtf, local_currency, 'igtf_base_amount', 'igtf_amount')
                    )
                    tax_subtotals.append(
                        igtf_vals(record, igtf, foreign_currency_obj, 'foreign_igtf_base_amount', 'foreign_igtf_amount')
                    )
                return tax_subtotals, tax_subtotals_foreign

    def _get_product_lines(self, record):
        """Líneas de detalle real (excluye secciones/notas: ``display_type``
        distinto de ``"product"``).

        Única fuente de verdad del filtro: la consumen tanto
        ``_prepare_detail_lines`` (``detallesItems``) como ``_prepare_totals``
        (``nroItems``), para que ambos conteos nunca se desincronicen.
        """
        return record.invoice_line_ids.filtered(lambda l: l.display_type == 'product')

    def _prepare_detail_lines(self, invoice):
        item_details = []
        line_number = 1
        for record in invoice:
            product_lines = self._get_product_lines(record)
            for line in product_lines:
                taxes = line.tax_ids.filtered(lambda t: t.amount)
                tax_rate = taxes[0].amount if taxes else 0.0

                # Multimoneda: si la factura es multimoneda (moneda de línea USD)
                # o la moneda base no es VES, los montos de línea van en la
                # moneda alterna (foreign_price/foreign_subtotal).
                if not record.is_invoice_multi_currency_enabled() and record.company_id.currency_id.name in ("VEF", "VES"):
                    base_price = line.price_unit
                    base_subtotal = line.price_subtotal
                    line_currency = record.currency_id
                else:
                    base_price = line.foreign_price
                    base_subtotal = line.foreign_subtotal
                    line_currency = record.company_id.currency_foreign_id

                discount_factor = (line.discount or 0.0) / 100.0
                unit_price = line_currency.round(base_price)
                discount_unit = line_currency.round(base_price * discount_factor)
                unit_price_discount = line_currency.round(base_price - discount_unit)
                discount_amount = line_currency.round(base_price * discount_factor * line.quantity)
                item_price = line_currency.round(base_subtotal)
                price_before_discount = line_currency.round(base_price * line.quantity)

                vat = line_currency.round(item_price * tax_rate / 100.0)
                total_item_value = line_currency.round(item_price + vat)

                tax_code, _rate = self._get_tfhka_tax_code(
                    tax_rate, line.product_id.display_name
                )

                item_details.append({
                    "numeroLinea": str(line_number),
                    "codigoPLU": line.product_id.barcode or line.product_id.default_code or "",
                    "indicadorBienoServicio": "2" if line.product_id.type == 'service' else "1",
                    "descripcion": line.product_id.name or "",
                    "cantidad": str(line.quantity),
                    "precioUnitario": "{:.2f}".format(unit_price),
                    "precioUnitarioDescuento": "{:.2f}".format(unit_price_discount),
                    "descuentoMonto": "{:.2f}".format(discount_amount),
                    "precioItem": "{:.2f}".format(item_price),
                    "precioAntesDescuento": "{:.2f}".format(price_before_discount),
                    "codigoImpuesto": tax_code,
                    "tasaIVA": str(round(tax_rate, 2)),
                    "valorIVA": "{:.2f}".format(vat),
                    "valorTotalItem": "{:.2f}".format(total_item_value),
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
            if record.invoice_payment_term_id.line_ids.nb_days > 0:
                return "Crédito"
            else:
                return "Inmediato"

    def _prepare_payments(self, invoice):
        try:
            payment_data = []
            for record in invoice:
                content_data = record.invoice_payments_widget.get("content", [])
                if content_data:
                    for item in content_data:
                        payment = self._get_payment(item.get('account_payment_id'))

                        if not payment:
                            continue

                        payment_info = self._build_payment_info(record, payment)
                        payment_data.append(payment_info)
                    return payment_data
            return False
        except Exception as e:
            _logger.error("Error processing payment methods: %s", e)
            return False

    def _get_payment(self, account_payment_id):
        return self.env['account.payment'].search([('id', '=', account_payment_id)])

    def _build_payment_info(self, invoice, payment):
        payment_id = self.env['account.payment'].search([('id', '=', payment.id)])
        payment_currency = payment_id.currency_id.name if payment_id.currency_id else "VES"
        payment_method = payment_id.journal_id.payment_method_code if payment_id.journal_id.payment_method_code else False
        multi_currency = invoice.is_invoice_multi_currency_enabled()

        if payment_currency == "VEF" or payment_currency == "VES":
            if multi_currency:
                # Multimoneda: el pago en VES se reporta como moneda local.
                currency_code = invoice.company_id.currency_id.code_tfhka
                exchange_rate = None
            else:
                currency_code = invoice.company_id.currency_foreign_id.code_tfhka
                if invoice.company_id.currency_id.name in ('VEF', 'VES'):
                    currency_code = invoice.company_id.currency_id.code_tfhka
                exchange_rate = None
        else:
            # Pago en moneda extranjera: se incluye el tipo de cambio.
            currency_code = payment_currency
            exchange_rate = "{:.4f}".format(payment_id.foreign_rate)

        # Fallback a la moneda de la factura si el pago no trae una propia
        # (mismo criterio defensivo que `payment_currency` arriba).
        payment_currency_obj = payment_id.currency_id or invoice.currency_id
        payment_info = {
            "descripcion": payment_method.description if payment_method else "",
            "fecha": payment_id.date.strftime("%d/%m/%Y") if payment_id.date else "",
            "forma": payment_method.code if payment_method else "",
            "monto": "{:.2f}".format(payment_currency_obj.round(payment_id.amount)),
            "moneda": currency_code,
        }

        if exchange_rate:
            payment_info["tipoCambio"] = exchange_rate

        return payment_info

    def _prepare_additional_information(self, invoice):
        """Prepara la sección ``infoAdicional`` del documento.

        Cuando ``tfhka_additional_info`` tiene contenido, envía un registro
        propio con campo ``Observaciones``: la plantilla estándar de TFHKA solo
        imprime registros propios de ``infoAdicional`` (Condicion, Info1, Info2,
        Observaciones, Formato) y usa ``*`` como salto de línea, por lo que los
        saltos de línea del texto se traducen a ``*``. El texto antes de ``:``
        sale en negrita por comportamiento de la plantilla. Si el texto está
        vacío (o solo espacios), retorna ``[]`` para no enviar el nodo vacío.
        """
        text = (invoice.tfhka_additional_info or "").strip()
        if not text:
            return []
        return [
            {
                "campo": TFHKA_ADDITIONAL_INFO_FIELD,
                "valor": re.sub(r"\s*\r?\n\s*", "*", text),
            }
        ]
