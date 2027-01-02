# Notas técnicas de diseño

Contenido migrado desde comentarios/docstrings largos en el código (regla del
equipo: máximo 4 líneas por comentario). Cada sección es referenciada desde
el código con `# Ver openspec: design-notes.md § <título>`.

## § foreign_exposure_at_residual (algoritmo)

`_foreign_exposure_at_residual(residual)` reemplaza la vieja fórmula basada
en tasa (`_compute_foreign_exchange_amount`). Es una función PURA de
`residual`: `foreign_original * (residual / original)`, donde `original =
debit - credit` (monto original en moneda de compañía, inmutable una vez
contabilizada la línea) y `foreign_original = foreign_debit - foreign_credit`
(fijado al contabilizar, nunca re-derivado de una tasa aquí).

Ser pura es lo que garantiza que una liquidación partida en varios partials
sume EXACTAMENTE el monto alterno fijo de la línea, sin arrastre de
redondeo: el residual DESPUÉS del partial N es el mismo valor que el
residual ANTES del partial N+1, así que la función evalúa idéntico en ambos
puntos y las diferencias de partials consecutivos "telescopan"
perfectamente (`foreign_at(original) - foreign_at(0)` para la suma de
CUALQUIER partición del rango `[0, original]`).

Los dos extremos (`residual == 0` o `residual == original`) se retornan
EXACTOS (0.0, o el monto alterno fijo sin modificar) sin multiplicar/redondear
ningún float ahí — ratio 0 o ratio 1 deben reproducir el valor guardado
exactamente, no una aproximación de punto flotante.

Cubierto por `test_foreign_exposure_at_residual_is_exact_at_both_extremes` y
`test_three_uneven_partials_sum_exactly_to_the_line_fixed_foreign_amount`.

## § La línea abierta sigue a la cuota que se cierra (ticket 17306)

Cada cuota lleva su monto alterno ya redondeado (200 VEF a 949,2226 = 0,21 -> 0,11 y 0,10),
mientras el pago se consumía a prorrata (0,10 y luego 0,11). Cada partial generaba un asiento
de ±0,01 y los dos se anulaban entre sí.

`_l10n_ve_settled_foreign_amounts`: la línea que se cierra consume todo lo que le queda; la que
sigue abierta consume su prorrata, salvo que el partial cierre una línea de un documento
(factura, nota) a la MISMA tasa, sin ninguna línea en la moneda alterna y con diferencia de a lo
sumo una unidad de redondeo: entonces consume lo mismo que la cuota.

Lo consumido por cada lado se guarda en el partial (`l10n_ve_debit/credit_foreign_consumed`), así
se deshace al desconciliar. El "restante" de una línea es su monto fijo menos lo guardado; si los
partials con registro no explican todo lo aplicado (datos anteriores, camino combinado con el
asiento nativo), se usa la prorrata de `_foreign_exposure_at_residual`, que sigue siendo pura.

Límite conocido: el residual alterno de una línea parcialmente aplicada en reportes sigue siendo
a prorrata (puede verse un céntimo distinto hasta que se cierre).

## § Exclusión: factura ya denominada en la moneda alterna

`_alt_exchange_diff_currency(rate_source)` retorna `False` (sin intentar
ningún cálculo) si: el toggle de compañía está apagado, no hay moneda
alterna configurada (o coincide con la de compañía), o `rate_source` (el
lado factura del partial, o el lado de fecha más antigua si ninguno es
factura — ver `_prepare_reconciliation_single_partial`) está denominado
directamente en esa moneda alterna.

Ese último caso preserva la exclusión histórica: cuando la factura ya está
en la moneda alterna, su exposición en esa moneda es fija y exacta desde el
origen (`amount_currency`) — no hay nada que revaluar, sin importar cuánto
diferencial nativo en VEF se genere (ese diferencial es un artefacto de
medir valor en una moneda que se devaluó, no un cambio real en la deuda en
USD). Ver requirement "Ninguna factura denominada en la moneda alterna
genera diferencial alterno" en `specs/foreign-currency-exchange-difference/spec.md`.

