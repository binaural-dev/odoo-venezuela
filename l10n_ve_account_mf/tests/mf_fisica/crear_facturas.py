"""Crea las facturas de prueba para la máquina fiscal (MF) física.

Se corre con ``odoo shell`` (ver README.md); no es un test y no se importa.
Busca o crea por nombre/atributo lo que necesita (cliente, impuestos,
productos, diarios, plazo), nada va con ids fijos. Guarda los ids de las
facturas en un JSON (``MF_IDS`` o, por omisión, ``mf_ids.json`` junto al
script) para que ``verificar_facturas.py`` los lea.

``MF_DRY_RUN=1``: no hace commit ni escribe el JSON; los datos viven solo en
la transacción (ver README para verificar y hacer rollback en el mismo run).
"""
# pylint: disable=undefined-variable,print-used
import json
import os
import traceback
from datetime import timedelta

from odoo import fields
from odoo.tests import Form

# "incluido": todas las facturas llevan impuestos con IVA incluido en el precio.
# "excluido": todas llevan impuestos con IVA excluido. Debe coincidir con el
# modo con que está configurada la MF (ver README).
MODO = "incluido"

DRY = os.environ.get("MF_DRY_RUN") == "1"
# MF_SOLO=MF-11,MF-12: solo esos escenarios (vacío = todos).
SOLO = {key.strip() for key in os.environ.get("MF_SOLO", "").split(",") if key.strip()}
INCL = MODO == "incluido"
LAB = "incl" if INCL else "excl"


def P(*args):
    print("@@", *args)


def stop(msg):
    P("FALTA:", msg)
    raise SystemExit("Detenido: %s" % msg)


def _ruta(var, nombre):
    ruta = os.environ.get(var)
    if ruta:
        return ruta
    base = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    return os.path.join(base, nombre)


if MODO not in ("incluido", "excluido"):
    stop("MODO debe ser 'incluido' o 'excluido'")

# --- datos base ------------------------------------------------------------
TODAY = fields.Date.context_today(env["account.move"])
YEST = TODAY - timedelta(days=1)
company = env.company
USD = env.ref("base.USD")
VEF = env.ref("base.VEF")
Tax = env["account.tax"]

for _day in (TODAY, YEST):
    if not env["res.currency.rate"].search_count(
        [("currency_id", "=", USD.id), ("name", "=", _day), ("company_id", "in", [company.id, False])]
    ):
        stop("no hay tasa USD del %s; créala antes de correr" % _day)

# Cliente, con una cédula ficticia: nueve dígitos que empiezan en 9 no son de
# nadie (como las pruebas de l10n_ve_contact).
TEST_VAT = "900015739"
partner = env["res.partner"].search([("name", "=", "TEST MF")], limit=1)
if not partner:
    partner = env["res.partner"].create(
        {"name": "TEST MF", "vat": TEST_VAT, "prefix_vat": "V", "taxpayer_type": "ordinary"}
    )
    P("cliente TEST MF creado", partner.id)
if (partner.prefix_vat, partner.vat) != ("V", TEST_VAT):
    partner.write({"prefix_vat": "V", "vat": TEST_VAT})

# Impuestos de venta porcentuales por tasa y modo (price_include).
RATES = {"16": (16.0, 1), "8": (8.0, 2), "LX": (31.0, 3), "EX": (0.0, 0)}


def get_tax(rate, code):
    cands = Tax.search(
        [("type_tax_use", "=", "sale"), ("amount_type", "=", "percent"), ("amount", "=", rate),
         ("company_id", "=", company.id), ("fiscal_code", "=", str(code))]
    )
    exact = cands.filtered(lambda t: t.price_include == INCL)
    if exact:
        return exact[0]
    if not rate:
        # El 0% no cambia con el modo; sirve cualquiera.
        if cands:
            return cands[0]
        stop("no hay impuesto de venta 0%% con fiscal_code %s" % code)
    if not cands:
        stop("no hay impuesto de venta %s%% con fiscal_code %s para copiar" % (rate, code))
    name = "IVA %s%% %s (TEST MF)" % (int(rate), "incluido" if INCL else "excluido")
    new = cands[0].copy(
        {"name": name, "price_include_override": "tax_included" if INCL else "tax_excluded"}
    )
    P("impuesto creado (copia de %s):" % cands[0].display_name, new.display_name)
    return new


