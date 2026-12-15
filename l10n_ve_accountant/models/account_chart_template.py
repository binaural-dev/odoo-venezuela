import logging

from odoo import _, models
from odoo.exceptions import UserError
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

# Defaults a branch cannot work without: with no receivable/payable account its contacts cannot be invoiced.
# The other properties of the template only warn when the root has no default to inherit.
BRANCH_REQUIRED_DEFAULTS = {
    ('res.partner', 'property_account_receivable_id'),
    ('res.partner', 'property_account_payable_id'),
}


class AccountChartTemplate(models.AbstractModel):
    _inherit = 'account.chart.template'

    def _post_load_data(self, template_code, company, template_data):
        """Let a branch inherit the account defaults of its root company.

        When a branch is created, the core resolves the property accounts of the
        template (e.g. receivable/payable) through the xmlid of the root company
        (``account.<root_id>_<xmlid>``). A root whose chart was not loaded from
        the template (custom or migrated chart) has no such xmlid and the branch
        creation fails. For the branches only, when that xmlid is missing the
        branch takes the default the root company already has.

        It complements ``_pre_load_data`` (ti-15416), which runs first and re-links
        the missing xmlids of the root by account code. This step only acts on the
        xmlids that could not be re-linked (e.g. a migrated chart whose codes differ
        from the template): instead of failing, the branch takes the root defaults.
        """
        company = company or self.env.company
        if not company.parent_id:
            return super()._post_load_data(template_code, company, template_data)

        data = dict(template_data)
        unresolved = []
        for field, model in self._get_property_accounts(data.get('additional_properties', {})).items():
            if model == 'res.company':
                # Fields of the company itself (e.g. the down payment account), not defaults of
                # another model: they are not in ir.default and are left to the core.
                continue
            xmlid = data.get(field)
            if xmlid and field in self.env[model]._fields and not self.ref(xmlid, raise_if_not_found=False):
                unresolved.append((field, model, xmlid))
                data.pop(field)
        res = super()._post_load_data(template_code, company, data)

        root = company.root_id
        to_copy, missing = [], []
        for field, model, xmlid in unresolved:
            default = self.env['ir.default']._get(model, field, company_id=root.id)
            if default:
                to_copy.append((field, model, xmlid, default))
            elif self.env['ir.default']._get(model, field):
                # A default for all the companies: the branch already gets it, nothing to copy.
                _logger.info(
                    "Branch %s: the xmlid '%s' of the chart template %s does not exist, "
                    "using the default for all the companies of %s.%s.",
                    company.display_name, xmlid, template_code, model, field,
                )
            elif (model, field) in BRANCH_REQUIRED_DEFAULTS:
                missing.append("%s.%s ('%s')" % (model, field, xmlid))
            else:
                _logger.warning(
                    "Branch %s: the xmlid '%s' of the chart template %s does not exist and %s has no default "
                    "for %s.%s: the branch is created without it.",
                    company.display_name, xmlid, template_code, root.display_name, model, field,
                )
        if missing:
            raise UserError(_(
                "The branch %(branch)s cannot be created: the chart template xmlids do not exist and its parent "
                "company %(root)s has no default value for: %(missing)s.",
                branch=company.display_name, root=root.display_name, missing=", ".join(missing),
            ))
        for field, model, xmlid, default in to_copy:
            _logger.warning(
                "Branch %s: the xmlid '%s' of the chart template %s does not exist, using the default of %s for %s.%s.",
                company.display_name, xmlid, template_code, root.display_name, model, field,
            )
            self.env['ir.default'].set(model, field, default, company_id=company.id)
        return res

    def _load(self, template_code, company, install_demo, force_create=True):
        res = super()._load(template_code, company, install_demo, force_create=force_create)
        # The constraint on `l10n_ve_use_foreign_exchange_diff` is skipped
        # while the chart loads (its config is written in separate steps),
        # so validate it once the load finishes: a chart that did not set
        # the exchange journal/accounts cannot keep the (default) flag on.
        company = company.sudo()
        if company.l10n_ve_use_foreign_exchange_diff:
            missing = company._l10n_ve_foreign_exchange_diff_missing_config()
            if missing:
                _logger.warning(
                    "Chart template %s left company %s without %s: disabling "
                    "'Use Alternate Currency Exchange Difference'.",
                    template_code, company.display_name, ", ".join(missing),
                )
                company.with_context(l10n_ve_skip_exchange_diff_check=True).l10n_ve_use_foreign_exchange_diff = False
        return res

    # TODO(20.0): revisar si el core ya repara xmlids de la raíz al cargar una sucursal; de ser así, eliminar este override.
    def _pre_load_data(self, template_code, company, template_data, data):
        """Re-vincula los xmlids de cuentas de la compañía raíz antes de cargar una sucursal.

        Reutiliza del core `company_xmlid`, `ir.model.data._update_xmlids` y el
        patrón de búsqueda por código de `_pre_reload_data`. Se sobrescribe un
        método privado porque es el único punto que corre antes de
        `_post_load_data`, donde `ref()` resuelve los xmlids de cuentas de la
        raíz y falla si se perdieron. El contrato queda fijado en
        tests/test_chart_template_relink.py (riesgo en upgrades 17->18->19).
        """
        if company.parent_id:
            self._l10n_ve_relink_root_xmlids(template_code, company, template_data, data)
        return super()._pre_load_data(template_code, company, template_data, data)

    def _l10n_ve_relink_root_xmlids(self, template_code, company, template_data, data):
        """Restaura los xmlids faltantes o huérfanos de las cuentas que una
        sucursal resuelve con `ref()` (que cae a `parent_ids[0]`).
        Nunca crea cuentas."""
        root = company.parent_ids[0]
        if not root.chart_template or root.chart_template != template_code:
            return
        Account = self.env['account.account']
        xmlids = set()
        # property_* del template que apuntan a cuentas (ver _post_load_data)
        for field, model in self._get_property_accounts(template_data.get('additional_properties', {})).items():
            value = template_data.get(field)
            model_field = self.env[model]._fields.get(field)
            if (
                value and isinstance(value, str) and '.' not in value
                and model_field and model_field.comodel_name == 'account.account'
            ):
                xmlids.add(value)
        # valores de res.company que apuntan a cuentas
        company_fields = self.env['res.company']._fields
        for field, value in data.get('res.company', {}).get(company.id, {}).items():
            model_field = company_fields.get(field)
            if (
                isinstance(value, str) and value and '.' not in value
                and model_field and model_field.comodel_name == 'account.account'
            ):
                xmlids.add(value)
        if not xmlids:
            return

        # Chequeo barato: el xmlid existe Y apunta a una cuenta existente.
        names = {f"{root.id}_{xmlid}": xmlid for xmlid in xmlids}
        self.env.cr.execute(SQL(
            """
            SELECT imd.name
              FROM ir_model_data imd
              JOIN account_account aa ON aa.id = imd.res_id
             WHERE imd.module = 'account'
               AND imd.model = 'account.account'
               AND imd.name IN %s
            """,
            tuple(names),
        ))
        found = {row[0] for row in self.env.cr.fetchall()}
        missing = [xmlid for name, xmlid in names.items() if name not in found]
        if not missing:
            return

        chart_accounts = self._get_chart_template_model_data(template_code, 'account.account')
        code_digits = int(template_data.get('code_digits', 6))
        repaired = 0
        for xmlid in sorted(missing):
            code = chart_accounts.get(xmlid, {}).get('code')
            if not code:
                continue  # no es una cuenta del plan (p. ej. una propiedad de diario)
            normalized_code = f'{code:<0{code_digits}}'
            root_accounts = Account.sudo().with_company(root).with_context(active_test=False)
            query = root_accounts._search(Account._check_company_domain(root))
            account_code = root_accounts._field_to_sql('account_account', 'code', query)
            query.add_where(SQL("%s SIMILAR TO %s", account_code, f'{code}0*'))
            accounts = Account.sudo().browse(query)
            exact = accounts.filtered(lambda a: a.with_company(root).code == normalized_code)
            account = exact[:1] or (accounts if len(accounts) == 1 else Account)
            if not account:
                _logger.warning(
                    "Cannot re-link xmlid %s of root company %s: %s account(s) found with code %s.",
                    xmlid, root.display_name, len(accounts), code,
                )
                continue
            if not account.active:
                _logger.warning(
                    "Re-linking xmlid %s of root company %s to archived account %s: "
                    "the branch default will point to an archived account.",
                    xmlid, root.display_name, account.display_name,
                )
            self.env['ir.model.data']._update_xmlids([{
                'xml_id': self.company_xmlid(xmlid, root),
                'record': account,
                'noupdate': True,
            }])
            repaired += 1
        if repaired:
            _logger.info(
                "Re-linked %s account xmlid(s) of root company %s before loading branch %s.",
                repaired, root.display_name, company.display_name,
            )
