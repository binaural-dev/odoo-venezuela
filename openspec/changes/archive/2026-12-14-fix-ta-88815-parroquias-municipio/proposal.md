## Why

Tarea https://www.binauraldev.com/odoo/project.task/88815. El Punto de Venta precarga la
parroquia del cliente desde la compañía de la sucursal, y varias parroquias de Caracas estaban
asignadas a otro municipio en la data maestra de `l10n_ve_location` (el error viene desde 16.0):
Libertador (Distrito Capital) tenía 5 parroquias que son de Trujillo y le faltaban 5 que son
suyas.

## What Changes

- Las parroquias `res_country_parish_652` a `_655` (Cristóbal Mendoza, Cruz Carrillo,
  Chiquinquirá y Matriz) pasan de Libertador al municipio Trujillo
  (`res_country_municipality_289`).
- `res_country_parish_651` (Valmore Rodríguez) pasa de Libertador al municipio Sucre del estado
  Trujillo (`res_country_municipality_288`, capital Sabana de Mendoza). Fuente: es.wikipedia.org,
  "Anexo:Parroquias del estado Trujillo".
- `res_country_parish_673` (San Pedro), `_674` (Santa Rosalía) y `_675` (Santa Teresa) pasan de
  Alto Orinoco a Libertador; `_676` (Sucre) pasa de Vargas a Libertador.
- `res_country_parish_677` (antes «Veintitres de Enero», en Alto Orinoco) pasa a Libertador y se
  llama «23 de Enero».
- `res_country_parish_20` se llama «Leoncio Martínez» (antes «Leóncio Mariches»).
- Las parroquias se reubican en el mismo registro (mismo id externo): ninguna se borra ni se
  recrea, así que los contactos conservan su `parish_id`.
- La pre-migración 19.0.1.3.1 alinea la ubicación del contacto con su parroquia reubicada
  solo cuando la ciudad lo confirma: si la ciudad es del estado nuevo o no hay ciudad, pasan el
  `municipality` (si todavía es el anterior) y el `state_id` (si todavía es del municipio
  anterior); si la ciudad es de otro estado, el contacto no se toca y se informa en el log,
  porque lo que está mal es su parroquia.
- Versión del módulo: 19.0.1.3.1.

## Fuera de alcance

El resto del estado Trujillo tiene parroquias corridas un municipio en la data (por ejemplo
`_647` a `_650` siguen en Trujillo, cuando `_648` a `_650` son de Sucre y `_647` duplica a
`_1181`, que es de San Rafael de Carvajal). Se corrige en un ticket aparte.

## Impact

- Módulo: `l10n_ve_location` (data de parroquias, migración 19.0.1.3.1).
- Datos: los contactos que usan las parroquias reubicadas siguen apuntándolas; solo cambia su
  municipio y su estado si eran los anteriores y la ciudad lo confirma; las correcciones
  manuales se respetan.