## § compute_alt_exchange_diff_from_settlement (caso standalone)

Diferencial alterno introducido al liquidar `self` y `other` dentro de un
mismo partial, donde el residual en moneda de compañía de cada línea se
mueve de `_before` a `_after`. Se calcula como `consumed(self) +
consumed(other)`, con `consumed(line) = foreign_at(residual_before) -
foreign_at(residual_after)` usando SOLO el monto alterno fijo de esa línea
(nunca una tasa re-derivada independientemente — el bug que esto reemplaza,
ver § "Bug de redondeo reportado en producción" abajo).

El resultado es simétrico en `self`/`other` por construcción: no importa
cuál es debit o credit, ni cuál es `rate_source` — nunca hace falta
re-orientar el signo en el caller. Verificado contra ambas orientaciones:
aplicar el resultado tal cual a la línea de cierre de `rate_source` siempre
sale con el signo correcto de pérdida/ganancia (convención `positivo =
pérdida`).

## § compute_alt_exchange_diff_from_slice (caso combinado)

Versión de un solo lado de la fórmula anterior, para una porción de
residual de ESTA línea que va de `residual_before` hasta cerrarse del todo
(0) — usado en `_inject_foreign_exchange_amounts`, donde el propio core ya
aisló esa porción como "lo que a esta línea específica le falta corregir",
sin nada pendiente del lado de la contraparte para esa misma corrección.

## § resolve_closing_line

Identifica a cuál de `debit_line`/`credit_line` pertenece un dict
`closing_vals` (construido por `_prepare_exchange_difference_move_vals` del
core), vía el comando `reconciled_lines_ids` que el core embebe ahí
(`Command.set` del AML exacto que se está cerrando) — más robusto que asumir
un orden de pareja fijo, ya que el core es libre de emitir una corrección
para un solo lado, el otro, o ambos, en cualquier orden. Retorna `None` si
no se puede determinar (defensivo ante un cambio futuro de esa forma en el
core).

## § inject_foreign_exchange_amounts (dos ramas del core)

El monto base se reconstruye del `debit`/`credit` que el propio core ya
calculó para la línea de cierre (`'debit': -residual si residual<0 else 0,
'credit': residual si residual>0 else 0'` — ver
`_prepare_exchange_difference_move_vals` del core). El core tiene una
SEGUNDA rama (`recon_currency == company_currency`) donde la corrección se
expresa vía `amount_residual_currency` en vez de `debit`/`credit` (ambos en
0 ahí) — se usa `amount_currency` (`-amount_residual_currency`) como
fallback para no saltarse esa rama.

Caveat conocido (preexistente, no reintroducido por esta sesión): en esa
segunda rama, `amount_currency` está expresado en la moneda PROPIA de la
línea de cierre, no necesariamente en moneda de compañía —
`_foreign_exposure_at_residual` lo sigue tratando como si tuviera la forma
de un residual en moneda de compañía, lo cual solo cuadra exacto cuando esa
moneda propia coincide con la moneda alterna (el caso real común: pagar una
factura en VEF desde un diario en USD).

## § _prepare_reconciliation_single_partial (hook principal)

Se engancha en `_prepare_reconciliation_single_partial` (corre en cada
partial, a diferencia de `_prepare_exchange_difference_move_vals`, que corre
una vez por asiento). Reglas:

- Honra `shadowed_aml_values`: el asistente de conciliación de Enterprise
  (`account_accountant`, `_compute_reco_wizard_data`) llama a este mismo
  método con `shadowed_aml_values` para simular residuales en cada
  recálculo de la pantalla (cada vez que el usuario cambia una selección),
  ANTES de que se confirme nada. El camino real de conciliación
  (`_reconcile_plan_with_sync`) nunca pasa ese parámetro, así que sirve
  como señal confiable de "esto es un preview". Si viene seteado, se
  devuelve `res` sin encolar el asiento standalone ni mutar
  `exchange_values` — de lo contrario, una simulación que el usuario nunca
  confirma tal cual puede terminar posteando igual un asiento real cuando
  el flujo real vacía la cola (`_create_exchange_difference_moves`), sin
  que corresponda a ninguna conciliación efectivamente hecha.
