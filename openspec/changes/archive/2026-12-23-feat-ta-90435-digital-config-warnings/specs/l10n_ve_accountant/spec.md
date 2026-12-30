## MODIFIED Requirements

### Requirement: Unicidad del nombre del asiento por partner, compañía y diario

El sistema DEBE (MUST) crear un índice único (`account_move_unique_name` / `account_move_unique_name_ve`) sobre (`name`, `partner_id`, `company_id`, `journal_id`) para asientos publicados con nombre distinto de `/`, renombrando previamente los duplicados históricos de documentos de compra con sufijos `(n)`. El error DEBE (MUST) decir el nombre que se repite y su diario, también al publicar varios asientos a la vez.

(Antes: el error no decía qué nombre se repetía.)

#### Scenario: Factura de proveedor duplicada

- **WHEN** se intenta publicar un documento con el mismo `name`, mismo partner, misma compañía y mismo diario que otro ya publicado
- **THEN** la base de datos rechaza la operación por el índice único

#### Scenario: Varias facturas con el mismo nombre

- **WHEN** se publican varias facturas en la misma operación y dos reciben el mismo nombre
- **THEN** no se publica ninguna y el error dice cuál es el nombre y el diario
