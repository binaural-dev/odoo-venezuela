# l10n_ve_contact

## Purpose

Adapta los contactos (`res.partner`) a la identificación fiscal venezolana: prefijo de RIF/cédula, autocompletado del nombre desde el registro electoral del CNE, controles de formato y duplicidad del CI/RIF y de duplicidad del email en toda vía de entrada, e inmutabilidad del nombre cuando el contacto tiene transacciones. Extiende `res.partner`, `res.company` y `res.config.settings`, y usa el helper compartido `tools/binaural_cne_query.py` del repositorio, importado como `from ...tools import binaural_cne_query` (es decir, resuelto como `odoo.addons.tools`, con la raíz del repositorio en el addons path). Depende de `base`, `contacts`, `account`, `l10n_ve_rate` y `l10n_ve_location` (los campos de municipio/parroquia/ciudad que este módulo marca con tracking se definen en `l10n_ve_location`).

## Requirements

### Requirement: Prefijo de identificación fiscal

Cada contacto DEBE (MUST) tener un campo `prefix_vat` de selección con los valores `V`, `E`, `J`, `G`, `P` y `C`, con `V` como valor por defecto y `tracking=True`, mostrado junto al `vat` en el formulario de contacto.

#### Scenario: Contacto nuevo

- **WHEN** se abre el formulario de un contacto nuevo
- **THEN** el prefijo aparece preseleccionado en `V` junto al campo de RIF/cédula

### Requirement: Autocompletado del nombre desde el CNE

El sistema DEBE (MUST) consultar el registro electoral del CNE (`http://www.cne.gov.ve/web/registro_electoral/ce.php`, helper `binaural_cne_query.get_default_name_by_vat`, timeout de 5 s, parseo con BeautifulSoup) y asignar el nombre obtenido en dos puntos: (a) en el onchange `_onchange_` de `vat`/`prefix_vat`, solo cuando hay `vat`, `name` está vacío y `prefix_vat` es `V` o `E`, validando antes con `_check_vat` que el `vat` solo contenga dígitos (si no, `MissingError` "The vat field only accepts numbers"); y (b) en `create`, cuando los valores traen `vat` sin `name` y `prefix_vat` es exactamente `V` (la condición `prefix_vat == "V" and ... and prefix_vat in ["V","E"]` deja fuera a `E`). Si el helper captura una excepción devuelve `("", False)` y el llamador no asigna nombre, dejando el error solo en el log.

#### Scenario: Cédula venezolana en el formulario

- **WHEN** un usuario escribe una cédula con prefijo `V` o `E` en un contacto sin nombre y el CNE responde con los datos del elector
- **THEN** el campo `name` se llena con el nombre devuelto por el CNE

#### Scenario: Cédula con caracteres no numéricos

- **WHEN** en el onchange el contacto no tiene nombre, el prefijo es `V` o `E` y el `vat` contiene caracteres que no son dígitos
- **THEN** se lanza `MissingError` indicando que el campo solo acepta números

#### Scenario: CNE inaccesible

- **WHEN** la consulta al CNE falla por timeout, error de conexión o HTML inesperado dentro del `try` del helper
- **THEN** el helper devuelve `("", False)`, el nombre no se asigna y el error solo queda en el log

#### Scenario: Respuesta del CNE sin filas de tabla

- **WHEN** el CNE responde 200 pero el HTML no contiene ninguna fila `<tr>` con los datos del elector, de modo que el helper llega al final de la función y devuelve `None`
- **THEN** el desempaquetado `name, flag = get_default_name_by_vat(...)` falla con `TypeError` y la creación o el onchange del contacto aborta

### Requirement: Unicidad de RIF/cédula