- Honra `no_exchange_difference`/`no_exchange_difference_no_recursive`: si
  el propio core suprime su lógica bajo ese contexto (p. ej. al cerrar la
  línea receivable del propio asiento de diferencial), un `exchange_values`
  ausente NO debe leerse como "nada que corregir" y caer al branch
  standalone — eso crearía un asiento que el core deliberadamente no quiso.
- Fecha: reusa `exchange_values['move_values']['date']` si el core construyó
  un asiento (el core ya la acomoda con `journal.accounting_date`). Si no
  construyó ninguno, aplica esa MISMA regla sobre `max(debit.date,
  credit.date)` (`journal.with_context(move_date=...).accounting_date`), para
  que nativo y standalone se fechen igual (ticket 16196) — nunca
  `fields.Date.context_today()`, que usaría la tasa de HOY en vez de la
  fecha real de liquidación de ese partial. Consecuencia: el standalone exige
  tasa en la fecha ajustada, igual que el nativo.
- `rate_source`: se prefiere el lado factura (mismo criterio que
  `account.partial.reconcile._compute_company_id`, "los asientos de
  diferencial deben crearse del lado factura si existe"). Si ninguno de los
  dos lados es factura (asientos varios, ambos 'entry'), se prefiere el
  lado de fecha MÁS ANTIGUA — es el único cuya tasa de reserva puede
  realmente diferir de la tasa de liquidación; preferir un lado arbitrario
  (p. ej. siempre debit) arriesga escoger la línea fechada EN la
  liquidación, cuya tasa siempre coincide con la actual, anulando el
  diferencial silenciosamente.
- Cuando `line_commands` no está vacío, el core ya decidió que hace falta
  una corrección en moneda de compañía para al menos uno de los dos lados —
  se reusa el monto que el core mismo calculó por pareja, nunca se
  re-deriva independientemente: una comparación de residual antes/después
  a secas da un valor distinto de cero para AMBOS lados de cualquier
  conciliación ordinaria, no solo el lado que de verdad necesita
  corrección, y misatribuiría el ajuste al lado equivocado.
- Cuando `line_commands` SÍ está vacío, significa genuinamente que nada
  necesitaba corrección en moneda de compañía (el core ya deja
  `remaining_debit/credit_amount` en cero ANTES de decidir qué módulo
  construye el documento final — verificado contra
  `account/models/account_move_line.py` del core — así que esto es
  independiente de si `l10n_ve_exchange_difference` desvía el asiento hacia
  una nota fiscal). Es seguro derivar el monto liquidado de una comparación
  de residual antes/después: sin ninguna corrección de por medio, ambos
  lados liquidan el mismo principal exacto, sin asimetría que misatribuir.

## § _create_standalone_foreign_exchange_difference_entry — sin partial, no se crea

`_find_settlement_partial` puede no encontrar el `account.partial.reconcile`
al que un descriptor encolado correspondía: por ejemplo, si quedó una
entrada residual de un preview del wizard de Enterprise (ver guard de
`shadowed_aml_values` arriba) que sobrevivió porque el usuario terminó
confirmando una liquidación distinta a la simulada. Sin `partial`, no hay
dónde enganchar `exchange_move_id` — el campo que le permite a core revertir
este asiento automáticamente si la conciliación se deshace después.

Postear el asiento de todos modos (como hacía antes, dejando solo un
`_logger.warning`) deja un asiento contable real y permanente sin ninguna
liquidación real detrás, y sin forma de limpiarse solo. El fix es no crear
el asiento en ese caso: se loguea el warning y se devuelve un recordset
vacío en vez de `move`.

## § open_reconcile_view (Reconciled Items)

> Actualización (ticket 15726): el asiento standalone se busca contra TODA
> la cadena de liquidación (factura, pago, asiento nativo vía
> `_all_reconciled_lines`), no solo contra el documento desde el que se abre
> la vista; y desde el propio asiento standalone se traen sus documentos
> origen y sus cadenas.

El `open_reconcile_view` del core solo incluye líneas con
`matched_debit_ids`/`matched_credit_ids` — el asiento standalone nunca
reconcilia contra nada por diseño, así que nunca aparecería ahí aunque sea
económicamente parte de la misma liquidación. El caso combinado no necesita
esta extensión: reusa el asiento nativo del core, que SÍ reconcilia de
verdad.

Se busca por `l10n_ve_exchange_foreign_source_move_id` O
`l10n_ve_exchange_foreign_payment_move_id` (el asiento standalone registra
ambos independientemente), filtrando solo la línea de "cierre" (mismo
`account_type` que la cuenta cobrar/pagar liquidada) — la otra línea
(contrapartida de ganancia/pérdida) no pertenece a esta vista. Se excluyen
asientos con `reversal_move_ids` (una reversión queda `posted`, "reversado,
no cancelado" — debe dejar de aparecer en el momento en que se revierte, ya
que la liquidación que rastreaba ya no existe).

El domain de `action` se parsea defensivamente (no se asume
`action['domain'][0][2]`) porque el core construye hoy un único leaf
`[('id', 'in', ids)]`, pero nada garantiza que esa forma sobreviva un
parche futuro del core.

## § _reverse_moves (account_move.py) — fix de reversión

Core revierte negando `balance`/`amount_currency`, pero no sabe nada de
`foreign_debit`/`foreign_credit` (campos propios de este módulo) — sin este
fix, esos campos quedaban en 0/0 (duplicados sin invertir, según el caso) en
vez de invertidos. El fix intercambia `foreign_debit`↔`foreign_credit` línea
por línea.

Sin este fix, revertir un asiento de diferencial alterno (standalone o
combinado) dejaba su registro en moneda alterna desbalanceado
permanentemente, aunque el asiento en VEF sí quedara correctamente revertido
— un hueco silencioso, ya que nada en el asiento de VEF delata el problema.

**Regresión encontrada en code review (post-QA) y corregida:** la primera
versión emparejaba las líneas posicionalmente (`zip(original.line_ids,
reversal.line_ids)`) y corría para CUALQUIER reversión, no solo la de los
asientos de esta funcionalidad. Servía para el asiento de diferencial alterno
(donde el core sí replica el orden 1:1), pero al ejecutarse también sobre
facturas y notas de crédito rompía esas otras: `account.move.copy_data`
(core) copia solo los comandos CREATE de las líneas de producto al invertir
una factura en nota de crédito, y las líneas de impuesto/término de pago se
regeneran en otro orden — la factura queda `['product', 'tax',
'payment_term']` y la NC `['product', 'payment_term', 'tax']`. El
emparejamiento posicional cruzaba línea de impuesto con línea por
cobrar/pagar y descuadraba `foreign_debit`/`foreign_credit` en cualquier NC
con impuesto, aunque el toggle `l10n_ve_use_foreign_exchange_diff` estuviera
apagado. También alteraba la reversión de asientos manuales (tomaba la tasa
alterna original en vez de recalcular a la tasa de la fecha de reversión).

El fix definitivo restringe el override a los asientos propios de la
funcionalidad (`l10n_ve_exchange_foreign_diff_entry=True` — viven en el
diario de diferencial, el core los copia 1:1, y nada más en este módulo les
recalcula `foreign_*`) y empareja por `id` (`sorted('id')`) en vez de por
posición, para no depender de que el orden de `line_ids` sobreviva un cambio
futuro del core. Test de regresión:
`test_credit_note_with_tax_stays_balanced_in_alternate_currency`.

## § _get_all_reconciled_invoice_partials — fila sintética en el widget de Pagos

`_get_all_reconciled_invoice_partials` es el único método que TODAS las
variantes de `_compute_payments_widget_reconciled_info` llaman (la del
core, y la reimplementación desde cero de `l10n_ve_igtf`, que nunca llama a
`super()`) — el único hook honesto para que el asiento standalone aparezca
en el widget "Pagos" de la factura, ya que nunca reconcilia por diseño y el
SQL propio del core jamás lo encuentra.

`is_exchange=True` es deliberado: oculta el botón "Desconciliar" (que de
otro modo quedaría muerto — no hay un partial real detrás de esta fila para
desconciliar) en el popover. El costo aceptado es que el renderer
duplicado/no-modificable de ese popover fija el `currency_id` de esa fila a
la moneda de COMPAÑÍA en vez de respetar la moneda alterna que este método
sí provee — un detalle visual, no afecta el monto ni el asiento contable
real.

Se filtra por `reversal_move_ids = False` por la misma razón que en
`open_reconcile_view`: un asiento reversado sigue `posted`, pero la
liquidación que rastreaba ya no existe — debe dejar de aparecer en el
widget de Pagos en el momento en que se revierte (antes de este fix, la
nota "Diferencial de cambio" seguía apareciendo en la factura después de
desconciliar, aunque el asiento ya estuviera revertido).

**Sin `sudo()`** en la búsqueda del asiento standalone: quien llega hasta
acá ya tiene acceso de lectura a la factura (`self`), y las reglas propias
del core (`account_move_comp_rule`, restringida a `company_id in
company_ids`, más `account_move_rule_group_invoice`/`account_move_see_all`,
que dan a cualquier usuario de Facturación/Contabilidad lectura total sobre
los asientos de su compañía) ya cubren este caso — no hay un ACL más
angosto que este `search()` estuviera saltándose.

## § account_partial_reconcile.unlink() — red de seguridad

`account.partial.reconcile.unlink()` normalmente NO necesita hacer nada
extra: al deshacer una conciliación por el camino nativo
(`remove_move_reconcile`/desconciliar desde la UI), el propio core ya
revierte `exchange_move_id` automáticamente antes o durante el `unlink`. La
red de seguridad cubre el escenario en que un flujo de terceros borra el
`account.partial.reconcile` SIN pasar por ese camino nativo completo (por
ejemplo, un `unlink()` directo sobre el partial disparado por lógica externa
que no invoca la reversión de core) — en ese caso, esta override revierte el
`exchange_move_id` (si sigue `posted` y sin `reversal_move_ids` ya) después
de que el `unlink()` del partial se complete. Es un no-op cuando el camino
nativo ya hizo el trabajo: la condición `move.state == 'posted' and not
move.reversal_move_ids` es falsa en ese caso porque el asiento ya quedó
revertido por el core.

## § widget de Pagos — símbolo de moneda incorrecto en la fila standalone (fix JS)

Bug visible: la fila sintética del asiento standalone en el widget "Pagos" de
la factura mostraba "Bs.F 0,23" en vez de "$ 0,23". Causa raíz: el componente
OWL de core (`account.AccountPaymentField`,
`@account/components/account_payment_field/account_payment_field`) arma
`value.amount_formatted = formatMonetary(value.amount, { currencyId:
value.currency_id })`, y `value.currency_id` llega ya hardcodeado a la
moneda de compañía para CUALQUIER fila `is_exchange=True`
(`_compute_payments_widget_reconciled_info`, core -- ver § arriba). No se
puede arreglar del lado de ese método: `l10n_ve_igtf` lo reimplementa desde
cero sin llamar a `super()`, así que cualquier override ahí queda bloqueado.

Solución: parche de `AccountPaymentField` en
`static/src/components/payment_field/payment_field.js`. Detecta la fila
propia por la combinación `partial_id === false && is_exchange === true`
(única: toda fila `is_exchange` nativa de Odoo siempre trae un `partial_id`
real, ver `account/models/account_move.py::_get_all_reconciled_invoice_partials`
del core). No hicieron falta campos nuevos en `account.move`:
`foreign_debit`/`foreign_credit`/`foreign_currency_id` ya son campos reales y
`store=True` en `account.move.line` desde el commit original de esta
feature -- el JS los lee directo por `orm.searchRead` sobre
`account.move.line` (filtrando por `move_id` y `account_id.account_type in
(asset_receivable, liability_payable)`, el mismo patrón de "línea de cierre"
que ya usa `_get_all_reconciled_invoice_partials`), sin pasar por
`account.move` para nada.

Timing sin condición de carrera visible: `getInfo()` es síncrono y se llama
inline desde el template (`t-value="this.getInfo()"`), así que no puede
esperar el RPC. El resultado se guarda en un `useState` cacheado por
`move_id`, poblado desde `onWillStart`/`onWillUpdateProps`. El primer render
sale con el valor por defecto (moneda de compañía, el mismo bug de siempre);
en cuanto el RPC resuelve, escribir en el `useState` reactivo dispara un
re-render que corrige `amount_formatted` -- en la práctica, sin parpadeo
perceptible para el usuario.

**Verificado con datos reales** (DB temporal, factura VEF + pago USD que
dispara el standalone, sin necesidad de navegador): la fila cruda del widget
traía `{'amount': 0.5, 'currency_id': <VEF>}` (mostraría "0,50 Bs.F"); el
`searchRead` que hace el JS sobre esa misma línea devuelve `{'foreign_debit':
0.0, 'foreign_credit': 0.5, 'foreign_currency_id': <USD>}` -- mismo monto
(0.5), moneda corregida a USD ("0,50 $"). DB temporal eliminada al terminar.

## § widget de Pagos en Odoo 20 — bloque propio en moneda alterna

En 20 el núcleo ya no lista las filas `is_exchange` en `content`: las agrupa en `exchange_info` y suma
el `balance` de sus líneas, en la moneda de la compañía. El asiento standalone vale 0 Bs, así que la
factura mostraba «0,00 Bs.F · Ver información sobre el intercambio» y el parche JS de arriba ya no
tenía filas que corregir. Además `l10n_ve_igtf` dejó de reimplementar el compute y llama a `super()`,
así que el arreglo puede vivir del lado del servidor.

`account.move._compute_payments_widget_reconciled_info` saca de `exchange_info` las líneas de cierre
de los asientos standalone y arma `l10n_ve_foreign_exchange_info` (`line_ids`, `exchange_amount` en
moneda alterna con signo positivo para ganancia, `exchange_amount_formatted` y `label`). El parche de
`AccountPaymentField` solo lo pasa a la plantilla, que agrega un renglón debajo del de la moneda de la
compañía con el mismo ícono que abre los apuntes (`action_open_exchange_items`). El JS que volvía a
leer `foreign_debit`/`foreign_credit` se quitó: en 20 ninguna variante del compute produce filas con
`partial_id === false && is_exchange === true`. Pruebas: `test_payments_widget_standalone_*`,
`test_payments_widget_native_exchange_stays_in_exchange_info` y
`test_payments_widget_hides_row_after_standalone_entry_reversed`.

## § Bug de redondeo reportado en producción (motivó `_foreign_exposure_at_residual`)

Caso real: factura de 133,00 VEF reservada a 8,65, liquidada en un solo
partial a 8,79. Con la fórmula VIEJA basada en tasa,
`round(133.00 * (1/8.65 - 1/8.79), 2)` da `0.24` — un centavo distinto del
valor real entre los dos montos fijos y ya redondeados de factura y pago
(`15.38 - 15.13 == 0.25`), porque esa fórmula reinventa el monto a partir de
una tasa en vez de leer los dos números reales que factura y pago ya llevan.
Este es el mismo patrón del caso reportado en producción
(`foreign_debit == 15.37`, `foreign_credit == 15.14`, dando `0.22` en vez de
`0.23`). Cubierto por
`test_full_settlement_with_non_clean_rates_matches_real_reported_amounts_exactly`.
