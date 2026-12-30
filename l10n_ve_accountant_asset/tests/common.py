"""Utilidades compartidas de los tests de la tasa de adquisición de las cuotas.

No es un TestCase: es un mixin, para que el cargador de tests no recoja el módulo dos veces.
"""

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import freeze_time

from odoo.addons.account_asset.models.account_asset_variant import (
    AccountAssetVariant as EnterpriseVariant,
)
from odoo.addons.account_asset.models.account_move import AccountMove as EnterpriseMove
from odoo.addons.l10n_ve_accountant.tests.common_rates import set_rate

ACQUISITION_RATE = 40.0
PUBLICATION_RATE = 50.0
# Tasa de la "factura de compra" que emula binaural_account_asset (distinta a las demás).
INVOICE_RATE = 857.0058
INVOICE_INVERSE_RATE = round(1 / INVOICE_RATE, 6)
MONTHLY_VALUE = 3527.70


class AcquisitionRateMixin:
    """Activo de 12 cuotas mensuales adquirido el primer día del mes (o del mes siguiente si
    hoy es el último día del mes: así la primera cuota siempre es futura), con tasa propia
    en la fecha de adquisición y otra distinta en la fecha de la primera cuota.

    Tasa de las cuotas: la propia del activo si es > 0 (``own_rate`` de ``_create_asset``);
    si no, la de la tabla en la fecha de adquisición.

    `create_date` viene del reloj real de la BD: las fechas se calculan con el "hoy" real y
    `freeze_time` solo envuelve la llamada al cron.
    """

    # None (solo este addon), "inner" (binaural dentro de la cadena del super, como en el
    # MRO real) o "outer" (binaural por fuera de este addon, orden inverso).
    binaural_order = None
    invoice_rates = (INVOICE_RATE, INVOICE_INVERSE_RATE)
    own_company = False
    company_currency_xmlid = "base.VEF"
    foreign_currency_xmlid = "base.USD"
    acquisition_value = ACQUISITION_RATE
    publication_value = PUBLICATION_RATE

    @classmethod
    def _setup_acquisition_case(cls, code_prefix):
        currencies = {
            "currency_id": cls.env.ref(cls.company_currency_xmlid).id,
            "foreign_currency_id": cls.env.ref(cls.foreign_currency_xmlid).id,
        }
        cls.env.ref(cls.foreign_currency_xmlid).active = True
        company = cls.env.company
        if cls.own_company:
            # Cambiar la moneda de una compañía con apuntes está prohibido: se usa una nueva.
            company = cls.env["res.company"].create(
                {"name": f"Asset rate {code_prefix}", "currency_id": currencies["currency_id"]}
            )
            company.foreign_currency_id = currencies["foreign_currency_id"]
            cls.env.user.company_ids |= company
            cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=company.ids))
        elif any(company[fname].id != value for fname, value in currencies.items()):
            company.write(currencies)
        company.partner_id.tz = "America/Caracas"
        cls.env = cls.env(context=dict(cls.env.context, tz="America/Caracas"))
        cls.company = company
        cls.foreign_currency = cls.env.ref(cls.foreign_currency_xmlid)
        cls.today = fields.Date.context_today(cls.env["account.move"])
        cls.acquisition_date = cls.today.replace(day=1)
        cls.first_date = cls.acquisition_date + relativedelta(months=1, days=-1)
        if cls.first_date <= cls.today:
            cls.acquisition_date += relativedelta(months=1)
            cls.first_date = cls.acquisition_date + relativedelta(months=1, days=-1)
        # Las tasas se siembran con el "inverse_company_rate" (set_rate): foreign_rate es
        # unidades de moneda de la compañía por unidad de la alterna.
        # Hoy primero: si coincide con otra fecha, esa tasa la pisa (las de abajo mandan).
        cls._seed_rate(cls.today, cls.acquisition_value)
        cls.acquisition_rate = cls._seed_rate(cls.acquisition_date, cls.acquisition_value)
        cls.publication_rate = cls._seed_rate(cls.first_date, cls.publication_value)
        Account = cls.env["account.account"]
        # La baja crea una línea con la diferencia (valor - depreciado) en la cuenta de
        # ganancia o pérdida de la compañía; sin ellas se descarta y el asiento queda
        # descuadrado.
        company.write(
            {
                "gain_account_id": Account.create(
                    {"name": "Asset Disposal Gain", "code": f"{code_prefix}4", "account_type": "income_other"}
                ).id,
                "loss_account_id": Account.create(
                    {"name": "Asset Disposal Loss", "code": f"{code_prefix}5", "account_type": "expense"}
                ).id,
            }
        )
        # Desde Odoo 20 la duración y el diario son del modelo de depreciación, y las cuentas,
        # de la cuenta de activo fijo.
        depreciation_model = cls.env["account.depreciation.model"].create(
            {
                "method": "linear",
                "method_number": 12,
                "method_period": "1",
                "journal_id": cls.env["account.journal"]
                .create({"name": "Assets", "code": f"T{code_prefix[-2:]}", "type": "general"})
                .id,
                "company_id": company.id,
            }
        )
        asset_account = Account.create(
            {
                "name": "Fixed Asset",
                "code": f"{code_prefix}1",
                "account_type": "asset_fixed",
                "depreciation_model_id": depreciation_model.id,
                "asset_depreciation_account_id": Account.create(
                    {"name": "Depreciation", "code": f"{code_prefix}2", "account_type": "asset_fixed"}
                ).id,
                "asset_expense_account_id": Account.create(
                    {"name": "Depreciation Expense", "code": f"{code_prefix}3", "account_type": "expense"}
                ).id,
            }
        )
        cls.asset_vals = {
            "name": "Vehicle",
            "account_asset_id": asset_account.id,
            "original_value": MONTHLY_VALUE * 12,
            "acquisition_date": cls.acquisition_date,
        }

    @classmethod
    def _seed_rate(cls, rate_date, value):
        """Siembra la tasa ``value`` (moneda de la compañía por unidad de la alterna) en
        ``rate_date`` y devuelve el dict de ``compute_rate`` de esa fecha exacta."""
        set_rate(cls.env, cls.foreign_currency, rate_date.isoformat(), cls.company, value)
        return (
            cls.env["res.currency.rate"]
            .with_company(cls.company)
            .compute_rate(cls.foreign_currency.id, rate_date)
        )

    def _patch_commit_progress(self):
        """El cron hace commit real: se neutraliza para no persistir fuera del test."""
        self.patch(
            self.registry["ir.cron"],
            "_commit_progress",
            lambda cron_model, processed=0, remaining=None, **kwargs: 1,
        )

    # -- emulación de binaural_account_asset -----------------------------
    def _emulate_binaural(self):
        """Emula binaural_account_asset (no es dependencia) en la posición pedida.

        Parchea la clase de enterprise (``inner``: queda DENTRO de la cadena del super de
        este addon, que es el MRO real) o la clase final del registro (``outer``: queda por
        fuera). Binaural escribe la tasa manual en las cuotas al prepararlas y en TODAS al
        recalcular el plan. En ``outer`` usa la tasa del activo (el campo debe existir: si el
        activo no trae tasa propia este addon le deja la de la tabla antes del super); en
        ``inner`` usa siempre la de ``invoice_rates``, como un binaural "terco" que este addon
        debe corregir después si difiere de la tasa efectiva del activo.
        """
        outer = self.binaural_order == "outer"
        asset_has_rate = "foreign_rate" in self.env["account.asset"]._fields
        if outer and not asset_has_rate:
            self.skipTest("El orden 'outer' necesita foreign_rate en account.asset (binaural).")
        move_cls = self.registry["account.move"] if outer else EnterpriseMove
        variant_cls = self.registry["account.asset.variant"] if outer else EnterpriseVariant
        original_prepare = move_cls._prepare_move_for_asset_depreciation
        original_board = variant_cls.compute_depreciation_board
        test = self

        def rates_of(asset):
            if outer:
                return asset.foreign_rate, asset.foreign_inverse_rate
            return test.invoice_rates

        def prepare(model, *, asset_variant, **kwargs):
            move_vals = original_prepare(model, asset_variant=asset_variant, **kwargs)
            rate, inverse_rate = rates_of(asset_variant.asset_id)
            move_vals.update(
                {
                    "manually_set_rate": True,
                    "foreign_rate": rate,
                    "foreign_inverse_rate": inverse_rate,
                }
            )
            return move_vals

        def board(variants, date=False):
            result = original_board(variants, date=date)
            for variant in variants:
                rate, inverse_rate = rates_of(variant.asset_id)
                variant.depreciation_move_ids.write(
                    {
                        "manually_set_rate": True,
                        "foreign_rate": rate,
                        "foreign_inverse_rate": inverse_rate,
                    }
                )
            return result

        self.patch(move_cls, "_prepare_move_for_asset_depreciation", prepare)
        self.patch(variant_cls, "compute_depreciation_board", board)

    # -- helpers ---------------------------------------------------------
    def _create_asset(self, validate=True, own_rate=None, **vals):
        """Crea (y valida) el activo. ``own_rate`` es la tasa propia del activo, una tupla
        ``(foreign_rate, foreign_inverse_rate)``: ``None`` = sin tasa propia (cuotas con la
        tasa de la tabla). Si ``account.asset`` no tiene el campo (binaural no instalado) se
        emula parchando ``_get_own_rate_values``, el único punto del puente que lo lee."""
        asset_vals = dict(self.asset_vals, **vals)
        if own_rate is not None:
            if "foreign_rate" in self.env["account.asset"]._fields:
                asset_vals.update(
                    {"foreign_rate": own_rate[0], "foreign_inverse_rate": own_rate[1]}
                )
            else:
                values = {"foreign_rate": own_rate[0], "foreign_inverse_rate": own_rate[1]}
                self.patch(
                    self.registry["account.asset"],
                    "_get_own_rate_values",
                    lambda asset: dict(values),
                )
        asset = self.env["account.asset"].create(asset_vals)
        if validate:
            asset.validate()
        return asset

    def _future_drafts(self, asset):
        """Cuotas de depreciación en borrador (futuras), en orden de fecha."""
        return asset.depreciation_move_ids.filtered(
            lambda m: m.state == "draft" and m.asset_move_type == "depreciation"
        ).sorted("date")

    def _posted(self, asset):
        return asset.depreciation_move_ids.filtered(
            lambda m: m.state == "posted" and m.asset_move_type == "depreciation"
        )

    def _debit_line(self, move):
        return move.line_ids.filtered(lambda line: line.debit)

    def _foreign_by_line(self, move):
        return {
            line.account_id: line.foreign_debit - line.foreign_credit
            for line in move.line_ids
        }

    def _publish(self, move):
        """Publica ``move`` con el cron nativo, en su fecha."""
        with freeze_time(f"{move.date} 15:00:00"):  # 11:00 en Caracas, el mismo día
            self.env["account.move"]._autopost_draft_entries()

    def _assert_rate_of(self, move, rate_values):
        self.assertTrue(move.manually_set_rate)
        self.assertAlmostEqual(move.foreign_rate, rate_values["foreign_rate"], places=6)
        self.assertAlmostEqual(
            move.foreign_inverse_rate, rate_values["foreign_inverse_rate"], places=6
        )

    def _remove_rates_until(self, rate_date):
        """Borra las tasas de la alterna con fecha <= ``rate_date`` (deja las posteriores)."""
        self.env["res.currency.rate"].search(
            [
                ("currency_id", "=", self.foreign_currency.id),
                ("company_id", "=", self.company.id),
                ("name", "<=", rate_date),
            ]
        ).unlink()

    def _assert_acquisition_rate(self, move):
        self._assert_rate_of(move, self.acquisition_rate)
