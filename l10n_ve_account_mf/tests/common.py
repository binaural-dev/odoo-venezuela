from odoo import fields
from odoo.tests import TransactionCase
from odoo.tools import float_round

RATE = 803.34  # Bs por USD

# Alícuota de cada código fiscal (TFHKA): 0 exento, 1 general, 2 reducida,
# 3 adicional.
MF_RATES = {0: 0.0, 1: 0.16, 2: 0.08, 3: 0.31}


def mf_simulate(payload, included, skip_non_positive=True):
    """Lo que imprime la MF TFHKA con ese payload (handoff de cálculos de la
    MF, verificado con máquinas reales): cada ítem es unitario (2 decimales) ×
    cantidad SIN redondear y la suma de cada alícuota no se redondea por
    línea. Excluido: IVA = round(base × tasa), total por suma. Incluido: la MF
    le quita el IVA a cada unidad y redondea esa base a 4 decimales; la base de
    la alícuota es la suma de base por unidad × cantidad, el IVA es esa suma ×
    tasa y los dos se redondean al imprimir. El total del documento es la suma
    exacta redondeada una vez. El driver salta los ítems sin precio
    (`skip_non_positive`). Los montos de los papeles están como valores fijos
    en `test_mf_printed_amounts`.
    ({código fiscal: (base impresa, IVA impreso)}, total)."""
    bases = {}
    for item in payload:
        price = float_round(item["price_unit"], precision_digits=2)
        if skip_non_positive and price <= 0:
            continue
        rate = MF_RATES[item["tax"]]
        if included and rate:
            price = float_round(price / (1 + rate), precision_digits=4)
        bases[item["tax"]] = bases.get(item["tax"], 0.0) + price * item["quantity"]
    printed, exact_total = {}, 0.0
    for code, base in bases.items():
        base = float_round(base, precision_digits=8)
        vat = float_round(base * MF_RATES[code], precision_digits=8)
        printed[code] = (
            float_round(base, precision_digits=2),
            float_round(vat, precision_digits=2),
        )
        exact_total += base + (vat if included else printed[code][1])
    return printed, float_round(exact_total, precision_digits=2)


