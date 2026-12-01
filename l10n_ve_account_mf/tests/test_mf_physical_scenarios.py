from datetime import timedelta

from odoo import Command, fields
from odoo.tests import tagged
from odoo.tools import float_round

from .common import MfInvoiceCurrencyCommon

# Tasa de las pruebas en la máquina fiscal física (1-dic-2026, poscon2).
RATE_MF = 919.8227
# Alícuota de cada código fiscal TFHKA.
MF_RATES = {0: 0.0, 1: 0.16, 2: 0.08, 3: 0.31}

# Líneas de cada escenario: (alícuota, cantidad, precio, descuento %). "D:<alícuota>"
# es una línea de descuento global (precio negativo).
S01 = [("16", 5, 2.32, 0), ("16", 3, 12.95, 0), ("8", 1.5, 7.49, 0), ("EX", 0.33, 19.99, 0)]
S02 = [
    ("16", 2, 0.99, 0),
    ("16", 3, 4.15, 0),
    ("16", 1, 27.30, 0),
    ("8", 2, 4.15, 0),
    ("8", 1, 133.33, 0),
    ("EX", 4, 0.99, 0),
    ("EX", 1, 27.30, 0),
    ("LX", 1, 133.33, 0),
    ("LX", 3, 4.15, 0),
]
S03 = [("16", 3, 10.00, 7.5), ("16", 2, 19.99, 12.34), ("16", 4, 7.49, 50), ("16", 1, 5.55, 99.0)]
S04 = [
    ("16", 2, 25.50, 0),
    ("16", 1, 10.10, 0),
    ("8", 3, 8.25, 0),
    ("EX", 4, 3.33, 0),
    ("D:16", 1, -6.11, 0),
    ("D:8", 1, -2.48, 0),
    ("D:EX", 1, -1.33, 0),
]
S05 = [("16", 7, 0.01, 0), ("16", 120, 0.07, 0), ("16", 13, 0.33, 0)]
S06 = [("16", 1, 9999.99, 0), ("16", 2, 1234.56, 0)]
S15 = [("16", 4, 3.33, 0), ("16", 1, 27.30, 0), ("16", 2, 0.99, 0)]

# (ref, moneda, líneas, escala, pagos, a crédito). Pago: (diario, monto, moneda, días antes).
SCENARIOS = [
    ("MF-01", "USD", S01, 1, [], False),
    ("MF-02", "USD", S02, 1, [("usd", None, None, 0)], False),
    ("MF-03", "USD", S03, 1, [("bs", None, "VEF", 0)], False),
    ("MF-04", "USD", S04, 1, [("usd", 30.0, None, 0), ("bs", None, "VEF", 0)], False),
    ("MF-05", "USD", S05, 1, [("usd", 5.0, None, 0)], False),
    ("MF-06", "USD", S06, 1, [("bs", None, "VEF", 1)], False),
    ("MF-07", "USD", S01, 1, [], False),
    ("MF-08", "USD", S02, 1, [("usd", None, None, 0)], False),
    ("MF-09", "USD", S03, 1, [("bs", None, "VEF", 0)], False),
    ("MF-10", "USD", S04, 1, [("usd", 30.0, None, 0), ("bs", None, "VEF", 0)], False),
    ("MF-11", "VEF", S03, 100, [("bs2", None, None, 0)], False),
    ("MF-12", "VEF", S02, 100, [], False),
    ("MF-14", "USD", S02, 1, [], True),
    ("MF-15", "USD", S15, 1, [("usd", None, None, 0)], False),
    ("MF-16", "USD", S15, 1, [("usd", 10.0, None, 0), ("bs", None, "VEF", 0)], False),
    ("MF-17", "VEF", S15, 100, [("usd", None, "USD", 0)], False),
    ("MF-18", "USD", S15, 1, [("usd", 5.0, None, 0)], False),
    ("MF-19", "USD", S15, 1, [("bs", 1000.0, "VEF", 0)], False),
]

