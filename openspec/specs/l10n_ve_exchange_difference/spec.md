# l10n_ve_exchange_difference

## Purpose

Documenta el diferencial cambiario de facturas y notas de CLIENTE en moneda
extranjera como Notas de Débito/Crédito fiscales reales, en vez del asiento
genérico interno que Odoo crea por defecto al conciliar. Intercepta el cálculo
nativo de Odoo (`_prepare_exchange_difference_move_vals`/
`_create_exchange_difference_moves`, núcleo `account.move.line`) para líneas
de factura/nota de cliente elegibles, y redirige el monto exacto que Odoo ya
determinó a una Nota de Débito (ganancia, diario dedicado con secuencia
propia) o Nota de Crédito (pérdida, mismo diario de venta que la factura de
origen) en vez del asiento genérico. La nota se crea y cierra de forma
síncrona, en el mismo punto de la transacción de conciliación donde Odoo crea
su propio asiento genérico, vinculada a la factura de origen y conciliada de
inmediato contra el residual. Si la conciliación factura-pago que originó la
nota se rompe, la nota (ya posteada, con secuencia fiscal real) se revierte
automáticamente -- nunca se cancela ni se borra, y desconciliarla directamente
está bloqueado. Solo aplica a facturas/notas de CLIENTE; cualquier otro caso
(facturas de proveedor, asientos misceláneos) sigue el comportamiento nativo
de Odoo sin modificar. Extiende `account.move`, `account.move.line` y
`account.partial.reconcile`. Depende de `account`, `l10n_ve_accountant`,
`od_journal_sequence`, `l10n_ve_invoice`, `l10n_ve_igtf` y
`account_invoice_pricelist`.

## Requirements

### Requirement: Una Nota de Débito se emite cuando hay ganancia cambiaria

El sistema SHALL emitir una Nota de Débito (out_invoice) vinculada a la factura
de origen, posteada en un diario dedicado con secuencia propia, y conciliada
contra el residual de diferencial, cuando la conciliación de una factura de
cliente en moneda extranjera contra un pago con tasa distinta deja un residual
positivo (lado de crédito) que representa una ganancia cambiaria.

La ND SHALL estar fechada como el diferencial (ver «Fecha de la nota de
diferencial»), no el día de la conciliación, y
SHALL incluir una línea de producto configurada en la compañía. Su numeración
(y la de cualquier ND/NC de este módulo, incluidas las reversiones) SHALL
recalcular también `payment_reference` en el mismo paso -- asignar `name`
directo, fuera del compute nativo que normalmente encadena ese recálculo por
dependencia, lo dejaría vacío para siempre en cualquier ND/NC de este módulo.

#### Scenario: Factura en USD pagada parcialmente con tasa peor

- **GIVEN** una factura de cliente por 100 USD, contabilizada el 2026-01-01 a tasa 40.0 (VEF/USD)
- **AND** se paga 100 USD el 2026-08-01 a tasa 36.0 (VEF/USD)
- **AND** el toggle `l10n_ve_exchange_use_nd_nc` está activado en la compañía
- **WHEN** se concilia la factura contra el pago
- **THEN** se genera una Nota de Débito con:
  - `move_type = 'out_invoice'`
  - `debit_origin_id = <id de la factura>`
  - `date = 2026-08-01` (la fecha más reciente del cruce, no hoy)
  - `journal_id = <diario dedicado con is_debit=True>`
  - `name = <secuencia dedicada NDDIFT/2026/0001>`
- **AND** la línea de la ND incluye `product_id = <producto configurado>`
- **AND** la línea está conciliada contra el residual de la factura

### Requirement: Una Nota de Crédito se emite cuando hay pérdida cambiaria

El sistema SHALL emitir una Nota de Crédito (out_refund) vinculada a la factura
de origen, posteada en el MISMO diario de venta que la factura de origen (no un
diario dedicado -- Odoo numera NC con `refund_sequence_id`), y conciliada contra
el residual, cuando la conciliación deja un residual negativo (lado de débito)
que representa una pérdida cambiaria.

La NC SHALL usar la cuenta de PÉRDIDA cambiaria de la compañía (no la de ingreso
del producto), porque `is_sale_document()` de Odoo trata `out_refund` igual que
`out_invoice` al resolver la cuenta de la línea.

El diario de la factura de origen SHALL tener su propia `refund_sequence_id`
configurada antes de conciliar -- el sistema NUNCA autoprovisiona esa
secuencia en silencio sobre el diario de venta del cliente (compartido con
cualquier factura/NC de negocio normal): lanza `UserError` explícito pidiendo
configuración.

#### Scenario: Factura en USD pagada parcialmente con tasa mejor

- **GIVEN** una factura de cliente por 100 USD, contabilizada el 2026-01-01 a tasa 40.0
- **AND** se paga 100 USD el 2026-08-01 a tasa 44.0 (tasa mejor, menos pesos necesarios)
- **AND** el toggle activado
- **AND** el diario de venta de la factura ya tiene `refund_sequence_id` configurada
- **WHEN** se concilia
- **THEN** se genera una Nota de Crédito con:
  - `move_type = 'out_refund'`
  - `reversed_entry_id = <id de la factura>`
  - `date = 2026-08-01`
  - `journal_id = <diario de venta original, no dedicado>`
  - `name = <refund_sequence_id del diario, ej: NC/2026/0001>`
- **AND** la línea tiene `account_id = company.expense_currency_exchange_account_id`
  (no derivado del producto)

#### Scenario: Diario de venta sin secuencia de NC configurada

- **GIVEN** una factura de cliente en USD cuyo diario de venta NO tiene `refund_sequence_id`
- **WHEN** la conciliación contra el pago deja un residual de pérdida cambiaria
- **THEN** se lanza `UserError` explícito pidiendo configurar la secuencia de NC del diario
- **AND** no se autoprovisiona nada en silencio sobre ese diario

### Requirement: ND/NC no se duplican en conciliaciones simultáneas

El sistema SHALL crear como máximo UNA Nota de Débito/Crédito por pareja (factura, pago).
Si dos reconciliaciones casi simultáneas del mismo (factura, pago) se ejecutan,
solo la primera crea la nota; la segunda detecta que ya existe y la reutiliza.

El guard anti-duplicado SHALL excluir notas ya revertidas (campo `reversal_move_ids`
no vacío), porque revertir una nota no la cancela, solo la marca como "tiene reversión".
Sin esta exclusión, re-conciliar tras romper y reasignar el mismo pago encontraría
la ND vieja revertida y saldría sin crear una nueva ni conciliar nada.

