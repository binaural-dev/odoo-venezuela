import json
import logging

import requests

from odoo import _, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

# Endpoints de la imprenta digital de The Factory HKA (relativos a company.url_tfhka).
TFHKA_ENDPOINTS = {
    "emision": "/Emision",
    "ultimo_documento": "/UltimoDocumento",
    "consulta_numeraciones": "/ConsultaNumeraciones",
    "asignar_numeraciones": "/AsignarNumeraciones",
    "anular": "/Anular",
    "descarga_archivo": "/DescargaArchivo",
    "estado_documento": "/EstadoDocumento",
}

# Timeout (segundos) para las llamadas HTTP a TFHKA.
TFHKA_TIMEOUT = 10

# A partir de este estado HTTP, una respuesta sin "codigo" de negocio no la
# dio la aplicación de TFHKA (502/503/504 del gateway, 500, 52x): es un fallo
# transitorio y la cola reintenta.
TFHKA_TRANSIENT_HTTP_STATUS_FROM = 500

# Además: HTTP y "codigo" de negocio que significan "vuelve a intentarlo"
# (tiempo agotado, demasiadas peticiones, consulta repetida antes de tiempo, o
# el servicio interno de TFHKA sin responder), no un rechazo del documento.
TFHKA_TRANSIENT_HTTP_STATUS = (408, 429)
TFHKA_TRANSIENT_CODES = ("99", "500")
# Rechazos que aseguran que el documento NO se emitió (datos inválidos).
TFHKA_REJECTED_CODES = ("203", "205")

# Rechazo de /Emision porque ese número ya está registrado.
TFHKA_DUPLICATE_DOCUMENT_CODE = "201"

# Respuesta de /EstadoDocumento cuando el documento no existe.
TFHKA_NOT_FOUND_CODES = ("203",)

# Marcador del mensaje de negocio de TFHKA para "no repitas esta consulta
# tan seguido" (ej. ConsultaNumeraciones llamado dos veces en <30s). Usado
# por tfhka.digitalization.mixin para decidir si vale la pena un único
# reintento con espera, en vez de tratarlo como cualquier otro error.
RATE_LIMIT_MESSAGE_MARKER = "realizada previamente"


def _is_rate_limit_message(message):
    return bool(message) and RATE_LIMIT_MESSAGE_MARKER in message.lower()


class TfhkaBusinessError(UserError):
    """UserError levantado cuando TFHKA respondió HTTP 200 con un ``codigo``
    de negocio distinto de éxito (200) o del caso especial 203+ultimo_documento.

    Lleva el código original en ``tfhka_code`` para que
    ``tfhka.digitalization.mixin`` pueda clasificar el fallo (error grave vs
    error de datos) sin tener que parsear el mensaje de negocio.
    """

    def __init__(self, message, tfhka_code=None):
        super().__init__(message)
        self.tfhka_code = tfhka_code


class TfhkaConnectionError(UserError):
    """UserError levantado cuando TFHKA no dio una respuesta (timeout, DNS,
    conexión rechazada, o un HTTP 5xx sin "codigo") -- un fallo de
    transporte, no una respuesta (de negocio o de validación) de TFHKA. No
    garantiza que TFHKA no haya recibido la petición: ver
    ``tfhka.service.base._resolve_unconfirmed_emission``.

    A diferencia de ``TfhkaBusinessError``/``TfhkaDataError``, esto es, por
    definición, transitorio: ``tfhka.digitalization.mixin`` lo reintenta
    solo (vuelve el documento a 'queued' en vez de 'error') en vez de cortar
    el encolado y esperar una intervención humana -- ver HD-15695.
    """


class TfhkaAuthConnectionError(TfhkaConnectionError, ValidationError):
    """Fallo transitorio al autenticar. Sigue siendo un ``ValidationError``
    para quien configura la compañía, y reintentable para la cola."""


def _business_code(response):
    try:
        body = response.json()
    except ValueError:
        return None
    if isinstance(body, dict) and body.get("codigo") is not None:
        return str(body.get("codigo"))
    return None


def _is_transient_failure(status_code, code):
    """``True`` si la respuesta significa "vuelve a intentarlo". Manda el
    ``codigo`` de negocio; sin él, decide el estado HTTP."""
    if code is not None:
        return code in TFHKA_TRANSIENT_CODES
    return status_code >= TFHKA_TRANSIENT_HTTP_STATUS_FROM or status_code in TFHKA_TRANSIENT_HTTP_STATUS


