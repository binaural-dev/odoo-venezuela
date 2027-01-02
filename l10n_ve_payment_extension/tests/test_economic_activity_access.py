from odoo.exceptions import AccessError
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

# Profiles that open the product form without any fiscal configuration group.
# The ones of modules this one does not depend on are only tested if installed.
PROFILES = {
    "internal": "base.group_user",
    "billing": "account.group_account_invoice",
    "sales": "sales_team.group_sale_salesman",
    "stock": "stock.group_stock_user",
    "cashier": "point_of_sale.group_pos_user",
}


@tagged("post_install", "-at_install", "economic_activity_access")
class TestEconomicActivityAccess(TransactionCase):
    """Ticket 17307: the product form shows the economic activities, so every
    internal user must be able to read them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        country = cls.env.ref("base.ve")
        municipality = cls.env["res.country.municipality"].create({
            "name": "TEST MUNICIPALITY 17307",
            "code": "TM17307",
            "country_id": country.id,
            "state_id": [(6, 0, country.state_ids[:1].ids)],
        })
        branch = cls.env["economic.branch"].create({"name": "Test branch 17307"})
        cls.activity = cls.env["economic.activity"].create({
            "name": "17307",
            "municipality_id": municipality.id,
            "branch_id": branch.id,
            "aliquot": 1,
            "description": "Test activity 17307",
            "minimum_monthly": 0,
            "minimum_annual": 0,
        })
        cls.product, cls.product_without_activity = cls.env["product.template"].create([
            {"name": "Product with activity", "ciu_ids": [(6, 0, cls.activity.ids)]},
            {"name": "Product without activity"},
        ])
        cls.users = {
            profile: new_test_user(
                cls.env,
                login=f"user_17307_{profile}",
                email=f"user_17307_{profile}@example.com",
                groups=f"base.group_user,{group}",
            )
            for profile, group in PROFILES.items()
            if cls.env.ref(group, raise_if_not_found=False)
        }

    def test_01_product_form_opens_without_fiscal_groups(self):
        for profile, user in self.users.items():
            for product in (self.product, self.product_without_activity):
                with self.subTest(profile=profile, product=product.name):
                    self.assertFalse(
                        user.has_group("l10n_ve_accountant.group_fiscal_config_user")
                    )
                    self.env.invalidate_all()
                    form = Form(product.with_user(user))
                    self.assertEqual(form.ciu_ids.ids, product.ciu_ids.ids)

    def test_02_economic_activity_stays_read_only(self):
        for profile, user in self.users.items():
            activity = self.activity.with_user(user)
            with self.subTest(profile=profile), mute_logger("odoo.addons.base.models.ir_access"):
                self.assertTrue(activity.has_access("read"))
                with self.assertRaises(AccessError):
                    activity.write({"aliquot": 2})
                with self.assertRaises(AccessError):
                    activity.copy({"name": "17307-2"})
                with self.assertRaises(AccessError):
                    activity.unlink()