#### Scenario: Dos conciliaciones casi simultáneas del mismo par invoice-payment

- **GIVEN** una factura y un pago en la misma transacción de base de datos
- **AND** dos threads/procesos intentan conciliar el mismo (factura, pago)
- **WHEN** la segunda conciliación busca una ND existente
- **THEN** encuentra la creada por la primera
- **AND** no crea una segunda

#### Scenario: Re-conciliación después de romper y reasignar

- **GIVEN** una factura con una ND ya emitida y revertida
- **AND** se rompe la conciliación original
- **AND** se reasigna el MISMO pago a la factura
- **WHEN** se concilia de nuevo
- **THEN** se crea una NUEVA ND (no reutiliza la revertida)
- **AND** la ND revertida sigue existiendo (nunca se cancela)

### Requirement: La reversión de la conciliación revierte (no cancela) la ND/NC

El sistema SHALL REVERTIR (generar un asiento de reversal) la ND/NC si la
conciliación que la originó se rompe, sin importar por qué VÍA se rompe -- el
botón ✕ del widget de pagos, o cualquier otro camino que termine borrando el
`account.partial.reconcile` correspondiente (ej. `remove_move_reconcile()`,
usado directo por `l10n_ve_igtf` al cancelar un anticipo). La reversión SHALL
generar un asiento de tipo opuesto (ND genera NC reversa, y viceversa) con
`l10n_ve_exchange_original_id` apuntando al original.

La reversión nunca SHALL CANCELAR ni BORRAR la nota, porque es un documento
fiscal ya posteado con correlativo real y no puede desaparecer del registro.
La reversión SHALL numerarse con la secuencia dedicada correspondiente
(nunca con el numerador normal del diario) -- si esa secuencia no está
configurada, SHALL abortar con `UserError` en vez de consumir un correlativo
ajeno en silencio.

El usuario NO SHALL poder romper la conciliación de la nota directamente (hacer
click ✕ sobre la nota misma), solo puede romper la conciliación original
(factura <-> pago), que automáticamente revierte la nota.

#### Scenario: Romper la conciliación factura-pago revierte la ND

- **GIVEN** una factura con una ND posteada y conciliada
- **WHEN** el usuario hace click ✕ en el widget de pagos de la factura
- **THEN** el partial entre factura y pago se destruye
- **AND** la ND se revierte automáticamente (nueva NC con `l10n_ve_exchange_original_id`)
- **AND** la ND original sigue existiendo con `state = 'posted'`

#### Scenario: Romper la conciliación por una vía distinta al widget también revierte la nota

- **GIVEN** una factura con una ND posteada y conciliada contra un anticipo
- **WHEN** se cancela el anticipo por `l10n_ve_igtf` (`remove_move_reconcile()`, sin pasar por el widget)
- **THEN** la ND se revierte igual, automáticamente
- **AND** no queda huérfana (posteada, con folio consumido, pero sin revertir)

#### Scenario: Intentar romper la conciliación de la nota directamente falla

- **GIVEN** una ND posteada
- **WHEN** el usuario intenta hacer click ✕ en el partial entre la ND y la factura
- **THEN** se lanza `UserError` bloqueando la acción
- **AND** se comunica que solo se puede romper vía la conciliación original

La detección de qué nota revertir (`account.partial.reconcile.unlink()`) SHALL correr para CUALQUIER partial que se elimine en el sistema, sin cortocircuitos basados en el estado ACTUAL del toggle `l10n_ve_exchange_use_nd_nc` de ninguna compañía involucrada: una nota emitida mientras el toggle estaba activo SHALL seguir revirtiéndose correctamente aunque el toggle se desactive DESPUÉS -- de lo contrario quedaría huérfana (posteada, con folio fiscal consumido, nunca revertida). Por la misma razón, esa detección NUNCA SHALL leer un campo escalar (ej. el toggle) directamente sobre la unión de las compañías de las dos líneas del partial -- un partial entre una sucursal y su matriz (soportado por el núcleo) involucra DOS compañías distintas, y esa lectura fallaría con `ValueError: Expected singleton` antes de llegar a revisar nada.

#### Scenario: El toggle se desactiva después de emitida la nota

- **GIVEN** una factura con una ND posteada, emitida mientras el toggle estaba activo
- **WHEN** se desactiva `l10n_ve_exchange_use_nd_nc` en la compañía
- **AND** luego se rompe la conciliación factura-pago que originó la ND
- **THEN** la ND se revierte igual, automáticamente
- **AND** no queda huérfana solo porque el toggle ya no está activo

#### Scenario: Se rompe un partial entre sucursal y matriz

- **GIVEN** un partial de conciliación cuya línea de débito es de una compañía y cuya línea de crédito es de la compañía MATRIZ de esa sucursal
- **WHEN** se elimina ese partial
- **THEN** la detección de nota a revertir no lanza `ValueError`
- **AND** se completa normalmente (revirtiendo la nota si existe, sin hacer nada si no)

### Requirement: Facturas conciliadas contra Notas de Crédito sueltas del mismo cliente también generan ND/NC

El sistema SHALL generar la ND/NC de diferencial también cuando una factura se
salda contra una Nota de Crédito de cliente SUELTA (sin `debit_origin_id` ni
`reversed_entry_id`, no derivada de un pago bancario -- ej. vía el widget
"outstanding credits" de la factura), no solo contra un pago real. Ambos
documentos (`out_invoice`/`out_refund`) califican por igual como "línea de
factura de cliente" en `reconcile()`, así que ninguno de los dos puede
asumirse como "el pago" por descarte -- la nota queda vinculada a cualquiera
de los dos que Odoo determine que retuvo el residual, y a la contraparte real
capturada vía `_prepare_reconciliation_single_partial` (no una adivinanza),
nunca a sí misma.

#### Scenario: Factura saldada contra una NC suelta del mismo cliente

- **GIVEN** una factura de cliente y una Nota de Crédito de cliente separada, sin relación entre sí, ambas en USD y fechadas con tasas distintas
- **WHEN** se concilian entre sí vía el widget de créditos pendientes de la factura
- **THEN** se genera una ND/NC de diferencial vinculada a UNO de los dos documentos como factura y al OTRO como su contraparte de pago
- **AND** la nota nunca queda vinculada a sí misma como su propio pago
- **AND** la nota queda cerrada por su propia conciliación

### Requirement: Pagos agrupados o multi-pago atribuyen la ND/NC a la factura y al pago CORRECTOS