T = {key: get_tax(rate, code) for key, (rate, code) in RATES.items()}

# Productos
PROD_NAMES = {
    "16": "Producto 16 (G)", "8": "Producto 8 (R)", "LX": "Producto 31 (A)",
    "EX": "Producto exento (E)", "DISC": "Descuento (DISC)",
}
PROD = {}
for key, pname in PROD_NAMES.items():
    prod = env["product.product"].search([("name", "=", pname)], limit=1)
    if not prod:
        prod = env["product.product"].create(
            {"name": pname, "type": "consu", "sale_ok": True, "list_price": 1.0}
        )
        P("producto creado", pname)
    PROD[key] = prod

# Diarios por payment_method y moneda.
Journal = env["account.journal"]


def get_journal(method, cur_is_usd):
    js = Journal.search(
        [("type", "in", ("cash", "bank")), ("payment_method", "=", method), ("company_id", "=", company.id)],
        order="id",
    )
    if cur_is_usd:
        js = js.filtered(lambda j: j.currency_id == USD)
    else:
        js = js.filtered(lambda j: not j.currency_id or j.currency_id == company.currency_id)
    if not js:
        stop("no hay diario con payment_method '%s' en %s" % (method, "USD" if cur_is_usd else "Bs"))
    return js[0]


JOURNAL = {"USD": get_journal("03", True), "BS01": get_journal("01", False), "BS02": get_journal("02", False)}

# Plazo de pago de 30 días.
term = env["account.payment.term"].search([("name", "in", ("30 Days", "30 días", "30 Días"))], limit=1)
if not term:
    term = env["account.payment.term"].create(
        {"name": "30 Days", "line_ids": [(0, 0, {"value": "percent", "value_amount": 100.0,
                                                  "delay_type": "days_after", "nb_days": 30})]}
    )
    P("plazo de pago creado")
if not DRY:
    env.cr.commit()  # pylint: disable=invalid-commit

# --- escenarios --------------------------------------------------------------
S01 = [("16", 5, 2.32, 0), ("16", 3, 12.95, 0), ("8", 1.5, 7.49, 0), ("EX", 0.33, 19.99, 0)]
S02 = [("16", 2, 0.99, 0), ("16", 3, 4.15, 0), ("16", 1, 27.30, 0), ("8", 2, 4.15, 0), ("8", 1, 133.33, 0),
       ("EX", 4, 0.99, 0), ("EX", 1, 27.30, 0), ("LX", 1, 133.33, 0), ("LX", 3, 4.15, 0)]
S03 = [("16", 3, 10.00, 7.5), ("16", 2, 19.99, 12.34), ("16", 4, 7.49, 50), ("16", 1, 5.55, 99.0)]
S04 = [("16", 2, 25.50, 0), ("16", 1, 10.10, 0), ("8", 3, 8.25, 0), ("EX", 4, 3.33, 0),
       ("D:16", 1, -6.11, 0), ("D:8", 1, -2.48, 0), ("D:EX", 1, -1.33, 0)]
S05 = [("16", 7, 0.01, 0), ("16", 120, 0.07, 0), ("16", 13, 0.33, 0)]
S06 = [("16", 1, 9999.99, 0), ("16", 2, 1234.56, 0)]
S15 = [("16", 4, 3.33, 0), ("16", 1, 27.30, 0), ("16", 2, 0.99, 0)]  # lista propia de MF-15 a MF-19