El sistema DEBE (MUST) rechazar con `ValidationError`, vía `check_duplicate_vat`, que dos contactos dueños de su CI/RIF tengan el mismo par `prefix_vat` + `vat`, por cualquier vía de entrada: formulario, Duplicar, RPC, importación o escritura parcial. Es dueño de su CI/RIF el contacto que es su propia entidad comercial (sin padre, o marcado como compañía) y que no es el partner de una `res.company`: los contactos y direcciones de una empresa llevan una copia del CI/RIF del padre (Odoo la sincroniza como campo comercial) con el prefijo por defecto, y las sucursales nativas de Odoo comparten el RIF de su matriz. Los contactos hijos no se validan ni cuentan como duplicado; el partner de una compañía no se valida, pero sí cuenta frente a otro contacto que se cree con su mismo prefijo y número.

- En `create` se valida una vez creado todo el lote, con el prefijo por defecto (`V`) cuando el payload no trae `prefix_vat`; así se detectan también las filas repetidas de una misma importación.
- En `write` se valida solo a los contactos cuyo `vat`, `prefix_vat` o país cambia de verdad, con sus valores finales (escribir solo uno de los campos también cuenta). Reescribir el CI/RIF que un contacto ya tiene no se valida, aunque otro contacto lo comparta por datos viejos.
- También se valida, sin revisar el formato, al contacto que se desarchiva y al que pasa a ser dueño de su CI/RIF (se le quita el padre o se marca como compañía).
- La búsqueda incluye los contactos archivados y excluye el propio registro. Con prefijo `P` (pasaporte) compara sin distinguir mayúsculas y sin tratar `_` ni `%` como comodines; con los demás prefijos compara exacto.
- Cuando la compañía activa tiene `validate_user_creation_by_company`, la búsqueda se limita a `company_id` = la compañía del contacto (o la activa si no tiene); en cualquier otro caso es global entre los contactos que el usuario puede ver. Ninguno de los dos flags desactiva el control: `validate_user_creation_general` solo cambia el texto del mensaje.
- Un proceso interno que corre con `sudo()` y la clave de contexto `skip_vat_unique_check` no se valida (la usa `binaural_clinics` para el CI compartido o derivado de un beneficiario). La clave sola, enviada por un usuario o por RPC, no alcanza.

#### Scenario: RIF duplicado

- **WHEN** se crea un contacto con un `prefix_vat` y un `vat` que ya tiene otro contacto dentro del alcance configurado
- **THEN** se lanza `ValidationError` y el contacto no se crea

#### Scenario: Payload sin prefijo

- **WHEN** se crea por RPC o importación un contacto sin `prefix_vat` y con el número de un contacto `V` existente
- **THEN** el prefijo toma `V` y se lanza `ValidationError`

#### Scenario: CI/RIF repetido dentro de una importación

- **WHEN** se importa un archivo con dos filas del mismo CI/RIF que no existía antes
- **THEN** la importación informa el error y no crea ningún contacto

#### Scenario: Escritura parcial

- **WHEN** un `write` cambia solo el `vat`, o solo el `prefix_vat`, y el par resultante ya lo tiene otro contacto
- **THEN** se lanza `ValidationError`

#### Scenario: Mismo número con otro prefijo

- **WHEN** existe `V-27436422` y se crea `J-27436422`
- **THEN** el contacto se crea

#### Scenario: Reescribir el mismo CI/RIF

- **WHEN** un `write` envía el mismo `vat` y `prefix_vat` que ya tiene un contacto que comparte su CI/RIF con otro por datos previos
- **THEN** no se valida la duplicidad y el `write` se guarda

#### Scenario: Dueño archivado

- **WHEN** el único contacto con ese CI/RIF está archivado y se crea otro con el mismo
- **THEN** se lanza `ValidationError`

#### Scenario: Desarchivar un duplicado

- **WHEN** se desarchiva un contacto cuyo CI/RIF ya tiene otro contacto activo
- **THEN** se lanza `ValidationError` y el contacto sigue archivado

#### Scenario: Pasaporte en otras mayúsculas

- **WHEN** existe el pasaporte `P-AB1234567` y se crea o escribe `P-ab1234567`, también dentro de un mismo lote
- **THEN** se lanza `ValidationError`; otro pasaporte (`P-KL5555555` frente a `P-IJ5555555`) se crea