El sistema SHALL determinar la factura exacta a la que pertenece cada residual
cuando un ÚNICO pago se aplica a VARIAS facturas de cliente en una sola
reconciliación (pago agrupado), y el pago exacto contra el que se concilió
cuando una ÚNICA factura se reconcilia contra VARIAS líneas de pago en una
sola llamada. No SHALL NUNCA ADIVINAR por orden de aparición en la lista en
NINGUNO de los dos sentidos, porque dos facturas (o dos pagos) con montos
distintos pueden dar resultados incorrectos.

Se logra capturando la pareja EXACTA (factura, pago) en el momento en que Odoo
calcula el residual, stasheando el par antes de permitir que Odoo prosiga, y
usando esa pareja real -- nunca el primer candidato de la lista -- para
determinar tanto la factura como el pago de cada nota.

#### Scenario: Pago agrupado a dos facturas con montos distintos

- **GIVEN** dos facturas de cliente de 100 USD y 500 USD
- **AND** un pago único de 600 USD que cubre ambas
- **WHEN** se concilian las dos facturas contra el pago
- **THEN** se generan DOS notas de diferencial, una por factura
- **AND** la nota de 100 USD está vinculada a la factura de 100 USD
- **AND** la nota de 500 USD está vinculada a la factura de 500 USD
- **AND** no hay swap o atribución cruzada

#### Scenario: Una factura conciliada contra más de una línea de pago en la misma llamada

- **GIVEN** una factura de cliente en USD
- **AND** se concilia en un solo `.reconcile()` contra dos líneas de pago distintas
- **WHEN** el residual de diferencial cae del lado de la factura en cada partial
- **THEN** cada nota queda atribuida al pago REAL de su propio partial
- **AND** ninguna nota queda atribuida al primer pago por defecto

### Requirement: La configuración falta-parámetro falla RUIDOSO antes de crear nota

El sistema SHALL validar que existan los parámetros obligatorios ANTES de
intentar crear la ND/NC, y SHALL NUNCA caer en silencio al numerador normal
del diario ni autoprovisionar configuración fiscal sobre un diario compartido
con documentos de negocio normales. Si falta el producto, la pricelist, la
secuencia dedicada de ND, o la secuencia de NC del diario de venta, SHALL
lanzar `UserError` EXPLÍCITO y NUNCA creará ni numerará una nota incompleta.

La validación ocurre en DOS puntos:
1. Al guardar la compañía (constraint `_check_l10n_ve_exchange_use_nd_nc_requires_config`)
2. Al momento de reconciliación (defensa en profundidad en `_create_exchange_difference_note`,
   `_compute_name_by_sequence` y `_reverse_moves`)

#### Scenario: Toggle activado sin producto configurado

- **GIVEN** una compañía con `l10n_ve_exchange_use_nd_nc = True`
- **AND** sin `l10n_ve_exchange_note_product_id` seteado
- **WHEN** el usuario intenta guardar la compañía
- **THEN** falla con `ValidationError` explícito
- **AND** no permite guardarse

#### Scenario: Configuración incompleta descubierta en tiempo de reconciliación

- **GIVEN** la compañía se guardó con configuración completa
- **AND** alguien después removió el producto configurado
- **WHEN** ocurre una conciliación que triggers la ND/NC
- **THEN** falla con `UserError` ANTES de crear el asiento
- **AND** se detalla qué falta

### Requirement: La ND/NC aplica a facturas de CLIENTE y de PROVEEDOR elegibles

El sistema SHALL crear ND/NC SOLO para documentos originales:
- `out_invoice`, `out_refund`, `in_invoice` e `in_refund`
- SIN `debit_origin_id` (no es ND/débito de otro documento)
- SIN `reversed_entry_id` (no es NC reversal de otro documento)
- SIN `l10n_ve_igtf_note_debit_origin` (no es ND generada por `l10n_ve_igtf`)
- que no sean una nota de este módulo ni su reversión

y SOLO cuando el diferencial se registra con nota: lo elige el usuario al pagar
(`l10n_ve_exchange_mode` = `note`) o, sin elección, el ajuste de la compañía
para clientes (`l10n_ve_exchange_use_nd_nc`) o para proveedores
(`l10n_ve_exchange_use_nd_nc_vendor`).

En proveedores la ND (`in_invoice` con `debit_origin_id`) se emite con pérdida y
la NC (`in_refund`, `reversed_entry_id` puesto después de cerrarla) con
ganancia, publicadas al momento, en Bs y con 0 en la moneda alterna. El número de factura
del proveedor (`name`) se completa después en la nota publicada, y el número de
control con el asistente del requisito «Número de control de la nota de
diferencial de proveedor». Al romper la conciliación se revierten como las de cliente.

Diario de cada nota: toda ND de diferencial SHALL ir al diario de la compañía
con «Débito» (`is_debit`) del tipo del lado, ventas en clientes y compras en
proveedores (`res.company._l10n_ve_exchange_debit_journal(side)`, la misma
regla del asistente de nota de débito de la localización), nunca al diario de la
factura. Un diario «Débito» del otro tipo no sirve. Toda NC SHALL ir al
diario de la factura, numerada con su secuencia de notas de crédito. La
reversión de una NC (que es una ND) SHALL ir al diario «Débito» de su tipo, y
la de una ND (que es una NC) a su mismo diario.

Lo que SHALL tener el diario de ND: en clientes, su secuencia propia de ND
(`l10n_ve_exchange_debit_note_sequence_id`, exigida al emitir) y su secuencia de
NC (`refund_sequence_id`, exigida al guardar los ajustes y al revertir). En
proveedores SHALL tener también su secuencia propia de ND de diferencial, que
numera la nota igual que en clientes (después se le carga el número de factura
del proveedor), y SHALL numerar aparte sus NC (`refund_sequence`); las dos se
exigen al ofrecer la nota, al emitir, al guardar los ajustes y al revertir. Si falta el diario o algo de lo
anterior: la revisión no ofrece la nota; guardar los ajustes con la nota activa
para ese lado lanza `ValidationError` que dice qué falta; y la creación de la
nota lanza `UserError` sin guardar nada.

El asiento misceláneo y cualquier otro documento siguen el comportamiento nativo
de Odoo. El asiento genérico nativo se etiqueta con
`l10n_ve_exchange_diff_entry = True` para trazabilidad cuando alguno de los dos
ajustes está activo, sin alterar su validación nativa (ej. la fecha de la
secuencia).

#### Scenario: Factura de proveedor con pérdida y nota

- **GIVEN** una factura de compra en USD a una tasa menor que la del pago
- **WHEN** se paga eligiendo «Nota de débito/crédito»
- **THEN** se publica una ND de proveedor por la diferencia en Bs, con 0 en USD, a la cuenta de pérdida
- **AND** la CxP queda en 0 en Bs y en USD, sin asiento automático

