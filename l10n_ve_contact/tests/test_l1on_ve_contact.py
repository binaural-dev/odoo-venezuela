from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo.exceptions import ValidationError, MissingError


@tagged("res_partner", "bin", "-at_install", "post_install")
class TestResPartner(TransactionCase):
    def setUp(self):
        super().setUp()
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "validate_user_creation_by_company": True,
        })
        self.partner = self.env["res.partner"].create({
            "name": "Test Partner",
            "prefix_vat": "V",
            "vat": "99000001",
            "email": "test@example.com",
            "country_id": self.env.ref("base.ve").id,
        })

        self.partner_company = self.env["res.partner"].create({
            "name": "Empresa Principal, C.A.",
            "is_company": True,
            "prefix_vat": "J",
            "vat": "900000001",
            "email": "contacto@empresa.example.com",
            "country_id": self.env.ref("base.ve").id,
        })

    def test_duplicate_vat(self):
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create({
                "name": "Another",
                "prefix_vat": "V",
                "vat": "99000001",
                "email": "other@example.com",
                "country_id": self.env.ref("base.ve").id,
            })

    def test_duplicate_email_unrelated_partners(self):
        """Validar que dos contactos independientes NO puedan tener el mismo correo"""
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create({
                "name": "Cliente Ajeno",
                "prefix_vat": "V",
                "vat": "99000003",
                "email": "contacto@empresa.example.com",
                "country_id": self.env.ref("base.ve").id,
            })

    def test_child_contact_same_email_on_create(self):
        """Validar que un contacto HIJO SÍ se pueda CREAR con el mismo correo de su padre"""
        child_partner = self.env["res.partner"].create({
            "name": "María Pérez (Contacto Hijo)",
            "is_company": False,
            "parent_id": self.partner_company.id,
            "email": "contacto@empresa.example.com",  # Mismo correo de la casa matriz
            "country_id": self.env.ref("base.ve").id,
        })
        self.assertEqual(child_partner.email, self.partner_company.email)

    def test_child_contact_same_email_on_write(self):
        """Validar que a un contacto existente se le pueda asignar el correo de su padre mediante WRITE"""
        child_partner = self.env["res.partner"].create({
            "name": "Juan Blonco",
            "is_company": False,
            "parent_id": self.partner_company.id,
            "email": "juan@example.com",
            "country_id": self.env.ref("base.ve").id,
        })
        
        child_partner.write({
            "email": "contacto@empresa.example.com"
        })
        self.assertEqual(child_partner.email, self.partner_company.email)

    def test_write_parent_id_and_email_simultaneously(self):
        """Validar que si asociamos un padre y cambiamos el email en el mismo WRITE, no falle"""
        independent_partner = self.env["res.partner"].create({
            "name": "Socio Externo",
            "email": "externo@example.com",
        })

        independent_partner.write({
            "parent_id": self.partner_company.id,
            "email": "contacto@empresa.example.com",
        })
        self.assertEqual(independent_partner.parent_id.id, self.partner_company.id)

    def test_write_only_email_no_parent(self):
        """Validar que actualizar únicamente el email de un contacto sin padre 
        no cause errores (no pete) con la lógica del record.parent_id.id"""
        
        independent_partner = self.env["res.partner"].create({
            "name": "Persona Natural",
            "email": "correo.inicial@example.com",
            "country_id": self.env.ref("base.ve").id,
        })
        
        independent_partner.write({
            "email": "correo.nuevo.limpio@example.com"
        })
        
        self.assertEqual(independent_partner.email, "correo.nuevo.limpio@example.com")

    def test_check_vat_invalid_characters(self):
        self.partner.vat = "12A34"
        with self.assertRaises(MissingError):
            self.partner._check_vat()

    def test_check_vat_valid(self):
        self.partner.vat = "123456"
        # Should not raise
        self.partner._check_vat()

    def _create_partner_transaction(self, partner):
        """Create at least one related transaction for the partner when possible.

        The name immutability constraint checks different models depending on what is
        installed in the database. This helper tries the safest options and returns
        True when a record was created.
        """
        if "sale.order" in self.env.registry.models:
            self.env["sale.order"].create({"partner_id": partner.id})
            return True

        if "purchase.order" in self.env.registry.models:
            self.env["purchase.order"].create({"partner_id": partner.id})
            return True

        return False

    def test_name_change_allowed_without_transactions(self):
        self.company.write({"validate_partner_name_immutable": True})

        self.partner.write({"name": "Renamed Partner"})
        self.assertEqual(self.partner.name, "Renamed Partner")

    def test_name_change_blocked_with_transactions_when_enabled(self):
        self.company.write({"validate_partner_name_immutable": True})

        created = self._create_partner_transaction(self.partner)
        if not created:
            self.skipTest(
                "No transaction model available in this test environment "
                "(sale.order/purchase.order)."
            )

        with self.assertRaises(ValidationError):
            self.partner.write({"name": "Should Fail"})

    def test_name_change_allowed_with_transactions_when_disabled(self):
        created = self._create_partner_transaction(self.partner)
        if not created:
            self.skipTest(
                "No transaction model available in this test environment "
                "(sale.order/purchase.order)."
            )

        self.company.write({"validate_partner_name_immutable": False})
        self.partner.write({"name": "Allowed Rename"})

        self.assertEqual(self.partner.name, "Allowed Rename")

    def _set_validations(self, by_company=False, general=False):
        self.company.write({
            "validate_user_creation_by_company": by_company,
            "validate_user_creation_general": general,
        })

    def _duplicate_vat_vals(self, **extra):
        vals = {
            "name": "Duplicate VAT",
            "prefix_vat": "V",
            "vat": "99000001",
            "country_id": self.env.ref("base.ve").id,
        }
        vals.update(extra)
        return vals

    def test_duplicate_vat_validations_off_create(self):
        """Con las validaciones apagadas un NIF duplicado se puede crear sin error"""
        self._set_validations(by_company=False, general=False)
        duplicate = self.env["res.partner"].create(self._duplicate_vat_vals())
        self.assertEqual(duplicate.vat, self.partner.vat)

    def test_duplicate_vat_validations_off_write(self):
        """Con las validaciones apagadas escribir un NIF duplicado no falla"""
        self._set_validations(by_company=False, general=False)
        other = self.env["res.partner"].create({
            "name": "Other",
            "prefix_vat": "V",
            "vat": "99000004",
            "country_id": self.env.ref("base.ve").id,
        })
        other.write({"vat": self.partner.vat})
        self.assertEqual(other.vat, self.partner.vat)

    def test_duplicate_email_validations_off(self):
        """Con las validaciones apagadas un correo duplicado no lanza error vacío"""
        self._set_validations(by_company=False, general=False)
        duplicate = self.env["res.partner"].create({
            "name": "Duplicate Email",
            "email": self.partner.email,
        })
        self.assertEqual(duplicate.email, self.partner.email)
        other = self.env["res.partner"].create({"name": "Other Email"})
        other.write({"email": self.partner.email})
        self.assertEqual(other.email, self.partner.email)

    def test_duplicate_vat_by_company_error_message(self):
        """Con validación por compañía el NIF duplicado falla con mensaje"""
        self._set_validations(by_company=True, general=False)
        with self.assertRaisesRegex(
            ValidationError, "same VAT number for this company"
        ):
            self.env["res.partner"].create(self._duplicate_vat_vals())

    def test_duplicate_email_by_company_error_message(self):
        """Con validación por compañía el correo duplicado falla con mensaje"""
        self._set_validations(by_company=True, general=False)
        with self.assertRaisesRegex(ValidationError, "same email address"):
            self.env["res.partner"].create({
                "name": "Duplicate Email",
                "email": self.partner.email,
            })

    def test_duplicate_vat_general_error(self):
        """Con validación general el NIF duplicado falla con mensaje"""
        self._set_validations(by_company=False, general=True)
        with self.assertRaisesRegex(ValidationError, "VAT number already exists"):
            self.env["res.partner"].create(self._duplicate_vat_vals())

    def test_duplicate_email_general_error(self):
        """Con validación general el correo duplicado falla con mensaje"""
        self._set_validations(by_company=False, general=True)
        with self.assertRaisesRegex(ValidationError, "same email already exists"):
            self.env["res.partner"].create({
                "name": "Duplicate Email",
                "email": self.partner.email,
            })

    def test_duplicate_vat_only_vat_in_create(self):
        """Un create que solo envía vat (prefix_vat por defecto) también valida"""
        self._set_validations(by_company=True, general=False)
        with self.assertRaises(ValidationError):
            self.env["res.partner"].create({
                "name": "Only VAT",
                "vat": self.partner.vat,
                "country_id": self.env.ref("base.ve").id,
            })

    def test_duplicate_vat_only_vat_in_write(self):
        """Un write que solo envía vat valida contra el prefijo del contacto"""
        self._set_validations(by_company=True, general=False)
        other = self.env["res.partner"].create({
            "name": "Other",
            "prefix_vat": "V",
            "vat": "99000004",
            "country_id": self.env.ref("base.ve").id,
        })
        with self.assertRaises(ValidationError):
            other.write({"vat": self.partner.vat})

    def test_duplicate_vat_only_prefix_in_write(self):
        """Un write que solo envía prefix_vat valida contra el vat del contacto"""
        self._set_validations(by_company=True, general=False)
        other = self.env["res.partner"].create({
            "name": "Other",
            "prefix_vat": "E",
            "vat": self.partner.vat,
            "country_id": self.env.ref("base.ve").id,
        })
        with self.assertRaises(ValidationError):
            other.write({"prefix_vat": "V"})

    # ------------------------------------------------------------------
    # Contactos hijos: ``vat`` se sincroniza del padre (campo comercial del
    # core) pero ``prefix_vat`` no, y no debe verse como NIF duplicado.
    # ------------------------------------------------------------------

    def _create_child(self, parent, name, **extra):
        vals = {
            "name": name,
            "is_company": False,
            "parent_id": parent.id,
            "country_id": self.env.ref("base.ve").id,
        }
        vals.update(extra)
        return self.env["res.partner"].create(vals)

    def test_children_of_company_do_not_clash_by_company(self):
        """Dos contactos hijos de una empresa J no chocan entre sí ni con ella
        (validación por compañía)"""
        self._set_validations(by_company=True, general=False)
        child_1 = self._create_child(self.partner_company, "Hijo 1")
        child_2 = self._create_child(self.partner_company, "Hijo 2")
        self.assertEqual(child_1.vat, self.partner_company.vat)
        self.assertEqual(child_2.vat, self.partner_company.vat)

    def test_children_of_company_do_not_clash_general(self):
        """Dos contactos hijos de una empresa J no chocan entre sí ni con ella
        (validación general)"""
        self._set_validations(by_company=False, general=True)
        child_1 = self._create_child(self.partner_company, "Hijo 1")
        child_2 = self._create_child(self.partner_company, "Hijo 2")
        self.assertEqual(child_1.vat, self.partner_company.vat)
        self.assertEqual(child_2.vat, self.partner_company.vat)

    def test_first_child_of_person_parent_no_false_duplicate(self):
        """El primer hijo de un padre V-99000001 hereda el vat con el prefijo V
        por defecto y no choca con el padre"""
        for by_company, general in ((True, False), (False, True)):
            self._set_validations(by_company=by_company, general=general)
            child = self._create_child(
                self.partner, "Hijo de persona %s" % ("c" if by_company else "g")
            )
            self.assertEqual(child.vat, self.partner.vat)
            self.assertEqual(child.prefix_vat, "V")

    def test_change_parent_vat_with_two_children(self):
        """Cambiar el VAT de una empresa con dos hijos no da duplicado: el core
        reescribe el vat de los hijos y eso no se valida"""
        self._set_validations(by_company=True, general=False)
        child_1 = self._create_child(self.partner_company, "Hijo 1")
        child_2 = self._create_child(self.partner_company, "Hijo 2")
        self.partner_company.write({"vat": "900000002"})
        self.assertEqual(self.partner_company.vat, "900000002")
        self.assertEqual(child_1.vat, "900000002")
        self.assertEqual(child_2.vat, "900000002")

    def test_change_parent_vat_with_two_children_general(self):
        """Igual que el caso anterior con validación general y un padre V"""
        self._set_validations(by_company=False, general=True)
        child_1 = self._create_child(self.partner, "Hijo 1")
        child_2 = self._create_child(self.partner, "Hijo 2")
        self.partner.write({"vat": "99000002"})
        self.assertEqual(child_1.vat, "99000002")
        self.assertEqual(child_2.vat, "99000002")

    def test_duplicate_vat_still_detected_with_children(self):
        """Una empresa con hijos sigue siendo detectada como NIF duplicado"""
        self._set_validations(by_company=True, general=False)
        self._create_child(self.partner_company, "Hijo 1")
        with self.assertRaisesRegex(ValidationError, "same VAT number"):
            self.env["res.partner"].create({
                "name": "Otra Empresa, C.A.",
                "is_company": True,
                "prefix_vat": "J",
                "vat": self.partner_company.vat,
                "country_id": self.env.ref("base.ve").id,
            })

    def test_duplicate_email_checked_when_cne_query_fails(self):
        """Si la consulta al CNE falla, el correo duplicado igual se valida"""
        self._set_validations(by_company=True, general=False)
        with patch(
            "odoo.addons.l10n_ve_contact.models.res_partner."
            "binaural_cne_query.get_default_name_by_vat",
            return_value=("", False),
        ):
            with self.assertRaisesRegex(ValidationError, "same email address"):
                self.env["res.partner"].create({
                    "prefix_vat": "V",
                    "vat": "99000005",
                    "email": self.partner.email,
                    "country_id": self.env.ref("base.ve").id,
                })

    def test_detach_child_with_same_vat_as_parent(self):
        """Separar un hijo de su padre lo convierte en entidad comercial con el
        vat heredado y prefijo V: queda duplicado del padre y se rechaza"""
        for by_company, general in ((True, False), (False, True)):
            self._set_validations(by_company=by_company, general=general)
            child = self._create_child(self.partner, "Hijo a separar")
            self.assertEqual(child.vat, self.partner.vat)
            with self.assertRaisesRegex(ValidationError, "VAT number"):
                child.write({"parent_id": False})

    def test_child_becomes_company_with_duplicate_vat(self):
        """Convertir un hijo en empresa lo vuelve entidad comercial con el vat
        heredado y prefijo V: queda duplicado del padre y se rechaza"""
        self._set_validations(by_company=True, general=False)
        child = self._create_child(self.partner, "Hijo a empresa")
        with self.assertRaisesRegex(ValidationError, "VAT number"):
            child.write({"is_company": True})

    def test_detach_child_validations_off(self):
        """Con las validaciones apagadas separar al hijo no lanza error"""
        self._set_validations(by_company=False, general=False)
        child = self._create_child(self.partner, "Hijo a separar")
        child.write({"parent_id": False})
        self.assertFalse(child.parent_id)

    def test_move_child_between_parents_no_false_duplicate(self):
        """Mover un hijo de un padre a otro sigue siendo un contacto: el vat se
        copia del nuevo padre (prefijo V por defecto) y no se valida"""
        self._set_validations(by_company=True, general=False)
        other_parent = self.env["res.partner"].create({
            "name": "Otro Padre",
            "prefix_vat": "V",
            "vat": "99000003",
            "country_id": self.env.ref("base.ve").id,
        })
        child = self._create_child(self.partner, "Hijo a mover")
        child.write({"parent_id": other_parent.id})
        self.assertEqual(child.parent_id, other_parent)
        self.assertEqual(child.vat, other_parent.vat)

    def test_delivery_address_of_company_no_false_duplicate(self):
        """Una dirección de entrega hija de una empresa hereda el vat y no se
        ve como duplicado (por compañía y general)"""
        for by_company, general in ((True, False), (False, True)):
            self._set_validations(by_company=by_company, general=general)
            delivery = self._create_child(
                self.partner_company, "Entrega", type="delivery"
            )
            self.assertEqual(delivery.type, "delivery")
            self.assertEqual(delivery.parent_id, self.partner_company)

    def test_duplicate_vat_still_detected_with_person_children(self):
        """Una persona V con hijos sigue siendo detectada como NIF duplicado:
        el filtro descarta a los hijos pero conserva al padre"""
        self._set_validations(by_company=True, general=False)
        self._create_child(self.partner, "Hijo 1")
        self._create_child(self.partner, "Hijo 2")
        with self.assertRaisesRegex(ValidationError, "same VAT number"):
            self.env["res.partner"].create(self._duplicate_vat_vals())
