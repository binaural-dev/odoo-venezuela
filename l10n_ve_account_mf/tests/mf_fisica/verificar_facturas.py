"""Verifica las facturas creadas por ``crear_facturas.py`` contra una MF simulada.

Lee los ids del JSON (``MF_IDS`` o ``mf_ids.json`` junto al script), o de la
variable ``IDS`` si se corrió concatenado con ``crear_facturas.py``. Imprime una
fila por factura (OK o FALLA + motivo) y guarda los payloads en un JSON
(``MF_PAYLOADS`` o ``mf_payloads.json``). Con ``MF_DRY_RUN=1`` no escribe nada y
al final hace rollback de la transacción.
"""
# pylint: disable=undefined-variable,print-used
import json
import os

from odoo.tools import float_round

DRY = os.environ.get("MF_DRY_RUN") == "1"
RATE = {0: 0.0, 1: 0.16, 2: 0.08, 3: 0.31}


def P(*args):
    print("@@", *args)


def r2(value):
    return float_round(value, precision_digits=2)


def _ruta(var, nombre):
    ruta = os.environ.get(var)
    if ruta:
        return ruta
    base = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    return os.path.join(base, nombre)


def simular(move):
    """Devuelve el registro de resultado de una factura, o con ok=False y motivo."""
    sign = move.direction_sign
    rec = {"ref": move.ref, "name": move.name, "cur": move.currency_id.name, "total": move.amount_total,
           "total_bs": abs(move.amount_total_signed), "payment_state": move.payment_state,
           "residual_bs": abs(move.amount_residual_signed),
           "regla": move._mf_company_unit_rate() if move._mf_in_other_currency() else None}
    try:
        pl = move.check_print_out_invoice()
    except Exception as exc:  # pylint: disable=broad-except
        rec["ok"] = False
        rec["motivo"] = "check_print: %s" % (getattr(exc, "args", [str(exc)])[0])
        return rec
    rec["payload"] = pl
    products = move.invoice_line_ids.filtered(lambda line: line.display_type == "product")
    included = bool(products[:1].tax_ids[:1].price_include)
    # MF simulada: ítem = unitario de 2 decimales × cantidad SIN redondear; suma
    # exacta por alícuota; excluido: IVA redondeado; incluido: la base de cada
    # unidad (precio ÷ (1 + tasa)) a 4 decimales; total = suma exacta redondeada
    # una vez.
    sums, skipped = {}, []
    for item in pl["invoice_lines"]:
        price = r2(item["price_unit"])
        if price <= 0:
            if item["price_unit"]:
                skipped.append((item["quantity"], item["price_unit"]))
            continue
        if included and RATE[item["tax"]]:
            price = float_round(price / (1 + RATE[item["tax"]]), precision_digits=4)
        sums[item["tax"]] = sums.get(item["tax"], 0.0) + price * item["quantity"]
    mf_split, exact_total = {}, 0.0
    for code, amount in sums.items():
        amount = float_round(amount, precision_digits=8)
        vat = float_round(amount * RATE[code], precision_digits=8)
        mf_split[code] = (r2(amount), r2(vat))
        exact_total += amount + (vat if included else r2(vat))
    entry = {}
    for line in products:
        code = line.tax_ids[:1].fiscal_code if line.tax_ids else 0
        base, vat = entry.get(code, (0.0, 0.0))
        entry[code] = (r2(base + line.balance * sign), vat)
    for line in move.line_ids.filtered("tax_repartition_line_id"):
        code = line.tax_line_id.fiscal_code
        base, vat = entry.get(code, (0.0, 0.0))
        entry[code] = (base, r2(vat + line.balance * sign))
    mf_total = r2(exact_total)
    diffs = {code: (r2(entry.get(code, (0, 0))[0] - mf_split.get(code, (0, 0))[0]),
                    r2(entry.get(code, (0, 0))[1] - mf_split.get(code, (0, 0))[1]))
             for code in set(mf_split) | set(entry)}

    # Lo que la MF redondea (IVA en excluido, base en incluido) debe ser igual;
    # lo que no redondea puede ir ±0,01 para que el asiento sume su total.
    def code_ok(code, diff):
        rounded, free = (0, 1) if included and RATE.get(code) else (1, 0)
        return not diff[rounded] and abs(diff[free]) <= 0.01

    lines_ok = all(code_ok(c, d) for c, d in diffs.items()) and r2(mf_total - rec["total_bs"]) == 0
    no_q = not any("discount_amount" in item for item in pl["invoice_lines"])
    pp = pl["payment_lines"]
    sum_pays = r2(sum(p["amount"] for p in pp))
    if move.payment_state == "not_paid":
        pays_ok = len(pp) == 1 and not pp[0]["amount"] and str(pp[0]["payment_method"]) == "01"
    else:
        pays_ok = r2(sum_pays - rec["total_bs"]) == 0
    rec.update({"mf_total": mf_total, "mf": mf_split, "asiento": entry, "dif": diffs,
                "items_saltados_por_driver": skipped, "sum_pagos": sum_pays, "incluido": included})
    rec["ok"] = lines_ok and no_q and pays_ok
    motivos = [txt for txt, bad in (("asiento≠MF", not lines_ok), ("q-", not no_q), ("pagos", not pays_ok)) if bad]
    if skipped:
        motivos.append("descuento global: el driver salta %s ítems ≤ 0" % len(skipped))
    rec["motivo"] = ", ".join(motivos)
    return rec


ids = globals().get("IDS")
if ids is None:
    with open(_ruta("MF_IDS", "mf_ids.json"), encoding="utf-8") as fh:
        ids = json.load(fh)
out = {}
for key, mid in sorted(ids.items()):
    move = env["account.move"].browse(mid)
    rec = simular(move)
    out[key] = rec
    if "payload" not in rec:
        P(key, move.name, "FALLA", rec["motivo"])
        continue
    pp = rec["payload"]["payment_lines"]
    P(key, move.name, rec["cur"], "incl" if rec["incluido"] else "excl", "total_bs", rec["total_bs"],
      "mf", rec["mf_total"], "pagos", [(p["payment_method"], p["amount"]) for p in pp], move.payment_state,
      "OK" if rec["ok"] else "FALLA " + rec["motivo"],
      {c: d for c, d in rec["dif"].items() if d != (0.0, 0.0)} or "")
if DRY:
    env.cr.rollback()
    P("DRY-RUN: rollback hecho, no quedó nada")
else:
    ruta = _ruta("MF_PAYLOADS", "mf_payloads.json")
    with open(ruta, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, default=str, ensure_ascii=False)
    P("payloads guardados en", ruta)
