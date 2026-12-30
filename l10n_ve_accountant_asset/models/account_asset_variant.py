from odoo import models

from .account_asset import RATE_FIELDS


class AccountAssetVariant(models.Model):
    _inherit = "account.asset.variant"

    def compute_depreciation_board(self, date=False):
        """
        Las cuotas de depreciación llevan la tasa efectiva del activo (ver
        ``account.asset._get_acquisition_rate_values``: su tasa propia si es > 0; si no, la de
        la tabla en la fecha de adquisición) y
        ``account.move._prepare_move_for_asset_depreciation``. Desde Odoo 20 el plan es de la
        variante (``account.asset.variant``); la tasa sigue siendo del activo, así que todas
        las variantes de un activo comparten la misma.

        ``binaural_account_asset`` (no es dependencia) escribe después del super la tasa del
        activo en TODAS las cuotas, también las ya publicadas, así que: si el activo no
        tiene tasa propia, antes del super se le deja la de la tabla para que esa escritura copie
        nuestro valor sea cual sea el orden del MRO (si ya la tiene no se escribe nada en el
        activo); y después se restauran las publicadas a como estaban y se corrigen las
        cuotas nuevas (los borradores y las que este mismo plan acaba de publicar) que difieran.
        Solo se escribe si algo cambia (evita mensajes "rate updated" y recálculos).

        Fuera de alcance: ``negative_revaluation``, ``disposal`` y ``modify`` con moneda
        distinta.
        """
        acquisition_rates = {
            asset: asset._get_acquisition_rate_values() for asset in self.asset_id
        }
        if "foreign_rate" in self.env["account.asset"]._fields:
            for asset, rates in acquisition_rates.items():
                if rates and not asset._has_own_rate() and asset._rate_differs(asset, rates):
                    asset.write({fname: rates[fname] for fname in RATE_FIELDS})
        snapshot = {
            move: {
                "manually_set_rate": move.manually_set_rate,
                **{fname: move[fname] for fname in RATE_FIELDS},
            }
            for move in self.depreciation_move_ids.filtered(
                lambda mv: mv.state == "posted" and mv.asset_move_type == "depreciation"
            )
        }
        result = super().compute_depreciation_board(date=date)
        for move, old in snapshot.items():
            if move.exists() and any(move[fname] != value for fname, value in old.items()):
                move.write(old)
        for variant in self:
            rates = acquisition_rates[variant.asset_id]
            if not rates:
                continue
            values = {"manually_set_rate": True, **{fname: rates[fname] for fname in RATE_FIELDS}}
            for move in variant.depreciation_move_ids.filtered(
                lambda mv: mv not in snapshot
                and mv.state != "cancel"
                and mv.asset_move_type == "depreciation"
            ):
                if not move.manually_set_rate or variant.asset_id._rate_differs(move, rates):
                    move.write(values)
        return result
