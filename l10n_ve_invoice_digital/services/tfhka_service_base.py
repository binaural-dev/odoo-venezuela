import json
import uuid

from odoo import models, fields, _
from odoo.exceptions import UserError
from pytz import timezone, utc

from .tfhka_client import (
    TFHKA_DUPLICATE_DOCUMENT_CODE,
    TFHKA_ENDPOINTS,
    TFHKA_REJECTED_CODES,
    TfhkaBusinessError,
)

# Zona horaria por defecto cuando el usuario no tiene una configurada.
TFHKA_DEFAULT_TZ = "America/Caracas"


class TfhkaDataError(UserError):
    """UserError levantado por una validación local -- de este lado, antes de
    llamar siquiera a TFHKA -- que detecta un dato del documento faltante o
    inválido (NIF/país/teléfono/correo del contacto, fecha, serie, moneda,
    impuesto, forma de pago). Es el equivalente local a los códigos de
    negocio 203/205 que TFHKA devolvería por el mismo tipo de problema si el
    documento llegara a enviarse.

    ``tfhka.digitalization.mixin`` clasifica cualquier excepción de este tipo
    como ``data_error``, igual que un código de negocio 203/205.
    """


class TfhkaSequenceMismatchError(TfhkaDataError):
    """El correlativo de Odoo no coincide con el de The Factory y nadie
    confirmó seguir de todas formas (``tfhka_auto_accept_sequence_mismatch``).

    Antes de la cola, este caso se resolvía sincrónicamente: el usuario que
    disparaba la digitalización veía en el acto un wizard de confirmación
    (``account.retention.alert.wizard``). Con el cron como único emisor real
    no hay nadie ahí para contestarlo, así que se levanta esta excepción en
    su lugar -- al heredar de ``TfhkaDataError`` el mixin ya la clasifica
    como ``data_error`` sin cambios adicionales, dejando la retención en un
    estado revisable en vez de marcarla ``success`` sin haber emitido nada.
    """


