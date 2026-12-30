"""Copia de la imprenta simulada de ``test_tfhka_transient_errors`` (19.0, #1861), que este ambiente no tiene."""
import json
from unittest.mock import MagicMock

POST = "odoo.addons.l10n_ve_invoice_digital.services.tfhka_client.requests.post"


def _response(status, body):
    response = MagicMock(status_code=status)
    if isinstance(body, dict):
        response.text = json.dumps(body)
        response.json.return_value = body
    else:
        response.text = body
        response.json.side_effect = ValueError("not json")
    return response


HTML_502 = _response(502, "<html><body>502 Bad Gateway</body></html>")


class FakeTfhka:
    """Imprenta simulada. ``emision`` es la cola de respuestas de /Emision
    (una excepción se lanza); agotada, responde éxito. ``last`` es lo que devuelve /UltimoDocumento y
    ``docs`` lo que devuelve /EstadoDocumento (``state_answer`` lo reemplaza).
    Con ``echo=False`` la imprenta no dice de qué transacción es un documento.
    ``assigned`` es el número con que emite, si no es el recibido."""

    def __init__(self, emision=(), accepts_before_failing=False, echo=True):
        self.emision = list(emision)
        self.accepts_before_failing = accepts_before_failing
        self.echo = echo
        self.last = 100
        self.sent = []
        self.docs = {}
        self.state_answer = None
        self.assigned = None
        self.last_queries = 0

    def accept(self, number, transaction_id):
        self.last = number
        self.docs[number] = {
            "numeroControl": "00-%s" % number,
            "transaccionId": transaction_id if self.echo else "",
        }

    def __call__(self, url, json=None, **kwargs):
        if url.endswith("/ConsultaNumeraciones"):
            return _response(200, {"codigo": "200", "numeraciones": [
                {"serie": "NO APLICA", "correlativo": "1", "hasta": "100000"}]})
        if url.endswith("/UltimoDocumento"):
            self.last_queries += 1
            return _response(200, {"codigo": "200", "numeroDocumento": self.last})
        if url.endswith("/EstadoDocumento"):
            if self.state_answer:
                return self.state_answer
            state = self.docs.get(int(json["numeroDocumento"]))
            if not state:
                return _response(200, {"codigo": "203", "mensaje": "No existe"})
            return _response(200, {"codigo": "200", "estado": state})
        if url.endswith("/Emision"):
            identification = json["documentoElectronico"]["encabezado"]["identificacionDocumento"]
            number = int(identification["numeroDocumento"])
            self.sent.append(number)
            if self.emision:
                if self.accepts_before_failing:
                    self.accept(number, identification["transaccionId"])
                answer = self.emision.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return answer
            if number in self.docs:
                return _response(200, {"codigo": "201", "mensaje": "Documento duplicado"})
            issued = self.assigned or number
            self.accept(int(issued), identification["transaccionId"])
            return _response(200, {"codigo": "200", "resultado": {
                "numeroControl": "00-%s" % int(issued), "numeroDocumento": str(issued),
            }})
        return _response(200, {"codigo": "200"})