#### Scenario: Factura de proveedor con ganancia y asiento

- **GIVEN** una factura de compra en USD a una tasa mayor que la del pago
- **WHEN** se paga eligiendo «Asiento contable»
- **THEN** se genera solo el asiento genérico nativo y ninguna nota

### Requirement: Los pagos de retención quedan excluidos del flujo de ND/NC

El sistema SHALL NOT generar ND/NC cuando la conciliación de una factura de
cliente contra un pago corresponde a una retención (ISLR/IVA/Municipal)
gestionada por `l10n_ve_payment_extension`, SIN que este módulo declare
ninguna dependencia (directa ni inversa) hacia ese módulo de retenciones.

La exclusión SHALL coordinarse exclusivamente vía una clave de contexto
explícita y propia (`l10n_ve_exchange_is_retention_reconcile`), NUNCA vía la
clave nativa genérica `no_exchange_difference` -- esta última la reutilizan
varios flujos con propósitos distintos, incluido este mismo módulo al cerrar
la línea por cobrar de su propia ND/NC, así que leerla aquí para detectar
retenciones confundiría cualquier otro llamador legítimo con una retención.

#### Scenario: Pago de retención sobre factura de cliente en moneda extranjera

- **GIVEN** una factura de cliente en moneda extranjera con el toggle
  `l10n_ve_exchange_use_nd_nc` activado en la compañía
- **WHEN** se concilia contra un pago de retención (`l10n_ve_payment_extension`,
  `account.retention._reconcile_all_payments`)
- **THEN** la reconciliación entra con el contexto
  `l10n_ve_exchange_is_retention_reconcile=True`
- **AND** el sistema NO genera ninguna ND/NC de este módulo para ese pago
- **AND** esa conciliación NO genera asiento de diferencial cambiario (se
  concilia con `no_exchange_difference`); la única diferencia que se registra
  es la de precisión entre monedas, como `write_off` del propio pago de
  retención (ver `l10n_ve_payment_extension`)

### Requirement: Un flujo mixto permite decidir por cliente si se emite ND/NC o el asiento nativo

El sistema SHALL ofrecer un toggle de compañía adicional
(`l10n_ve_exchange_validate_partner_note`, Binaural Settings) que, combinado
con el toggle base `l10n_ve_exchange_use_nd_nc`, permite que la empresa
decida el flujo de diferencial cambiario (ND/NC fiscal vs. asiento nativo) de
forma individual por cliente, en vez de aplicar el mismo flujo a todos por
igual.

Con `l10n_ve_exchange_validate_partner_note` DESACTIVADO (default), el
comportamiento SHALL ser idéntico al de antes de que este toggle existiera:
todo cliente con el toggle base activado recibe ND/NC.

Con `l10n_ve_exchange_validate_partner_note` ACTIVADO, el sistema SHALL
consultar el campo `l10n_ve_exchange_allow_note` (booleano) en la ficha del
cliente (`res.partner`, pestaña Contabilidad) para cada factura liquidada:
- Si está marcado: se emite la ND/NC fiscal real, como siempre.
- Si NO está marcado: la línea sigue el comportamiento nativo de Odoo
  (asiento genérico interno), SIN generar ninguna ND/NC para esa factura.

El campo `l10n_ve_exchange_allow_note` en el contacto SHALL mostrarse
únicamente cuando la compañía activa tiene
`l10n_ve_exchange_validate_partner_note` activado -- oculto en caso
contrario, para no exponer una opción sin efecto.

#### Scenario: Flujo mixto activado, cliente CON permiso de nota

- **GIVEN** `l10n_ve_exchange_use_nd_nc` y `l10n_ve_exchange_validate_partner_note`
  activados en la compañía
- **AND** el cliente de la factura tiene `l10n_ve_exchange_allow_note = True`
- **WHEN** se concilia la factura de ese cliente contra un pago con diferencial
- **THEN** se emite la ND/NC fiscal real, como en el flujo estándar

#### Scenario: Flujo mixto activado, cliente SIN permiso de nota

- **GIVEN** `l10n_ve_exchange_use_nd_nc` y `l10n_ve_exchange_validate_partner_note`
  activados en la compañía
- **AND** el cliente de la factura tiene `l10n_ve_exchange_allow_note = False` (default)
- **WHEN** se concilia la factura de ese cliente contra un pago con diferencial
- **THEN** NO se emite ninguna ND/NC para esa factura
- **AND** el diferencial cambiario se registra con el asiento genérico nativo de Odoo

#### Scenario: Flujo mixto desactivado (comportamiento sin cambios)

- **GIVEN** `l10n_ve_exchange_use_nd_nc` activado y
  `l10n_ve_exchange_validate_partner_note` DESACTIVADO en la compañía
- **WHEN** se concilia cualquier factura de cliente elegible contra un pago con diferencial
- **THEN** se emite la ND/NC fiscal real, sin importar `l10n_ve_exchange_allow_note`
  del cliente

### Requirement: El selector del Producto de Nota de Diferencial solo ofrece candidatos compatibles

El `domain` de `res.company.l10n_ve_exchange_note_product_id` SHALL restringir
el selector a productos de tipo Servicio cuyo impuesto de venta sea el exento
por defecto (`exent_aliquot_sale`) Y cuyo impuesto de compra sea el exento
por defecto (`exent_aliquot_purchase`), ambos de `l10n_ve_accountant`. Si
cualquiera de los dos impuestos exentos no está configurado en la compañía,
el selector SHALL NOT ofrecer ningún producto.

El selector real que ve el usuario es
`res.config.settings.l10n_ve_exchange_note_product_id` (Ajustes > Binaural
Settings), un `related='company_id...'`. Ese campo SHALL declarar el mismo
`domain` string de forma explícita e idéntica a la de `res.company` -- en
Odoo 19 un related NO hereda un `domain` de tipo string de su campo de
origen (`_related_domain`, `odoo/orm/fields_relational.py`, lo descarta
salvo que el campo sea `inherited`); sin esa declaración explícita, el
selector de Ajustes queda sin ningún filtro.

Esta restricción es solo de UI (el `domain` está declarado como string,
evaluado únicamente del lado del cliente web) -- no reemplaza la validación
real de `_check_l10n_ve_exchange_note_product_id`, que sigue aplicando sobre
cualquier valor asignado por otra vía (ORM directo, API).

#### Scenario: Ambos impuestos exentos configurados

- **GIVEN** la compañía tiene `exent_aliquot_sale` y `exent_aliquot_purchase` configurados
- **WHEN** se abre el selector de `l10n_ve_exchange_note_product_id` (Ajustes o `res.company`)
- **THEN** solo aparecen productos de tipo Servicio con AMBOS impuestos asignados

