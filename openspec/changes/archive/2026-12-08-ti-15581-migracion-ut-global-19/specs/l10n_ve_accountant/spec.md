## MODIFIED Requirements

### Requirement: La unidad tributaria es global

El modelo `tax.unit` NO DEBE (MUST NOT) tener compañía: no define `company_id`
y cada unidad tributaria es visible y utilizable desde cualquier compañía,
porque la UT es un valor nacional publicado por el SENIAT. La migración
19.0.1.1.4 (19.0.1.0.55 en `maintenance-19.0`) DEBE (MUST) quitar la compañía
de las unidades tributarias existentes (deja `company_id` en `NULL` y sin
`NOT NULL` antes de que el ORM elimine la columna). Su versión DEBE (MUST) ser
mayor que la de `l10n_ve_accountant` ya instalada en las bases de la línea
19.0, para que la actualización la ejecute.

#### Scenario: Otra compañía ve la unidad tributaria

- **GIVEN** una unidad tributaria creada con la compañía A activa
- **WHEN** se buscan unidades tributarias con la compañía B como única compañía permitida
- **THEN** la unidad tributaria aparece en el resultado

#### Scenario: Base con unidades tributarias de una compañía

- **GIVEN** una base con `l10n_ve_accountant` 19.0.1.1.3 o anterior y unidades tributarias que tienen `company_id`
- **WHEN** se actualiza `l10n_ve_accountant`
- **THEN** las unidades tributarias quedan sin compañía y conservan su valor, fecha y estado