class TfhkaApiClient(models.AbstractModel):
    """Cliente HTTP de la API de The Factory HKA.

    Capa de transporte pura (paralela a ``unidigital.api.client``):
    autenticación, ejecución de la petición y normalización de la respuesta.
    La compañía se pasa **explícitamente** en cada método; este servicio nunca
    lee ``self.env.company``. El armado de los payloads vive en
    ``tfhka.document.service`` / ``tfhka.retention.service``.
    """

    _name = "tfhka.api.client"
    _description = "TFHKA API Client"

    def _base_url(self, company):
        if company.url_tfhka:
            return company.url_tfhka.rstrip("/")
        raise UserError(_("The URL is not configured in the company settings."))

    def _token(self, company):
        if company.token_auth_tfhka:
            return company.token_auth_tfhka
        raise ValidationError(_("Configuration error: The authentication token is empty."))

    def _log_call(self, company, endpoint, payload, origin, status_code, response_payload, success):
        log_vals = {
            "company_id": company.id,
            "endpoint": endpoint,
            "http_method": "POST",
            "request_payload": json.dumps(
                self.env["tfhka.api.log"]._sanitize_payload(payload),
                default=str,
                indent=2,
            )
            if payload
            else False,
            "status_code": status_code,
            "response_payload": str(response_payload) if response_payload is not None else False,
            "success": bool(success),
        }
        if origin:
            log_vals.update(
                {
                    "res_model": origin._name,
                    "res_id": origin.id,
                    "res_name": origin.display_name,
                }
            )

        # Persist in an isolated cursor: the caller often raises right after
        # this (e.g. a UserError for a business error TFHKA returned), which
        # rolls back the current transaction and would silently wipe out the
        # very log row we just wrote if it shared that transaction.
        try:
            with self.pool.cursor() as log_cr:
                self.env(cr=log_cr)["tfhka.api.log"].sudo().create(log_vals)
        except Exception:
            _logger.exception("TFHKA: failed to persist API log entry for %s", endpoint)

    def _get_business_error_message(self, data, code):
        """Mensaje de un rechazo de negocio. TFHKA manda ``mensaje`` o
        ``validaciones`` vacíos y el usuario veía «None» (tarea 90435)."""
        message = data.get("mensaje") or _("no message (code %(code)s)", code=code)
        return (
            _("Error in the API response: %(message)s \n%(validation)s")
            % {"message": message, "validation": data.get("validaciones") or ""}
        ).strip()

    def _request(self, company, endpoint_key, payload, _retried=False, origin=None):
        """Ejecuta un POST a TFHKA y devuelve la respuesta decodificada.

        Preserva el protocolo actual: ``codigo == "200"`` ok, ``codigo == "203"``
        con validaciones en ``ultimo_documento`` -> 0, 401 -> regenera el token y
        reintenta **una sola vez**, HTTP != 200 -> ``TfhkaBusinessError`` (con el
        ``codigo`` de negocio si el cuerpo lo trae -- TFHKA a veces devuelve el
        mismo shape ``{"codigo", "mensaje", "validaciones"}`` bajo un status HTTP
        distinto de 200, p. ej. 400 por un campo que excede su longitud), y
        ``RequestException`` -> ``UserError`` (sin código, es un fallo de
        transporte). Cada intento (incluido el reintento tras un 401) se
        registra en ``tfhka.api.log``.
        """
        base_url = self._base_url(company)
        endpoint = TFHKA_ENDPOINTS.get(endpoint_key)

        if not endpoint:
            raise UserError(
                _("Endpoint '%(endpoint_key)s' is not defined.") % {"endpoint_key": endpoint_key}
            )

        url = f"{base_url}{endpoint}"
        headers = {"Authorization": f"Bearer {self._token(company)}"}

        try:
            response = requests.post(url, json=payload, headers=headers, timeout=TFHKA_TIMEOUT)

            if response.status_code == 200:
                data = response.json()
                # TFHKA devuelve "codigo" indistintamente como entero o cadena
                # según el endpoint; se normaliza para no depender del tipo.
                code = str(data.get("codigo"))
                response_json = json.dumps(
                    self.env["tfhka.api.log"]._sanitize_payload(data),
                    default=str,
                    indent=2,
                )
                if code == "200":
                    self._log_call(
                        company, endpoint, payload, origin, response.status_code, response_json, True
                    )
                    return data
                elif code == "203" and data.get("validaciones") and endpoint_key == "ultimo_documento":
                    self._log_call(
                        company, endpoint, payload, origin, response.status_code, response_json, False
                    )
                    return 0
                else:
                    _logger.error("Error in the API response: %s \n%s", data.get('mensaje'), data.get('validaciones'))
                    self._log_call(
                        company, endpoint, payload, origin, response.status_code, response_json, False
                    )
