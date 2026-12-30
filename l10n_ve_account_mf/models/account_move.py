import logging
import re
import unicodedata
from contextlib import contextmanager

from odoo import Command, _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_round

_logger = logging.getLogger(__name__)

# Caché del cursor con los grupos de la MF de cada documento
# (`_mf_company_unit_cached`), su tope de entradas y el contador de cambios
# que la invalida (`_mf_unit_groups_touch`).
MF_UNIT_GROUPS_CACHE = "l10n_ve_account_mf.unit_groups"
MF_UNIT_GROUPS_CACHE_SIZE = 256
MF_UNIT_GROUPS_VERSION = "l10n_ve_account_mf.unit_groups_version"
# Campos del documento que no cambian los grupos de la MF: al escribirlos no
# se mueve el contador.
MF_MOVE_NEUTRAL_FIELDS = frozenset(
    {"write_date", "write_uid", "is_manually_modified", "needed_terms_dirty"}
)


class AccountMoveInh(models.Model):
    _inherit = "account.move"

    is_credit = fields.Boolean(default=False)
    mf_serial = fields.Char(
        string="Fiscal machine serial", default=False, copy=False, tracking=True
    )
    mf_invoice_number = fields.Char(
        string="Sequence number", default=False, copy=False, tracking=True
    )
    mf_reportz = fields.Char(string="Report number Z", default=False, copy=False, tracking=True)

    print_type = fields.Selection(related="company_id.invoice_print_type", store=True)

    def has_printed(self, invoice_number):
        """Verifica si el número fiscal ya fue usado en otra factura.

        :return: True si existe más de un account.move con ese número
        """
        if not invoice_number:
            return False

        return (
            len(
                self.env["account.move"].search(
                    [("mf_invoice_number", "=", invoice_number)], limit=2
                )
            )
            > 1
        )

    def report_z(self, serial, response):
        """Asigna el reporte Z (contador + 1) a todas las facturas de la
        máquina que están pendientes de Z.

        Llamado desde el frontend tras imprimir el Reporte Z (I0Z) y leer S1.
        """
        data = response.get("data", False)

        if not response.get("valid", False):
            raise ValidationError(response.get("message", "No se pudo imprimir el reporte Z"))

        serial = data.get("_registeredMachineNumber")

        account_moves = self.env["account.move"].search(
            ["&", ("mf_serial", "=", serial), ("mf_reportz", "=", False)]
        )

        number_of_last_z = data.get("_dailyClosureCounter", False)
        if False in [data, number_of_last_z]:
            _logger.info("NO SE RECUPERO EL Z DE LA MAQUINA: %s", serial)
            number_of_last_z = self._get_z_and_add_one(serial)
            _logger.info("ULTIMO Z: %s", number_of_last_z)

        for invoice in account_moves:
            invoice.write({"mf_reportz": int(number_of_last_z) + 1})
        return number_of_last_z

    def _get_z_and_add_one(self, serial):
        account_move = self.env["account.move"].search(
            ["&", ("mf_serial", "=", serial), ("mf_reportz", "!=", False)],
            order="mf_reportz desc",
            limit=1,
        )
        if not account_move:
            return 0
        return account_move.mf_reportz

    @api.onchange("is_credit")
    def _onchange_is_credit(self):
        for i in self:
            if i.mf_invoice_number:
                raise ValidationError(_("You can't edit a paper invoice"))
            if i.is_credit:
                if i.amount_residual != i.amount_total:
                    raise ValidationError(
                        _("You cannot convert an invoice to credit if it has associated payments")
                    )

    def _mf_persist_vals(self, result_data):
        """Construye los vals fiscales a persistir tras una impresión Web Serial.

        Incluye mf_invoice_number, mf_serial y mf_reportz (si viene).
        """
        self.ensure_one()
        vals = {
            "mf_invoice_number": result_data.get("sequence"),
            "mf_serial": result_data.get("serial_machine"),
        }
        if result_data.get("mf_reportz"):
            vals["mf_reportz"] = result_data["mf_reportz"]
        return vals

    def log_mf_print_failure(self, action=None, reason=None):
        """Deja constancia en el chatter de un intento fallido de impresión fiscal.

        Llamado desde el frontend Web Serial cuando no hay conexión con la
        máquina fiscal o el driver reporta un error.
        """
        action_labels = {
            "print_out_invoice": _("Factura"),
            "print_out_refund": _("Nota de crédito"),
            "print_debit_note": _("Nota de débito"),
            "reprint_document": _("Reimpresión"),
        }
        label = action_labels.get(action, action or _("Documento fiscal"))
        body = _(
            "No se ha impreso en máquina fiscal (%(label)s) porque no hay "
            "máquina fiscal conectada.",
            label=label,
        )
        if reason:
            body += _(" Detalle: %(reason)s", reason=reason)
        for move in self:
            move.message_post(body=body)
        return True

    def _get_mf_flag21(self):
        """Flag 21 (formato numérico TFHKA) para impresión Web Serial."""
        self.ensure_one()
        return self.company_id.mf_flag_21 or "00"

    def _mf_in_other_currency(self):
        """Factura de una compañía en Bs en otra moneda (USD, EUR): la máquina
        fiscal trabaja en Bs y los montos del documento hay que llevarlos a la
        moneda de la compañía.

        Una compañía en otra moneda (USD) no pasa por aquí: su moneda alterna
        es el Bs y sus líneas ya van en Bs por `foreign_price`; convertirlas a
        la moneda de la compañía mandaría dólares a la máquina fiscal."""
        self.ensure_one()
        vef = self._mf_vef()
        return (
            self.company_currency_id == vef
            and bool(self.currency_id)
            and self.currency_id != vef
        )

    def _mf_vef(self):
        """El Bs (`base.VEF`) sin consultar la base: `env.ref` comprueba con
        una consulta que el registro exista, y quien lo pide aquí corre por
        cada línea en cada sincronización."""
        return self.env["res.currency"].browse(
            self.env["ir.model.data"]._xmlid_to_res_id("base.VEF", raise_if_not_found=True)
        )

    def _mf_company_rate(self):
        """Tasa moneda de la factura → moneda de la compañía con la que quedó
        contabilizada (multiplicador)."""
        self.ensure_one()
        if self.amount_total:
            return abs(self.amount_total_signed) / self.amount_total
        return 1 / self.invoice_currency_rate if self.invoice_currency_rate else 0.0

    # ---- Unitario en Bs: asiento igual a la máquina fiscal ------------------

    def _mf_company_unit_rate(self):
        """Tasa de la factura como multiplicador: Bs por unidad de la moneda de
        la factura. En la moneda alterna de la compañía (USD) es la «Tasa» del
        documento (`foreign_rate`, la que ve y puede cambiar el usuario); en
        otra moneda (EUR), la tasa cargada de esa moneda para la fecha de tasa
        de la factura. Una factura en la moneda de la compañía (Bs) no se
        convierte: 1."""
        self.ensure_one()
        if self.currency_id == self.company_currency_id:
            return 1.0
        if self.currency_id == self.company_id.foreign_currency_id:
            return self.foreign_rate
        rate = (
            self.env["res.currency.rate"]
            .with_company(self.company_id)
            .compute_rate(self.currency_id.id, self._get_rate_date(), raise_if_not_found=False)
        )
        return rate.get("foreign_rate", 0.0)

    def _mf_company_unit_price(self, line):
        """Unitario en Bs de una línea de una factura en otra moneda: precio
        neto de descuento × tasa de la factura (`_mf_company_unit_rate`),
        redondeado con «Product Price». En una factura en Bs (`_mf_bs_valued`)
        es el precio neto redondeado: 1.999,00 −12,34 % → 1.752,32, no
        1.752,3234.

        Es lo que recibe la máquina fiscal y de donde sale el asiento en Bs
        (`_mf_company_unit_amounts`): la MF solo sabe imprimir unitario ×
        cantidad, así que el asiento se valora igual
        (5 × $ 2,32 a 803,34 → 5 × 1.863,75 = 9.318,75, no 9.318,74).
        """
        self.ensure_one()
        if line.display_type != "product":
            return 0.0
        digits = self.env["decimal.precision"].precision_get("Product Price")
        price = line.price_unit * (1 - line._get_effective_discount_percent() / 100.0)
        return float_round(price * self._mf_company_unit_rate(), precision_digits=digits)

    def _mf_bs_valued(self):
        """Factura en Bs, la moneda de la compañía. Odoo redondea el total de
        cada línea y, con IVA incluido, `l10n_ve_accountant` también la base de
        cada línea; la MF redondea el unitario, lo multiplica por la cantidad
        sin redondear y redondea una vez por alícuota:
        - con descuento: 2 × 1.752,32 = 3.504,64, no round(2 × 1.752,3234) =
          3.504,65 (ticket 636: MF 9.028,50, Odoo 9.028,51);
        - con IVA incluido y cantidades fraccionarias, el total (ticket 631 en
          incluido: MF 62.807,05, Odoo 62.807,06);
        - con IVA incluido, la base y el IVA de la alícuota (MF-17: base
          round(4.260 ÷ 1,16) = 3.672,41 e IVA 587,59; Odoo 3.672,42 y 587,58).
        """
        self.ensure_one()
        vef = self._mf_vef()
        return self.company_currency_id == vef and self.currency_id == vef

    def _mf_product_lines(self):
        """Líneas de producto, de donde las toma el core para los impuestos
        (`_get_rounded_base_and_tax_lines`): del asiento si el documento está
        guardado; en el formulario, antes de guardar, las de la factura (las
        del asiento todavía no las tienen)."""
        self.ensure_one()
        lines = self.line_ids if self.id or not self.is_invoice(True) else self.invoice_line_ids
        return lines.filtered(lambda line: line.display_type == "product")

    def _mf_from_pos(self):
        """Documento creado por el PdV (`pos_order_ids` de `point_of_sale`).
        El PdV calcula sus montos, imprime su propio documento fiscal y
        concilia los pagos de la orden contra esos montos: se queda como lo
        dejó el PdV. Este módulo no depende del PdV, por eso se mira si el
        campo existe; sudo porque el contador puede no ver los pedidos."""
        self.ensure_one()
        return "pos_order_ids" in self._fields and bool(self.sudo().pos_order_ids)

    def _mf_company_unit_valued(self):
        """El documento se valora como la máquina fiscal: factura o nota de
        crédito de cliente de una compañía en Bs que imprime por máquina
        fiscal, en otra moneda o en Bs (`_mf_bs_valued`), salvo las que
        crea el PdV (`_mf_from_pos`)."""
        self.ensure_one()
        return (
            self.move_type in ("out_invoice", "out_refund")
            and self.company_id.invoice_print_type == "fiscal"
            and not self._mf_from_pos()
            and (
                (self._mf_in_other_currency() and bool(self._mf_company_unit_rate()))
                or self._mf_bs_valued()
            )
        )

    def _mf_company_unit_applies(self):
        """El asiento en Bs se recalcula como la máquina fiscal: documento
        valorado así (`_mf_company_unit_valued`) y en borrador."""
        self.ensure_one()
        return self.state == "draft" and self._mf_company_unit_valued()

    @api.model
    def _mf_round_to_total(self, values, total, currency):
        """Lleva a céntimos los montos exactos `values` para que sumen `total`:
        cada uno a su redondeo, y lo que falta o sobra, céntimo a céntimo, a
        los de mayor residuo (el que más perdió al redondear recibe primero)."""
        rounded = [currency.round(value) for value in values]
        if not values:
            return rounded
        steps = round((total - sum(rounded)) / currency.rounding)
        if steps:
            direction = 1 if steps > 0 else -1
            order = sorted(
                range(len(values)),
                key=lambda i: (direction * (values[i] - rounded[i]), abs(values[i])),
                reverse=True,
            )
            for k in range(abs(steps)):
                i = order[k % len(order)]
                rounded[i] = currency.round(rounded[i] + direction * currency.rounding)
        return rounded

    def _mf_company_unit_groups(self):
        """Montos en Bs por impuesto como los calcula la máquina fiscal TFHKA
        (handoff de cálculos de la MF, verificado con máquinas reales):
        {impuesto: {"base", "vat", "lines": [(línea, base, IVA)]}}, montos en
        Bs sin signo; o None si alguna línea tiene algo que la MF no sabe
        imprimir.

        - Cada ítem es unitario en Bs × cantidad, SIN redondear, y la MF suma
          los ítems de cada alícuota sin redondear nada por línea.
        - Excluido: la base es esa suma; se redondea el IVA
          (round(base × tasa)) y el total sale por suma.
        - Incluido: la suma es el total de la alícuota; se redondea la base
          (round(total ÷ (1 + tasa))) y el IVA sale por diferencia.
        - El total del documento es la suma exacta redondeada una vez (ticket
          631: IVA G 7.424,81 + R 826,74, total 71.058,60, no 71.058,61).

        Lo que la MF no redondea (la base en excluido, el IVA en incluido) se
        lleva a céntimos para que el asiento sume el total de la MF
        (`_mf_round_to_total`); después cada alícuota se reparte entre sus
        líneas igual.

        Se calcula una vez por estado del documento (`_mf_company_unit_cached`).
        """
        self.ensure_one()
        return self._mf_company_unit_cached()[0]

    def _mf_company_unit_line_amounts(self):
        """{id de línea: (base, IVA)} en Bs de `_mf_company_unit_groups`; vacío
        si el documento no tiene líneas o tiene algo que la MF no imprime."""
        self.ensure_one()
        return self._mf_company_unit_cached()[1]

    def _mf_company_unit_signature(self, lines):
        """Todo lo que determina `_mf_compute_unit_groups`: monedas, tasa,
        decimales del unitario, impuestos y, por línea, precio, cantidad,
        descuento efectivo e impuestos."""
        cc = self.company_currency_id
        return (
            self.currency_id.id,
            cc.id,
            cc.rounding,
            self._mf_company_unit_rate(),
            self.env["decimal.precision"].precision_get("Product Price"),
            tuple(
                (tax.id, tax.amount, tax.amount_type, tax.price_include, tax.include_base_amount)
                for tax in lines.tax_ids
            ),
            tuple(
                (
                    line.id,
                    line.price_unit,
                    line.quantity,
                    line._get_effective_discount_percent(),
                    line.tax_ids._ids,
                )
                for line in lines
            ),
        )

    @api.model
    def _mf_unit_groups_touch(self):
        """Mueve el contador de cambios de `_mf_company_unit_cached`: se llama
        al modificar un documento o una línea (`modified`), salvo los campos
        que no cambian los grupos de la MF."""
        cache = self.env.cr.cache
        cache[MF_UNIT_GROUPS_VERSION] = cache.get(MF_UNIT_GROUPS_VERSION, 0) + 1

    def modified(self, fnames, create=False, before=False):
        if self and fnames and not MF_MOVE_NEUTRAL_FIELDS.issuperset(fnames):
            self._mf_unit_groups_touch()
        return super().modified(fnames, create=create, before=before)

    def _mf_company_unit_cached(self):
        """(grupos, {id de línea: (base, IVA)}) del documento, calculados una
        vez por estado. Los ganchos por línea (`_mf_company_line_amounts`,
        `account.move.line._price_included_split`) los piden por cada línea en
        cada sincronización; recalcularlos en cada pedido hacía que guardar una
        factura costara el cuadrado de sus líneas.

        Quedan en la caché del cursor, que Odoo vacía con la del ORM (también
        al volver a un savepoint), con la firma de lo que los determina
        (`_mf_company_unit_signature`): si algo cambia, se recalculan. La
        firma recorre todas las líneas, así que solo se vuelve a sacar cuando
        se modificó un documento o una línea (`_mf_unit_groups_touch`); las
        sincronizaciones escriben saldos línea por línea, y esos no cuentan."""
        self.ensure_one()
        cache = self.env.cr.cache
        version = cache.get(MF_UNIT_GROUPS_VERSION, 0)
        entries = cache.setdefault(MF_UNIT_GROUPS_CACHE, {})
        key = (self.id, self.env)
        cached = entries.get(key)
        if cached is not None and cached[0] == version:
            return cached[2], cached[3]
        lines = self._mf_product_lines()
        signature = self._mf_company_unit_signature(lines)
        if cached is not None and cached[1] == signature:
            groups, by_line = cached[2], cached[3]
        else:
            groups = self._mf_compute_unit_groups(lines)
            by_line = {
                line.id: (base, vat)
                for group in (groups or {}).values()
                for line, base, vat in group["lines"]
            }
        if len(entries) >= MF_UNIT_GROUPS_CACHE_SIZE:
            entries.clear()
        entries[key] = (version, signature, groups, by_line)
        return groups, by_line

    def _mf_compute_unit_groups(self, lines):
        """El cálculo de `_mf_company_unit_groups` sobre las líneas de producto
        `lines` (`_mf_product_lines`)."""
        self.ensure_one()
        cc = self.company_currency_id
        entries_by_tax = {}
        for line in lines:
            tax = line.tax_ids
            if len(tax) > 1 or (tax and (tax.amount_type != "percent" or tax.include_base_amount)):
                return None
            exact = float_round(
                self._mf_company_unit_price(line) * line.quantity, precision_digits=6
            )
            entries_by_tax.setdefault(tax, []).append((line, exact))
        if not entries_by_tax:
            return {}

        taxes = list(entries_by_tax)
        info = {}
        for tax in taxes:
            total = float_round(sum(x for _line, x in entries_by_tax[tax]), precision_digits=6)
            rate = tax.amount / 100.0 if tax else 0.0
            included = bool(tax.price_include and rate)
            if included:
                base = cc.round(total / (1 + rate))
                info[tax] = {"rate": rate, "included": True, "base": base, "free": total - base}
            else:
                info[tax] = {"rate": rate, "included": False, "vat": cc.round(total * rate), "free": total}
        doc_total = cc.round(
            sum(
                values["base"] + values["free"] if values["included"] else values["free"] + values["vat"]
                for values in info.values()
            )
        )
        fixed = sum(
            values["base"] if values["included"] else values["vat"] for values in info.values()
        )
        free = self._mf_round_to_total(
            [info[tax]["free"] for tax in taxes], cc.round(doc_total - fixed), cc
        )

        groups = {}
        for tax, free_amount in zip(taxes, free, strict=True):
            values = info[tax]
            rate = values["rate"]
            entries = entries_by_tax[tax]
            if values["included"]:
                base, vat = values["base"], free_amount
                bases = self._mf_round_to_total([x / (1 + rate) for _l, x in entries], base, cc)
                vats = self._mf_round_to_total(
                    [x - b for (_l, x), b in zip(entries, bases, strict=True)], vat, cc
                )
            else:
                base, vat = free_amount, values["vat"]
                bases = self._mf_round_to_total([x for _l, x in entries], base, cc)
                vats = self._mf_round_to_total([b * rate for b in bases], vat, cc)
            groups[tax] = {
                "base": base,
                "vat": vat,
                "lines": [
                    (line, line_base, line_vat)
                    for (line, _x), line_base, line_vat in zip(entries, bases, vats, strict=True)
                ],
            }
        return groups

    def _mf_company_line_amounts(self, line):
        """(base, IVA) en Bs de una línea de producto de un documento valorado
        como la MF, o None: en borrador, los de `_mf_company_unit_groups`; ya
        publicado, la base del asiento (el IVA lo dan sus líneas de impuesto)."""
        self.ensure_one()
        if not self._mf_company_unit_valued():
            return None
        if self.state != "draft":
            return line.balance * self.direction_sign, None
        return self._mf_company_unit_line_amounts().get(line.id)

    def _prepare_product_base_line_for_taxes_computation(self, product_line):
        """Las bases e IVA en Bs que calcula Odoo para el bloque de totales, la
        cuenta por cobrar y las líneas de impuesto son los de la MF
        (`_mf_company_line_amounts`), como montos fijos del core en la moneda de
        la compañía. Los de la moneda de la factura no cambian, salvo en una
        factura en Bs, donde son los mismos: el subtotal de la línea
        (`price_subtotal`) y los totales de la factura también son los de la
        MF."""
        base_line = super()._prepare_product_base_line_for_taxes_computation(product_line)
        amounts = self._mf_company_line_amounts(product_line)
        if not amounts:
            return base_line
        base, vat = amounts
        suffixes = [""]
        if self.currency_id == self.company_currency_id:
            suffixes.append("_currency")
        for suffix in suffixes:
            base_line[f"manual_total_excluded{suffix}"] = base
        manual = dict(base_line.get("manual_tax_amounts") or {})
        for tax in product_line.tax_ids:
            values = dict(manual.get(str(tax.id)) or {})
            for suffix in suffixes:
                values[f"base_amount{suffix}"] = base
                if vat is not None:
                    values[f"tax_amount{suffix}"] = vat
            manual[str(tax.id)] = values
        base_line["manual_tax_amounts"] = manual or None
        return base_line

    def _mf_company_unit_amounts(self):
        """Saldo en Bs de cada línea, calculado como la máquina fiscal
        (`_mf_company_unit_groups`): {línea: balance}, o None si el documento
        tiene algo que la MF no sabe imprimir (deja el asiento como lo calculó
        Odoo). La cuenta por cobrar es lo que suma lo demás, con el signo
        contrario.
        """
        self.ensure_one()
        cc = self.company_currency_id
        lines = self.line_ids
        pt_lines = lines.filtered(lambda line: line.display_type == "payment_term")
        tax_lines = lines.filtered("tax_repartition_line_id")
        handled = {
            "product",
            "tax",
            "payment_term",
            "cogs",
            "line_section",
            "line_subsection",
            "line_note",
        }
        if not pt_lines:
            return None
        # Redondeo de efectivo, descuento por pronto pago, asignación de
        # descuentos, etc.: la MF no los imprime como ítems.
        if any(line.display_type not in handled for line in lines - tax_lines):
            return None
        groups = self._mf_company_unit_groups()
        if not groups:
            return None

        sign = self.direction_sign
        balances = {}
        for tax, group in groups.items():
            vat = group["vat"]
            for line, base, _vat in group["lines"]:
                balances[line] = sign * base
            own_tax_lines = tax_lines.filtered(lambda line, tax=tax: line.tax_line_id == tax)
            if not own_tax_lines:
                if not cc.is_zero(vat):
                    return None
                continue
            if len(own_tax_lines) > 1 or own_tax_lines.tax_repartition_line_id.factor_percent != 100:
                return None
            balances[own_tax_lines] = sign * vat

        # Un impuesto que no sale de las líneas de producto (manual, de otro
        # tipo): no se sabe cómo lo imprimiría la MF.
        if tax_lines - self.env["account.move.line"].union(*balances):
            return None

        others = lines - pt_lines - self.env["account.move.line"].union(*balances)
        receivable = -cc.round(sum(balances.values()) + sum(others.mapped("balance")))
        diff = cc.round(receivable - sum(pt_lines.mapped("balance")))
        for line in pt_lines:
            balances[line] = line.balance
        if diff:
            target = max(pt_lines, key=lambda line: abs(line.balance))
            balances[target] = cc.round(target.balance + diff)
        return balances

    def _mf_invoice_sync_disabled(self):
        """Hay otra sincronización de líneas en curso (o se pidió saltarla):
        mismo criterio que `_disable_recursion` del core. La de afuera recalcula
        al terminar."""
        stack = self.env.cr.cache.get("account_disable_recursion_stack")
        if stack is not None:
            try:
                return bool(stack["skip_invoice_sync"])
            except KeyError:
                pass
        return bool(self.env.context.get("skip_invoice_sync"))

    def _mf_sync_company_unit_amounts(self):
        """Lleva el asiento en Bs a lo que imprime la máquina fiscal
        (`_mf_company_unit_amounts`). Corre al final de la sincronización de
        líneas, después de `l10n_ve_accountant`, y escribe todo junto: el
        asiento queda cuadrado en una sola escritura, sin volver a sincronizar
        el asiento ni sus líneas.

        Los montos en la moneda de la factura (`amount_currency`) y en la
        alterna no cambian. En una factura en Bs la moneda de la factura es la
        de la compañía: `amount_currency` es el mismo saldo y el subtotal de
        cada línea se vuelve a calcular (el reparto de una alícuota entre sus
        líneas depende de las demás). Un reverso (NC desde la factura) conserva
        los saldos copiados de la factura (`skip_real_portion_distribution`).
        """
        if self.env.context.get("skip_real_portion_distribution"):
            return
        Line = self.env["account.move.line"]
        for move in self:
            if not isinstance(move.id, int) or not move._mf_company_unit_applies():
                continue
            balances = move._mf_company_unit_amounts()
            if not balances:
                continue
            cc = move.company_currency_id
            same_currency = move.currency_id == cc
            commands = [
                Command.update(
                    line.id,
                    {"balance": balance, "amount_currency": balance}
                    if same_currency
                    else {"balance": balance},
                )
                for line, balance in balances.items()
                if cc.compare_amounts(line.balance, balance)
                or (same_currency and cc.compare_amounts(line.amount_currency, balance))
            ]
            if commands:
                # Sin la sincronización de la línea: la de l10n_ve_accountant
                # vuelve a partir la base del IVA incluido línea por línea
                # (`_fix_price_included_base_per_line`) y deshace el reparto.
                move.with_context(skip_invoice_sync=True, skip_invoice_line_sync=True).write(
                    {"line_ids": commands}
                )
            if same_currency:
                products = move.line_ids.filtered(lambda line: line.display_type == "product")
                for fname in ("price_subtotal", "price_total"):
                    self.env.add_to_compute(Line._fields[fname], products)

    @contextmanager
    def _sync_dynamic_lines(self, container):
        with super()._sync_dynamic_lines(container):
            yield
        if not self._mf_invoice_sync_disabled():
            container["records"]._mf_sync_company_unit_amounts()

    def _mf_build_payment_lines(self, absolute=False):
        """Construye las líneas de pago para la máquina fiscal desde el
        widget de pagos de la factura.

        :param absolute: usar valor absoluto de los montos (NC)
        """
        self.ensure_one()
        payments = self.invoice_payments_widget

        if not payments:
            return [{"amount": 0, "payment_method": "01"}]

        if self._mf_in_other_currency():
            payment_lines = self._mf_build_company_payment_lines(
                payments["content"], absolute=absolute
            )
        else:
            payment_lines = []
            in_vef = self.company_currency_id == self.env.ref("base.VEF")
            for payment in payments["content"]:
                if in_vef and payment.get("is_exchange"):
                    # La diferencia en cambio no es un pago.
                    continue
                journal_id = self.env["account.journal"].search(
                    [("name", "=", payment["journal_name"])], limit=1
                )
                amount = abs(payment["amount"]) if absolute else payment["amount"]
                new_payment = {
                    "amount": amount,
                    "payment_method": journal_id["payment_method"] or "01",
                    "_journal": journal_id,
                }
                if payment["currency_id"] != self.env.ref("base.VEF").id:
                    new_payment["amount"] = amount * self.foreign_inverse_rate

                payment_lines.append(new_payment)

        return self._mf_settle_payment_lines(payment_lines)

    def _mf_build_company_payment_lines(self, content, absolute=False):
        """Pagos de una factura en otra moneda, en la moneda de la compañía.

        Cada pago vale lo conciliado en la moneda de la compañía (`amount` de
        la conciliación): un pago en Bs vale lo que se cobró, sin pasar por
        los centavos de la moneda de la factura (medio centavo de dólar son
        Bs 4). Sin conciliación, lo conciliado en la moneda de la factura a la
        tasa de la factura. La diferencia en cambio no es un pago y no se
        envía. Si la factura quedó pagada completa, el último pago absorbe el
        redondeo para que la suma sea el total de la factura en la moneda de
        la compañía (es decir, a la tasa de la factura).
        """
        self.ensure_one()
        company_currency = self.company_currency_id
        rate = self._mf_company_rate()
        payment_lines = []
        paid_currency = 0.0
        for payment in content:
            if payment.get("is_exchange"):
                continue
            journal = self.env["account.journal"].search(
                [("name", "=", payment["journal_name"])], limit=1
            )
            amount_currency = payment["amount"]
            paid_currency += amount_currency
            partial = self.env["account.partial.reconcile"].browse(payment.get("partial_id") or [])
            amount = abs(partial.amount) if partial else abs(amount_currency) * rate
            amount = company_currency.round(-amount if amount_currency < 0 else amount)
            payment_lines.append(
                {
                    "amount": abs(amount) if absolute else amount,
                    "payment_method": journal["payment_method"] or "01",
                    "_journal": journal,
                }
            )
        if payment_lines and self.currency_id.is_zero(paid_currency - self.amount_total):
            total = abs(self.amount_total_signed)
            others = sum(abs(line["amount"]) for line in payment_lines[:-1])
            last = payment_lines[-1]
            sign = -1 if last["amount"] < 0 else 1
            last["amount"] = sign * company_currency.round(total - others)
        return payment_lines

    def _mf_foreign_unit_valued(self):
        """Customer invoice or credit note printed on a fiscal machine by a
        company whose alternate currency is Bs (e.g. a company in USD): its
        entry in Bs is valued as the machine prints it. A document already in
        Bs needs no conversion, and the ones created by the POS keep the
        amounts of the POS."""
        self.ensure_one()
        vef = self.env.ref("base.VEF")
        return (
            self.move_type in ("out_invoice", "out_refund")
            and self.company_id.invoice_print_type == "fiscal"
            and self.company_id.currency_id != vef
            and self.company_id.foreign_currency_id == vef
            and self.currency_id != vef
            and not ("pos_order_ids" in self._fields and self.sudo().pos_order_ids)
        )

    def _prepare_product_foreign_base_line_for_taxes_computation(self, product_line):
        """The tax in Bs comes from the unit price the fiscal machine prints."""
        base_line = super()._prepare_product_foreign_base_line_for_taxes_computation(product_line)
        if self._mf_foreign_unit_valued():
            base_line["price_unit"] = product_line._mf_foreign_unit_price()
            base_line["discount"] = 0.0
        return base_line

    @api.model
    def _mf_is_foreign_payment_code(self, code):
        """Código de pago en divisas (20-24): la máquina le cobra IGTF. Se lee
        como TfhkaDriver._isDivisaPaymentMethod (solo los dígitos)."""
        digits = "".join(char for char in str(code or "") if char.isdigit())
        return bool(digits) and 20 <= int(digits) <= 24

    @api.model
    def _mf_journal_charges_igtf(self, journal):
        """El diario cobra IGTF en Odoo: diario IGTF en divisas de
        l10n_ve_igtf. Este módulo no depende de él; sin el campo, no cobra."""
        return bool(
            journal
            and "is_igtf" in journal._fields
            and journal.is_igtf
            and journal.currency_id
            and journal.currency_id != self.env.ref("base.VEF")
        )

    def _mf_igtf_rate(self):
        """Porcentaje de IGTF de la compañía (l10n_ve_igtf); 3 % sin él."""
        self.ensure_one()
        company = self.company_id
        return company.igtf_percentage if "igtf_percentage" in company._fields else 3.0

    def _mf_check_unpaid_balance(self):
        """Con la compañía en «no imprimir hasta que esté pagada», una factura
        o nota de débito con saldo no se imprime: la máquina solo cierra el
        documento si los pagos cubren el total."""
        self.ensure_one()
        if self.company_id.mf_unpaid_balance != "block":
            return
        if not self.currency_id.is_zero(self.amount_residual):
            raise ValidationError(
                _(
                    "%(document)s is not fully paid and the company prints documents on the "
                    "fiscal printer only when they are paid. Register the remaining payment, "
                    "or change the fiscal printer setting for unpaid documents.",
                    document=self.display_name,
                )
            )

    def _mf_settle_payment_lines(self, payment_lines):
        """Ordena y completa los pagos para que la máquina cierre el documento
        (`199`). Solo en compañías en Bs; en las demás quedan como estaban.

        - Un pago con código de divisa (20-24) hace que la máquina le cobre
          IGTF y lo sume al total. Si el diario cobra IGTF en Odoo, se suma ese
          IGTF al pago; si no, no se imprime: la máquina cobraría un IGTF que
          la factura no tiene (como el PdV con un método sin IGTF, tarea 85447).
        - Primero los pagos en Bs, después el saldo y al final las divisas, con
          el IGTF de todas en la última: la máquina calcula el IGTF de un pago
          que sobra solo sobre lo que falta por pagar (manual TFHKA, p. 83),
          así que la última cierra exacto.
        - Si la factura no está pagada completa, el saldo va como "01", igual
          que una factura sin pagos (`101`), para que el documento cierre (con
          la compañía en «no imprimir hasta que esté pagada» no se llega aquí:
          `_mf_check_unpaid_balance`).
        """
        self.ensure_one()
        no_payment = [{"amount": 0, "payment_method": "01"}]
        if self.company_currency_id != self.env.ref("base.VEF"):
            for line in payment_lines:
                line.pop("_journal", None)
            return payment_lines or no_payment

        currency = self.company_currency_id
        national, foreign = [], []
        for line in payment_lines:
            journal = line.pop("_journal", None)
            if not self._mf_is_foreign_payment_code(line["payment_method"]):
                national.append(line)
                continue
            if not self._mf_journal_charges_igtf(journal):
                raise ValidationError(
                    _(
                        "The payment from %(journal)s goes to the fiscal printer with the "
                        "foreign currency code %(code)s: the printer charges IGTF on it, and "
                        "this payment did not charge IGTF. Mark the journal as an IGTF journal "
                        "or give it a national currency code (01-19).",
                        journal=journal.display_name if journal else "?",
                        code=line["payment_method"],
                    )
                )
            foreign.append(line)
        if not national and not foreign:
            return no_payment

        sign = -1 if (national or foreign)[0]["amount"] < 0 else 1
        if not self.currency_id.is_zero(self.amount_residual):
            paid = sum(abs(line["amount"]) for line in national + foreign)
            residual = currency.round(abs(self.amount_total_signed) - paid)
            if residual > 0:
                national.append({"amount": sign * residual, "payment_method": "01"})

        if foreign:
            rate = self._mf_igtf_rate() / 100.0
            igtf = sum(currency.round(abs(line["amount"]) * rate) for line in foreign)
            last = foreign[-1]
            last_sign = -1 if last["amount"] < 0 else 1
            last["amount"] = last_sign * currency.round(abs(last["amount"]) + igtf)
        return national + foreign

    def _mf_close_with_direct_payment(self):
        """El último pago en divisas puede ir como pago directo (`1XX`): la
        máquina cobra todo lo que falte del documento, con su IGTF. El driver
        solo lo hace en los modelos que lo necesitan (Tally 1140, ticket 17323).

        Solo si lo que falta es de verdad de ese pago: documento pagado
        completo y todos los pagos en divisas de diarios que cobran IGTF. Si
        no, la máquina cobraría IGTF sobre el saldo, o uno que Odoo no tiene.
        En compañías en Bs. `_mf_settle_payment_lines` ya separa el saldo e
        impide imprimir con un diario sin IGTF."""
        self.ensure_one()
        payments = self.invoice_payments_widget
        if not payments:
            return False
        names = [
            payment["journal_name"]
            for payment in payments["content"]
            if not payment.get("is_exchange")
        ]
        Journal = self.env["account.journal"]
        journals = [Journal.search([("name", "=", name)], limit=1) for name in names]
        foreign = [
            journal for journal in journals if self._mf_is_foreign_payment_code(journal.payment_method)
        ]
        if not foreign:
            return False
        if self.company_currency_id == self._mf_vef():
            return True
        return self.currency_id.is_zero(self.amount_residual) and all(
            self._mf_journal_charges_igtf(journal) for journal in foreign
        )

    def _mf_build_invoice_lines(self):
        """Construye las líneas de producto para la máquina fiscal.

        El precio se expresa en VEF (usa foreign_price si la compañía opera
        en otra moneda) con el descuento % de línea ya aplicado; el
        formateo/redondeo final lo hace el driver Web Serial.
        """
        self.ensure_one()
        if self._mf_in_other_currency() or self._mf_company_unit_valued():
            # En otra moneda o en Bs de una compañía fiscal: el unitario de donde sale
            # el asiento (`_mf_company_unit_price`).
            return self._mf_build_company_invoice_lines()

        invoice_lines = []
        vef_id = self.env.ref("base.VEF").id

        for line in self.invoice_line_ids:
            price_vef = line.price_unit
            if self.company_id.currency_id.id != vef_id:
                price_vef = line.foreign_price
            if self._mf_foreign_unit_valued():
                price_vef = line._mf_foreign_unit_price()
            elif line.discount:
                price_vef = price_vef * (1 - line.discount / 100.0)
            invoice_lines.append(
                {
                    "tax": line.tax_ids[0].fiscal_code if line.tax_ids else 0,
                    "price_unit": price_vef,
                    "quantity": line.quantity,
                    "code": False,
                    "name": self._mf_line_name(line),
                }
            )

        return invoice_lines

    def _mf_line_name(self, line):
        if line.product_id:
            return (
                f"[{line.product_id.default_code}] "
                f"{self._normalize_product_name(line.product_id.name)}"
            )
        return self._normalize_product_name(line.name)

    def _mf_build_company_invoice_lines(self):
        """Líneas de una factura en otra moneda, en la moneda de la compañía,
        o de una factura en Bs (`_mf_bs_valued`).

        Cada ítem es el unitario en Bs (`_mf_company_unit_price`, con el
        descuento % de la línea dentro) × la cantidad: lo mismo de lo que sale
        el asiento en Bs, así que lo que imprime la MF cuadra con el asiento sin
        descuentos por monto (`q-`) ni repartir redondeos. Igual que con las
        facturas en Bs, el precio lleva o no el IVA según el impuesto, que se
        configura alineado con el tipo de tasa de la MF.
        """
        self.ensure_one()
        return [
            {
                "tax": line.tax_ids[:1].fiscal_code if line.tax_ids else 0,
                "price_unit": self._mf_company_unit_price(line),
                "quantity": line.quantity,
                "code": False,
                "name": self._mf_line_name(line),
            }
            for line in self.invoice_line_ids
        ]

    def _mf_build_base_payload(self):
        """Bloques comunes del payload para el driver Web Serial."""
        self.ensure_one()
        return {
            "flag_21": self._get_mf_flag21(),
            "company_id": {"name": self.company_id.name},
            "partner_id": {
                "name": self._normalize_product_name(self.partner_id.name),
                "vat": f"{self.partner_id.prefix_vat}-{self.partner_id.vat}",
                "address": self.partner_id.street or False,
                "phone": self.partner_id.phone or False,
            },
        }

    def check_reprint(self):
        """Valida y devuelve los datos para reimprimir el documento actual."""
        if not self.mf_invoice_number:
            raise ValidationError(_("The invoice has not already been printed"))

        if not self.invoice_line_ids:
            return {"valid": False, "message": "La factura no tiene lineas"}

        return {
            "type": self.move_type,
            "mf_number": self.mf_invoice_number,
            "is_debit_note": self.is_debit_journal,
        }

    def _mf_check_pos_print_verification(self):
        """Rechaza imprimir el documento de un pedido del PdV "por verificar".

        El PdV marca así el pedido cuando no supo si la máquina emitió su
        documento: si lo emitió, imprimirlo aquí lo duplica. Se resuelve en
        el PdV antes de su siguiente impresión o con el asistente del pedido.
        Este módulo no depende de l10n_ve_pos_mf, por eso se mira si el campo
        existe. Tarea 85447.
        """
        self.ensure_one()
        if "pos.order" not in self.env or (
            "mf_print_verification" not in self.env["pos.order"]._fields
        ):
            return
        # sudo: el contador que imprime la factura puede no tener acceso a los
        # pedidos del PdV; solo se lee la marca para negarle la impresión.
        orders = self.env["pos.order"].sudo().search([("account_move", "=", self.id)])
        pending = orders.filtered("mf_print_verification")[:1]
        if pending:
            raise ValidationError(
                _(
                    "This document comes from the PoS order %(order)s, and it is not known "
                    "whether the fiscal printer printed it. It cannot be printed until it is "
                    "verified: the PoS verifies it before its next print, or a PoS manager "
                    "resolves it from the order.",
                    order=pending.display_name,
                )
            )

    def check_print_out_invoice(self):
        """Valida la factura y construye el payload de impresión fiscal."""
        if self.mf_invoice_number:
            raise ValidationError(_("The invoice has already been printed"))
        self._mf_check_pos_print_verification()
        if self.state in ["draft", "cancel"]:
            raise ValidationError(_("Cannot print an invoice without validation"))
        if self.invoice_date != fields.Date.context_today(self):
            raise ValidationError(_("Cannot print an invoice with a future date"))
        if (
            self.is_credit
            and self.company_id.mf_unpaid_balance != "block"
            and self.amount_residual != self.amount_total
        ):
            raise ValidationError(_("You cannot print a credit invoice with associated payments"))
        self._mf_check_unpaid_balance()

        if not self.invoice_line_ids:
            return {"valid": False, "message": "La factura no tiene lineas"}

        payload = self._mf_build_base_payload()
        payload["invoice_lines"] = self._mf_build_invoice_lines()
        payload["payment_lines"] = self._mf_build_payment_lines()
        payload["close_with_direct_payment"] = self._mf_close_with_direct_payment()
        return payload

    def print_out_invoice(self, values):
        """Persiste los datos fiscales tras imprimir la factura."""
        _logger.info("MF print_out_invoice values: %s", values)
        result_data = values.get("data", {})
        sequence = result_data.get("sequence")

        self.write(self._mf_persist_vals(result_data))

        if self.has_printed(sequence):
            warning = _(
                "Ya existe otra factura con el mismo número fiscal %(sequence)s. "
                "Revisa las facturas anteriores.",
                sequence=sequence,
            )
            self.message_post(body=warning)
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Advertencia"),
                    "message": warning,
                    "type": "warning",
                    "sticky": True,
                },
            }

    def check_print_out_refund(self):
        """Valida la NC y construye el payload de impresión fiscal."""
        if self.mf_invoice_number:
            raise ValidationError(_("The invoice has already been printed"))
        self._mf_check_pos_print_verification()
        if self.invoice_date != fields.Date.context_today(self):
            raise ValidationError(_("The credit note must be made on the same day"))
        if self.state in ["draft", "cancel"]:
            raise ValidationError(_("Cannot print an invoice without validation"))
        if not self.reversed_entry_id or not self.reversed_entry_id.mf_invoice_number:
            raise ValidationError(
                _("The original invoice has no fiscal machine number (mf_invoice_number)")
            )

        if not self.invoice_line_ids:
            return {"valid": False, "message": "La factura no tiene lineas"}

        payment_lines = []
        close_with_direct_payment = False

        # En NC de POS, usar pagos reales de la orden para no perder la
        # separación por método fiscal (el widget puede agrupar). Buscar por
        # el move actual y por la factura afectada.
        candidate_move_ids = [self.id]
        if self.reversed_entry_id:
            candidate_move_ids.append(self.reversed_entry_id.id)

        pos_order = (
            self.env["pos.order"].search(
                [("account_move", "in", candidate_move_ids)],
                order="id desc",
                limit=1,
            )
            if "pos.order" in self.env
            else False
        )

        if pos_order and pos_order.payment_ids:
            for payment in pos_order.payment_ids:
                fiscal_method = (
                    getattr(payment.payment_method_id, "code_fiscal_printer", False)
                    or payment.payment_method_id.journal_id.payment_method
                    or "01"
                )
                payment_lines.append(
                    {
                        "amount": abs(payment.amount or 0.0),
                        "payment_method": fiscal_method,
                    }
                )
        else:
            payment_lines = self._mf_build_payment_lines(absolute=True)
            close_with_direct_payment = self._mf_close_with_direct_payment()

        payload = self._mf_build_base_payload()
        payload["invoice_affected"] = {
            "number": self.reversed_entry_id.mf_invoice_number,
            "serial_machine": self.reversed_entry_id.mf_serial,
            "date": self.reversed_entry_id.invoice_date.strftime("%d/%m/%Y"),
        }
        payload["invoice_lines"] = self._mf_build_invoice_lines()
        payload["payment_lines"] = payment_lines
        payload["close_with_direct_payment"] = close_with_direct_payment
        return payload

    def print_out_refund(self, values):
        """Persiste los datos fiscales tras imprimir la NC."""
        _logger.info("MF print_out_refund values: %s", values)
        result_data = values.get("data", {})
        self.write(self._mf_persist_vals(result_data))

    def check_print_debit_note(self):
        """Valida la ND y construye el payload de impresión fiscal."""
        if self.mf_invoice_number:
            raise ValidationError(_("The invoice has already been printed"))
        if self.invoice_date != fields.Date.context_today(self):
            raise ValidationError(_("The debit note must be made on the same day"))
        if self.state in ["draft", "cancel"]:
            raise ValidationError(_("Cannot print an invoice without validation"))
        if not self.debit_origin_id or not self.debit_origin_id.mf_invoice_number:
            raise ValidationError(
                _("The original invoice has no fiscal machine number (mf_invoice_number)")
            )
        self._mf_check_unpaid_balance()

        if not self.invoice_line_ids:
            return {"valid": False, "message": "La factura no tiene lineas"}

        payload = self._mf_build_base_payload()
        payload["invoice_affected"] = {
            "number": self.debit_origin_id.mf_invoice_number,
            "serial_machine": self.debit_origin_id.mf_serial,
            "date": self.debit_origin_id.invoice_date.strftime("%d/%m/%Y"),
        }
        payload["invoice_lines"] = self._mf_build_invoice_lines()
        payload["payment_lines"] = self._mf_build_payment_lines()
        payload["close_with_direct_payment"] = self._mf_close_with_direct_payment()
        return payload

    def print_debit_note(self, values):
        """Persiste los datos fiscales tras imprimir la ND."""
        _logger.info("MF print_debit_note values: %s", values)
        result_data = values.get("data", {})
        self.write(self._mf_persist_vals(result_data))

    def _normalize_product_name(self, name):
        if not name:
            return ""

        normalized = unicodedata.normalize("NFKD", str(name))
        no_accents = "".join(c for c in normalized if not unicodedata.combining(c))
        cleaned = re.sub(r"[^\w\s]", " ", no_accents)
        final_name = re.sub(r"\s+", " ", cleaned).strip()

        return final_name
