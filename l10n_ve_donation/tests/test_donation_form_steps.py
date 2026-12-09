from lxml import etree

from odoo.tests import Form, tagged
from odoo.tools.safe_eval import safe_eval

from .common import TestDonationCommon

DONATION_FORM = "l10n_ve_donation.view_picking_form_donation"

# Every name the visibility conditions of the picking form read.
CONTEXT_DEFAULTS = {
    "id": False,
    "is_donation": False,
    "picking_type_id": False,
    "picking_type_code": False,
    "operation_code": False,
    "partner_id": False,
    "donation_reason": False,
    "sale_id": False,
    "state": "draft",
    "source_physical_address": False,
    "destination_physical_address": False,
}


@tagged("post_install", "-at_install", "l10n_ve_donation")
class TestDonationFormSteps(TestDonationCommon):
    """The donation form by steps (task 88735).

    Covers: REQ-DON-039.

    A new donation shows what can be filled with what is already chosen:
    operation type, date and mark; then the partner, the location and, in a
    delivery, the reasons; then the source document and the tabs. A saved
    donation is shown complete and a regular transfer is not changed. The
    fields that do not apply to a donation (consignment, return, dispatch
    guide, reception date) are never shown.
    """

    # ── the conditions, as the views declare them ──

    def _arch(self, view_xmlid=None):
        """The form with all its extensions, before the groups are applied: the
        header declares some fields once for who manages several locations and
        once for who does not, and the result must not depend on who runs it.
        `None` is the form of the regular transfers."""
        View = self.env["ir.ui.view"]
        view = self.env.ref(view_xmlid) if view_xmlid else View.browse(
            View.default_view("stock.picking", "form")
        )
        arch = view._get_combined_arch()
        return etree.fromstring(arch) if isinstance(arch, (str, bytes)) else arch

    def _evaluate(self, node, **values):
        condition = node.get("invisible")
        if condition in (None, "0", "False"):
            return False
        return bool(safe_eval(condition, {**CONTEXT_DEFAULTS, **values}))

    def _is_hidden(self, name, view_xmlid=DONATION_FORM, **values):
        """Whether the field `name` is hidden, by the condition of its visible
        declaration in the header (the technical copies with `invisible="1"`
        and the fields of the lines of the operations are skipped)."""
        nodes = [
            node for node in self._arch(view_xmlid).xpath(f"//sheet/group//field[@name='{name}']")
            if node.get("invisible") not in ("1", "True")
        ]
        self.assertEqual(len(nodes), 1, f"{name}: one visible declaration expected, got {len(nodes)}")
        return self._evaluate(nodes[0], **values)

    def _is_notebook_hidden(self, view_xmlid=DONATION_FORM, **values):
        nodes = self._arch(view_xmlid).xpath("//notebook")
        self.assertEqual(len(nodes), 1)
        return self._evaluate(nodes[0], **values)

    def _is_partner_label_hidden(self, view_xmlid=DONATION_FORM, **values):
        nodes = self._arch(view_xmlid).xpath("//div[hasclass('o_td_label')][label[@for='partner_id']]")
        self.assertEqual(len(nodes), 1)
        return self._evaluate(nodes[0], **values)

    def _step(self, code=False, **values):
        """The values of a new donation (not saved) with the type chosen or not."""
        chosen = {"picking_type_id": True, "picking_type_code": code, "operation_code": code} if code else {}
        return {"is_donation": True, **chosen, **values}

    # ── step 1: new ──

    def test_step_1_a_new_donation_shows_only_type_date_and_mark(self):
        values = self._step()
        self.assertFalse(self._is_hidden("picking_type_id", **values))
        self.assertFalse(self._is_hidden("scheduled_date", **values))
        self.assertFalse(self._is_hidden("is_donation", **values))
        for name in (
            "partner_id", "location_id", "location_dest_id", "origin", "donation_reason",
            "is_consignment", "is_return", "is_dispatch_guide", "reception_date",
        ):
            with self.subTest(field=name):
                self.assertTrue(self._is_hidden(name, **values))
        self.assertTrue(self._is_partner_label_hidden(**values))
        self.assertTrue(self._is_notebook_hidden(**values))

    # ── step 2: with the type ──

    def test_step_2_a_delivery_shows_the_address_the_origin_and_the_reasons(self):
        values = self._step("outgoing")
        for name in ("partner_id", "location_id", "donation_reason"):
            with self.subTest(field=name):
                self.assertFalse(self._is_hidden(name, **values))
        self.assertFalse(self._is_partner_label_hidden(**values))
        for name in ("location_dest_id", "origin"):
            with self.subTest(field=name):
                self.assertTrue(self._is_hidden(name, **values))
        self.assertTrue(self._is_notebook_hidden(**values))

    def test_step_2_a_reception_shows_the_donor_and_the_destination(self):
        values = self._step("incoming")
        for name in ("partner_id", "location_dest_id"):
            with self.subTest(field=name):
                self.assertFalse(self._is_hidden(name, **values))
        self.assertFalse(self._is_partner_label_hidden(**values))
        for name in ("location_id", "donation_reason", "origin"):
            with self.subTest(field=name):
                self.assertTrue(self._is_hidden(name, **values))
        self.assertTrue(self._is_notebook_hidden(**values))

    # ── step 3: the address of the location ──

    def test_step_3_the_address_of_the_location_shows_only_when_it_has_one(self):
        delivery = self._step("outgoing")
        self.assertTrue(self._is_hidden("source_physical_address", **delivery))
        self.assertFalse(self._is_hidden(
            "source_physical_address", **delivery, source_physical_address="Calle 1",
        ))
        reception = self._step("incoming")
        self.assertTrue(self._is_hidden("destination_physical_address", **reception))
        self.assertFalse(self._is_hidden(
            "destination_physical_address", **reception, destination_physical_address="Calle 2",
        ))

    # ── step 4: the recipient or the donor ──

    def test_step_4_the_recipient_or_the_donor_shows_the_source_and_the_tabs(self):
        for code in ("outgoing", "incoming"):
            values = self._step(code, partner_id=True)
            with self.subTest(code=code):
                self.assertFalse(self._is_hidden("origin", **values))
                self.assertFalse(self._is_notebook_hidden(**values))

    def test_step_4_the_reason_of_a_delivery_also_shows_them(self):
        """A delivery is validated with the recipient or the reason: with the
        reason alone the products must be loadable."""
        values = self._step("outgoing", donation_reason=True)
        self.assertFalse(self._is_hidden("origin", **values))
        self.assertFalse(self._is_notebook_hidden(**values))

    # ── what does not apply to a donation ──

    def test_consignment_return_dispatch_guide_and_reception_date_never_show(self):
        states = {
            "new": self._step(),
            "delivery": self._step("outgoing", partner_id=True),
            "reception": self._step("incoming", partner_id=True),
            "saved": self._step("outgoing", id=True, partner_id=True),
            "done": self._step("outgoing", id=True, partner_id=True, state="done"),
        }
        for state, values in states.items():
            for name in ("is_consignment", "is_return", "is_dispatch_guide", "reception_date"):
                with self.subTest(state=state, field=name):
                    self.assertTrue(self._is_hidden(name, **values))

    def test_a_saved_donation_is_shown_complete(self):
        """A donation already saved, even a draft without recipient or reason,
        keeps its whole form as before."""
        for code in ("outgoing", "incoming"):
            values = self._step(code, id=True)
            with self.subTest(code=code):
                self.assertFalse(self._is_hidden("partner_id", **values))
                self.assertFalse(self._is_hidden("origin", **values))
                self.assertFalse(self._is_notebook_hidden(**values))
                self.assertFalse(self._is_partner_label_hidden(**values))

    # ── a regular transfer is not changed ──

    def test_a_regular_transfer_is_not_changed(self):
        for state, values in {
            "new": {},
            "with type": {"picking_type_id": True, "picking_type_code": "outgoing", "operation_code": "outgoing"},
        }.items():
            with self.subTest(state=state):
                for name in ("partner_id", "origin", "is_consignment", "is_return"):
                    self.assertFalse(self._is_hidden(name, view_xmlid=None, **values), name)
                self.assertFalse(self._is_notebook_hidden(view_xmlid=None, **values))
                self.assertFalse(self._is_partner_label_hidden(view_xmlid=None, **values))

    def test_a_regular_transfer_keeps_the_addresses_of_the_locations(self):
        values = {"picking_type_id": True, "picking_type_code": "outgoing", "operation_code": "outgoing"}
        self.assertFalse(self._is_hidden("source_physical_address", view_xmlid=None, **values))
        values = {**values, "picking_type_code": "incoming", "operation_code": "incoming"}
        self.assertFalse(self._is_hidden("destination_physical_address", view_xmlid=None, **values))

    # ── the real form, step by step ──

    def _donation_form(self):
        picking = self.env["stock.picking"].with_context(donation_menu=True)
        return Form(picking, view=DONATION_FORM)

    def test_form_of_a_new_donation_goes_through_the_steps(self):
        with self._donation_form() as form:
            self.assertTrue(form.is_donation)
            self.assertTrue(form._get_modifier("partner_id", "invisible"))
            self.assertTrue(form._get_modifier("origin", "invisible"))
            form.picking_type_id = self.picking_type_donation
            self.assertFalse(form._get_modifier("partner_id", "invisible"))
            self.assertFalse(form._get_modifier("donation_reason", "invisible"))
            self.assertTrue(form._get_modifier("origin", "invisible"))
            form.partner_id = self.partner
            self.assertFalse(form._get_modifier("origin", "invisible"))

    def test_form_of_a_new_donation_with_the_reason_alone_shows_the_source(self):
        with self._donation_form() as form:
            form.picking_type_id = self.picking_type_donation
            self.assertTrue(form._get_modifier("origin", "invisible"))
            form.donation_reason = "Medicines for patients"
            self.assertFalse(form._get_modifier("origin", "invisible"))

    def test_form_of_a_saved_donation_is_complete(self):
        picking = self._create_donation_picking()
        form = Form(picking, view=DONATION_FORM)
        self.assertFalse(form._get_modifier("origin", "invisible"))
        self.assertFalse(form._get_modifier("partner_id", "invisible"))
