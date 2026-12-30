## ADDED Requirements

### Requirement: Parroquias en su municipio

La data maestra DEBE (MUST) ubicar cada parroquia en su municipio. El municipio Libertador
(`res_country_municipality_1`, Distrito Capital) DEBE (MUST) tener exactamente las 22 parroquias
de Caracas: Altagracia, Antímano, Caricuao, Catedral, Coche, El Junquito, El Paraíso, El Recreo,
El Valle, La Candelaria, La Pastora, La Vega, Macarao, San Agustín, San Bernardino, San José, San
Juan, San Pedro, Santa Rosalía, Santa Teresa, Sucre y 23 de Enero. Las parroquias Cristóbal
Mendoza, Cruz Carrillo, Chiquinquirá y Matriz (`res_country_parish_652` a `_655`) DEBEN (MUST)
pertenecer al municipio Trujillo, la parroquia Valmore Rodríguez (`res_country_parish_651`) DEBE
(MUST) pertenecer al municipio Sucre del estado Trujillo, y la parroquia `res_country_parish_20` DEBE
(MUST) llamarse «Leoncio Martínez». Una parroquia mal ubicada se corrige cambiando su municipio o
su nombre en el mismo registro, nunca borrándola ni recreándola, para que los contactos que ya la
usan no la pierdan.

#### Scenario: Libertador con sus parroquias

- **WHEN** se instala o actualiza el módulo
- **THEN** Libertador tiene 22 parroquias, con los nombres de Caracas, incluidas San Pedro, Santa Rosalía, Santa Teresa, Sucre y 23 de Enero

#### Scenario: Parroquias de Trujillo fuera de Caracas

- **WHEN** se consultan las parroquias de Libertador
- **THEN** no aparece ninguna de `res_country_parish_651` a `_655`: `_652` a `_655` pertenecen al municipio Trujillo y `_651` al municipio Sucre (Trujillo)

#### Scenario: Contacto con parroquia reubicada

- **WHEN** un contacto usa una parroquia que la corrección cambió de municipio
- **THEN** sigue apuntando a la misma parroquia

#### Scenario: Ubicación del contacto alineada al actualizar

- **WHEN** se actualiza el módulo y un contacto con una parroquia reubicada todavía tiene el municipio anterior de esa parroquia, y su ciudad es del estado nuevo o no tiene ciudad
- **THEN** su municipio y su estado pasan a los de la parroquia, sin cambios manuales

### Requirement: Migración que alinea la ubicación del contacto cuando la ciudad lo confirma

En el formulario el usuario elige primero el estado, y el municipio y la ciudad se filtran por
estado; lo que estaba mal era la lista de parroquias. Por eso la ciudad decide. Para cada
contacto con una parroquia reubicada y con el municipio anterior de esa parroquia, la
pre-migración 19.0.1.3.1 de `l10n_ve_location`:

- si la ciudad del contacto es del estado del municipio nuevo, o no tiene ciudad, DEBE (MUST)
  poner en `res.partner.municipality` el municipio nuevo y, si su `state_id` es todavía un estado
  del municipio anterior, el estado del municipio nuevo;
- si la ciudad es de cualquier otro estado, NO DEBE (MUST NOT) modificar el contacto y DEBE
  (MUST) contarlo en el log (`WARNING`) para revisar su parroquia a mano.

NO DEBE (MUST NOT) modificar a los contactos con otro municipio (correcciones manuales), NO DEBE
(MUST NOT) cambiar la ciudad ni la parroquia, y DEBE (MUST) poder ejecutarse más de una vez sin
cambiar el resultado.

#### Scenario: Contacto sin ciudad con el municipio anterior

- **WHEN** se actualiza una base con un contacto sin ciudad, de municipio Alto Orinoco, estado Amazonas y parroquia San Pedro (`res_country_parish_673`)
- **THEN** el contacto queda con municipio Libertador, estado Distrito Capital y la misma parroquia

#### Scenario: Contacto de Caracas con una parroquia de Trujillo

- **WHEN** un contacto de estado Distrito Capital, municipio Libertador y ciudad de Distrito Capital tiene la parroquia Matriz (`res_country_parish_652`)
- **THEN** la migración no lo modifica (sigue en Distrito Capital) y lo informa en el log para revisar su parroquia

#### Scenario: Contacto con otro municipio u otro estado

- **WHEN** el municipio del contacto no es el anterior de su parroquia, o su estado no es uno del municipio anterior
- **THEN** la migración no modifica ese campo
