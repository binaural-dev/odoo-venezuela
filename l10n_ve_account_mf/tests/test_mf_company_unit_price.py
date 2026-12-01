import logging
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import tagged
from odoo.tools import float_round

from .common import RATE, MfInvoiceCurrencyCommon

_logger = logging.getLogger(__name__)

# Alícuota de cada código fiscal (TFHKA): 0 exento, 1 general, 2 reducida,
# 3 adicional.
MF_RATES = {0: 0.0, 1: 0.16, 2: 0.08, 3: 0.31}


def _r2(value):
    return float_round(value, precision_digits=2)


@tagged("post_install", "-at_install")
class TestMfCompanyUnitPrice(MfInvoiceCurrencyCommon):
    """Factura en USD de una compañía en Bs que imprime por máquina fiscal: el
    asiento en Bs se calcula desde el unitario en Bs redondeado («Product
    Price»), igual que lo que imprime la MF, y cuadra con ella al céntimo."""

    # ---- Máquina fiscal simulada ---------------------------------------------

    def _mf_simulate(self, payload, included):
        """Lo que imprime la MF con ese payload, según el handoff de cálculos
        de la MF (verificado con máquinas reales): cada ítem es unitario (2
        decimales) × cantidad SIN redondear, y la suma de cada alícuota no se
        redondea por línea. Excluido: IVA = round(base × tasa), total por
        suma. Incluido: base = round(total ÷ (1 + tasa)), IVA por diferencia.
        El total del documento es la suma exacta redondeada una vez.
        ({código fiscal: (base impresa, IVA impreso)}, total)."""
        sums = {}
        for item in payload:
            price = _r2(item["price_unit"])
            if price <= 0:
                continue  # TfhkaDriver salta los ítems sin precio.
            sums[item["tax"]] = sums.get(item["tax"], 0.0) + price * item["quantity"]
        printed, exact_total = {}, 0.0
        for code, amount in sums.items():
            amount = float_round(amount, precision_digits=6)
            rate = MF_RATES[code]
            if included and rate:
                base = _r2(amount / (1 + rate))
                printed[code] = (base, _r2(amount - base))
                exact_total += amount
            else:
                vat = _r2(amount * rate)
                printed[code] = (_r2(amount), vat)
                exact_total += amount + vat
        return printed, _r2(exact_total)

    def _entry_by_code(self, move):
        """Asiento en Bs por código fiscal: {código: (base, IVA)}."""
        sign = move.direction_sign
        result = {}
        for line in move.invoice_line_ids:
            code = line.tax_ids[:1].fiscal_code if line.tax_ids else 0
            base, vat = result.get(code, (0.0, 0.0))
            result[code] = (_r2(base + line.balance * sign), vat)
        for line in move.line_ids.filtered("tax_repartition_line_id"):
            code = line.tax_line_id.fiscal_code
            base, vat = result.get(code, (0.0, 0.0))
            result[code] = (base, _r2(vat + line.balance * sign))
        return result

    def _without_mf_unit(self):
        """El asiento como antes del cambio: la factura no se valora por el
        unitario en Bs (ni el paso final ni la base del IVA incluido)."""
        AccountMove = type(self.env["account.move"])
        # create=True: la prueba en rojo corre estos tests contra el código
        # anterior, que no tiene el método.
        return patch.object(
            AccountMove, "_mf_company_unit_valued", lambda self: False, create=True
        )

    def _assert_matches_mf(self, move, included, label):
        payload = move._mf_build_invoice_lines()
        mf, mf_total = self._mf_simulate(payload, included)
        entry = self._entry_by_code(move)
        self.assertEqual(set(mf), set(entry), label)
        # El total (lo que se cobra) es el de la MF, al céntimo.
        self.assertAlmostEqual(abs(move.amount_total_signed), mf_total, places=2, msg=label)
        receivable = move.line_ids.filtered(lambda line: line.display_type == "payment_term")
        self.assertAlmostEqual(
            -sum(receivable.mapped("balance")) * move.direction_sign, mf_total, places=2, msg=label
        )
        for code in sorted(mf):
            # Lo que la MF redondea (IVA en excluido, base en incluido) es
            # igual; lo que no redondea puede ir un céntimo arriba o abajo
            # para que el asiento sume su total.
            rounded, free = (0, 1) if included and MF_RATES[code] else (1, 0)
            self.assertAlmostEqual(
                entry[code][rounded], mf[code][rounded], places=2, msg=f"{label} {code}"
            )
            self.assertLessEqual(
                abs(entry[code][free] - mf[code][free]), 0.0101, msg=f"{label} {code}"
            )
        # Sin descuentos por monto (`q-`): el ítem ya es lo del asiento.
        for item in payload:
            self.assertNotIn("discount_amount", item, label)
        return payload, mf, entry

    def _check_case(self, label, lines, included=False):
        """Factura publicada con el cambio contra la misma sin él: en USD
        igual; en Bs, el asiento cuadra con la MF simulada. Deja en el log la
        fila de la tabla del informe."""
        move = self._invoice(self.usd, lines)
        with self._without_mf_unit():
            before = self._invoice(self.usd, lines)
        payload, mf, entry = self._assert_matches_mf(move, included, label)

        # Montos en USD: los mismos que sin el cambio.
        for field in ("amount_untaxed", "amount_tax", "amount_total"):
            self.assertAlmostEqual(move[field], before[field], places=2, msg=f"{label} {field}")
        self.assertEqual(
            move.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.amount_currency)),
            before.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.amount_currency)),
            label,
        )

        before_entry = self._entry_by_code(before)
        for code in sorted(mf):
            _logger.info(
                "MF-CASE|%s|alicuota=%s|asiento base=%.2f iva=%.2f|mf base=%.2f iva=%.2f"
                "|antes base=%.2f iva=%.2f",
                label,
                code,
                *entry[code],
                *mf[code],
                *before_entry[code],
            )
        _logger.info(
            "MF-TOTAL|%s|asiento=%.2f|mf=%.2f|antes=%.2f|usd=%.2f",
            label,
            abs(move.amount_total_signed),
            self._mf_simulate(payload, included)[1],
            abs(before.amount_total_signed),
            move.amount_total,
        )
        for line, old, item in zip(
            move.invoice_line_ids, before.invoice_line_ids, payload, strict=True
        ):
            _logger.info(
                "MF-LINE|%s|%s x %s desc %s%%|unit_bs=%s|asiento=%.2f|antes=%.2f|usd x tasa=%.4f",
                label,
                line.quantity,
                line.price_unit,
                line.discount,
                item["price_unit"],
                abs(line.balance),
                abs(old.balance),
                abs(line.amount_currency) * RATE,
            )
        return move, payload

    # ---- Casos -----------------------------------------------------------

    def test_01_excluded_tax(self):
        move, payload = self._check_case(
            "1 excluido",
            [(5, 2.32, self.tax_excluded, 0), (3, 12.95, self.tax_excluded, 0)],
        )
        self.assertEqual([item["price_unit"] for item in payload], [1863.75, 10403.25])
        self.assertEqual(
            move.invoice_line_ids.mapped(lambda line: abs(line.balance)), [9318.75, 31209.75]
        )

    def test_02_fractional_quantities(self):
        move, payload = self._check_case(
            "2 fraccionarias",
            [(1.5, 7.49, self.tax_excluded, 0), (0.33, 19.99, self.tax_exempt, 0)],
        )
        # $ 7,49 × 803,34 = 6.017,0166 y $ 19,99 × 803,34 = 16.058,7666.
        self.assertEqual([item["price_unit"] for item in payload], [6017.02, 16058.77])
        self.assertEqual(
            move.invoice_line_ids.mapped(lambda line: abs(line.balance)), [9025.53, 5299.39]
        )

    def test_03_mixed_rates(self):
        self._check_case(
            "3 alicuotas",
            [
                (5, 2.32, self.tax_excluded, 0),
                (2, 4.15, self.tax_reduced, 0),
                (3, 1.13, self.tax_reduced, 0),
                (1.5, 7.49, self.tax_exempt, 0),
            ],
        )

    def test_04_line_discounts(self):
        self._check_case(
            "4 descuentos",
            [
                (4, 12.95, self.tax_excluded, 7.5),
                (3, 19.99, self.tax_excluded, 12.34),
                (2, 10.0, self.tax_excluded, 50),
            ],
        )

    def test_05_included_tax_several_lines(self):
        self._check_case(
            "5 incluido 16",
            [
                (3, 1.13, self.tax_included, 0),
                (7, 0.37, self.tax_included, 0),
                (2, 12.95, self.tax_included, 0),
                (1.5, 7.49, self.tax_included, 0),
            ],
            included=True,
        )

    def test_05b_included_tax_mixed_rates(self):
        self._check_case(
            "5b incluido mixto",
            [
                (2, 12.95, self.tax_included, 0),
                (5, 2.32, self.tax_included, 7.5),
                (3, 4.15, self.tax_reduced_included, 0),
                (2, 4.15, self.tax_exempt_included, 0),
            ],
            included=True,
        )

    def test_06_large_and_small_amounts(self):
        move, payload = self._check_case(
            "6 grandes y chicos",
            [
                (1, 9999.99, self.tax_excluded, 0),
                (120, 0.07, self.tax_excluded, 0),
                (7, 0.01, self.tax_excluded, 0),
            ],
        )
        self.assertEqual([item["price_unit"] for item in payload], [8033391.97, 56.23, 8.03])

    def _exchange_difference(self, move):
        """Diferencia en cambio en Bs que dejó la conciliación de la cuenta por
        cobrar (asientos del diario de diferencia en cambio)."""
        receivable = move.line_ids.filtered(lambda line: line.display_type == "payment_term")
        partials = receivable.matched_debit_ids | receivable.matched_credit_ids
        counterparts = (partials.debit_move_id | partials.credit_move_id) - receivable
        exchange_moves = partials.exchange_move_id | counterparts.move_id.filtered(
            lambda m: m.journal_id == self.company.currency_exchange_journal_id
        )
        amount = sum(
            exchange_moves.line_ids.filtered(
                lambda line: line.account_id == receivable.account_id
            ).mapped("balance")
        )
        return amount, exchange_moves

    def test_07_full_payment_in_usd(self):
        lines = [
            (4, 12.95, self.tax_excluded, 7.5),
            (3, 19.99, self.tax_excluded, 12.34),
            (1.5, 7.49, self.tax_reduced, 0),
        ]
        move, _payload = self._check_case("7 pago USD", lines)
        with self._without_mf_unit():
            before = self._invoice(self.usd, lines)
        for invoice, label in ((move, "ahora"), (before, "antes")):
            self._pay(invoice, self.bank_usd)
            self.assertIn(invoice.payment_state, ("paid", "in_payment"), label)
            self.assertTrue(invoice.currency_id.is_zero(invoice.amount_residual), label)
            self.assertTrue(invoice.company_currency_id.is_zero(invoice.amount_residual_signed), label)
            exchange, exchange_moves = self._exchange_difference(invoice)
            _logger.info(
                "MF-PAYMENT|%s|total_bs=%.2f|usd=%.2f|usd x tasa=%.2f|diferencia_cambio_bs=%.2f|%s",
                label,
                abs(invoice.amount_total_signed),
                invoice.amount_total,
                _r2(invoice.amount_total * RATE),
                exchange,
                exchange_moves.mapped("name"),
            )
        charges = patch.object(
            type(self.env["account.move"]), "_mf_journal_charges_igtf", return_value=True
        )
        igtf = patch.object(type(self.env["account.move"]), "_mf_igtf_rate", return_value=3.0)
        with charges, igtf:
            payments = move._mf_build_payment_lines()
        # Un solo pago en divisas: vale el total en Bs de la factura (el de la
        # MF) más el 3 % de IGTF que le cobra la máquina.
        self.assertEqual(len(payments), 1)
        self.assertAlmostEqual(
            payments[0]["amount"], _r2(abs(move.amount_total_signed) * 1.03), places=2
        )

    def test_09_other_currency_multiplies_its_own_rate(self):
        """Factura en EUR (ni Bs ni la moneda alterna): el unitario es el
        precio × la tasa cargada del EUR."""
        eur = self.env.ref("base.EUR")
        eur.active = True
        self.env["res.currency.rate"].create(
            {
                "name": fields.Date.today(),
                "currency_id": eur.id,
                "inverse_company_rate": 870.55,
                "company_id": self.company.id,
            }
        )
        move = self._invoice(
            eur, [(5, 2.32, self.tax_excluded, 0), (3, 12.95, self.tax_excluded, 0)]
        )
        self.assertEqual(move.currency_id, eur)
        payload, _mf, _entry = self._assert_matches_mf(move, False, "EUR")
        # € 2,32 × 870,55 = 2.019,676 y € 12,95 × 870,55 = 11.273,6225.
        self.assertEqual([item["price_unit"] for item in payload], [2019.68, 11273.62])

    def test_09b_ticket_631(self):
        """MF-01 impresa en la MF física (ticket 631, tasa 919,8227): ítems
        10.669,95 / 35.735,10 / 10.334,205 / 6.067,7958; IVA G 7.424,81 y
        R 826,74; total 71.058,60, no 71.058,61. La base no la redondea la MF
        (excluido): el céntimo lo absorbe la base de mayor residuo, R8."""
        groups = {
            name: self.env["account.tax.group"].create(
                {"name": name, "company_id": self.company.id, "country_id": self.env.ref("base.ve").id}
            )
            for name in ("G16", "R8", "EX")
        }
        general = self._tax("IVA 16 G", groups["G16"], "tax_excluded")
        reduced = self._tax("IVA 8 R", groups["R8"], "tax_excluded", amount=8.0)
        exempt = self._tax("Exento E", groups["EX"], "tax_excluded", amount=0.0)
        move = self._invoice(
            self.usd,
            [
                (5, 2.32, general, 0),
                (3, 12.95, general, 0),
                (1.5, 7.49, reduced, 0),
                (0.33, 19.99, exempt, 0),
            ],
            post=False,
        )
        move.write(
            {
                "foreign_rate": 919.8227,
                "foreign_inverse_rate": self.env["res.currency.rate"].compute_inverse_rate(919.8227),
                "manually_set_rate": True,
            }
        )
        self._post(move)
        payload, _mf, entry = self._assert_matches_mf(move, False, "ticket 631")
        self.assertEqual(
            [item["price_unit"] for item in payload], [2133.99, 11911.70, 6889.47, 18387.26]
        )
        self.assertAlmostEqual(move.amount_total_signed, 71058.60, places=2)
        self.assertEqual(entry, {1: (46405.05, 7424.81), 2: (10334.20, 826.74), 0: (6067.80, 0.0)})
        # El bloque de totales muestra las bases y el IVA del asiento.
        tax_groups = {
            group["group_name"]: group for group in move.tax_totals["subtotals"][0]["tax_groups"]
        }
        self.assertAlmostEqual(tax_groups["EX"]["base_amount"], 6067.80, places=2)
        self.assertAlmostEqual(tax_groups["G16"]["base_amount"], 46405.05, places=2)
        self.assertAlmostEqual(tax_groups["G16"]["tax_amount"], 7424.81, places=2)
        self.assertAlmostEqual(tax_groups["R8"]["base_amount"], 10334.20, places=2)
        self.assertAlmostEqual(tax_groups["R8"]["tax_amount"], 826.74, places=2)
        self.assertAlmostEqual(move.tax_totals["total_amount"], 71058.60, places=2)

    # ---- Regresiones: igual que antes ----------------------------------------

    def _assert_same_as_before(self, move, before, label):
        for field in ("amount_untaxed", "amount_tax", "amount_total", "amount_total_signed"):
            self.assertAlmostEqual(move[field], before[field], places=2, msg=f"{label} {field}")
        self.assertEqual(
            move.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.amount_currency, l.balance)),
            before.line_ids.sorted("id").mapped(lambda l: (l.display_type, l.amount_currency, l.balance)),
            label,
        )

    def test_08a_company_currency_invoice_same_amounts(self):
        """Una factura en Bs también se valora como la MF
        (test_mf_bs_unit_price); con IVA excluido, cantidades enteras y sin
        descuento, los montos son los mismos."""
        lines = [(5, 1863.75, self.tax_excluded, 0), (3, 10403.25, self.tax_excluded, 0)]
        draft = self._invoice(self.vef, lines, post=False)
        self.assertTrue(draft._mf_company_unit_applies())
        self._post(draft)
        with self._without_mf_unit():
            before = self._invoice(self.vef, lines)
        self._assert_same_as_before(draft, before, "Bs")
        self.assertAlmostEqual(draft.amount_total_signed, 47013.06, places=2)

    def test_08b_free_print_type_unchanged(self):
        self.company.invoice_print_type = "free"
        lines = [(5, 2.32, self.tax_excluded, 0), (3, 12.95, self.tax_excluded, 0)]
        move = self._invoice(self.usd, lines)
        with self._without_mf_unit():
            before = self._invoice(self.usd, lines)
        self._assert_same_as_before(move, before, "forma libre")
        # Sigue la conversión del total de cada línea: 5 × $ 2,32 = Bs 9.318,74.
        self.assertEqual(
            move.invoice_line_ids.mapped(lambda line: abs(line.balance)), [9318.74, 31209.76]
        )

    def test_08c_usd_company_unchanged(self):
        ve = self.env.ref("base.ve")
        company = self.env["res.company"].create(
            {
                "name": "MF USD",
                "currency_id": self.usd.id,
                "country_id": ve.id,
                "invoice_print_type": "fiscal",
            }
        )
        if "foreign_currency_id" in company._fields:
            company.foreign_currency_id = self.vef
        today = fields.Date.today()
        self.env["res.currency.rate"].create(
            {
                "name": today,
                "currency_id": self.vef.id,
                "inverse_company_rate": 1 / RATE,
                "company_id": company.id,
            }
        )
        env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
        Account = env["account.account"]

        def account(code, account_type, reconcile=False):
            return Account.create(
                {
                    "code": code,
                    "name": code,
                    "account_type": account_type,
                    "company_ids": [Command.set(company.ids)],
                    "reconcile": reconcile,
                }
            )

        tax_group = env["account.tax.group"].create({"name": "IVA MF USD", "company_id": company.id})
        receivable = account("129901", "asset_receivable", True)
        income = account("409901", "income")
        tax_account = account("209901", "liability_current", True)
        journal = env["account.journal"].create(
            {
                "name": "Ventas MF USD",
                "code": "VMFU",
                "type": "sale",
                "company_id": company.id,
                "default_account_id": income.id,
            }
        )
        repartition = [
            Command.create({"repartition_type": "base"}),
            Command.create({"repartition_type": "tax", "account_id": tax_account.id}),
        ]
        tax = env["account.tax"].create(
            {
                "name": "IVA 16 MF USD",
                "amount": 16.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "company_id": company.id,
                "tax_group_id": tax_group.id,
                "fiscal_code": 1,
                "invoice_repartition_line_ids": repartition,
                "refund_repartition_line_ids": repartition,
            }
        )
        partner = (
            env["res.partner"]
            .with_company(company)
            .create(
                {
                    "name": "Cliente MF USD",
                    "company_id": company.id,
                    "property_account_receivable_id": receivable.id,
                }
            )
        )

        def invoice(currency, price):
            move = env["account.move"].with_context(check_move_validity=False).create(
                {
                    "move_type": "out_invoice",
                    "partner_id": partner.id,
                    "currency_id": currency.id,
                    "journal_id": journal.id,
                    "invoice_date": today,
                    "company_id": company.id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "name": "L",
                                "quantity": 5,
                                "price_unit": price,
                                "account_id": income.id,
                                "tax_ids": [Command.set(tax.ids)],
                            }
                        )
                    ],
                }
            )
            self.assertFalse(move._mf_company_unit_applies())
            self._post(move)
            return move

        for currency, price in ((self.usd, 2.32), (self.vef, 1863.75)):
            move = invoice(currency, price)
            with self._without_mf_unit():
                before = invoice(currency, price)
            self._assert_same_as_before(move, before, f"compañía USD, factura {currency.name}")

    # ---- Sincronización: borrador, tasa, nota de crédito ---------------------

    def test_10_draft_edits_and_rate_change_keep_matching(self):
        move = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "currency_id": self.usd.id,
                "journal_id": self.sale_journal.id,
                "invoice_date": fields.Date.today(),
                "company_id": self.company.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "L",
                            "quantity": quantity,
                            "price_unit": price,
                            "account_id": self.acc_inc.id,
                            "tax_ids": [Command.set(self.tax_excluded.ids)],
                        }
                    )
                    for quantity, price in ((5, 2.32), (3, 12.95))
                ],
            }
        )
        self.assertTrue(move._mf_company_unit_applies())
        self._assert_matches_mf(move, False, "borrador")
        first, second = move.invoice_line_ids
        first.quantity = 7
        self._assert_matches_mf(move, False, "cantidad")
        self.assertAlmostEqual(abs(first.balance), 7 * 1863.75, places=2)
        move.write({"invoice_line_ids": [Command.update(second.id, {"price_unit": 3.33})]})
        self._assert_matches_mf(move, False, "precio")
        move.write(
            {
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "L3",
                            "quantity": 1.5,
                            "price_unit": 7.49,
                            "discount": 12.34,
                            "account_id": self.acc_inc.id,
                            "tax_ids": [Command.set(self.tax_reduced.ids)],
                        }
                    )
                ]
            }
        )
        self._assert_matches_mf(move, False, "línea nueva")
        move.write({"invoice_line_ids": [Command.delete(second.id)]})
        self._assert_matches_mf(move, False, "línea borrada")
        # «Tasa» del documento cambiada a mano en el borrador: el unitario la
        # multiplica (2,32 × 900,12 = 2.088,2784 → 2.088,28).
        Rate = self.env["res.currency.rate"]
        move.write(
            {
                "foreign_rate": 900.12,
                "foreign_inverse_rate": Rate.compute_inverse_rate(900.12),
                "manually_set_rate": True,
            }
        )
        self.assertEqual(move._mf_company_unit_rate(), 900.12)
        self.assertEqual(move._mf_company_unit_price(first), 2088.28)
        self._assert_matches_mf(move, False, "tasa")
        balances = move.line_ids.sorted("id").mapped("balance")
        self._post(move)
        self.assertEqual(move.line_ids.sorted("id").mapped("balance"), balances)
        self._assert_matches_mf(move, False, "publicada")

    def test_11_credit_note_mirrors_the_invoice_and_the_mf(self):
        move = self._invoice(
            self.usd,
            [(5, 2.32, self.tax_excluded, 0), (3, 12.95, self.tax_excluded, 7.5)],
        )
        reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=move.ids)
            .create({"journal_id": move.journal_id.id, "reason": "MF"})
        )
        refund = self.env["account.move"].browse(reversal.refund_moves()["res_id"])
        self.assertEqual(refund.move_type, "out_refund")
        self.assertEqual(
            sorted(refund.line_ids.mapped(lambda l: (l.display_type, -l.balance))),
            sorted(move.line_ids.mapped(lambda l: (l.display_type, l.balance))),
        )
        self._post(refund)
        self._assert_matches_mf(refund, False, "NC total")
        # NC parcial, hecha a mano: también como la imprime la MF.
        partial = self._invoice(
            self.usd, [(2, 2.32, self.tax_excluded, 0)], move_type="out_refund"
        )
        self.assertGreater(partial.invoice_line_ids.balance, 0)
        self._assert_matches_mf(partial, False, "NC parcial")