class MfInvoiceCurrencyCommon(TransactionCase):
    """Compañía en Bs con USD como moneda alterna, impuestos con código fiscal,
    diarios de banco en USD y en Bs, y ayudas para facturar y pagar."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vef = cls.env.ref("base.VEF")
        cls.usd = cls.env.ref("base.USD")
        cls.usd.active = True
        cls.company = cls.env.ref("base.main_company")
        ve = cls.env.ref("base.ve")
        wanted = {
            "currency_id": cls.vef,
            "foreign_currency_id": cls.usd,
            "country_id": ve,
            "account_fiscal_country_id": ve,
        }
        # Solo lo que difiere: en una BD con movimientos no se puede reescribir
        # la moneda alterna aunque sea la misma.
        vals = {name: rec.id for name, rec in wanted.items() if cls.company[name] != rec}
        if cls.company.tax_calculation_rounding_method != "round_globally":
            vals["tax_calculation_rounding_method"] = "round_globally"
        if vals:
            cls.company.write(vals)
        # La compañía imprime por máquina fiscal (TFHKA, Flag 21 = 00: unitario
        # de 2 decimales) y «Product Price» va a 2 decimales, como la deja
        # l10n_ve_pos_mf con la MF (ticket 16356): el unitario en Bs que se
        # redondea con esa precisión es el mismo que imprime la máquina.
        cls.company.invoice_print_type = "fiscal"
        cls.company.mf_flag_21 = "00"
        cls.env.ref("product.decimal_price").digits = 2
        today = fields.Date.today()
        Rate = cls.env["res.currency.rate"]
        for currency, value in ((cls.vef, 1.0), (cls.usd, RATE)):
            Rate.search(
                [
                    ("currency_id", "=", currency.id),
                    ("company_id", "=", cls.company.id),
                    ("name", ">=", today),
                ]
            ).unlink()
            Rate.create(
                {
                    "name": today,
                    "currency_id": currency.id,
                    "inverse_company_rate": value,
                    "company_id": cls.company.id,
                }
            )

        cls.acc_rec = cls._account("129900", "MF Receivable", "asset_receivable", True)
        cls.acc_inc = cls._account("409900", "MF Income", "income")
        cls.acc_tax = cls._account("209900", "MF Tax", "liability_current", True)
        cls.acc_bank = cls._account("109900", "MF Bank USD", "asset_cash")

        tax_group = cls.env["account.tax.group"].create(
            {
                "name": "IVA MF",
                "company_id": cls.company.id,
                "country_id": ve.id,
            }
        )
        cls.tax_excluded = cls._tax("IVA 16 MF excluido", tax_group, "tax_excluded")
        cls.tax_included = cls._tax("IVA 16 MF incluido", tax_group, "tax_included")
        cls.tax_exempt = cls._tax("Exento MF", tax_group, "tax_excluded", amount=0.0)
        cls.tax_reduced = cls._tax("IVA 8 MF excluido", tax_group, "tax_excluded", amount=8.0)
        cls.tax_reduced_included = cls._tax(
            "IVA 8 MF incluido", tax_group, "tax_included", amount=8.0
        )
        cls.tax_exempt_included = cls._tax(
            "Exento MF incluido", tax_group, "tax_included", amount=0.0
        )

        cls.sale_journal = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.company.id)], limit=1
        )
        if not cls.sale_journal:
            # BD sin plan contable (CI): no hay diario de ventas.
            cls.sale_journal = cls.env["account.journal"].create(
                {
                    "name": "Ventas MF",
                    "code": "VMF",
                    "type": "sale",
                    "company_id": cls.company.id,
                    "default_account_id": cls.acc_inc.id,
                }
            )
        lines = cls.env["account.payment.method.line"]
        for xmlid, payment_type in (
            ("account.account_payment_method_manual_in", "inbound"),
            ("account.account_payment_method_manual_out", "outbound"),
        ):
            lines |= lines.create(
                {
                    "name": f"MF USD {payment_type}",
                    "payment_method_id": cls.env.ref(xmlid).id,
                    "payment_type": payment_type,
                    "payment_account_id": cls.acc_bank.id,
                }
            )
        cls.bank_usd = cls.env["account.journal"].create(
            {
                "name": "Banco USD MF",
                "code": "BUMF",
                "type": "bank",
                "currency_id": cls.usd.id,
                "default_account_id": cls.acc_bank.id,
                "company_id": cls.company.id,
                "payment_method": "20",
                "inbound_payment_method_line_ids": [
                    (6, 0, lines.filtered(lambda l: l.payment_type == "inbound").ids)
                ],
                "outbound_payment_method_line_ids": [
                    (6, 0, lines.filtered(lambda l: l.payment_type == "outbound").ids)
                ],
            }
        )
        vef_lines = cls.env["account.payment.method.line"]
        for xmlid, payment_type in (
            ("account.account_payment_method_manual_in", "inbound"),
            ("account.account_payment_method_manual_out", "outbound"),
        ):
            vef_lines |= vef_lines.create(
                {
                    "name": f"MF Bs {payment_type}",
                    "payment_method_id": cls.env.ref(xmlid).id,
                    "payment_type": payment_type,
                    "payment_account_id": cls.acc_bank.id,
                }
            )
        cls.bank_vef = cls.env["account.journal"].create(
            {
                "name": "Banco Bs MF",
                "code": "BBMF",
                "type": "bank",
                "default_account_id": cls.acc_bank.id,
                "company_id": cls.company.id,
                "payment_method": "01",
                "inbound_payment_method_line_ids": [
                    (6, 0, vef_lines.filtered(lambda l: l.payment_type == "inbound").ids)
                ],
                "outbound_payment_method_line_ids": [
                    (6, 0, vef_lines.filtered(lambda l: l.payment_type == "outbound").ids)
                ],
            }
        )
        cls.product = cls.env["product.product"].create(
            {
                "name": "Producto MF",
                "type": "service",
                "property_account_income_id": cls.acc_inc.id,
                "taxes_id": [(5, 0, 0)],
            }
        )
        cls.pricelist_usd = cls.env["product.pricelist"].create(
            {"name": "USD MF", "currency_id": cls.usd.id, "company_id": cls.company.id}
        )
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Cliente MF",
                "property_account_receivable_id": cls.acc_rec.id,
            }
        )

    @classmethod
    def _account(cls, code, name, account_type, reconcile=False):
        account = cls.env["account.account"].search(
            [("code", "=", code), ("company_ids", "in", cls.company.id)], limit=1
        )
        return account or cls.env["account.account"].create(
            {
                "code": code,
                "name": name,
                "account_type": account_type,
                "company_ids": [(6, 0, cls.company.ids)],
                "reconcile": reconcile,
            }
        )

    @classmethod
    def _tax(cls, name, tax_group, price_include, amount=16.0):
        fiscal_code = {16.0: 1, 8.0: 2, 31.0: 3}.get(amount, 0)
        repartition = [
            (0, 0, {"repartition_type": "base", "factor_percent": 100.0}),
            (
                0,
                0,
                {
                    "repartition_type": "tax",
                    "factor_percent": 100.0,
                    "account_id": cls.acc_tax.id,
                },
            ),
        ]
        return (
            cls.env["account.tax"]
            .with_company(cls.company)
            .create(
                {
                    "name": name,
                    "amount": amount,
                    "amount_type": "percent",
                    "type_tax_use": "sale",
                    "company_id": cls.company.id,
                    "tax_group_id": tax_group.id,
                    "price_include_override": price_include,
                    "fiscal_code": fiscal_code,
                    "invoice_repartition_line_ids": repartition,
                    "refund_repartition_line_ids": repartition,
                }
            )
        )

    def _invoice(self, currency, lines, post=True, move_type="out_invoice"):
        in_usd = currency == self.usd
        move = (
            self.env["account.move"]
            .with_context(check_move_validity=False)
            .create(
                {
                    "move_type": move_type,
                    "partner_id": self.partner.id,
                    "currency_id": currency.id,
                    "journal_id": self.sale_journal.id,
                    "invoice_date": fields.Date.today(),
                    "company_id": self.company.id,
                    "pricelist_id": self.pricelist_usd.id if in_usd else False,
                    "invoice_line_ids": [
                        (
                            0,
                            0,
                            {
                                "product_id": self.product.id,
                                "name": "L",
                                "quantity": quantity,
                                "price_unit": price,
                                "discount": discount,
                                "account_id": self.acc_inc.id,
                                "tax_ids": [(6, 0, tax.ids)],
                            },
                        )
                        for quantity, price, tax, discount in lines
                    ],
                }
            )
        )
        if post:
            self._post(move)
        return move

    def _post(self, move):
        # Sin el contexto, l10n_ve_accountant abre un aviso y no publica.
        move.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(move.state, "posted")

    def _pay(self, move, journal, amount=None, currency=None):
        vals = {"journal_id": journal.id, "payment_date": fields.Date.today()}
        if amount is not None:
            vals["amount"] = amount
        if currency:
            vals["currency_id"] = currency.id
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=move.ids
        ).create(vals)._create_payments()
        move.invalidate_recordset()
