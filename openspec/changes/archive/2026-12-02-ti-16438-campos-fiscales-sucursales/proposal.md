# Fix: la retención ISLR de cliente no calculaba con una sucursal como empresa activa

## Why

Ticket de helpdesk #16438 (Daiko Premium): con una sucursal como empresa
activa, la línea de la retención ISLR de cliente se creaba con total de
factura, % base imponible, % tarifa y monto retenido en 0, sin ningún
error. Con la casa matriz activa la misma factura calculaba bien.

`account.retention.line._get_islr_type_person_id()` toma, para ISLR de
cliente, `company_id.partner_id.type_person_id` (la empresa activa).
`_compute_related_fields()` solo asigna los campos si alguna línea del
concepto coincide con ese tipo de persona. El contacto de la sucursal
nacía con `type_person_id`, `withholding_type_id` y `taxpayer_type`
vacíos o por defecto, ninguna línea coincidía y el cálculo terminaba sin
asignar nada ni avisar.

Las sucursales comparten la identidad fiscal de la casa matriz, así que
esos datos no deben configurarse por separado en cada sucursal.

## What Changes

- `l10n_ve_payment_extension/models/res_partner.py`
  - `_l10n_ve_branch_synced_fields()`: lista de campos fiscales que las
    sucursales heredan (`type_person_id`, `withholding_type_id`,
    `taxpayer_type`).
  - `_l10n_ve_root_fiscal_values()`: valores de esos campos que el contacto
    de la raíz tiene configurados (los vacíos se omiten).
  - `_l10n_ve_propagate_fiscal_fields_to_branches(values, branches=None)`:
    escribe en las sucursales los `values` recibidos (solo los campos de la
    lista), en lugar de copiar siempre los tres campos. Por defecto escribe
    en todas las sucursales de la raíz (`child_of`, incluidas las
    archivadas); con `branches` solo en esas.
  - `_fields_sync()`: pasa a la propagación lo que realmente se escribió en
    el contacto de la compañía raíz (único gancho del core que recibe solo
    los campos cambiados; el sync comercial del core va por el `parent_id`
    del contacto y los contactos de las sucursales no cuelgan del de la
    matriz).
  - `@api.constrains` `_l10n_ve_check_branch_fiscal_fields()`: bloquea que
    el contacto de una sucursal tenga un valor distinto al de su raíz, solo
    en los campos que la raíz tiene con valor.
- `l10n_ve_payment_extension/models/res_company.py`
  - `create()` (multi): al crear una sucursal, aplica a su contacto, y solo
    al suyo, los valores que tiene la raíz (el core solo copia campos de
    `res.company`).
- `l10n_ve_payment_extension/migrations/19.0.2.2.14/`: iguala los contactos
  de las sucursales existentes a los de su raíz, sobrescribiendo lo que
  tuvieran, pero solo los campos que tienen valor en la raíz: un campo
  vacío en la raíz no se toca en las sucursales. Se deja un `warning` por
  cada valor de sucursal que se sobrescribe y por cada valor que se
  conserva por tener la raíz el campo vacío.
- `l10n_ve_payment_extension/tests/test_branch_fiscal_propagation.py`
  (nuevo): propagación (incluye sucursal de sucursal), bloqueo, sucursal
  nueva, migración (sobrescritura y warning) y tipo de persona de la
  retención ISLR de cliente con la sucursal activa.

## Non-goals

- No se toca `_get_islr_type_person_id()`: con los datos propagados el
  cálculo ya encuentra el tipo de persona.
- No se distingue una sucursal de otro RIF: la propagación aplica a todas
  las sucursales de la raíz.
- No se usa `store=True` ni la lista de campos delegados del core
  (`_get_company_root_delegated_field_names`), que solo aplica a campos de
  `res.company`.
- No se cubre `condition_withholding_id` en el formulario de la compañía de
  una sucursal (ver Impact).
- Solo se sincroniza el `taxpayer_type` del contacto (`l10n_ve_tax_payer`).
  El de `res.company` (`l10n_ve_accountant`), que es el que lee
  `l10n_ve_invoice`, sigue siendo independiente.
- No se agrega comodidad de UI (campos en solo lectura): la constraint ya
  garantiza la regla.

## Despliegue

- La migración 19.0.2.2.14 sobrescribe en las sucursales los valores que la
  matriz tiene configurados. Lo que se sobrescribe queda en tres sitios: un
  `warning` del log, el historial de cambios del contacto y una nota en el
  chatter del contacto de la sucursal con el valor anterior y el nuevo, de
  modo que se puede restaurar a mano.
- Una sucursal comparte el RIF de su matriz, así que es el mismo
  contribuyente y tiene el mismo tipo de persona, de retención y de
  contribuyente. Que una sucursal figure como `ordinary` es el valor por
  defecto del campo, no una decisión de negocio.
- Antes de actualizar una base con sucursales conviene correr esta consulta de
  solo lectura, que lista qué hará la migración por sucursal y campo
  (`se completa`, `se sobrescribe` o `se conserva`). Solo importan las filas
  `se sobrescribe`: son las únicas donde la sucursal pierde un valor propio.

```sql
SELECT r.name AS matriz, b.name AS sucursal, f.campo, f.sucursal AS valor_sucursal, f.matriz AS valor_matriz,
       CASE WHEN f.matriz IS NULL THEN 'se conserva'
            WHEN f.sucursal IS NULL THEN 'se completa'
            ELSE 'se sobrescribe' END AS accion
FROM res_company b
JOIN res_company r ON r.id = split_part(b.parent_path, '/', 1)::int
JOIN res_partner pb ON pb.id = b.partner_id
JOIN res_partner pr ON pr.id = r.partner_id
CROSS JOIN LATERAL (VALUES
    ('type_person_id', pb.type_person_id::text, pr.type_person_id::text),
    ('withholding_type_id', pb.withholding_type_id::text, pr.withholding_type_id::text),
    ('taxpayer_type', pb.taxpayer_type::text, pr.taxpayer_type::text)
) AS f(campo, sucursal, matriz)
WHERE b.parent_id IS NOT NULL
  AND f.sucursal IS DISTINCT FROM f.matriz
ORDER BY r.name, b.name, f.campo;
```

## Impact

- Overrides nuevos: `res.partner._fields_sync` y `res.company.create`.
  Ambos justificados arriba (no hay otro punto de enganche en el core).
- Riesgo: `_fields_sync` es un método privado del core; el test
  `test_a_root_edit_propagates_to_descendants` fija el comportamiento ante
  cambios entre versiones.
- Un campo vacío en la raíz significa "la raíz no opina" en todo el módulo:
  la migración, la creación de sucursales y la constraint no lo usan, y la
  propagación de otros campos no lo toca. La migración sobrescribe los
  valores de las sucursales con los de su raíz solo si la raíz tiene valor;
  si la raíz tiene el campo vacío, la sucursal conserva el suyo (con un
  `warning`) hasta que se configure la matriz. Conviene revisar los
  warnings y configurar la matriz después de migrar.
- Vaciar un campo a propósito en la matriz sí se propaga: lo que se escribe
  en la matriz se copia tal cual a las sucursales.
- Caso abierto: `condition_withholding_id` sigue editable en el formulario
  de compañía de una sucursal; el cambio se rechaza con el mensaje del
  contacto.
- Specs afectadas: `l10n_ve_payment_extension` (tres requisitos nuevos: herencia
  de los datos fiscales de la raíz, migración 19.0.2.2.14 y retención ISLR de
  cliente de una sucursal).
- Versión de manifest: `l10n_ve_payment_extension` 19.0.2.2.14.