#### Scenario: Contactos y direcciones de una empresa

- **WHEN** se agregan una dirección a una persona `V-30111222`, o dos contactos a una empresa `J-30111333`, y Odoo les copia el CI/RIF del padre
- **THEN** se crean, y cambiar después el RIF de la empresa se propaga a sus contactos sin error

#### Scenario: Persona con el número de los contactos de una empresa

- **WHEN** la empresa `J-30111555` tiene contactos (que llevan su número con el prefijo por defecto `V`) y se crea la persona `V-30111555`
- **THEN** la persona se crea

#### Scenario: Dirección desvinculada de su padre

- **WHEN** a la dirección de la persona `V-30111666` se le quita el padre y conserva el número copiado
- **THEN** se lanza `ValidationError`, porque pasa a ser dueña de un CI/RIF que ya tiene la persona

#### Scenario: Crear la empresa desde un contacto

- **WHEN** un contacto `J-311222333` con nombre de empresa usa «Crear empresa», aunque exista la persona `V-311222333`
- **THEN** la empresa se crea con `J-311222333` y el contacto queda como su hijo con la copia del RIF

#### Scenario: Sucursal con el RIF de la matriz

- **WHEN** se crea una sucursal (`res.company` con `parent_id`) con el mismo RIF que su compañía matriz
- **THEN** la sucursal se crea

#### Scenario: Validación por compañía

- **WHEN** `validate_user_creation_by_company` está activo y el RIF duplicado pertenece a un contacto de otra compañía o a un contacto sin compañía (`company_id` vacío)
- **THEN** la creación es permitida, porque el dominio exige coincidencia exacta de compañía

#### Scenario: Ambos flags desactivados

- **WHEN** la compañía tiene `validate_user_creation_by_company` y `validate_user_creation_general` en `False` y se crea un contacto con un RIF ya usado en cualquier compañía
- **THEN** la creación se rechaza igualmente: el control es global y no configurable

#### Scenario: Proceso interno de clínicas

- **WHEN** un proceso interno escribe con `sudo()` y `skip_vat_unique_check` un CI derivado (`27436422H1`) o compartido
- **THEN** el `write` se guarda sin validar formato ni duplicidad; el mismo `write` hecho por un usuario con la clave en el contexto lanza `ValidationError`

### Requirement: Formato del CI/RIF en toda vía de entrada

El sistema DEBE (MUST) rechazar con `ValidationError` el CI/RIF nuevo de un contacto dueño de su CI/RIF (ver *Unicidad de RIF/cédula*) cuyo país es Venezuela o está vacío, si no tiene solo dígitos, sin separadores ("The vat field only accepts numbers"); con prefijo `P` admite letras y dígitos ("The passport only accepts letters and numbers"). Se valida al crear y al cambiar `vat`, `prefix_vat` o el país, por cualquier vía (formulario, RPC, importación), antes de buscar duplicados. No se valida el CI/RIF de un contacto de otro país, el que no es nuevo (un contacto que se desarchiva con un CI/RIF viejo con separadores) ni el de los contactos que no son dueños de su CI/RIF. El dígito verificador del RIF no se valida (es de `base_vat`).

#### Scenario: Separadores o letras

- **WHEN** se crea un contacto venezolano con `vat` `12AB`, `12.345.678`, `12-345` o `12 345` y prefijo distinto de `P`
- **THEN** se lanza `ValidationError` y el contacto no se crea

#### Scenario: Pasaporte con letras

- **WHEN** se crea un contacto con prefijo `P` y `vat` `AB1234567`
- **THEN** se guarda; cambiarlo a `AB-1234567` lanza `ValidationError`

#### Scenario: Contacto de otro país

- **WHEN** se crea un proveedor de España con `vat` `ESA12345674`
- **THEN** se guarda con su formato

#### Scenario: Cambio de país

- **WHEN** un contacto de España con `vat` `12.345.678` pasa a Venezuela
- **THEN** se lanza `ValidationError`

#### Scenario: Desarchivar un contacto con formato viejo