<<<<<<< HEAD
                    raise TfhkaBusinessError(
                        self._get_business_error_message(data, code),
                        tfhka_code=code,
                    )
=======
                    message = _("Error in the API response: %(message)s \n%(validation)s") % {
                        "message": data.get('mensaje'), "validation": data.get('validaciones'),
                    }
                    if code in TFHKA_TRANSIENT_CODES:
                        raise TfhkaConnectionError(message)
                    raise TfhkaBusinessError(message, tfhka_code=code)
>>>>>>> 860bc5742 (Merge pull request #1861 from binaural-dev/19.0_fix-ti_17231_tfhka_cola_502)
            if response.status_code == 401:
                if _retried:
                    _logger.error("TFHKA authentication still failing after token refresh.")
                    self._log_call(
                        company, endpoint, payload, origin, response.status_code, response.text, False
                    )
                    raise UserError(_("TFHKA authentication failed: the token is invalid even after refreshing it. Please verify the credentials."))
                _logger.error("Error 401: Invalid or expired token. Refreshing and retrying once.")
                self._log_call(
                    company, endpoint, payload, origin, response.status_code, response.text, False
                )
                company.generate_token_tfhka()
                return self._request(company, endpoint_key, payload, _retried=True, origin=origin)
            else:
                _logger.error("HTTP error %s: %s", response.status_code, response.text)
                self._log_call(
                    company, endpoint, payload, origin, response.status_code, response.text, False
                )
                # TFHKA doesn't always wrap a business error in HTTP 200 --
                # some validation failures (e.g. a field exceeding its max
                # length) come back as a non-200 HTTP status whose body is
                # still the same {"codigo", "mensaje", "validaciones"} shape.
                # Without this, those responses would raise a plain UserError
                # with no .tfhka_code, so the mixin could never classify them
                # as 'data_error' even for codes 203/205.
                tfhka_code = _business_code(response)
                if _is_transient_failure(response.status_code, tfhka_code):
                    raise TfhkaConnectionError(
                        _("The Factory HKA is temporarily unavailable (HTTP %(status_code)s).")
                        % {"status_code": response.status_code}
                    )
                raise TfhkaBusinessError(
                    _("HTTP error %(status_code)s: %(text)s")
                    % {"status_code": response.status_code, "text": response.text},
                    tfhka_code=tfhka_code,
                )
        except requests.exceptions.RequestException as e:
            _logger.error("Error connecting to the API: %s", e)
            self._log_call(company, endpoint, payload, origin, None, str(e), False)
            raise TfhkaConnectionError(_("Error connecting to the API: %(error)s") % {"error": e})

    def authenticate(self, company, payload):
        """POST /Autenticacion. Único punto de salida HTTP para el login de
        company -- antes vivía directamente en ``res.company.generate_token_tfhka``
        con su propio ``requests.post``, sin pasar por este cliente. Sin URL
        en la compañía (``_base_url``) no sale la llamada: así queda una base
        neutralizada, cuyo ``neutralize.sql`` borra URL, usuario, clave y
        token. Transporte puro: devuelve la ``Response`` cruda,
        la interpretación de negocio (guardar token, sincronizar series, ...)
        sigue en ``res.company`` porque necesita escribir en ese registro
        específico."""
        url = f"{self._base_url(company)}/Autenticacion"
        try:
            response = requests.post(url, json=payload, timeout=TFHKA_TIMEOUT)
        except requests.exceptions.RequestException as e:
            _logger.error("Error connecting to the TFHKA API: %s", e)
            self._log_call(company, "/Autenticacion", payload, None, None, str(e), False)
            raise TfhkaAuthConnectionError(_("Error connecting to the TFHKA API: %s", e)) from e
        if _is_transient_failure(response.status_code, _business_code(response)):
            self._log_call(company, "/Autenticacion", payload, None, response.status_code, response.text, False)
            raise TfhkaAuthConnectionError(
                _("The Factory HKA is temporarily unavailable (HTTP %(status_code)s).")
                % {"status_code": response.status_code}
            )
        return response

    # ------------------------------------------------------------------
    # Endpoints
    # ------------------------------------------------------------------

    def emit(self, company, payload, origin=None):
        """POST /Emision. Devuelve la respuesta validada."""
        return self._request(company, "emision", payload, origin=origin)

    def get_document_state(self, company, document_type, document_number, series="", origin=None):
        """POST /EstadoDocumento. Devuelve el nodo ``estado`` del documento
        (``numeroControl``, ``transaccionId``, ...) o ``{}`` si no existe.
        Cualquier otro rechazo (p. ej. consulta repetida antes de tiempo) se
        propaga: no dice si el documento existe."""
        payload = {
            "serie": series,
            "tipoDocumento": document_type,
            "numeroDocumento": document_number,
            "transaccionId": "",
        }
        try:
            response = self._request(company, "estado_documento", payload, origin=origin)
        except TfhkaBusinessError as error:
            if error.tfhka_code not in TFHKA_NOT_FOUND_CODES:
                raise
            return {}
        return response.get("estado") or {}

    def annul(self, company, payload, origin=None):
        """POST /Anular. Anula un documento digital (serie/tipo/numero + motivo)."""
        return self._request(company, "anular", payload, origin=origin)

    def download_document(self, company, document_type, document_number, series="", origin=None):
        """POST /DescargaArchivo. Devuelve el PDF ya digitalizado en base64
        (campo ``archivo`` de la respuesta), para adjuntarlo a un correo sin
        guardarlo en el documento de origen."""
        payload = {
            "serie": series,
            "tipoDocumento": document_type,
            "numeroDocumento": document_number,
        }
        return self._request(company, "descarga_archivo", payload, origin=origin)

    def get_last_document_number(self, company, document_type, series="", origin=None):
        """POST /UltimoDocumento. Devuelve el último número como entero (0 si no existe).

        ``numeroDocumento = 0`` es un valor legítimo: significa que la serie aún
        no tiene documentos emitidos, que es justo el caso de una instalación
        nueva. La comprobación por veracidad devolvía la respuesta completa (un
        dict) en ese caso, y los llamadores reventaban al hacer ``int(last) + 1``
        o ``last + 1``.
        """
        payload = {
            "serie": series,
            "tipoDocumento": document_type,
        }
        response = self._request(company, "ultimo_documento", payload, origin=origin)

        if not isinstance(response, dict):
            return int(response or 0)
        try:
            return int(response.get("numeroDocumento") or 0)
        except (TypeError, ValueError):
            _logger.warning(
                "TFHKA devolvio un numeroDocumento no numerico: %r",
                response.get("numeroDocumento"),
            )
            return 0

    def assign_numbering(self, company, detalle_asignacion, origin=None):
        """POST /AsignarNumeraciones. Reserva por adelantado un rango de
        ``numeroDocumento`` (y su ``numeroControl`` correspondiente) para una
        emisión por lotes. Devuelve la respuesta completa de TFHKA
        (``rangosAsignados``, ``detallesReserva``, ``fechaAsignacion``, ...)."""
        payload = {"detalleAsignacion": detalle_asignacion}
        return self._request(company, "asignar_numeraciones", payload, origin=origin)

    def query_numbering(self, company, series="", origin=None):
        """POST /ConsultaNumeraciones. Valida que la serie exista y tenga rango."""
        payload = {
            "serie": series,
            "tipoDocumento": "",
            "prefix": "",
        }
        response = self._request(company, "consulta_numeraciones", payload, origin=origin)

        if response:
            approves = False
            found_series = False
            for numbering in response.get("numeraciones", []):
                series_tfhka = numbering.get("serie", "")
                if series_tfhka != series and series_tfhka != "NO APLICA":
                    continue

                end_number = numbering.get("hasta")
                start_number = numbering.get("correlativo")
                found_series = True

                if int(start_number) < int(end_number):
                    approves = True
                    break

            if not found_series:
                raise UserError(
                    _(
                        "The series '%(series)s' is not configured in The Factory HKA. "
                        "Please contact the administrator."
                    )
                    % {"series": series}
                )

            if not approves:
                raise UserError(_("The numbering range is exhausted. Please contact the administrator."))

            return