#### Scenario: Falta uno de los dos impuestos exentos

- **GIVEN** la compañía NO tiene `exent_aliquot_purchase` configurado (o le falta `exent_aliquot_sale`)
- **WHEN** se abre el selector de `l10n_ve_exchange_note_product_id` (Ajustes o `res.company`)
- **THEN** el selector no ofrece ningún producto, sin importar cuántos productos de tipo Servicio existan

#### Scenario: El domain de res.config.settings no depende de la propagación automática

- **GIVEN** el `domain` de `res.company.l10n_ve_exchange_note_product_id`
- **WHEN** se compara contra el `domain` de `res.config.settings.l10n_ve_exchange_note_product_id`
- **THEN** ambos son idénticos -- el related declara su propio string explícito

### Requirement: El widget de Conciliación Bancaria de Enterprise queda fuera de alcance a propósito

El sistema SHALL NOT generar ND/NC cuando la conciliación de una factura de
cliente contra una línea de extracto bancario ocurre a través del widget de
Conciliación Bancaria de Odoo Enterprise (`account_accountant`). Es una
decisión de alcance CONFIRMADA por el responsable del ticket, no una
limitación pendiente de resolver: ese widget calcula y aplica su propio
ajuste de diferencial cambiario directo sobre la línea de conciliación del
extracto (`account.bank.statement.line._reconcile_payments`, sin llamar
`account.move.line.reconcile()` en ningún momento), así que nunca pasa por el
mecanismo que este módulo intercepta. La contabilidad no se ve afectada
(Odoo resuelve el diferencial por su cuenta, sin pérdida de dinero ni
descuadre) -- lo único que no ocurre es la emisión de la ND/NC fiscal real,
y eso es intencional para este flujo.

Cualquier desarrollo propio de Binaural que necesite conciliar facturas de
cliente SHALL hacerlo siempre a través de `account.move.line.reconcile()`
(nunca `_reconcile_plan()` directo) para no perder, por una vía evitable,
la emisión de la ND/NC que si aplica al flujo del ticket.

#### Scenario: Conciliación vía el dashboard de extractos bancarios de Enterprise

- **GIVEN** una factura de cliente en moneda extranjera
- **WHEN** se concilia contra una línea de extracto bancario desde el widget de Conciliación Bancaria de Enterprise
- **THEN** Odoo resuelve el diferencial cambiario con su propio mecanismo interno del widget
- **AND** no se genera ninguna ND/NC de este módulo
- **AND** esto es el comportamiento esperado, no un defecto

### Requirement: Una factura en moneda de compañía pagada vía el asistente estándar no deja residual de redondeo

El sistema SHALL NOT generar ND/NC cuando una factura de cliente en moneda de
COMPAÑÍA (VEF) se liquida por completo con el asistente "Registrar Pago" en
un diario de moneda extranjera, dejando que el asistente calcule el monto por
defecto (sin que el usuario escriba un monto propio). Verificado empíricamente
(trazas sobre `account.payment.move_id.line_ids`): Odoo calcula primero el
monto de la línea contraparte del pago en moneda de COMPAÑÍA, exactamente
igual al residual pendiente de la factura, y de ahí DERIVA el monto en moneda
extranjera -- nunca al revés. Como la factura ya está en moneda de compañía,
no hay ningún lado con una conversión independiente que pueda dejar un
sobrante: `amount_residual` (y `amount_residual_currency`) quedan en 0.0
exactos tras la conciliación, así que el motor nativo de Odoo
(`_prepare_reconciliation_single_partial`) nunca encuentra un residual que
corregir y `_prepare_exchange_difference_move_vals` -- el método que este
módulo intercepta -- nunca se invoca.

Esto corrige una expectativa anterior de este documento (y de su test de
cobertura) que asumía, sin verificarlo contra el comportamiento real de Odoo,
que este escenario simple SIEMPRE deja un residual de redondeo. Un escenario
que sí deje un residual real para una factura en moneda de compañía (ej. vía
un monto de pago escrito a mano que no coincide centavo a centavo, o vía el
widget de Conciliación Bancaria de Enterprise -- ver el requirement de ese
widget, que de todas formas nunca pasa por este módulo) queda fuera del
alcance de este requirement, que cubre específicamente el flujo estándar del
asistente con monto por defecto.

#### Scenario: Factura en VEF pagada por completo con el asistente estándar en un diario USD

- **GIVEN** una factura de cliente en moneda de compañía (VEF)
- **AND** se liquida con el asistente "Registrar Pago" en un diario de moneda
  extranjera (USD), aceptando el monto por defecto que calcula el asistente
- **WHEN** se concilia
- **THEN** la línea contraparte del pago queda con `balance` (VEF) EXACTAMENTE
  igual al residual que tenía la factura
- **AND** `amount_residual` de la factura queda en 0.0 exacto, sin redondeo
  pendiente
- **AND** no se genera ninguna ND/NC de este módulo, porque no hay ningún
  residual que documentar

### Requirement: Compatibilidad con `l10n_ve_igtf`

El sistema SHALL funcionar correctamente cuando `l10n_ve_igtf` está también
activado. Ambos módulos son independientes y se aplican sobre la misma
conciliación sin interferencia.

- ND/NC de este módulo SÍ llevan el `l10n_ve_exchange_diff_entry` tag
- ND de IGTF (`l10n_ve_igtf_note_debit_origin`) SÍ están excluidas de generar
  ND/NC de este módulo (guard en `reconcile()`)

#### Scenario: Factura con diferencial cambiario + IGTF

- **GIVEN** una factura de cliente en USD con diferencial cambiario + IGTF
- **WHEN** se concilia con un pago
- **THEN** se genera una ND/NC de diferencial cambiario
- **AND** también se calcula/aplica IGTF
- **AND** ambas se aplican correctamente sin duplicación ni error

### Requirement: Corrección de `payment_state` cuando una ND/NC cierra una factura sin pago real de por medio

El sistema SHALL corregir el `payment_state` nativo de Odoo a `'paid'` cuando
una factura de cliente queda TOTALMENTE cerrada (residual cero) por una
combinación de documentos donde NINGUNO es un `account.payment`/línea de
extracto real, pero AL MENOS UNO es una ND/NC de este módulo -- el caso
concreto es el "cruce de anticipo" de `l10n_ve_igtf`
(`_reconcile_move_with_payment_difference`, un `account.move` armado a mano,
`move_type='entry'`, sin `origin_payment_id`) cuando ese cruce deja además un
residual de diferencial cambiario.