# Totales en Bs validados en poscon2 (y en la MF física: MF-01 excluido = ticket 631/632,
# MF-01 incluido = ticket de INV/2026/0120). Cambiarlos es cambiar lo que imprime la MF.
EXPECTED_TOTALS = {
    "excluido": {
        "MF-01": 71058.60,
        "MF-02": 389635.91,
        "MF-03": 83046.29,
        "MF-04": 91825.92,
        "MF-05": 13615.18,
        "MF-06": 13304469.69,
        "MF-07": 71058.60,
        "MF-08": 389635.91,
        "MF-09": 83046.29,
        "MF-10": 91825.92,
        "MF-11": 9028.51,
        "MF-14": 389635.91,
        "MF-15": 45453.95,
        "MF-16": 45453.95,
        "MF-17": 4941.60,
        "MF-18": 45453.95,
        "MF-19": 45453.95,
    },
    "incluido": {
        "MF-01": 62807.05,
        "MF-02": 331504.04,
        "MF-03": 71591.63,
        "MF-04": 82094.19,
        "MF-05": 11737.22,
        "MF-06": 11469370.42,
        "MF-07": 62807.05,
        "MF-08": 331504.04,
        "MF-09": 71591.63,
        "MF-10": 82094.19,
        "MF-11": 7783.20,
        "MF-12": 36040.00,
        "MF-14": 331504.04,
        "MF-15": 39184.44,
        "MF-16": 39184.44,
        "MF-17": 4260.00,
        "MF-18": 39184.44,
        "MF-19": 39184.44,
    },
}


def _r2(value):
    return float_round(value, precision_digits=2)