class TfhkaServiceBase(models.AbstractModel):
    """Base compartida de los servicios de TFHKA.

    Reúne la obtención de datos comunes a factura y retención (paralelo a los
    helpers de ``unidigital.*.service``): la fecha/hora de emisión y el nodo de
    identificación fiscal del sujeto (comprador / sujeto retenido). La heredan
    ``tfhka.document.service`` y ``tfhka.retention.service``.

    Puntos de extensión (para que ``l10n_ve_dispatch_guide_digital`` reutilice
    esta base en el futuro):

    * :meth:`_get_party_source` — de qué contacto se toman los datos fiscales.
    * :meth:`_get_party_address` — qué campo de dirección se reporta.
    """

    _name = "tfhka.service.base"
    _description = "TFHKA Service Base"

    # ------------------------------------------------------------------
    # Emisión sin duplicados
    # ------------------------------------------------------------------

    def _emit_once(self, record, payload, document_number, document_type, series=""):
        """/Emision dejando constancia *antes* de llamar: el ``transaccionId``
        propio del documento y el número enviado quedan guardados (con commit)
        hasta que haya una respuesta definitiva, así un timeout, un 5xx o un
        proceso muerto nunca terminan en un reenvío a ciegas.

        Devuelve la respuesta de TFHKA, o ``None`` si el documento ya estaba
        emitido y quedó registrado sin reenviar.
        """
        if not record.tfhka_transaction_id:
            record.tfhka_transaction_id = uuid.uuid4().hex
        identification = payload["documentoElectronico"]["encabezado"]["identificacionDocumento"]
        identification["transaccionId"] = record.tfhka_transaction_id
        record.tfhka_sent_number = str(document_number)
        record._tfhka_commit()
        try:
            return self.env["tfhka.api.client"].emit(record.company_id, payload, origin=record)
        except TfhkaBusinessError as error:
            if error.tfhka_code == TFHKA_DUPLICATE_DOCUMENT_CODE:
                registered, _last = self._resolve_unconfirmed_emission(record, document_type, series)
                if registered:
                    return None
            elif error.tfhka_code in TFHKA_REJECTED_CODES:
                # Solo estos aseguran que no se emitió. Ante cualquier otro
                # error se conserva el número y se consulta antes de reenviar.
                record.tfhka_sent_number = False
            raise

    def _resolve_unconfirmed_emission(self, record, document_type, series=""):
        """Aclara un envío sin respuesta definitiva preguntando a TFHKA.

        Devuelve ``(registrado, último)``. ``registrado``: TFHKA ya había
        emitido este documento y quedó registrado, no hay que enviarlo.
        ``último``: el último documento de TFHKA si hubo que consultarlo, para
        no repetir la consulta (TFHKA rechaza repetirla antes de 30 segundos),
        o ``None``. Si no se puede saber si lo emitió, levanta ``UserError`` y
        lo resuelve una persona.
        """
        number = record.tfhka_sent_number
        if not number:
            return False, None
        client = self.env["tfhka.api.client"]
        company = record.company_id
        try:
            state = client.get_document_state(company, document_type, number, series, origin=record)
        except TfhkaBusinessError:
            state = {}  # no lo aclaró: decide /UltimoDocumento, más abajo
        control_number = state.get("numeroControl")

        if (
            record.tfhka_transaction_id
            and state.get("transaccionId") == record.tfhka_transaction_id
            and control_number
        ):
            record._tfhka_register_issued(control_number, number)
            record.tfhka_sent_number = False
            record.message_post(
                body=_(
                    "The Factory HKA had already issued number %(number)s for this "
                    "document. It was registered without sending it again."
                )
                % {"number": number},
            )
            return True, None

        if self._is_number_taken_by_another(record, document_type, series, number):
            record.tfhka_sent_number = False
            return False, None

        last = int(client.get_last_document_number(company, document_type, series, origin=record) or 0)
        if last >= int(number):
            raise UserError(
                _(
                    "A previous attempt to send number %(number)s got no answer and it "
                    "could not be confirmed whether The Factory HKA issued it. Check "
                    "number %(number)s in The Factory HKA and then use 'Issued by TFHKA' "
                    "or 'Not issued by TFHKA' on this document."
                )
                % {"number": number}
            )
        return False, last

    def _get_issued_number(self, record, response, sent_number):
        """Número con el que TFHKA emitió ``record``: el de la respuesta, no el
        enviado. Al recibir un ``transaccionId`` TFHKA puede asignar el suyo, y
        guardar el enviado dejaría en Odoo el número de otro documento fiscal.
        Si difieren se avisa en el chatter. Sin número en la respuesta vale el
        enviado."""
        issued = str((response.get("resultado") or {}).get("numeroDocumento") or "").strip()
        sent = str(sent_number or "")
        # Como enteros: TFHKA puede devolverlo con ceros a la izquierda.
        if not issued.isdigit() or (sent.isdigit() and int(issued) == int(sent)):
            return sent_number
        issued = str(int(issued))
        if sent:
            record.message_post(
                body=_(
                    "The Factory HKA issued this document with number %(issued)s, not with "
                    "number %(sent)s, which Odoo sent."
                )
                % {"issued": issued, "sent": sent},
                message_type="comment",
            )
        return issued

    def _is_number_taken_by_another(self, record, document_type, series, number):
        """``True`` si el log muestra que otro documento emitió ese número (la
        numeración es por tipo y serie, no por diario) *después* de que este
        lo envió. Uno anterior no prueba nada: puede ser del ambiente de
        pruebas de TFHKA, si la base se usó allí antes de salir a producción.
        """
        logs = self.env["tfhka.api.log"].sudo().search(
            [
                ("company_id", "=", record.company_id.id),
                ("endpoint", "=", TFHKA_ENDPOINTS["emision"]),
                ("request_payload", "ilike", '"numeroDocumento": "%s"' % number),
            ],
            order="id",
        )
        sent_by_record = False
        for log in logs:
            document = (
                json.loads(log.request_payload)
                .get("documentoElectronico", {})
                .get("encabezado", {})
                .get("identificacionDocumento", {})
            )
            if (document.get("numeroDocumento"), document.get("tipoDocumento"), document.get("serie") or "") != (
                str(number), document_type, series,
            ):
                continue
            if (log.res_model, log.res_id) == (record._name, record.id):
                sent_by_record = True
            elif sent_by_record and log.success:
                return True
        return False

    # ------------------------------------------------------------------
    # Fecha/hora de emisión
    # ------------------------------------------------------------------

    def _localize(self, naive_utc_dt, record):
        """Convierte un ``Datetime`` naive en UTC (como devuelve
        ``fields.Datetime.now()`` o cualquier campo ``Datetime`` normal) a la
        zona horaria del usuario, con fallback a Caracas.

        Hay que localizarlo antes de convertir, o ``astimezone`` interpretaría
        el naive como hora local del servidor y el resultado saldría
        desplazado.
        """
        tz = timezone(record.env.user.tz or TFHKA_DEFAULT_TZ)
        return utc.localize(naive_utc_dt).astimezone(tz)

    def _get_emission_datetime(self, record):
        """``now`` en la zona horaria del usuario. Usado por defecto por
        ``tfhka.retention.service``, que no tiene (ni necesita) un campo
        propio al que anclar la emisión; ``tfhka.document.service`` la
        sobreescribe para anclarla a la fecha/hora de la factura -- ver
        ``_get_emission_datetime`` ahí.
        """
        return self._localize(fields.Datetime.now(), record)

    # ------------------------------------------------------------------
    # Identificación del sujeto (comprador / sujeto retenido)
    # ------------------------------------------------------------------

    def _get_party_source(self, record):
        """Contacto del que se toman los datos fiscales. Punto de extensión."""
        record.ensure_one()
        return record.partner_id

    def _get_party_address(self, partner):
        """Dirección a reportar para el sujeto. Punto de extensión.

        Se arma localmente a partir de los campos de dirección estándar
        (calle, calle 2, código postal + ciudad, estado, país), sin
        depender de ``contact_address_complete`` (vive en ``web_map``,
        Enterprise, no declarado como dependencia de este módulo LGPL-3 -
        en Community el campo no existe) ni de ``contact_address`` (repite
        el nombre del contacto, que ya va en ``razonSocial``, y separa con
        saltos de línea literales).
        """
        zip_city = " ".join(filter(None, [partner.zip, partner.city]))
        parts = [
            partner.street,
            partner.street2,
            zip_city,
            partner.state_id.name,
            partner.country_id.name,
        ]
        return ", ".join(filter(None, parts)) or "no definida"

    def _parse_partner_identification(self, partner):
        """(tipo, número) de identificación fiscal a partir de ``vat``/``prefix_vat``.

        Requiere que ``partner.vat`` ya esté validado como no vacío por el
        llamador — cada punto de uso lanza su propio mensaje de negocio para
        ese caso. Compartido entre ``_get_fiscal_party`` (comprador / sujeto
        retenido) y cualquier otro sujeto fiscal que necesite el mismo
        formato de RIF/cédula (p. ej. el tercero de facturación a terceros).
        """
        vat = partner.vat.upper()
        if vat[0].isalpha():
            identification_type = vat[0]
            identification_number = vat[1:]
        else:
            identification_type = ""
            identification_number = vat

        if partner.prefix_vat:
            identification_type = partner.prefix_vat

        identification_number = identification_number.replace("-", "").replace(".", "")
        return identification_type, identification_number

    def _get_fiscal_party(self, record):
        """Construye el nodo de identificación (comprador / sujeto retenido).

        Parseo de RIF/cédula (tipo + número), limpieza y validaciones de
        NIF/país/teléfono/correo comunes a factura y retención. Devuelve
        ``None`` si el registro no tiene contacto.
        """
        record.ensure_one()
        partner = self._get_party_source(record)
        if not partner:
            return None

        if not partner.vat:
            raise TfhkaDataError(_("The 'NIF' field of the Customer cannot be empty for digitalization."))

        identification_type, identification_number = self._parse_partner_identification(partner)

        if not partner.country_code:
            raise TfhkaDataError(_("The 'Country' field of the Customer cannot be empty for digitalization."))

        if not (partner.mobile or partner.phone):
            raise TfhkaDataError(_("The 'Mobile' field of the Customer cannot be empty for digitalization."))

        if not partner.email:
            raise TfhkaDataError(_("The 'Email' field of the Customer cannot be empty for digitalization."))

        return {
            "tipoIdentificacion": identification_type,
            "numeroIdentificacion": identification_number,
            "razonSocial": partner.name,
            "direccion": self._get_party_address(partner),
            "pais": partner.country_code,
            "telefono": [partner.mobile or partner.phone],
            "notificar": "Si" if record.company_id.notify_email_tfhka else "No",
            "correo": [partner.email],
        }