Sin esta corrección, el cálculo nativo de Odoo
(`account.move._compute_payment_state`) clasifica ese caso como
`payment_state = 'reversed'` -- exclusivo a este módulo: SIN él, ese mismo
escenario (anticipo + diferencial) siempre resolvía a `'paid'`, porque el
asiento genérico nativo que Odoo genera por defecto también es
`move_type='entry'` (nunca introduce `'out_refund'` en la combinación de
tipos que el núcleo evalúa). Al reemplazar ese asiento genérico por una NC
fiscal real (`out_refund`, el propósito de este módulo), esa NC pasa a ser la
pieza que sí introduce `'out_refund'` en la combinación, y el núcleo concluye
erróneamente que la factura fue "revertida" en vez de pagada.

Verificado empíricamente que esta corrección NO protege, de forma
adicional, la base imponible de IGTF de `l10n_ve_igtf.compute_bi_igtf`: en
CUALQUIER escenario donde el bug de `payment_state` puede dispararse (el
historial COMPLETO de conciliación de la factura no tiene ningún pago
real), la propia fórmula de `compute_bi_igtf` tampoco encuentra ningún pago
real del cual sacar base imponible, así que da 0 igual, esté o no corregido
`payment_state`. Un pago real en el historial de la factura, en cambio,
mantiene el cómputo nativo en su rama `has_payment`, que nunca evalúa la
condición de reversión -- no existe un escenario alcanzable que combine un
pago real de IGTF con este bug. El valor de esta corrección es
`payment_state` en sí mismo (reportes, filtros, cualquier otra lógica que lo
lea), no la protección de la base imponible de IGTF.

La corrección SHALL re-evaluar la MISMA comparación de `move_type` que usa el
núcleo, pero excluyendo del conjunto los documentos que sean, a la vez,
`l10n_ve_exchange_diff_entry=True` Y de un `move_type` que este módulo
realmente emite (`out_invoice`/`out_refund`) -- NUNCA solo por el flag: ese
mismo flag también marca (para trazabilidad) el asiento genérico nativo de
Odoo, que es legítimo dejar en el cómputo normal. Si al excluir las notas
propias la combinación restante YA NO arma una reversión, corrige a
`'paid'` -- el valor por defecto que el propio núcleo ya usa en esa rama
antes de evaluar la condición de reversión. Si la combinación restante SIGUE
armando una reversión (ej. una Nota de Crédito de NEGOCIO real, no
relacionada, que también participó en cerrar la factura), NO SHALL corregir
nada -- esa clasificación es genuina.

Si al excluir las notas propias NO queda NINGUNA otra contraparte
(`remaining_types` vacío -- por ejemplo, tras desconciliar el cruce de
anticipo que originalmente acompañaba a la nota, dejándola como la ÚNICA
pieza de la conciliación), la corrección NO SHALL forzar `'paid'`: una nota
propia sola como contraparte es EXACTAMENTE la definición nativa de
`'reversed'` del núcleo (un solo `out_refund`), así que el valor que el
núcleo ya calculó es correcto y forzar `'paid'` ahí lo sobrescribiría con un
valor desactualizado.

Un documento marcado con `l10n_ve_exchange_diff_entry=True` cuyo `move_type`
NO sea ni `'entry'` (asiento genérico) ni `out_invoice`/`out_refund` (nota
propia) SHALL abortar con `UserError` explícito en vez de ignorarse en
silencio -- ese flag no tiene ningún otro uso legítimo en el módulo, así que
verlo en cualquier otro tipo de documento indica un estado inconsistente que
podría corromper este mismo cómputo más adelante de forma mucho más difícil
de diagnosticar.

Esta corrección NO SHALL requerir `.sudo()`: a diferencia de
`compute_bi_igtf` (que sí lo necesita, ver spec de `l10n_ve_igtf`), el
escenario real que corrige (factura + cruce de anticipo + nota propia)
siempre ocurre dentro de la MISMA compañía -- `_create_exchange_difference_note`
ya fuerza que la nota sea de `invoice.company_id`. Si algún día una
contraparte de otra compañía (sucursal/matriz, fuera de alcance) no es
visible para el usuario/proceso actual, SHALL fallar con `AccessError` en vez
de completar el flujo en silencio.

#### Scenario: Factura cerrada por anticipo + NC de diferencial no queda "revertida"

- **GIVEN** una factura de cliente en USD
- **AND** se cierra vía el cruce de anticipo de `l10n_ve_igtf` (`entry`, sin `origin_payment_id`)
- **AND** ese cruce deja un residual de pérdida cambiaria, documentado con la NC de este módulo
- **WHEN** se recomputa `payment_state` de la factura
- **THEN** queda `'paid'`, no `'reversed'`
- **AND** `l10n_ve_igtf.bi_igtf` (y los otros 3 campos de base imponible) quedan en cero de todas formas -- correcto, no un efecto residual del bug: el cruce de anticipo no tiene línea de IGTF, así que no hay base real que proteger en este escenario

#### Scenario: Una reversión genuina, no relacionada, no se corrige

- **GIVEN** una factura cerrada por una combinación que incluye una Nota de Crédito de NEGOCIO real (no de este módulo) además de una nota propia de una conciliación anterior no relacionada
- **WHEN** se recomputa `payment_state`
- **AND** excluir la nota propia de la combinación NO cambia el resultado (la NC de negocio por sí sola ya arma la reversión)
- **THEN** `payment_state` se queda en `'reversed'`

#### Scenario: La nota propia queda sola tras desconciliar el resto -- no se fuerza 'paid'

- **GIVEN** una factura cuya conciliación incluía un cruce de anticipo y su NC de diferencial
- **AND** el cruce de anticipo se desconcilia, dejando la NC como la ÚNICA contraparte restante
- **WHEN** se recomputa `payment_state`
- **THEN** el sistema NO fuerza `'paid'` -- se respeta el `'reversed'` que el núcleo ya calculó, correcto para una sola nota de crédito como contraparte

#### Scenario: Documento con el flag en un `move_type` inesperado aborta

- **GIVEN** un documento con `l10n_ve_exchange_diff_entry=True` cuyo `move_type` no es `'entry'`, `'out_invoice'` ni `'out_refund'`
- **WHEN** participa en el cómputo de `payment_state` de una factura marcada `'reversed'`
- **THEN** se lanza `UserError` explícito en vez de ignorarlo en silencio

### Requirement: Acoplamiento a API interna se detecta en test + runtime

