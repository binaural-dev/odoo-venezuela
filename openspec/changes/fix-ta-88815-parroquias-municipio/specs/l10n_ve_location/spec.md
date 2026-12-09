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

### Requirement: Migración que alinea el municipio del contacto con su parroquia

La pre-migración 19.0.1.3.1 de `l10n_ve_location` DEBE (MUST) poner en `res.partner.municipality`
el municipio nuevo de la parroquia reubicada a los contactos cuyo municipio sea todavía el
anterior de esa parroquia. NO DEBE (MUST NOT) modificar a los contactos con otro municipio ni su
`state_id`, y DEBE (MUST) poder ejecutarse más de una vez sin cambiar el resultado.

#### Scenario: Contacto con el municipio anterior

- **WHEN** se actualiza una base con un contacto de municipio Alto Orinoco y parroquia San Pedro (`res_country_parish_673`)
- **THEN** el contacto queda con municipio Libertador y la misma parroquia

#### Scenario: Contacto con otro municipio

- **WHEN** el municipio del contacto no es el anterior de su parroquia
- **THEN** la migración no lo modifica