- **WHEN** se desarchiva un contacto que tiene guardado `J-30111777-1` de antes de esta regla
- **THEN** se reactiva; el formato solo se exige cuando se cambia el CI/RIF

#### Known Limit: pasaporte con letras desde el formulario

- **WHEN** un usuario teclea `AB1234567` con prefijo `P` en el formulario de contacto
- **THEN** el widget `l10n_ve_vat` descarta las letras y guarda `1234567` (*CI/RIF solo con dígitos al escribir*), mientras que por importación o RPC el pasaporte se guarda con sus letras

### Requirement: Duplicidad de email en contactos

El sistema DEBE (MUST) rechazar con `ValidationError`, vía `check_duplicate_email`, que un `res.partner` de tipo `contact` tenga un email que ya tiene **cualquier** otro partner activo (el dominio no filtra por `type`). Se compara la dirección normalizada (`email_normalized`: en minúsculas y sin el nombre de «Nombre <a@b.com>»), así que no distingue mayúsculas ni trata `_` o `%` como comodines; un email que no se puede normalizar se compara exacto sin distinguir mayúsculas.

- En `create`, antes de crear, cuando los valores traen `email` y el `type` es `contact` (o no viene), haya respondido o no el CNE; y una vez creado el lote, cada contacto cuyo email se repite, sin distinguir mayúsculas, en otro contacto del mismo lote (las direcciones del lote no cuentan para esa repetición).
- En `write`, después del `super().write()`, a los registros de tipo `contact` cuyo email cambia, a los que pasan a tipo `contact` y a los que se desarchivan, con su email final.
- Los partners archivados no cuentan: Odoo crea partners por su cuenta para una dirección buscando solo entre los activos (correo entrante, usuarios nuevos, registro en el portal), y esos flujos fallarían. Lo que se bloquea es desarchivar un contacto cuyo email ya tiene otro activo.
- Igual que en el RIF, con `validate_user_creation_by_company` la búsqueda se limita a la compañía del contacto (o la activa si no tiene) y si no es global; los flags solo cambian el alcance y el mensaje, nunca desactivan el control.

#### Scenario: Email repetido

- **WHEN** se guarda un contacto de tipo `contact` con un email que ya tiene otro partner activo dentro del alcance configurado, aunque ese otro partner sea una dirección de entrega o una compañía
- **THEN** se lanza `ValidationError`

#### Scenario: Email en otras mayúsculas

- **WHEN** existe `test@example.com` y se crea un contacto con `TEST@Example.COM`
- **THEN** se lanza `ValidationError`

#### Scenario: Guion bajo en el email

- **WHEN** existe `a_b@example.com` y se crea un contacto con `axb@example.com`
- **THEN** el contacto se crea: `_` no actúa como comodín

#### Scenario: Email repetido dentro del mismo lote

- **WHEN** se crean en una sola llamada (por ejemplo una importación) dos contactos de tipo `contact` con `DUP@EXAMPLE.COM` y `dup@example.com`, que no existían antes
- **THEN** se lanza `ValidationError` y no se crea ninguno

#### Scenario: Email de un contacto archivado

- **WHEN** el único partner con `archived@example.com` está archivado y se crea otro contacto con ese email, o llega un correo de esa dirección y Odoo crea su remitente
- **THEN** el contacto se crea; desarchivar después el viejo lanza `ValidationError`

#### Scenario: Desarchivar un duplicado

- **WHEN** se desarchiva un contacto cuyo email ya tiene otro partner activo
- **THEN** se lanza `ValidationError`

#### Scenario: Reescribir el mismo email

- **WHEN** un `write` envía en `email` el mismo valor que ya tiene el contacto (un formulario, una importación o cualquier proceso que reenvía todos los campos), aunque otro partner ya comparta ese email por datos previos
- **THEN** no se valida la duplicidad y el `write` se guarda

#### Scenario: Dirección de entrega

- **WHEN** se escribe un registro con `type` distinto de `contact` (por ejemplo una dirección de factura) con un email repetido
- **THEN** la validación de email no se aplica a ese registro mientras no pase a `contact`