El módulo está acoplado al método INTERNO `_prepare_reconciliation_single_partial`
de Odoo 19.0-20260710. Si Odoo cambia este método (firma o keys de diccionario),
el error SHALL DETECTARSE RÁPIDAMENTE, no en silencio meses después.

Se logra con:
1. **Test de compatibilidad (`test_odoo_core_api_compatibility`):** Verifica
   que la firma y los parámetros sean exactamente los esperados.
2. **Runtime guard:** Verifica que `debit_values['aml']` y `credit_values['aml']`
   existan antes de stashearlos. Si no existen, lanza `UserError` explícito
   (no `RuntimeError`: una excepción interna genérica no se muestra en un
   diálogo legible al usuario, aborta la transacción igual de ruidoso pero en
   silencio de cara al usuario).

#### Scenario: Firma del método cambia en futuro Odoo 19.x

- **GIVEN** Odoo 19.2 cambia la firma de `_prepare_reconciliation_single_partial`
- **WHEN** se ejecutan los tests
- **THEN** `test_odoo_core_api_compatibility` falla con TypeError
- **AND** el error es claro

#### Scenario: Keys de diccionario cambian en futuro Odoo 19.x

- **GIVEN** Odoo 19.1 renombra `debit_values['aml']` por `debit_values['line']`
- **WHEN** ocurre una reconciliación
- **THEN** el runtime guard detecta que `'aml'` no existe
- **AND** lanza `UserError` explícito ANTES de stashear None
- **AND** la reconciliación falla ruidoso, no silenciosamente

### Requirement: Un pago con fecha futura se rechaza antes de la conciliación

