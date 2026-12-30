## Why

Con las validaciones de duplicados apagadas, crear o editar un contacto con NIF o correo
repetido lanzaba un `ValidationError` con mensaje vacio. Ademas, la validacion del NIF solo se
ejecutaba cuando el formulario enviaba a la vez `prefix_vat` y `vat`, por lo que un envio con un
solo campo no se validaba.

## What Changes

- Con ambas validaciones apagadas, la verificacion de NIF y de correo duplicado no hace nada.
- El NIF se valida despues de crear o escribir, con los valores finales del contacto
  (`prefix_vat` y `vat` del registro), aunque el envio traiga solo uno de los dos campos.
- Solo se validan las entidades comerciales (`commercial_partner_id == partner`): el core copia
  `vat` a los contactos hijos pero no `prefix_vat`, y esos hijos se veian como duplicados de su
  padre o entre si. La busqueda de duplicados tambien descarta a los contactos hijos.
- En `write`, el NIF tambien se valida cuando el envio trae `parent_id` o `is_company`: un hijo
  que se separa de su padre o pasa a ser empresa queda como entidad comercial con el `vat`
  heredado y su propio prefijo, y puede quedar duplicado. Un hijo que solo cambia de padre sigue
  siendo contacto y no se valida.
- En `create`, si la consulta al CNE falla ya no se omite la validacion del correo duplicado.
- Tests para los tres modos: validaciones apagadas, por compania y general.
- Version de `l10n_ve_contact` a `17.0.0.0.8`.

## Impact

- Modulo: `l10n_ve_contact` (`res.partner`: `check_duplicate_vat`, `check_duplicate_email`,
  `create`, `write`).
- Sin cambios de esquema ni de vistas; no hay textos nuevos para traducir.

## Pendiente de decision (lider tecnico)

1. **Validacion "por compania" y `self.env.company`**: `check_duplicate_vat` filtra por
   `company_id = company_id or self.env.company.id`, pero ningun llamador le pasa `company_id`:
   usa la compania activa del usuario y no la del contacto. Ademas el `search` no incluye
   archivados ni contactos sin compania (`company_id = False`) y corre con las reglas de acceso
   del usuario, por lo que puede no ver duplicados de otras companias. Es un defecto previo a este
   change; no se corrige aqui.
2. **Cambio de comportamiento intencional**: con ambas validaciones apagadas (valor por defecto,
   `res_company.py`) ahora se permiten NIF y correo duplicados; antes se bloqueaban con un
   `ValidationError` de mensaje vacio. Confirmar que ese es el comportamiento deseado para los
   clientes que no activaron ninguna validacion.
3. **Alcance de la spec**: en una tarea (`ta_`) la regla pide la spec completa del modulo; este
   change documenta solo los requisitos que modifica. Se propone aceptar solo el requisito y
   abrir una tarea de deuda para la spec completa de `l10n_ve_contact`.