#### Scenario: Pasar a tipo contacto

- **WHEN** una dirección con el email de otro partner cambia su `type` a `contact` sin cambiar el email
- **THEN** se lanza `ValidationError`

#### Scenario: CNE inaccesible al crear

- **WHEN** se crea un contacto con `vat`, sin `name`, con prefijo `V`, la consulta al CNE no responde y el email ya existe
- **THEN** se lanza `ValidationError` por el email, antes de crear el contacto

### Requirement: Inmutabilidad del nombre con transacciones

Cuando la **compañía activa del usuario** tiene `validate_partner_name_immutable` (por defecto `True`, configurable vía campo related en `res.config.settings`), la constraint `_check_name_immutable` (`@api.constrains("name")`) DEBE (MUST) impedir guardar el `name` de un contacto que tenga registros asociados en `sale.order`, `purchase.order`, `account.move` (limitado a `move_type` en `out_invoice`/`in_invoice`) o `account.move.line`, saltando los modelos que no estén en el registro. Como el chequeo de `account.move.line` solo filtra por `partner_id`, cualquier apunte contable del partner —incluidos pagos y asientos que no son facturas— basta para bloquear el cambio.

#### Scenario: Contacto con facturas

- **WHEN** se intenta renombrar un contacto que es partner de al menos una factura o de cualquier apunte contable
- **THEN** se lanza `ValidationError` indicando que no se puede modificar el nombre de un contacto con transacciones asociadas

#### Scenario: Control desactivado

- **WHEN** la compañía activa del usuario tiene `validate_partner_name_immutable` en `False`
- **THEN** el nombre puede modificarse aunque existan transacciones, incluso si la compañía dueña del contacto sí tiene el control activo

#### Scenario: Usuario con el grupo de edición

- **WHEN** el usuario que guarda pertenece al grupo `l10n_ve_contact.group_edit_partner_name_immutable` (asignado por defecto a `base.user_root` y `base.user_admin`) y renombra un contacto con transacciones
- **THEN** el nombre se guarda sin lanzar `ValidationError`; los usuarios sin el grupo siguen bloqueados

### Requirement: País por defecto Venezuela

El campo `country_id` de `res.partner` DEBE (MUST) tener como valor por defecto Venezuela (`base.ve`) y `tracking=True`.

#### Scenario: Contacto nuevo

- **WHEN** se crea un contacto sin indicar país
- **THEN** el país queda establecido en Venezuela

### Requirement: Compañía por defecto en contactos

El campo `company_id` de `res.partner` DEBE (MUST) tener como valor por defecto la compañía activa del usuario (`_default_company_id`).

#### Scenario: Contacto creado en multicompañía

- **WHEN** un usuario con compañía activa X crea un contacto sin indicar compañía
- **THEN** el contacto queda asignado a la compañía X

### Requirement: Partner propio al crear una compañía

Al crear una `res.company`, el `create` sobrescrito DEBE (MUST) crear primero su partner, sin heredar `default_parent_id` ni `default_company_id` del contexto (la acción «Sucursales» trae el de la compañía matriz), con `name` tomado obligatoriamente de `vals["name"]`, `is_company = False`, `image_1920` = el `logo` recibido, y `email`, `phone`, `website` y `country_id` de la compañía; después le pone `company_id = False` y lo asigna como `partner_id` de la compañía nueva. El `vat` no se pasa al crear el partner: lo escribe el campo relacionado `res.company.vat` una vez creada la compañía, cuando el partner ya es el de la compañía y no se valida como contacto (las sucursales comparten el RIF de su matriz). Una creación de compañía sin la clave `name` en los valores falla con `KeyError`.

#### Scenario: Alta de compañía

- **WHEN** se crea una compañía nueva con nombre y RIF
- **THEN** su partner se crea con `is_company = False`, `company_id` en falso (visible desde todas las compañías), queda asignado a `partner_id` y recibe el RIF de la compañía

