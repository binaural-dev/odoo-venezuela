## MODIFIED Requirements

### Requirement: Catálogo de ciudades único por estado y país

El modelo `res.country.city` DEBE (MUST) exigir nombre, país y estado, e impedir registrar dos ciudades con el mismo nombre para el mismo estado y país por dos vías: el índice `models.Constraint` `_name_uniq` (`UNIQUE (name, country_id, state_id)`; en Odoo 19 `_sql_constraints` ya no se lee), que solo compara el texto exacto, y la restricción Python `_check_name_normalized_unique`, que compara el nombre sin mayúsculas, acentos, puntuación ni espacios repetidos (`utils.normalize_name`) y lanza `ValidationError` con el nombre de la ciudad existente. El índice solo existe tras instalar o actualizar el módulo sobre datos sin repetidos exactos; la restricción Python valida al crear y al renombrar, incluida la creación rápida.

#### Scenario: Ciudad duplicada

- **WHEN** se crea una ciudad con un nombre ya registrado para el mismo estado y país
- **THEN** la creación es rechazada

#### Scenario: Variante del mismo nombre

- **WHEN** se crea o renombra una ciudad con un nombre que solo difiere en mayúsculas, acentos, puntuación o espacios («ZZ BARQUISIMETO», «Caracas.») de otra del mismo estado y país
- **THEN** se lanza `ValidationError` indicando la ciudad existente

#### Scenario: Mismo nombre en otro estado

- **WHEN** se crea una ciudad cuyo nombre normalizado ya existe pero en otro estado
- **THEN** la creación es aceptada

## ADDED Requirements

### Requirement: Estados únicos por nombre y país

`res.country.state` DEBE (MUST) rechazar con `ValidationError` (`_check_name_normalized_unique_in_country`) crear o renombrar un estado cuyo nombre normalizado ya exista en el mismo país, aunque tenga otro código; el núcleo solo impide repetir el código. La validación NO DEBE (MUST NOT) correr durante la carga de datos (`install_mode`), para no romper localizaciones de otros países.

#### Scenario: Estado repetido con otro código

- **WHEN** se crea el estado «Lara» (o «LARA», «Lará») con el código «3001» en Venezuela, donde ya existe «Lara»
- **THEN** se lanza `ValidationError`

#### Scenario: Mismo nombre en otro país

- **WHEN** se crea un estado con el nombre de uno existente en otro país
- **THEN** la creación es aceptada

### Requirement: Migración que une estados y ciudades repetidos

La pre-migración 19.0.1.3.0 de `l10n_ve_location` DEBE (MUST) unir, antes de que Odoo cree el índice `res_country_city_name_uniq`, los estados con el mismo nombre normalizado y país y las ciudades con el mismo nombre normalizado, país y estado (contando los estados ya unidos). Conserva el registro con id externo y, si no hay, el más referenciado (menor id en empate); mueve todas las claves foráneas de una columna hacia él, resolviendo choques en tablas many2many; alinea `res.partner.city` con el nombre conservado; y borra solo los repetidos sin id externo propio que quedaron sin referencias, dejando un aviso en el log de los que no pudo mover.

#### Scenario: Ciudades repetidas con contactos

- **WHEN** se actualiza una base con «Barquisimeto» y «BARQUISIMETO» en el mismo estado, cada una con contactos
- **THEN** queda la más usada, todos los contactos apuntan a ella, su `city` muestra el nombre conservado y la otra se borra

#### Scenario: Estados repetidos con ciudades

- **WHEN** existen estados «Lara» repetidos (otro código) con ciudades «Cabudare» colgando de cada uno
- **THEN** se conserva el estado de la localización, las ciudades y los contactos pasan a él, las ciudades repetidas se unen y los estados sobrantes se borran

#### Scenario: Índice creado tras la migración

- **WHEN** la actualización continúa después de la migración
- **THEN** `res_country_city_name_uniq` se crea sin error

### Requirement: Creación rápida de estado y ciudad desde el contacto

El formulario de contacto DEBE (MUST) ocultar la creación rápida (`no_quick_create`) de estado y ciudad; «Crear y editar…» sigue disponible y pasa por las validaciones de unicidad.

#### Scenario: Escribir una ciudad que no existe

- **WHEN** un usuario escribe en el campo de ciudad un nombre inexistente
- **THEN** no se ofrece crearla al vuelo, solo «Crear y editar…»
