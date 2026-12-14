## MODIFIED Requirements

### Requirement: Cuenta destino de los pagos anticipados

Las cuentas de anticipo del partner (`default_advance_customer_account_id` y `default_advance_supplier_account_id`) DEBEN (MUST) ser `company_dependent`: cada empresa guarda su propia cuenta por partner. Cuando un pago tiene `is_advance_payment` activo, `_compute_destination_account_id` DEBE (MUST) asignar como cuenta destino la que `res.partner._get_advance_account` devuelve para la compañía del pago: la cuenta del partner para esa compañía o, si no tiene, la de sus empresas padre, siempre que pertenezca a esa compañía o a una de sus empresas padre; si no, la cuenta de anticipos de la compañía (`advance_customer_account_id` / `advance_supplier_account_id`). Los asientos de IGTF del pago, el asiento por diferencia del asistente de registro de pagos, `check_advance_config` y los cruces de anticipo (incluido el de `l10n_ve_igtf_note_debit`) DEBEN (MUST) usar la misma regla con la compañía del documento. `_check_igtf_apply_improved` DEBE (MUST) considerar solo la cuenta del partner (`_get_partner_advance_account`), sin la de la compañía. Al crear un partner, cada empresa que lo ve (todas si es compartido; las sucursales de su empresa si no) DEBE (MUST) recibir la cuenta indicada en la creación si pertenece a esa empresa o a una de sus empresas padre, y si no, la cuenta de anticipos de esa empresa; si la cuenta se indica vacía, el partner queda sin cuenta en todas. Los campos DEBEN (MUST) tener `check_company`: en una empresa solo se puede elegir una cuenta de esa empresa o de una de sus empresas padre. El formulario del partner NO DEBE (MUST NOT) exigirlos, porque pueden quedar vacíos en una empresa (una sucursal usa la cuenta de su empresa padre). La lectura de la cuenta de las empresas padre DEBE (MUST) funcionar para un usuario que solo tiene acceso a la sucursal.

#### Scenario: Anticipo de cliente

- **WHEN** se marca un pago de cliente como anticipo y el partner tiene una cuenta de anticipo de cliente de la compañía del pago
- **THEN** la cuenta destino del pago es esa cuenta de anticipo

#### Scenario: Contacto compartido con una cuenta distinta en cada empresa

- **WHEN** un contacto compartido tiene una cuenta de anticipo personalizada en cada empresa y cada empresa le hace un anticipo
- **THEN** cada pago toma la cuenta personalizada de su empresa, y cambiar la de una empresa no cambia la de la otra

#### Scenario: Contacto con la cuenta de otra empresa del grupo

- **WHEN** una empresa hace un anticipo (de cliente o de proveedor) a un contacto cuya cuenta para esa empresa no le pertenece, o que no tiene cuenta para ella
- **THEN** la cuenta destino es la cuenta de anticipos de la empresa del pago y el pago se guarda sin error de cruce entre empresas

#### Scenario: Sucursal

- **WHEN** una sucursal sin cuenta propia en el contacto hace un anticipo a un contacto que tiene cuenta para su empresa padre
- **THEN** la cuenta destino es la cuenta de la empresa padre

#### Scenario: Contacto sin cuenta de anticipo

- **WHEN** el contacto no tiene cuenta de anticipo para la empresa ni para sus empresas padre
- **THEN** el anticipo usa la cuenta de anticipos de la compañía y el IGTF no se aplica por `_check_igtf_apply_improved`

#### Scenario: Contacto compartido nuevo usado desde otra empresa

- **GIVEN** dos empresas con cuentas de anticipo, ambas contribuyentes especiales
- **WHEN** se crea un contacto compartido en la primera y se le factura o paga desde la segunda
- **THEN** en la segunda el contacto tiene la cuenta de anticipos de esa empresa y el IGTF se aplica

#### Scenario: Contacto nuevo creado sin cuenta de anticipo

- **WHEN** se crea un contacto compartido con las cuentas de anticipo vacías
- **THEN** no tiene cuenta en ninguna empresa y el IGTF no se aplica en ninguna

#### Scenario: Usuario que solo tiene la sucursal

- **WHEN** un usuario con acceso solo a la sucursal hace un anticipo a un contacto que no tiene cuenta en la sucursal y sí en la empresa padre
- **THEN** el anticipo toma la cuenta de la empresa padre sin error de acceso a empresas no permitidas

#### Scenario: Cuenta de otra empresa en el contacto

- **WHEN** en una empresa se elige para el contacto una cuenta de anticipo de otra empresa que no es su empresa padre
- **THEN** Odoo no permite guardarla

#### Scenario: Contacto sin cuenta en la empresa

- **WHEN** se abre en una empresa un contacto que no tiene cuenta de anticipo en ella
- **THEN** el formulario permite guardar otros cambios sin elegir una cuenta