# (clave, descripción, moneda, líneas, escala de precios, pagos, a crédito)
# pago: (diario, monto o None, moneda del pago o None, fecha o None=hoy)
ESCENARIOS = [
    ("MF-01", "USD %s contado" % LAB, USD, S01, 1, [], False),
    ("MF-02", "USD %s impuestos mezclados pagada USD" % LAB, USD, S02, 1, [("USD",)], False),
    ("MF-03", "USD %s descuentos linea pagada Bs" % LAB, USD, S03, 1, [("BS01", None, VEF)], False),
    ("MF-04", "USD %s descuento global pago mixto" % LAB, USD, S04, 1,
     [("USD", 30.0), ("BS01", None, VEF)], False),
    ("MF-05", "USD %s precios chicos pago parcial USD" % LAB, USD, S05, 1, [("USD", 5.0)], False),
    ("MF-06", "USD %s montos grandes pagada Bs ayer" % LAB, USD, S06, 1, [("BS01", None, VEF, YEST)], False),
    ("MF-07", "USD %s contado" % LAB, USD, S01, 1, [], False),
    ("MF-08", "USD %s impuestos mezclados pagada USD" % LAB, USD, S02, 1, [("USD",)], False),
    ("MF-09", "USD %s descuentos linea pagada Bs" % LAB, USD, S03, 1, [("BS01", None, VEF)], False),
    ("MF-10", "USD %s descuento global pago mixto" % LAB, USD, S04, 1,
     [("USD", 30.0), ("BS01", None, VEF)], False),
    ("MF-11", "Bs %s descuentos linea pagada Bs (x100)" % LAB, VEF, S03, 100, [("BS02",)], False),
    ("MF-12", "Bs %s impuestos mezclados sin pago (x100)" % LAB, VEF, S02, 100, [], False),
    ("MF-14", "USD %s credito 30 dias" % LAB, USD, S02, 1, [], True),
    ("MF-15", "USD %s pagada USD IGTF" % LAB, USD, S15, 1, [("USD",)], False),
    ("MF-16", "USD %s pago USD 10 y resto Bs" % LAB, USD, S15, 1, [("USD", 10.0), ("BS01", None, VEF)], False),
    ("MF-17", "Bs %s x100 pagada USD IGTF" % LAB, VEF, S15, 100, [("USD", None, USD)], False),
    ("MF-18", "USD %s pago parcial USD 5" % LAB, USD, S15, 1, [("USD", 5.0)], False),
    ("MF-19", "USD %s pago parcial Bs 1000" % LAB, USD, S15, 1, [("BS01", 1000.0, VEF)], False),
]

IDS = {}


def lines_for(spec, scale):
    out = []
    for key, qty, price, disc in spec:
        taxk = key[2:] if key.startswith("D:") else key
        pid = PROD["DISC" if key.startswith("D:") else key].id
        out.append((0, 0, {"product_id": pid, "quantity": qty, "price_unit": round(price * scale, 2),
                           "discount": disc, "tax_ids": [(6, 0, T[taxk].ids)]}))
    return out


def pay(move, jkey, amount=None, cur=None, pdate=None):
    ctx = move.action_register_payment()["context"]
    form = Form(env["account.payment.register"].with_context(**ctx))
    form.journal_id = JOURNAL[jkey]
    form.payment_date = pdate or TODAY
    if cur and form.currency_id != cur:
        form.currency_id = cur
    if amount is not None:
        form.amount = amount
    form.save().action_create_payments()


def mk(key, desc, cur, spec, scale, pays, credit):
    ref = "%s %s" % (key, desc)
    try:
        with env.cr.savepoint():
            lines = lines_for(spec, scale)
            vals = {
                "move_type": "out_invoice", "partner_id": partner.id, "invoice_date": TODAY, "date": TODAY,
                "currency_id": cur.id, "ref": ref, "invoice_line_ids": lines,
                "pricelist_id": env["product.pricelist"].search([("currency_id", "=", cur.id)], limit=1).id or False,
            }
            if credit:
                vals.update({"is_credit": True, "invoice_payment_term_id": term.id})
            move = env["account.move"].with_context(
                from_loyalty=any(line[2]["price_unit"] < 0 for line in lines)
            ).create(vals)
            move._post()
            for args in pays:
                pay(move, *args)
        if not DRY:
            env.cr.commit()  # pylint: disable=invalid-commit
        IDS[key] = move.id
        P("OK", ref, move.name, move.currency_id.name, move.amount_total, move.payment_state)
    except Exception as exc:  # pylint: disable=broad-except
        P("FALLO", ref, repr(exc)[:400])
        traceback.print_exc()


P("MODO", MODO, "| fecha", TODAY, "| dry-run" if DRY else "")
for esc in ESCENARIOS:
    if not SOLO or esc[0] in SOLO:
        mk(*esc)

if DRY:
    P("DRY-RUN: sin commit ni JSON; verifica en el mismo run (README) o se descarta al salir")
else:
    ruta = _ruta("MF_IDS", "mf_ids.json")
    with open(ruta, "w", encoding="utf-8") as fh:
        json.dump(IDS, fh)
    P("ids guardados en", ruta)
