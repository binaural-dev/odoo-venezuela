from ast import literal_eval

from odoo import _, fields, models
from odoo.fields import Domain

from odoo.tools.float_utils import float_round

import logging

_logger = logging.getLogger(__name__)

FIELDSPRODUCTS=[
    "id",
    "name",
    "qty_available",
    "free_qty",
    "virtual_available",
    "default_code",
    "standard_price",
]


class StockInventoryValuationWizard(models.TransientModel):
    """Inventory valuation report of the localization, at a date and for a location.

    Odoo 19 extended the core wizard "Inventory at Date" (``stock.quantity.history``), which Odoo 20
    removed: the stock report now takes the date in its search panel. This wizard keeps the fields
    and the download of Odoo 19, opens from the stock report and starts at the date chosen there.
    """

    _name = "stock.inventory.valuation.wizard"
    _description = "Inventory valuation report"

    inventory_datetime = fields.Datetime(
        "Inventory at Date",
        help="Choose a date to get the inventory at that date",
        default=lambda self: fields.Datetime.to_datetime(self.env.context.get("to_date")) or fields.Datetime.now(),
        required=True,
    )
    warehouse_search_id = fields.Many2one("stock.location")

    except_products_at_zero = fields.Boolean(
        help="No aplica cuando hay un almacén elegido: en ese caso el reporte ya "
        "excluye los productos en cero por su cuenta.",
    )

    def get_fields_products(self):
        return list(FIELDSPRODUCTS)

    def open_at_date(self):
        """Open the stock report at the date and location of the wizard."""
        action = self.env["ir.actions.act_window"]._for_xml_id("stock.action_product_stock_view")
        context = dict(self.env.context, to_date=fields.Datetime.to_string(self.inventory_datetime))
        if self.warehouse_search_id:
            context["location"] = self.warehouse_search_id.id
        action["context"] = context
        if self.warehouse_search_id or self.except_products_at_zero:
            domain = action.get("domain") or []
            if isinstance(domain, str):
                domain = literal_eval(domain)
            action["domain"] = list(domain) + [("qty_available", "!=", 0)]
        return action

    def generate_report(self):
        company = self.env.company
        warehouse_search_id = self.warehouse_search_id
        inventory_datetime = self.inventory_datetime
        except_product = self.except_products_at_zero
        # Fecha de corte local (Caracas): una sola conversión, reusada en
        # data["to_date"] y para buscar la tasa (punto 4/6 de la revisión).
        cutoff_date = fields.Date.context_today(self, inventory_datetime)
        domain = [
            ("is_storable", "=", True),
        ]

        qty_companies = len(self.env["res.company"].sudo().search([]))
        if qty_companies > 1:
            domain = Domain.AND(
                [domain, [("company_id", "in", (company.id, False))]]
            )
        # allowed_company_ids explícito: with_company() solo no alcanza, deja
        # las demás compañías activas en env.companies sumándose en avg_cost/
        # total_value (ver _compute_value del core, que itera self.env.companies).
        context = {"to_date": inventory_datetime, "allowed_company_ids": [company.id]}
        if warehouse_search_id:
            context["location"] = warehouse_search_id.id
            # avg_cost/total_value (stock_account._compute_value) solo prorratean
            # por almacén completo si "warehouse_id" viaja en el contexto (el
            # core pisa "location" internamente con todas las ubicaciones
            # valoradas de la compañía, así que ese prorrateo no depende de la
            # ubicación elegida en sí). warehouse_search_id es una stock.location
            # (puede ser una sub-ubicación, ver T34); su campo warehouse_id
            # (stored, soporta hijas) resuelve el almacén al que pertenece.
            if warehouse_search_id.warehouse_id:
                context["warehouse_id"] = warehouse_search_id.warehouse_id.id
            domain = Domain.AND([domain, [("qty_available", "!=", 0)]])
        products = self.env["product.product"].with_context(**context)
        product_ids = products.search(domain)
        uom_by_product = {product.id: product.uom_id for product in product_ids}

        product_fields = self.env["product.product"]._fields
        last_cost_installed = "latest_standard_price" in product_fields
        foreign_cost_installed = "foreign_total_value" in product_fields

        fields_products = self.get_fields_products()
        # total_value (no avg_cost): avg_cost y total_value son Monetary y el
        # ORM redondea un Monetary a la precisión de la moneda apenas se
        # asigna al caché (Monetary.convert_to_cache, odoo/orm/fields_numeric
        # .py). stock_account._compute_value calcula primero total_value
        # (ya redondeado una vez al asignarlo) y recién después avg_cost =
        # total_value / qty (redondeado OTRA vez al asignarlo). Multiplicar
        # ese avg_cost dos-veces-redondeado por una cantidad grande amplifica
        # el segundo redondeo (tarea 85214, José 17/12: harina de trigo daba
        # 593.965,44 Bs contra 593.961,43 Bs esperado). total_value ya trae
        # el total prorrateado por almacén (ver warehouse_id en el contexto
        # más abajo) con un solo redondeo a precisión de moneda: usarlo
        # directo evita la amplificación.
        fields_products.append("total_value")
        if last_cost_installed:
            fields_products.append("latest_standard_price")
        if foreign_cost_installed:
            fields_products.append("foreign_total_value")
        product_ids = product_ids.read(fields=fields_products)

        currency_rounding = company.currency_id.rounding
        foreign_rounding = (
            company.foreign_currency_id.rounding
            if foreign_cost_installed and company.foreign_currency_id
            else False
        )

        products_filter = []
        for prod in product_ids:
            qty_available = prod["qty_available"]
            is_zero = uom_by_product[prod["id"]].is_zero(qty_available)
            if except_product and is_zero:
                continue
            # Costo/valor de la fila: total_value (ya prorrateado por almacén
            # vía "warehouse_id" en el contexto cuando aplica, ver más arriba)
            # es el TOTAL de la fila -- no se recalcula multiplicando un
            # costo unitario ya redondeado por qty_available, porque eso
            # amplifica el redondeo del tipo Monetary (ver comentario al
            # leer "total_value" más arriba). El costo unitario de la
            # columna es solo para MOSTRAR: se deriva de total_value/qty sin
            # redondeo intermedio y se redondea recién al final.
            total_value = 0.0 if is_zero else prod["total_value"]
            prod["total_cost"] = float_round(
                total_value, precision_rounding=currency_rounding
            )
            unit_cost = 0.0 if is_zero else total_value / qty_available
            prod["unit_cost"] = float_round(
                unit_cost, precision_rounding=currency_rounding
            )
            if foreign_cost_installed:
                total_value_foreign = 0.0 if is_zero else prod["foreign_total_value"]
                prod["total_cost_foreign"] = float_round(
                    total_value_foreign, precision_rounding=foreign_rounding
                )
                unit_cost_foreign = (
                    0.0 if is_zero else total_value_foreign / qty_available
                )
                prod["unit_cost_foreign"] = float_round(
                    unit_cost_foreign, precision_rounding=foreign_rounding
                )
            products_filter.append(prod)

        total_cost = float_round(
            sum(prod["total_cost"] for prod in products_filter),
            precision_rounding=currency_rounding,
        )
        # Suma de productos con unidades distintas: se redondea con la precisión
        # general de unidades de medida. "+ 0.0" evita mostrar "-0,00".
        total_qty = (
            float_round(
                sum(prod["qty_available"] for prod in products_filter),
                precision_digits=self.env["decimal.precision"].precision_get(
                    "Product Unit"
                ),
            )
            + 0.0
        )
        total_cost_foreign = False
        if foreign_cost_installed:
            total_cost_foreign = float_round(
                sum(prod["total_cost_foreign"] for prod in products_filter),
                precision_rounding=foreign_rounding,
            )

        # Tasa informativa de encabezado (nunca se usa para calcular Bs/USD):
        # use_last_rate resuelve sábados/feriados con la última tasa anterior.
        rate_values = self.env["res.currency.rate"].with_company(company).compute_rate(
            company.foreign_currency_id.id,
            cutoff_date,
            raise_if_not_found=False,
            use_last_rate=True,
        )
        rate_label = _("sin tasa registrada")
        if rate_values.get("foreign_rate"):
            rate_precision = self.env["decimal.precision"].precision_get("Tasa")
            rate_label = "%.*f" % (rate_precision, rate_values["foreign_rate"])

        # prefix_vat lo define l10n_ve_contact, que l10n_ve_stock no depende.
        if "prefix_vat" in company.partner_id._fields:
            company_vat = (company.partner_id.prefix_vat or "") + (company.vat or "")
        else:
            company_vat = company.vat or ""

        data = {
            "warehouse_id": warehouse_search_id.display_name if warehouse_search_id else False,
            "company_id": company,
            "company_name": company.name,
            "company_vat": company_vat,
            "to_date": cutoff_date,
            "today": fields.Date.context_today(self),
            "product_ids": products_filter,
            "last_cost": last_cost_installed,
            "foreign_cost": foreign_cost_installed,
            "total_qty": total_qty,
            "total_cost": total_cost,
            "total_cost_foreign": total_cost_foreign,
            "rate_label": rate_label,
        }

        return self.env.ref("l10n_ve_stock.inventory_valuation_report").report_action(
            [], data=data
        )