Un pago (`account.payment`) o un asistente de registrar pago con fecha posterior a hoy NO PUEDE (MUST NOT) guardarse (ver `l10n_ve_accountant`, ticket #15682), por lo que nunca llega a la conciliación ni genera ND/NC de diferencial con fecha futura. La exención `l10n_ve_skip_future_date_check` de `action_post()` sigue vigente para las notas de diferencial: su fecha es la del cruce, que ya no puede ser futura.

#### Scenario: Pago con fecha futura sobre factura en divisa

- **WHEN** se intenta registrar un pago con fecha posterior a hoy sobre una factura en divisa
- **THEN** se lanza un error de validación en el asistente, no se crea el pago y no se genera ninguna ND/NC de diferencial

#### Scenario: Tests de aislamiento de tasas

- **WHEN** los tests de esta capa necesitan fechas sin tasas propias
- **THEN** usan fechas pasadas (años 2000-2019), no futuras, para no chocar con el guard de fecha futura de `l10n_ve_invoice`

#### Scenario: Fixtures de test independientes de otros módulos

- **WHEN** los tests de esta capa necesitan un diario de banco en la moneda de la compañía
- **THEN** solo reutilizan uno existente si su método de pago entrante tiene `payment_account_id`; de lo contrario crean el suyo, para no depender de diarios de la plantilla contable (p. ej. al instalar `account_asset`)

#### Scenario: Reversión por el wizard estándar

- **WHEN** una nota de diferencial se revierte con el wizard estándar
- **THEN** la reversión no debe tener `invoice_date` (tasa) posterior a su `invoice_date_display`; el test usa la misma fecha de la nota original

### Requirement: Notas de diferencial en la vista previa

En modo de vista previa la nota de diferencial DEBE (MUST) contarse en el resumen sin quedar creada.

#### Scenario: Vista previa con notas de diferencial activas

- **WHEN** la compañía genera notas de diferencial y se pide la vista previa de un cruce
- **THEN** el resumen muestra la nota como documento y no queda ninguna nota creada

### Requirement: El usuario elige al pagar cómo se registra el diferencial

Cuando el pago desde la factura («Pagar», también en lote) o la aplicación de un
pago pendiente («Agregar», conciliación bancaria) deja diferencia en cambio, la
revisión del TA-88008 SHALL mostrar «Registrar diferencial como»: «Nota de
débito/crédito» o «Asiento contable». El valor por defecto SHALL venir del
ajuste de la compañía para clientes o para proveedores y el usuario lo puede
cambiar. Si cambia la opción, al confirmar SHALL ensayarse otra vez y mostrarse
el nuevo resultado sin guardar nada.

La opción de nota SHALL estar disponible solo con el producto y la tarifa de la
nota configurados, el diario de ND de su tipo completo (ver «Diario de cada nota»), y con al
menos un contacto que la permita cuando la compañía lo valida. En un lote la
elección vale para todas las facturas; a los contactos que no permiten la nota
se les registra el asiento.

La elección SHALL mostrarse solo si hay diferencial en Bs (moneda de la
compañía): la nota solo registra el monto en Bs. Un diferencial solo en moneda
alterna (por ejemplo, el pago en Bs no indexado) SHALL registrarse siempre con
el asiento de diferencial alterno, sin ofrecer la nota.

#### Scenario: Sin diferencial no se pide nada

- **WHEN** el pago o el cruce no deja diferencia en cambio
- **THEN** se hace directo, sin mostrar la elección

#### Scenario: Cambiar la opción en la revisión

- **GIVEN** la revisión muestra el diferencial con «Nota de débito/crédito»
- **WHEN** el usuario elige «Asiento contable» y confirma
- **THEN** la revisión se vuelve a mostrar con el asiento, sin guardar nada
- **AND** al confirmar otra vez se genera solo el asiento

#### Scenario: Cancelar la revisión

- **WHEN** el usuario cierra la revisión sin confirmar
- **THEN** no se registra el pago ni se concilia nada

#### Scenario: Contacto que no permite la nota

- **GIVEN** la compañía valida que el contacto permita la nota y el contacto no la permite
- **THEN** la opción de nota no está disponible y se usa el asiento contable

#### Scenario: Diferencial solo en moneda alterna

- **GIVEN** la nota es el valor por defecto de la compañía
- **WHEN** un pago en Bs no indexado de una factura en USD deja solo diferencial alterno
- **THEN** la revisión muestra el diferencial con «Asiento contable» y no muestra «Registrar diferencial como»
- **AND** se crea el asiento de diferencial alterno y ninguna nota

### Requirement: Fecha de la nota de diferencial

La nota de diferencial (cliente o proveedor, ND o NC, con pago normal o
anticipo) SHALL fecharse como el asiento de diferencial. La base SHALL ser la
fecha del cruce: la más reciente de los dos documentos, con las facturas a su
fecha de factura (`invoice_date_display`), así que la nota nunca queda antes de
su factura ni del pago. La fecha contable SHALL salir de `_get_accounting_date`
del tipo y del diario de la nota, la regla de Odoo (`journal.accounting_date`):
si la base cae en un período bloqueado, se lleva al primer período abierto
según la secuencia del diario, y en compras se mueve además según esa
secuencia, como una factura de proveedor. En clientes la fecha de la nota es la
contable; en proveedores la fecha de factura queda en la del cruce y solo la
contable se mueve. La revisión del TA-88008 SHALL avisar el movimiento.

#### Scenario: Pago anterior a la factura

- **GIVEN** una factura de cliente o de proveedor del 2026-08-01 pagada con fecha 2026-01-15
- **WHEN** se elige la nota
- **THEN** la nota lleva fecha de factura 2026-08-01, nunca la del pago

#### Scenario: Período bloqueado

- **GIVEN** el período de ventas o de compras bloqueado al 2026-09-30 y un cruce del 2026-08-01
- **WHEN** se elige la nota
- **THEN** la fecha contable de la nota es posterior al 2026-09-30 (la que da `_get_accounting_date`)
- **AND** la revisión del pago avisa que la fecha del diario de la nota se mueve por el bloqueo

#### Scenario: La revisión anuncia lo que se crea

- **GIVEN** un cruce con diferencial nativo y alterno, con nota o con asiento, con o sin fecha movida
- **THEN** la revisión muestra el monto nativo, el alterno, la fecha y el diario del documento que se crea
- **AND** con nota, la nota lleva solo el monto nativo (0 en la moneda alterna) y el alterno sale aparte en su asiento, cuyo diario y fecha avisa el mensaje
- **AND** si la fecha de la nota se mueve, el aviso de fechas movidas nombra su diario y la fecha con que queda

#### Scenario: NC de proveedor sin secuencia de notas de crédito

- **GIVEN** un diario de compras sin secuencia de notas de crédito (`refund_sequence_id`)
- **WHEN** el cruce de una factura de proveedor deja una ganancia y se elige la nota
- **THEN** se lanza `UserError` pidiendo configurar la secuencia de NC del diario, como en clientes
- **AND** no se registra el pago ni se crea la nota

#### Scenario: ND de proveedor en el diario de compras «Débito»

- **GIVEN** un diario de compras con «Débito» y secuencia de NC
- **WHEN** el cruce de una factura de proveedor deja una pérdida y se elige la nota
- **THEN** la ND se publica en ese diario, no en el de la factura, y su reversión al desconciliar queda en el mismo diario
- **AND** la NC de una ganancia queda en el diario de la factura, y su reversión (una ND) va al diario de compras «Débito»

#### Scenario: Sin diario de compras «Débito»

- **GIVEN** la compañía solo tiene un diario «Débito» de ventas, o el de compras no numera aparte sus NC
- **WHEN** se paga una factura de proveedor con diferencial
- **THEN** la revisión no ofrece la nota y registra el asiento
- **AND** guardar los ajustes con la nota de proveedor activa lanza `ValidationError` que dice qué falta

### Requirement: La nota de diferencial no deja huecos ni queda sin poder revertirse

Durante el ensayo de la revisión (TA-88008), la nota NO DEBE (MUST NOT) tomar su número (ND, NC) ni el número de control: se numera solo en la ejecución real (`_l10n_ve_skip_external`). La nota DEBE (MUST) encontrarse y revertirse al quitar el cruce, también cuando se creó al aplicar una nota de crédito. Solo se ofrece la nota si el diario «Débito» de su lado tiene la secuencia de ND y la de NC, y si el producto de la nota lleva solo el impuesto Exento de su lado (venta en clientes, compra en proveedores).

#### Scenario: Pago con revisión y nota

- **WHEN** un pago con nota pasa por la revisión y se confirma, aunque se cambie de opción
- **THEN** la secuencia de número de control y la de ND suben exactamente 1

#### Scenario: Se quita el cruce de una nota de crédito

- **WHEN** una factura y su nota de crédito se cruzaron con «Agregar» y «Nota», en cliente o en proveedor, y se quita el cruce
- **THEN** la nota de diferencial se revierte

#### Scenario: Diario de ND de cliente sin secuencia de NC

- **WHEN** el diario «Débito» de ventas no tiene secuencia de NC
- **THEN** la nota no se ofrece y emitirla da un error claro

#### Scenario: Producto de la nota con IVA de compra

- **WHEN** el producto de la nota tiene un impuesto de compra distinto del Exento
- **THEN** guardar los ajustes falla, la nota de proveedor no se ofrece y emitirla da un error claro, sin guardar nada

### Requirement: Número de control de la nota de diferencial de proveedor

La nota de proveedor se publica al momento, pero su número de control lo da el
documento del proveedor. En la revisión del pago o del cruce de UNA factura de
proveedor con «Nota de débito/crédito» elegida SHALL mostrarse el campo opcional
«Número de control de la nota»; si se carga, SHALL asignarse a la nota creada.
Si no se carga, la factura de origen SHALL mostrar un aviso y la nota un botón
«Asignar número de control», que abren un asistente para cargarlo. Una vez
asignado, el aviso y el botón SHALL desaparecer.

#### Scenario: Cargado al pagar

- **GIVEN** una factura de proveedor con diferencial y la nota elegida
- **WHEN** el usuario carga el número de control en la revisión y confirma
- **THEN** la nota se crea publicada con ese número de control y sin aviso pendiente

#### Scenario: Asignado después

- **GIVEN** una nota de proveedor publicada sin número de control
- **THEN** la factura de origen muestra el aviso y la nota el botón
- **WHEN** el usuario asigna el número desde el aviso o desde el botón
- **THEN** la nota queda con el número y desaparecen el aviso y el botón

#### Scenario: Varias facturas o asiento contable

- **WHEN** el pago es de varias facturas, de cliente, o se elige el asiento contable
- **THEN** no se pide el número de control al pagar

### Requirement: El asiento de diferencial lleva la fecha que calcula el nativo

El asiento interno de diferencial cambiario SHALL llevar siempre la fecha que calcula el asiento nativo (`journal.accounting_date` del core). `l10n_ve_exchange_difference` SHALL NOT sustituirla por la de la factura ni por la del pago: se retira `_l10n_ve_keep_exchange_entry_date`, que forzaba la fecha de la factura en compras (regla del change `ta-88006-pago-misma-fecha-bs-factura`, que se deja sin editar). El diferencial alterno de los anticipos en Bs pasa por este mismo asiento.

#### Scenario: Pago de compra posterior a la factura

- **GIVEN** una factura de proveedor del día 0 pagada el día 3 con diferencial real
- **WHEN** se genera el asiento de diferencial
- **THEN** el asiento queda con la fecha que calcula el nativo para ese cruce, igual que con el módulo desinstalado
