## ADDED Requirements

### Requirement: Carga del módulo sin recalcular sus 13 campos pesados de una sola vez

Al cargar este módulo (`-u`/`-i`), el sistema NO DEBE (MUST NOT) encolar para recalcular de una sola
vez, sobre toda la tabla, ninguno de los 13 campos `store=True` pesados que este módulo declara
(`stock.move.qty_return`, `sale.order.is_consignation`, los 7 campos propios de `stock.picking` que
dependen de ellos, `account.move.guide_number` y los 3 de `stock.move.line`). En su lugar, DEBE
(MUST): crear por SQL, vacías, las columnas de esos 13 campos que aún no existan (antes de que
`_auto_init` pueda verlas faltantes y encolar el recálculo); hacer, una sola vez por base, un
catch-up de esos 13 campos mientras ninguna protección está activa todavía, para que el mecanismo
genérico de recálculo en bloques (`l10n_ve_base`) lo procese en bloques acotados sin ningún
`cr.commit()`; y, recién después, proteger esos 13 campos (`env.transaction.protected`) para el
resto de la carga de este módulo, liberando esa protección al terminar — en una migración, al
finalizar el upgrade; en una instalación nueva, donde los migration scripts de Odoo nunca corren,
vía `post_init_hook`.

#### Scenario: Primera carga sobre una base con muchos `stock.picking`

- **WHEN** este módulo se instala o actualiza por primera vez sobre una base con cientos de miles de
  `stock.picking`/`stock.move`
- **THEN** los 13 campos se recalculan una sola vez, en bloques, sin que el proceso muera por
  memoria

#### Scenario: Instalación nueva (sin migration scripts)

- **WHEN** el módulo instala desde cero (estado `to install`, no `to upgrade`)
- **THEN** la protección se libera igual, vía `post_init_hook`, aunque ningún migration script haya
  corrido

#### Scenario: Carga posterior en el mismo proceso

- **WHEN** otro módulo que también toca `stock.picking` dispara una segunda carga en el mismo
  proceso, con la bandera de catch-up ya puesta
- **THEN** no se repite el recálculo masivo; la protección se empuja igual para esa carga

### Requirement: Columnas creadas por SQL conservan el valor por defecto de su campo

Al precrear por SQL una columna de uno de los 13 campos pesados (`MISSING_COLUMNS`), el sistema NO
DEBE (MUST NOT) aplicarle ningún valor por defecto: se recalcula justo después, así que un `NULL`
transitorio no sobrevive. Al precrear por SQL una columna de un campo de OTRO modelo que alguno de
esos 13 cómputos lee directo (`DEPENDENCY_COLUMNS`: `stock.warehouse.is_consignation_warehouse`,
`sale.order.document`) — necesaria solo por el orden de carga entre modelos, no porque sea pesada —
el sistema DEBE (MUST) aplicarle el `DEFAULT` propio de su campo y rellenar con él cualquier fila
existente que quede en `NULL`, porque nada vuelve a recalcular esa columna después. Una columna que
ya existía (de cualquiera de las dos listas) NO DEBE (MUST NOT) tocarse.

(Hallazgo de la revisión de código del PR odoo-venezuela#1843, bloqueante 2: antes de esta regla,
`MISSING_COLUMNS` incluía también columnas de campos con default que ningún cómputo pesado lee
—journals de la compañía, `invoice_cron_type`/`invoice_cron_time`, `transport_data_source`,
`res.partner.default_document`, entre otras—, dejándolas en `NULL` para toda compañía o contacto
existente en una base migrada.)

#### Scenario: Columna de un campo pesado, genuinamente nueva

- **WHEN** se crea por SQL una columna de uno de los 13 campos pesados que no existía
- **THEN** queda vacía (`NULL`) hasta que el catch-up la recalcula en el mismo `_auto_init`

#### Scenario: Columna de dependencia, genuinamente nueva

- **WHEN** se crea por SQL `stock_warehouse.is_consignation_warehouse` o `sale_order.document` y no
  existía
- **THEN** la columna queda con el `DEFAULT` de su campo (`false` / `'invoice'`) y toda fila
  existente que no lo tuviera se rellena con ese valor

#### Scenario: Columna que ya existe

- **WHEN** cualquiera de las columnas de las dos listas ya existe en la base
- **THEN** no se toca: ni se recrea, ni se le cambia el default, ni se rellena ninguna fila
