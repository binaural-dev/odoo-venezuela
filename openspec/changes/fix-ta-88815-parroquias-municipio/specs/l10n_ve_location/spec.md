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

- **WHEN** se actualiza el módulo y un contacto con una parroquia reubicada todavía tiene el municipio anterior de esa parroquia y un estado de ese municipio
- **THEN** su municipio y su estado pasan a los de la parroquia, sin cambios manuales; si su municipio o su estado fueron cambiados a mano a otro valor, se respetan

### Requirement: Migración que alinea el municipio y el estado del contacto con su parroquia

La pre-migración 19.0.1.3.1 de `l10n_ve_location` DEBE (MUST) poner en `res.partner.municipality`
el municipio nuevo de la parroquia reubicada a los contactos cuyo municipio sea todavía el
anterior de esa parroquia. A los contactos que quedan con ese municipio nuevo y cuyo `state_id`
sea todavía un estado del municipio anterior, DEBE (MUST) ponerles el estado del municipio nuevo.
NO DEBE (MUST NOT) modificar a los contactos con otro municipio ni con otro estado (correcciones
manuales), NO DEBE (MUST NOT) cambiar la ciudad (solo cuenta en el log los contactos con ciudad
de otro estado) y DEBE (MUST) poder ejecutarse más de una vez sin cambiar el resultado.

#### Scenario: Contacto con el municipio anterior

- **WHEN** se actualiza una base con un contacto de municipio Alto Orinoco, estado Amazonas y parroquia San Pedro (`res_country_parish_673`)
- **THEN** el contacto queda con municipio Libertador, estado Distrito Capital y la misma parroquia

#### Scenario: Contacto con otro municipio u otro estado

- **WHEN** el municipio del contacto no es el anterior de su parroquia, o su estado no es uno del municipio anterior
- **THEN** la migración no modifica ese campo

#### Scenario: Ciudad de otro estado

- **WHEN** un contacto alineado tiene una ciudad de otro estado
- **THEN** la ciudad no cambia y la migración lo informa en el log para revisarlo