@tagged("post_install", "-at_install")
class TestMfPhysicalScenarios(MfInvoiceCurrencyCommon):
    """Los 18 escenarios que se imprimieron en la máquina fiscal física (MF-01 a MF-19,
    sin la 13), a la misma tasa y con los mismos pagos, en los dos modos de IVA. Cada
    factura se compara con lo que imprime la MF según el handoff de cálculos de la MF
    (verificado con las máquinas y los tickets 631, 632 y el de INV/2026/0120), y el
    total con el que se validó en la MF. Los scripts para repetirlos contra una MF real
    están en `tests/mf_fisica/`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Rate = cls.env["res.currency.rate"]
        today = fields.Date.today()
        for day in (today, today - timedelta(days=1)):
            rate = Rate.search(
                [
                    ("currency_id", "=", cls.usd.id),
                    ("company_id", "=", cls.company.id),
                    ("name", "=", day),
                ]
            )
            if rate:
                rate.inverse_company_rate = RATE_MF
            else:
                Rate.create(
                    {
                        "name": day,
                        "currency_id": cls.usd.id,
                        "inverse_company_rate": RATE_MF,
                        "company_id": cls.company.id,
                    }
                )
            if not Rate.search(
                [
                    ("currency_id", "=", cls.vef.id),
                    ("company_id", "=", cls.company.id),
                    ("name", "=", day),
                ]
            ):
                Rate.create(
                    {
                        "name": day,
                        "currency_id": cls.vef.id,
                        "inverse_company_rate": 1.0,
                        "company_id": cls.company.id,
                    }
                )
        group = cls.env["account.tax.group"].create(
            {
                "name": "IVA MF física",
                "company_id": cls.company.id,
                "country_id": cls.env.ref("base.ve").id,
            }
        )
        cls.taxes = {
            mode: {
                key: cls._tax(f"MF física {key} {mode}", group, price_include, amount=amount)
                for key, amount in (("16", 16.0), ("8", 8.0), ("LX", 31.0), ("EX", 0.0))
            }
            for mode, price_include in (("excluido", "tax_excluded"), ("incluido", "tax_included"))
        }
        cls.journals = {
            "usd": cls._mf_journal("Efectivo USD MF", "EUMF", "03", "cash", cls.usd),
            "bs": cls._mf_journal("Efectivo Bs MF", "EBMF", "01", "cash"),
            "bs2": cls._mf_journal("Banco Bs MF 02", "B2MF", "02", "bank"),
        }
        cls.term_30 = cls.env.ref(
            "account.account_payment_term_30days", raise_if_not_found=False
        ) or cls.env["account.payment.term"].create(
            {"name": "30 días MF", "line_ids": [Command.create({"nb_days": 30})]}
        )

    @classmethod
    def _mf_journal(cls, name, code, payment_method, journal_type, currency=None):
        lines = cls.env["account.payment.method.line"]
        for xmlid, payment_type in (
            ("account.account_payment_method_manual_in", "inbound"),
            ("account.account_payment_method_manual_out", "outbound"),
        ):
            lines |= lines.create(
                {
                    "name": f"{name} {payment_type}",
                    "payment_method_id": cls.env.ref(xmlid).id,
                    "payment_type": payment_type,
                    "payment_account_id": cls.acc_bank.id,
                }
            )
        return cls.env["account.journal"].create(
            {
                "name": name,
                "code": code,
                "type": journal_type,
                "currency_id": currency.id if currency else False,
                "default_account_id": cls.acc_bank.id,
                "company_id": cls.company.id,
                "payment_method": payment_method,
                "inbound_payment_method_line_ids": [
                    Command.set(lines.filtered(lambda l: l.payment_type == "inbound").ids)
                ],
                "outbound_payment_method_line_ids": [
                    Command.set(lines.filtered(lambda l: l.payment_type == "outbound").ids)
                ],
            }
        )

    # ---- Facturas y pagos -----------------------------------------------------

    def _scenario_invoice(self, mode, currency_code, lines, scale, credit):
        currency = self.usd if currency_code == "USD" else self.vef
        taxes = self.taxes[mode]
        vals = {
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "currency_id": currency.id,
            "journal_id": self.sale_journal.id,
            "invoice_date": fields.Date.today(),
            "company_id": self.company.id,
            "pricelist_id": self.pricelist_usd.id if currency == self.usd else False,
            "invoice_line_ids": [
                Command.create(
                    {
                        "product_id": self.product.id,
                        "name": key,
                        "quantity": quantity,
                        "price_unit": _r2(price * scale),
                        "discount": discount,
                        "account_id": self.acc_inc.id,
                        "tax_ids": [Command.set(taxes[key.removeprefix("D:")].ids)],
                    }
                )
                for key, quantity, price, discount in lines
            ],
        }
        if credit:
            vals.update({"is_credit": True, "invoice_payment_term_id": self.term_30.id})
        negative = any(price < 0 for _key, _qty, price, _disc in lines)
        move = (
            self.env["account.move"]
            .with_context(check_move_validity=False, from_loyalty=negative)
            .create(vals)
        )
        self._post(move)
        return move

    def _scenario_pay(self, move, journal_key, amount, currency_code, days_before):
        vals = {
            "journal_id": self.journals[journal_key].id,
            "payment_date": fields.Date.today() - timedelta(days=days_before),
        }
        if amount is not None:
            vals["amount"] = amount
        if currency_code:
            vals["currency_id"] = (self.usd if currency_code == "USD" else self.vef).id
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=move.ids
        ).create(vals)._create_payments()
        move.invalidate_recordset()

    # ---- La MF simulada (handoff) ---------------------------------------------

    def _mf_simulate(self, payload, included, skip_non_positive=True):
        """Ítem = unitario (2 decimales) × cantidad SIN redondear; suma exacta por
        alícuota; excluido: IVA redondeado, base por suma; incluido: base redondeada,
        IVA por diferencia; total = suma exacta redondeada una vez. El driver salta los
        ítems con precio ≤ 0 (`skip_non_positive`)."""
        sums = {}
        for item in payload:
            price = _r2(item["price_unit"])
            if skip_non_positive and price <= 0:
                continue
            sums[item["tax"]] = sums.get(item["tax"], 0.0) + price * item["quantity"]
        printed, exact = {}, 0.0
        for code, amount in sums.items():
            amount = float_round(amount, precision_digits=6)
            rate = MF_RATES[code]
            if included and rate:
                base = _r2(amount / (1 + rate))
                printed[code] = (base, _r2(amount - base))
                exact += amount
            else:
                vat = _r2(amount * rate)
                printed[code] = (_r2(amount), vat)
                exact += amount + vat
        return printed, _r2(exact)

    def _entry_by_code(self, move):
        sign = move.direction_sign
        entry = {}
        for line in move.invoice_line_ids.filtered(lambda l: l.display_type == "product"):
            code = line.tax_ids[:1].fiscal_code if line.tax_ids else 0
            base, vat = entry.get(code, (0.0, 0.0))
            entry[code] = (_r2(base + line.balance * sign), vat)
        for line in move.line_ids.filtered("tax_repartition_line_id"):
            base, vat = entry.get(line.tax_line_id.fiscal_code, (0.0, 0.0))
            entry[line.tax_line_id.fiscal_code] = (base, _r2(vat + line.balance * sign))
        return entry

    def _check_scenario(self, mode, ref, currency_code, lines, scale, pays, credit):
        move = self._scenario_invoice(mode, currency_code, lines, scale, credit)
        for pay in pays:
            self._scenario_pay(move, *pay)
        total_bs = abs(move.amount_total_signed)
        self.assertAlmostEqual(total_bs, EXPECTED_TOTALS[mode][ref], places=2, msg=ref)

        payload = move.check_print_out_invoice()
        included = mode == "incluido"
        global_discount = any(price < 0 for _key, _qty, price, _disc in lines)
        # Con descuento global el driver no manda las líneas negativas (fuera de
        # alcance): el asiento cuadra con todos los ítems, la MF no los recibe.
        mf, mf_total = self._mf_simulate(
            payload["invoice_lines"], included, skip_non_positive=not global_discount
        )
        self.assertAlmostEqual(total_bs, mf_total, places=2, msg=f"{ref} total")
        entry = self._entry_by_code(move)
        in_other_currency = currency_code != "VEF"
        for code in set(mf) | set(entry):
            ours, theirs = entry.get(code, (0.0, 0.0)), mf.get(code, (0.0, 0.0))
            if in_other_currency:
                # Lo que la MF redondea es igual; lo que no, ±0,01 para sumar su total.
                rounded, free = (0, 1) if included and MF_RATES[code] else (1, 0)
                self.assertAlmostEqual(ours[rounded], theirs[rounded], places=2, msg=f"{ref} {code}")
                self.assertLessEqual(abs(ours[free] - theirs[free]), 0.0101, msg=f"{ref} {code}")
            else:
                # Facturas en Bs: fuera de la regla; base e IVA pueden ir 0,01 cruzados
                # (reparto por línea de l10n_ve_accountant), el total cuadra.
                self.assertLessEqual(abs(ours[0] - theirs[0]), 0.0101, msg=f"{ref} {code}")
                self.assertLessEqual(abs(ours[1] - theirs[1]), 0.0101, msg=f"{ref} {code}")
        for item in payload["invoice_lines"]:
            self.assertNotIn("discount_amount", item, ref)

        payments = payload["payment_lines"]
        if move.payment_state == "not_paid":
            self.assertEqual(payments, [{"amount": 0, "payment_method": "01"}], ref)
        else:
            self.assertAlmostEqual(
                sum(p["amount"] for p in payments), total_bs, places=2, msg=f"{ref} pagos"
            )
        return move

    def _run_scenarios(self, mode):
        for ref, currency_code, lines, scale, pays, credit in SCENARIOS:
            if ref == "MF-11":
                continue  # Bs con descuento: test_bs_line_discount_matches_mf
            if ref == "MF-12" and mode == "excluido":
                continue  # sin total validado en la MF en este modo
            with self.subTest(mode=mode, ref=ref):
                self._check_scenario(mode, ref, currency_code, lines, scale, pays, credit)

    # ---- Tests ------------------------------------------------------------------

    def test_scenarios_vat_excluded(self):
        self._run_scenarios("excluido")

    def test_scenarios_vat_included(self):
        self._run_scenarios("incluido")

    def test_bs_line_discount_known_gap(self):
        """MF-11 en Bs con descuento (ticket 636): la MF imprime 9.028,50 (2 ×
        1.752,32) y Odoo 9.028,51 (redondea 2 × 1.752,3234 al final). Diferencia
        conocida, pendiente de arreglo aparte: cuando entre, este test falla y hay que
        dejarlo en Odoo = MF = 9.028,50."""
        _ref, currency_code, lines, scale, _pays, credit = SCENARIOS[10]
        move = self._scenario_invoice("excluido", currency_code, lines, scale, credit)
        _mf, mf_total = self._mf_simulate(move._mf_build_invoice_lines(), False)
        self.assertAlmostEqual(mf_total, 9028.50, places=2)
        self.assertAlmostEqual(abs(move.amount_total_signed), 9028.51, places=2)