#### Scenario: Sucursal creada desde la compañía matriz

- **WHEN** se crea una sucursal desde la pestaña «Sucursales» de la compañía matriz
- **THEN** el partner de la sucursal no queda como hijo de ningún contacto

### Requirement: Bloqueo de eliminación de contactos

El módulo DEBE (MUST) sobrescribir la ACL `base.access_res_partner_group_partner_manager` dejando `perm_unlink = 0` (con lectura, escritura y creación en 1), de modo que ni siquiera los administradores de contactos (`base.group_partner_manager`) puedan eliminar registros de `res.partner`.

#### Scenario: Intento de borrado

- **WHEN** un usuario del grupo de administración de contactos intenta eliminar un contacto
- **THEN** la operación es rechazada por falta de permiso de eliminación

### Requirement: Seguimiento de cambios en los datos del contacto

Los campos clave del contacto DEBEN (MUST) registrar sus cambios en el chatter (`tracking=True`): `name`, `mobile`, `street`, `street2`, `zip`, `country_id`, `state_id`, `city_id`, `municipality`, `parish_id`, `prefix_vat`, y las propiedades comerciales `property_supplier_payment_term_id`, `property_payment_term_id`, `property_product_pricelist` y `property_account_position_id`.

#### Scenario: Cambio de dirección

- **WHEN** un usuario modifica la calle o el estado de un contacto
- **THEN** el cambio queda registrado como valor anterior/nuevo en el chatter del contacto

### Requirement: Datos obligatorios en el formulario de contacto

La vista `res_partner_l10n_ve_form_contacts` DEBE (MUST) eliminar el `vat` de su posición original y volver a colocarlo junto a `prefix_vat` (sin etiqueta, con placeholder "CI/RIF: 12345678") marcándolo `required="1"`, y agregar `required="1"` a `street`, `country_id` y `state_id`.

#### Scenario: Guardado sin RIF

- **WHEN** un usuario intenta guardar un contacto sin `vat` desde el formulario de contactos
- **THEN** el formulario impide guardar hasta llenar el campo

### Requirement: CI/RIF solo con dígitos al escribir

El `vat` de los formularios de contacto DEBE (MUST) usar el widget `l10n_ve_vat`, que descarta al escribir o pegar todo carácter que no sea un dígito ASCII, con cualquier `prefix_vat`, y pide el teclado numérico. Si `partner_autocomplete` le pone `field_partner_autocomplete`, `res.partner._get_view` DEBE (MUST) devolverle `l10n_ve_vat`. El widget DEBE (MUST) estar en `web.assets_backend` y `point_of_sale._assets_pos`.

#### Scenario: Letras tecleadas por error

- **WHEN** un usuario teclea "12a3B4" en el CI/RIF del formulario de contacto
- **THEN** el campo muestra "1234", las letras nunca aparecen y se guarda "1234"

#### Scenario: CI/RIF pegado con prefijo y separadores

- **WHEN** un usuario pega "V-12.345.678" en el CI/RIF
- **THEN** el campo queda en "12345678"

#### Scenario: Pasaporte

- **WHEN** el prefijo es `P` y el usuario teclea "AB98765"
- **THEN** el campo queda en "98765": la letra va en el prefijo

#### Scenario: Una letra sola

- **WHEN** el contacto tiene "1234" guardado y el usuario teclea una letra al final
- **THEN** el campo sigue en "1234" y el formulario no queda con cambios sin guardar

#### Scenario: partner_autocomplete instalado

- **WHEN** `partner_autocomplete` está instalado y fuerza `field_partner_autocomplete` en el `vat` de los formularios de contacto
- **THEN** el `vat` usa `l10n_ve_vat` y el `name` conserva el autocompletado

#### Scenario: Contacto desde el PdV

- **WHEN** el cajero crea o edita un cliente desde el PdV (formulario `l10n_ve_pos.view_partner_form_pos` en un diálogo) y teclea o pega letras en el CI/RIF
- **THEN** el campo descarta las letras igual que en el backend
