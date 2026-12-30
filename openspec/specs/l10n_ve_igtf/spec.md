# l10n_ve_igtf

## Purpose

Gestiona los pagos anticipados (cuentas puente de anticipo de clientes y proveedores, widget de anticipos en factura, cruces de anticipo) y la aplicación del Impuesto a las Grandes Transacciones Financieras (IGTF, 3% por defecto) en pagos y facturas, incluyendo su columna en los libros fiscales. Extiende `account.move`, `account.move.line`, `account.payment`, `account.payment.register`, `account.tax`, `account.account`, `account.journal`, `res.partner`, `res.company` y `wizard.accounting.reports`, y define el modelo abstracto `l10n_ve_igtf.utils` y el wizard `move.action.cancel.advance.payment.wizard`. Depende de `l10n_ve_accountant` (moneda alterna, `taxpayer_type`), `l10n_ve_invoice` (libros fiscales, forma libre), `l10n_ve_tax_payer` y `l10n_ve_base`.

## Requirements

### Requirement: Cuentas de anticipo restringidas por tipo

Una cuenta contable con `is_advance_account` activo DEBE (MUST) ser de tipo `asset_current` o `liability_current` (onchange `_onchange_is_advance_account` de `account.account`), y las cuentas de anticipo por defecto de la compañía (`advance_customer_account_id`, `advance_supplier_account_id`) DEBEN (MUST) estar marcadas como cuenta de anticipo (onchange `_onchange_default_igtf_account` de `res.company`, que no valida cuando el contexto trae `install_mode` o `skip_check`).

#### Scenario: Marcar una cuenta por cobrar como anticipo

- **WHEN** se marca `is_advance_account` en una cuenta cuyo tipo no es activo o pasivo corriente
- **THEN** se lanza un error indicando los tipos permitidos

#### Scenario: Cuenta por defecto sin marca

- **WHEN** se configura como cuenta de anticipo de la compañía una cuenta sin `is_advance_account`
- **THEN** se lanza un error de validación

### Requirement: Cuenta destino de los pagos anticipados

Las cuentas de anticipo del partner (`default_advance_customer_account_id` y `default_advance_supplier_account_id`) DEBEN (MUST) ser `company_dependent`: cada empresa guarda su propia cuenta por partner. Cuando un pago tiene `is_advance_payment` activo, `_compute_destination_account_id` DEBE (MUST) asignar como cuenta destino la que `res.partner._get_advance_account` devuelve para la compañía del pago: la cuenta del partner para esa compañía o, si no tiene, la de sus empresas padre, siempre que pertenezca a esa compañía o a una de sus empresas padre; si no, la cuenta de anticipos de la compañía (`advance_customer_account_id` / `advance_supplier_account_id`). Los asientos de IGTF del pago, el asiento por diferencia del asistente de registro de pagos, `check_advance_config` y los cruces de anticipo (incluido el de `l10n_ve_igtf_note_debit`) DEBEN (MUST) usar la misma regla con la compañía del documento. `_check_igtf_apply_improved` DEBE (MUST) considerar solo la cuenta del partner (`_get_partner_advance_account`), sin la de la compañía. Al crear un partner, cada empresa que lo ve (todas si es compartido; las sucursales de su empresa si no) DEBE (MUST) recibir la cuenta indicada en la creación si pertenece a esa empresa o a una de sus empresas padre, y si no, la cuenta de anticipos de esa empresa; si la cuenta se indica vacía, el partner queda sin cuenta en todas. Los campos DEBEN (MUST) tener `check_company`: en una empresa solo se puede elegir una cuenta de esa empresa o de una de sus empresas padre. El formulario del partner NO DEBE (MUST NOT) exigirlos, porque pueden quedar vacíos en una empresa (una sucursal usa la cuenta de su empresa padre). La lectura de la cuenta de las empresas padre DEBE (MUST) funcionar para un usuario que solo tiene acceso a la sucursal.

#### Scenario: Anticipo de cliente

- **WHEN** se marca un pago de cliente como anticipo y el partner tiene una cuenta de anticipo de cliente de la compañía del pago
- **THEN** la cuenta destino del pago es esa cuenta de anticipo

#### Scenario: Contacto compartido con una cuenta distinta en cada empresa

- **WHEN** un contacto compartido tiene una cuenta de anticipo personalizada en cada empresa y cada empresa le hace un anticipo
- **THEN** cada pago toma la cuenta personalizada de su empresa, y cambiar la de una empresa no cambia la de la otra

#### Scenario: Contacto con la cuenta de otra empresa del grupo

- **WHEN** una empresa hace un anticipo (de cliente o de proveedor) a un contacto cuya cuenta para esa empresa no le pertenece, o que no tiene cuenta para ella
- **THEN** la cuenta destino es la cuenta de anticipos de la empresa del pago y el pago se guarda sin error de cruce entre empresas

#### Scenario: Sucursal

- **WHEN** una sucursal sin cuenta propia en el contacto hace un anticipo a un contacto que tiene cuenta para su empresa padre
- **THEN** la cuenta destino es la cuenta de la empresa padre

#### Scenario: Contacto sin cuenta de anticipo

- **WHEN** el contacto no tiene cuenta de anticipo para la empresa ni para sus empresas padre
- **THEN** el anticipo usa la cuenta de anticipos de la compañía y el IGTF no se aplica por `_check_igtf_apply_improved`

#### Scenario: Contacto compartido nuevo usado desde otra empresa

- **GIVEN** dos empresas con cuentas de anticipo, ambas contribuyentes especiales
- **WHEN** se crea un contacto compartido en la primera y se le factura o paga desde la segunda
- **THEN** en la segunda el contacto tiene la cuenta de anticipos de esa empresa y el IGTF se aplica

#### Scenario: Contacto nuevo creado sin cuenta de anticipo

- **WHEN** se crea un contacto compartido con las cuentas de anticipo vacías
- **THEN** no tiene cuenta en ninguna empresa y el IGTF no se aplica en ninguna

#### Scenario: Usuario que solo tiene la sucursal

- **WHEN** un usuario con acceso solo a la sucursal hace un anticipo a un contacto que no tiene cuenta en la sucursal y sí en la empresa padre
- **THEN** el anticipo toma la cuenta de la empresa padre sin error de acceso a empresas no permitidas

#### Scenario: Cuenta de otra empresa en el contacto

- **WHEN** en una empresa se elige para el contacto una cuenta de anticipo de otra empresa que no es su empresa padre
- **THEN** Odoo no permite guardarla

#### Scenario: Contacto sin cuenta en la empresa

- **WHEN** se abre en una empresa un contacto que no tiene cuenta de anticipo en ella
- **THEN** el formulario permite guardar otros cambios sin elegir una cuenta

### Requirement: Validación de la cuenta destino según el tipo de pago

El constraint `_check_advance_payment_account` de `account.payment` DEBE (MUST) exigir: en anticipos de proveedor una cuenta `asset_current` con `is_advance_account`; en anticipos de cliente una cuenta `liability_current` con `is_advance_account`; y en pagos estándar prohibir cuentas de anticipo y exigir tipos `asset_receivable` o `liability_payable`. La validación se omite cuando el pago no tiene cuenta destino y cuando el contexto trae `install_mode` o `skip_check`, y el error se lanza como `UserError`.

#### Scenario: Anticipo de cliente con cuenta incorrecta

- **WHEN** un pago anticipado de cliente usa una cuenta que no es pasivo corriente de anticipo
- **THEN** se lanza un error indicando el tipo de cuenta requerido

#### Scenario: Pago estándar con cuenta de anticipo

- **WHEN** un pago sin marca de anticipo usa una cuenta con `is_advance_account`
- **THEN** se lanza un error pidiendo desmarcar el anticipo o cambiar la cuenta

#### Scenario: Carga de datos con contexto de instalación

- **WHEN** se escribe un pago con `install_mode` o `skip_check` en el contexto
- **THEN** el constraint no valida la cuenta destino

### Requirement: Diarios IGTF con moneda extranjera obligatoria

Un diario con `is_igtf` activo DEBE (MUST) tener moneda asignada y distinta de VEF (onchange `_check_igtf_currency` de `account.journal`).

#### Scenario: Diario IGTF en bolívares

- **WHEN** se marca `is_igtf` en un diario con moneda VEF o sin moneda
- **THEN** se lanza un error exigiendo una moneda extranjera

### Requirement: El pago con diario IGTF en el formulario es un anticipo

En el formulario de pago, elegir un diario IGTF DEBE (MUST) marcar `is_advance_payment` (onchange `_onchange_journal_id` de `account.payment`), sin rechazar el diario, y la marca DEBE (MUST) quedar de solo lectura mientras el diario sea IGTF. Si el pago ya tiene contacto y la cuenta destino no es de anticipo, DEBE (MUST) lanzarse un error que pida configurar una cuenta de anticipo en el contacto o en los ajustes de contabilidad. Esta regla es solo del formulario: el asistente de registro de pagos (`account.payment.register`) NO DEBE (MUST NOT) cambiar, y sus pagos con diario IGTF siguen siendo pagos normales.

#### Scenario: Elegir un diario IGTF

- **WHEN** en un pago de cliente o de proveedor con contacto se selecciona un diario IGTF y hay cuenta de anticipo
- **THEN** `is_advance_payment` queda marcado y bloqueado, y la cuenta destino es la de anticipo

#### Scenario: Diario elegido antes que el contacto

- **WHEN** se selecciona un diario IGTF y después el contacto
- **THEN** el pago se guarda como anticipo con la cuenta de anticipo del contacto

#### Scenario: Cambio a un diario sin IGTF

- **WHEN** se cambia el diario IGTF por uno sin IGTF
- **THEN** `is_advance_payment` sigue marcado pero vuelve a ser editable

#### Scenario: Sin cuenta de anticipo

- **WHEN** se selecciona un diario IGTF en un pago cuyo contacto no tiene cuenta de anticipo, ni la compañía
- **THEN** se lanza un error que pide configurar una cuenta de anticipo

#### Scenario: Pago desde la factura

- **WHEN** se registra con un diario IGTF el pago de una factura desde el asistente
- **THEN** el pago creado no es anticipo y no usa la cuenta de anticipo

### Requirement: Duplicado de pagos con diario IGTF

Al duplicar un pago normal cuyo diario es IGTF, el duplicado DEBE (MUST) salir marcado como anticipo y con la cuenta destino de anticipo (`copy_data` de `account.payment`), tomada con la regla de `res.partner._get_advance_account` para la compañía del pago: la del contacto o sus empresas padre y, si no hay, la de la compañía. Si no existe ninguna, el duplicado DEBE (MUST) quedar como el original, para no impedir duplicar. El original no cambia, y un valor de `is_advance_payment` pasado en `default` se respeta.

#### Scenario: Duplicar un pago creado desde la factura

- **WHEN** se duplica un pago normal con diario IGTF y hay cuenta de anticipo
- **THEN** el duplicado es un anticipo con la cuenta de anticipo y, al publicarlo, no lleva líneas de IGTF

#### Scenario: Duplicar sin cuenta de anticipo

- **WHEN** se duplica un pago normal con diario IGTF y ni el contacto ni la compañía tienen cuenta de anticipo
- **THEN** el duplicado queda sin marca de anticipo y con la misma cuenta destino del original

### Requirement: Aplicabilidad del IGTF según tipo de contribuyente

`_check_igtf_apply_improved` de `res.partner` DEBE (MUST) determinar si aplica IGTF: en documentos de venta (`out_invoice`/`out_refund`) aplica cuando la compañía es contribuyente `special` o `formal` y el partner tiene cuenta de anticipo de cliente; en documentos de compra (`in_invoice`/`in_refund`) aplica cuando el `taxpayer_type` del proveedor es `special` o `formal` y el partner tiene cuenta de anticipo de proveedor; en cualquier otro caso no aplica.

#### Scenario: Venta de compañía contribuyente especial

- **WHEN** se evalúa una factura de cliente y la compañía es contribuyente especial
- **THEN** el método devuelve verdadero si el partner tiene cuenta de anticipo de cliente

#### Scenario: Compra a proveedor ordinario

- **WHEN** se evalúa una factura de proveedor cuyo `taxpayer_type` es `ordinary`
- **THEN** el método devuelve falso y no se aplica IGTF

### Requirement: Porcentaje de IGTF configurable por compañía

La compañía DEBE (MUST) definir el porcentaje del IGTF en `igtf_percentage` (por defecto 3.00) junto con las cuentas de IGTF de cliente (`customer_account_igtf_id`, pasivo corriente) y de proveedor (`supplier_account_igtf_id`, gasto) y el diario de cruces `advance_payment_igtf_journal_id`, todos editables desde `res.config.settings`.

#### Scenario: Cambio del porcentaje

- **WHEN** un administrador cambia el porcentaje de IGTF en ajustes
- **THEN** los nuevos cálculos de IGTF usan ese porcentaje

### Requirement: Fórmula de cálculo del IGTF por pago

`calculate_igtf_for_payment` de `l10n_ve_igtf.utils` DEBE (MUST) calcular el IGTF como el mínimo entre el monto pagado y la deuda residual de la factura (ambos convertidos a moneda de la compañía a la fecha del pago, o a la fecha de la factura cuando el pago no es indexado, según el parámetro `indexed_default`) multiplicado por `igtf_percentage/100`, topado por el IGTF restante de la factura (`igtf_top_aply - alter_bi_igtf`); devuelve 0 cuando ese restante es exactamente cero, cuando el tope iguala el residual convertido (con IGTF no nulo) o cuando el IGTF calculado supera el tope, y convierte el resultado desde la moneda de la compañía a la moneda del pago salvo que se pida la base (`base=True`).

#### Scenario: Pago parcial en divisa

- **WHEN** se paga en divisa una porción de una factura sin IGTF previo
- **THEN** el IGTF es el monto pagado (convertido) por el porcentaje de la compañía, expresado en la moneda del pago

#### Scenario: Tope de IGTF consumido

- **WHEN** el IGTF acumulado de la factura (`alter_bi_igtf`) iguala exactamente el tope (`igtf_top_aply`)
- **THEN** el cálculo devuelve 0 y no se genera más IGTF

#### Scenario: Pago no indexado

- **WHEN** el cálculo se invoca con `indexed_default` falso
- **THEN** las conversiones a la moneda de la compañía usan la tasa de la fecha de la factura y no la del pago

### Requirement: Detección del IGTF en el wizard de pagos

El campo `is_igtf` del wizard `account.payment.register` DEBE (MUST) activarse solo cuando el diario del pago tiene `is_igtf`, el partner aplica IGTF según `_check_igtf_apply_improved`, la moneda del wizard no es VEF, la factura no es una nota de débito (`debit_origin_id`) y su diario no es de compra internacional.

#### Scenario: Pago en divisa a factura ordinaria

- **WHEN** se abre el wizard con diario IGTF sobre una factura de cliente aplicable en moneda distinta de VEF
- **THEN** `is_igtf` y `is_igtf_on_foreign_exchange` quedan activos

#### Scenario: Factura de compra internacional

- **WHEN** la factura pertenece al diario de compra internacional
- **THEN** `is_igtf` permanece falso aunque el diario del pago sea IGTF

### Requirement: El monto del wizard incluye el IGTF

Cuando `is_igtf` está activo, `_compute_amount` del wizard DEBE (MUST) fijar `amount` como el monto por defecto a pagar más el IGTF calculado, exponiendo el IGTF en `igtf_amount`/`igtf_to_show` y el monto sin IGTF en `amount_without_difference`; si el usuario edita el monto, el IGTF se recalcula sobre el monto introducido y la diferencia de pago (`payment_difference`) se calcula contra el monto efectivo (monto menos IGTF).

#### Scenario: Apertura del wizard con IGTF

- **WHEN** el wizard se abre con IGTF aplicable
- **THEN** `amount` es el residual por defecto más el IGTF y `amount_without_difference` es el residual sin IGTF

#### Scenario: Edición manual del monto

- **WHEN** el usuario cambia el monto del pago
- **THEN** el IGTF se recalcula sobre el nuevo monto y `payment_difference` compara el monto efectivo contra lo adeudado

### Requirement: Exclusión de diarios IGTF en la selección por defecto

`_compute_journal_id` y `_get_batch_journal` del wizard DEBEN (MUST) excluir los diarios con `is_igtf` al proponer el diario por defecto del pago, de modo que un diario IGTF solo se use por selección explícita del usuario.

#### Scenario: Apertura del wizard

- **WHEN** el wizard busca el diario por defecto
- **THEN** los diarios marcados `is_igtf` no se proponen automáticamente

### Requirement: Línea contable de IGTF en el asiento del pago

Al generar las líneas del pago (`_prepare_move_line_default_vals`), un pago creado desde el wizard (`payment_from_wizard`) con `igtf_percentage` distinto de cero e `igtf_amount` mayor que cero DEBE (MUST) agregar una línea "IGTF" contra la cuenta IGTF de la compañía (`customer_account_igtf_id` o `supplier_account_igtf_id` según `partner_type`, con error si no está configurada), ajustando la contrapartida por cobrar/pagar para separar la porción del impuesto y recalculando la línea de write-off cuando existe; la línea no se genera cuando alguna factura origen pertenece al diario de compra internacional, ni en flujos con contexto `from_pos`, ni cuando las líneas ya incluyen una sobre la cuenta de anticipo del partner.

#### Scenario: Pago de cliente con IGTF

- **WHEN** se crea desde el wizard un pago entrante con IGTF calculado
- **THEN** el asiento del pago incluye una línea "IGTF" al crédito por la porción del impuesto contra la cuenta IGTF de clientes

#### Scenario: Cuenta IGTF sin configurar

- **WHEN** se genera la línea de IGTF sin cuenta IGTF configurada en la compañía
- **THEN** se lanza un error pidiendo asignarla en los ajustes

#### Scenario: Factura de importación

- **WHEN** las facturas origen del pago pertenecen a un diario de compra internacional
- **THEN** el asiento del pago no incluye línea de IGTF

### Requirement: Ajuste de balances en pagos del wizard sin IGTF

Para un pago creado desde el wizard (`payment_from_wizard`) cuyo `igtf_amount` es cero o negativo, `_prepare_move_line_default_vals` DEBE (MUST) forzar la cuadratura contra el residual real de las facturas origen: cuando el pago trae líneas de write-off y el asiento tiene al menos tres líneas, `_fix_writeoff_balance` fija el balance de la contrapartida (`vals[1]`) en el negativo del residual firmado de las facturas origen (`-amount_residual_signed`), recalcula su `amount_currency` desde ese balance y absorbe la diferencia en la línea de write-off (`vals[2]`); cuando no hay write-off, y siempre que la diferencia entre ese residual y el balance de la línea de liquidez no supere 0,1, todas las facturas origen tengan la misma fecha de documento y esa fecha coincida con la del pago, fija los balances de las dos primeras líneas en ±`amount_residual_signed` según el `payment_type` (liquidez positiva y contrapartida negativa en pagos `inbound`; al revés en `outbound`), de modo que el balance conserve el signo de `amount_currency` también al pagar notas de crédito (NC de cliente = pago `outbound`, NC de proveedor = pago `inbound`).

#### Scenario: Pago con write-off sin IGTF

- **WHEN** se crea desde el wizard un pago sin IGTF con línea de write-off cuyo balance de contrapartida difiere del residual de la factura
- **THEN** la contrapartida queda por el residual en moneda de la compañía y el write-off absorbe la diferencia

#### Scenario: Pago exacto en la fecha de la factura

- **WHEN** un pago sin IGTF ni write-off cancela una única factura cuya fecha de documento es la del pago y la diferencia de conversión es menor o igual a 0,1
- **THEN** los balances de liquidez y contrapartida se fijan en el residual de la factura con los signos correspondientes al tipo de pago

#### Scenario: Reembolso de una nota de crédito de cliente sin IGTF

- **WHEN** se paga desde el wizard, en un diario sin IGTF, una nota de crédito de cliente cuya fecha es la del pago (pago `outbound` con `partner_type` cliente)
- **THEN** la línea de liquidez queda al haber y la contrapartida al debe, y en cada línea `balance` y `amount_currency` conservan el mismo signo, por lo que el asiento no viola `account_move_line_check_amount_currency_balance_sign`

#### Scenario: Reembolso de una nota de crédito de proveedor

- **WHEN** se paga desde el wizard una nota de crédito de proveedor cuya fecha es la del pago (pago `inbound` con `partner_type` proveedor)
- **THEN** la línea de liquidez queda al debe y la contrapartida al haber, con `balance` y `amount_currency` del mismo signo

### Requirement: Base imponible del IGTF acumulada en la factura

`compute_bi_igtf` de `account.move` DEBE (MUST) mantener por factura: `igtf_top_aply` (tope = `amount_total_signed` por el porcentaje, menos el porcentaje de IGTF de los importes conciliados por pagos sin línea de IGTF), `bi_igtf` (base imponible acumulada de los pagos con IGTF conciliados, limitada a `amount_total_signed`), `alter_bi_igtf` (IGTF acumulado aplicado) y `foreign_bi_igtf` (base convertida a la moneda del documento, limitada a `amount_total`), recorriendo los asientos de pago conciliados y sus conciliaciones parciales -- derivados directamente de `matched_debit_ids`/`matched_credit_ids` sobre las líneas conciliables (no del Many2many computado `reconciled_lines_ids`, que dispara el `Field.write()` completo al escribirse y puede producir `RecursionError` en cadenas de `super()` profundas, ver ticket 14119, PR #1163). El cálculo solo se ejecuta cuando `_igtf_base_is_computable()` devuelve verdadero. Por defecto (ticket 16785), cuando el residual del documento es distinto de cero, o cuando está publicado, no está en `reversed` y tiene líneas conciliables con conciliaciones parciales; en cualquier otro caso los cuatro campos quedan en cero. `payment_state` no sirve de compuerta porque Odoo lo recalcula antes o después de `bi_igtf` según el orden de recálculo. Los módulos que cubren documentos que ese criterio deja fuera sobrescriben el gancho (`l10n_ve_pos_igtf`: la NC del PdV en `reversed`).

Ese derivado DEBE (MUST) resolverse con `.sudo()` antes de leer las líneas del asiento de pago contraparte: a diferencia de `reconciled_lines_ids` (núcleo), que filtra sus contrapartes con `_filtered_access('read')` antes de devolverlas, `matched_debit_ids`/`matched_credit_ids` no aplica ese mismo filtro -- sin `.sudo()`, este compute ALMACENADO (`store=True`) lanzaría `AccessError` en cuanto el usuario actual no tenga permiso de lectura sobre la contraparte (ej. un pago en OTRA compañía), en vez de simplemente omitir esa línea como hacía el comportamiento anterior.

#### Scenario: Gancho de aplicabilidad

- **WHEN** `compute_bi_igtf` evalúa un documento
- **THEN** consulta `_igtf_base_is_computable()`, que por defecto decide con el residual y con las conciliaciones ya escritas, no con `payment_state`
- **AND** un módulo puede ampliar el criterio sin cambiar el comportamiento contable general

#### Scenario: Factura pagada con IGTF

- **WHEN** una factura tiene un pago conciliado cuyo asiento contiene línea de IGTF
- **THEN** `bi_igtf` acumula la base del pago, `alter_bi_igtf` acumula el IGTF y ninguno supera los topes de la factura

#### Scenario: Pago sin IGTF

- **WHEN** el pago conciliado no tiene línea de IGTF
- **THEN** el tope `igtf_top_aply` se reduce en el porcentaje de IGTF del importe conciliado por ese pago

#### Scenario: Documento sin residual y sin pagos

- **WHEN** el documento tiene residual cero y no está publicado, está en `reversed` o no tiene conciliaciones
- **THEN** `igtf_top_aply`, `bi_igtf`, `alter_bi_igtf` y `foreign_bi_igtf` quedan en cero

#### Scenario: Pago conciliado en una compañía sin acceso de lectura para el usuario actual

- **GIVEN** una factura conciliada contra un pago cuyo asiento vive en una compañía a la que el usuario actual no tiene acceso de lectura
- **WHEN** se recomputa `compute_bi_igtf` para esa factura
- **THEN** el cálculo se completa sin `AccessError`, incluyendo ese pago en la base imponible

**Decisión sobre bases ya instaladas (sin recompute retroactivo):** cuando la fórmula de este compute cambió (PR #1163, del derivado por `reconciled_lines_ids` al de `matched_debit_ids`/`matched_credit_ids`), NO se agregó ningún script de migración para forzar el recálculo de los 4 campos en facturas ya cerradas de bases existentes -- decisión CONFIRMADA con el responsable del ticket. Los 4 campos son `@api.depends('amount_residual')`, así que cualquier factura que vuelva a tocarse (nueva conciliación, romper una existente) recomputa sola con la fórmula nueva; una factura cerrada que nadie vuelve a tocar conserva su base imponible tal como quedó reportada en su momento -- alterar en silencio la base imponible de un período fiscal ya declarado sería peor que la inconsistencia entre facturas viejas y nuevas en la misma base.

**Desde el ticket 16785** el guard ya no usa `payment_state` como compuerta (`_igtf_base_is_computable`) y `payment_state` está en el `@api.depends`; el párrafo siguiente queda como antecedente.

El propio compute también lee `rec.payment_state` en su guard (`if abs(rec.amount_residual) > 0 or rec.payment_state in ['paid','in_payment']`), campo que NO está en el `@api.depends` -- estructuralmente, un cambio de `payment_state` sin un cambio acompañante de `amount_residual` no dispara el recompute por sí solo. Investigado (`l10n_ve_exchange_difference`, Requirement "Corrección de `payment_state`...") si esto era explotable en la práctica -- vía el único caso real donde `payment_state` se corrige DESPUÉS de que el núcleo lo calculó mal (factura cerrada por anticipo + NC de diferencial, sin pago real de por medio) -- y NO lo es, por dos razones independientes: (1) el acceso a un campo marcado "por computar" en Odoo siempre dispara su cómputo completo de forma síncrona antes de devolver el valor, así que no hay forma de leer un `payment_state` a medio corregir vía la API de campos; y (2) en ese mismo escenario (cero pagos reales en todo el historial de conciliación), la fórmula de este compute tampoco encuentra ningún pago real del cual sacar base imponible, así que da 0 de todas formas, con o sin `payment_state` corregido -- no hay base real que una lectura obsoleta pudiera perder. Confirmado con test (`test_invoice_closed_by_advance_cross_and_note_does_not_end_up_reversed`, `l10n_ve_exchange_difference`). La ausencia de `payment_state` en el `@api.depends` sigue siendo una simplificación de la decisión de arriba, no una garantía separada -- pero no hay hoy un escenario conocido donde importe.

### Requirement: Bloque IGTF en el resumen de impuestos

`_get_tax_totals_summary` de `account.tax` DEBE (MUST) agregar al resumen la clave `igtf` con: `apply_igtf` (verdadero solo cuando `bi_igtf > 0`), `igtf_show` (verdadero cuando el importe es solo sugerido), el nombre con el porcentaje, y la base y el monto del IGTF en moneda del documento y de la compañía con sus formatos; cuando `bi_igtf` es cero la base usada es el total del documento, de modo que el bloque reporta un IGTF sugerido en lugar de cero. En la raíz del resumen (no dentro de `igtf`) DEBE (MUST) agregar `amount_total_igtf` / `foreign_amount_total_igtf` con sus versiones formateadas. Para `out_invoice` agrega además el bloque `igtf_free_form` con el IGTF calculado sobre el total de la factura y el flag `show_igtf_suggested_account_move` de la compañía, que se expone como dato del bloque y no condiciona su creación.

#### Scenario: Factura con IGTF aplicado

- **WHEN** una factura tiene `bi_igtf` mayor que cero
- **THEN** `tax_totals['igtf']` reporta `apply_igtf` verdadero con la base real acumulada y el monto del impuesto

#### Scenario: Factura de venta sin pagos

- **WHEN** la factura de cliente no tiene IGTF aplicado
- **THEN** `tax_totals['igtf']` reporta `apply_igtf` falso con la base igual al total de la factura y el bloque `igtf_free_form` sugiere el IGTF sobre ese total

El widget `TaxVesTotalsField` (`static/src/components/tax_totals.xml`, usado cuando el documento se opera en moneda de la compañía) DEBE (MUST) renderizar en la fila "IGTF(sugerido)" el monto `totals.igtf.foreign_igtf_amount` (el porcentaje ya aplicado sobre la base), nunca `totals.igtf.foreign_igtf_base_amount` (la base/total del documento) -- ambas claves conviven en el mismo dict y son fáciles de confundir al extender la plantilla.

#### Scenario: IGTF sugerido en la vista de moneda de la compañía

- **WHEN** se muestra el bloque de totales de una factura en moneda de la compañía con `igtf_show` verdadero
- **THEN** la fila "IGTF(sugerido)" muestra el 3% de la base (`foreign_igtf_amount`), no el total de la factura (`foreign_igtf_base_amount`)

### Requirement: Widget de anticipos pendientes en la factura

Las facturas publicadas con estado de pago `not_paid` o `partial` DEBEN (MUST) exponer en `invoice_outstanding_credits_debits_widget_advance_payment` las líneas no conciliadas del partner comercial cuyo saldo tenga el signo contrario al documento, buscadas sobre las cuentas por cobrar/pagar de la propia factura más las cuentas de anticipo del tipo que corresponde al `move_type` (`liability_current` para `out_invoice` e `in_refund`; `asset_current` para el resto), y conservando solo las líneas que llevan `payment_id_advance` o que están en una cuenta de anticipo y nacen de un pago (la línea tiene `payment_id` o `payment_id_advance`, o su asiento tiene `origin_payment_id`, `origin_payment_advanced_payment_id` o `is_advance_move`), con el monto residual convertido a la moneda de la factura. Una línea de un asiento manual en una cuenta de anticipo, sin pago de origen, NO DEBE (MUST NOT) ofrecerse. El widget estándar de créditos pendientes DEBE (MUST) excluir las líneas de anticipo y los asientos de cruce (`is_advance_move`), y `invoice_has_outstanding` considera ambos widgets. La conversión respeta `keep_alter_value_vef` del pago: los pagos en VEF con la marca («Conservar monto alterno histórico») se convierten desde `amount_residual` a la fecha del pago (alterno histórico), y sin la marca desde `amount_residual_currency` a la fecha mayor entre la «Fecha de tasa» de la factura y el pago; cuando la línea ya está en la moneda de la factura se usa `amount_residual_currency` sin conversión.

#### Scenario: Factura con anticipo disponible

- **WHEN** el partner tiene un anticipo publicado sin conciliar y la factura está publicada con saldo
- **THEN** el widget de anticipos lista la línea con su monto convertido a la moneda de la factura

#### Scenario: Pago VEF con revalorización

- **WHEN** un anticipo en VEF tiene `keep_alter_value_vef` activo
- **THEN** su monto en el widget se convierte desde el residual en VEF con la tasa de la fecha del pago (alterno histórico)

#### Scenario: Asiento manual en una cuenta de anticipo

- **WHEN** el contacto de la factura tiene un asiento manual publicado, sin pago, en una cuenta de anticipo, y además un anticipo real publicado sin conciliar
- **THEN** el widget de anticipos lista la línea del anticipo real y no la del asiento manual

### Requirement: Cruce de anticipo al aplicarlo a una factura

Al aplicar un anticipo desde el widget (`js_assign_outstanding_line` sobre una línea cuyo asiento es de anticipo: `is_advance_move`, con `origin_payment_advanced_payment_id`, o cuyo pago origen tiene `is_advance_payment`), el sistema DEBE (MUST) crear un asiento de cruce ("CRUCE DE ANTICIPO") en el diario `advance_payment_igtf_journal_id` de la compañía activa, con una línea en la cuenta de anticipo y su contrapartida en la cuenta por cobrar/pagar de la factura por el mínimo entre el residual de la factura y el anticipo disponible según el widget, fechado en la fecha de conversión del widget (o en la fecha del pago cuando el pago tiene `keep_alter_value_vef`), publicarlo y conciliarlo doblemente: las líneas de anticipo contra el pago original y las líneas por cobrar/pagar contra la factura (`_reconcile_move_with_payment_difference`). DEBE (MUST) agregar la línea "IGTF" solo cuando el diario del pago es IGTF, el partner aplica IGTF según `_check_igtf_apply_improved`, el diario de la factura no es de compra internacional y el IGTF calculado con `calculate_igtf_for_payment` es mayor que cero; en ese caso, si el anticipo disponible alcanza, la base aplicada se incrementa con el IGTF convertido a la moneda del documento.

Como esta conciliación se arma a mano sobre `account.move` propios (nunca un `account.payment` real), `_reconcile_move_with_payment_difference` DEBE (MUST), justo después de conciliar las líneas por cobrar/pagar, forzar el recálculo perezoso (`env.add_to_compute`) de `payment_state` en la factura -- sin esto, `payment_state` puede quedar con el valor que tenía ANTES del cruce (ej. `partial` aunque `amount_residual` ya diera 0.0) en vez de recalcularse a `paid`, porque el flujo no pasa por el camino estándar de pagos que dispara ese recálculo de forma natural.

#### Scenario: Aplicación de anticipo simple

- **WHEN** se aplica un anticipo sin IGTF a una factura con saldo
- **THEN** se crea y publica un asiento de cruce por el monto aplicado y la factura queda conciliada por esa porción

#### Scenario: Cruce de anticipo que salda la factura actualiza payment_state

- **GIVEN** una factura con residual pendiente
- **WHEN** se aplica un anticipo que salda la factura por completo (`_reconcile_move_with_payment_difference`)
- **THEN** `payment_state` de la factura queda en `paid`, no en el valor que tenía antes del cruce

#### Scenario: Anticipo con IGTF

- **WHEN** el pago de anticipo proviene de un diario IGTF, el partner aplica IGTF y el diario de la factura no es de compra internacional
- **THEN** el asiento de cruce incluye una línea "IGTF" contra la cuenta IGTF correspondiente y la contrapartida ajustada

#### Scenario: Anticipo aplicado a una importación

- **WHEN** la factura pertenece a un diario con `is_purchase_international`
- **THEN** el asiento de cruce se crea sin línea de IGTF

#### Scenario: Anticipo agotado

- **WHEN** el monto disponible del anticipo para la factura es cero
- **THEN** se lanza un error indicando que no se encontró el monto de anticipo a aplicar

### Requirement: Desaplicación de pagos y anticipos

`js_remove_outstanding_partial` DEBE (MUST): cuando la conciliación pertenece al asiento de un pago con cruces de anticipo activos (`advanced_move_ids` no cancelados) y ese asiento es el del propio pago, abrir el wizard `move.action.cancel.advance.payment.wizard` en lugar de desconciliar directamente; cuando el asiento es el de un cruce, ejecutar `remove_igtf_from_account_move` y luego desconciliar, cancelar y desvincular ese cruce (`cancel_advance_payment_transaction`); en el resto de casos ejecutar `remove_igtf_from_account_move` y, si este no actuó, delegar en el comportamiento nativo.

`remove_igtf_from_account_move` DEBE (MUST) pasar el asiento del pago a borrador, eliminar su línea IGTF trasladando el importe a la contrapartida por cobrar/pagar (reclasificada a la cuenta de anticipo del partner cuando la cuenta destino del pago no era de anticipo), marcar el pago como anticipo con `igtf_amount` 0, y finalmente volver a publicar el asiento —salvo que el asiento tenga `origin_payment_advanced_payment_id`, caso en el que se desvincula de `advanced_move_ids` y se cancela en lugar de publicarse—. Los pagos en la moneda VEF sin `origin_payment_advanced_payment_id` quedan fuera de este proceso y se desconcilian por el flujo nativo.

#### Scenario: Quitar un pago con cruces activos

- **WHEN** se desaplica desde la factura el pago origen de cruces de anticipo no cancelados
- **THEN** se abre el wizard de cancelación de anticipos en lugar de desconciliar

#### Scenario: Quitar un pago en divisa con IGTF

- **WHEN** se desaplica un pago en divisa cuyo asiento tiene línea IGTF
- **THEN** la línea IGTF se elimina, su importe se reintegra a la contrapartida sobre la cuenta de anticipo y el pago queda como anticipo disponible

#### Scenario: Quitar un pago en VEF sin cruces

- **WHEN** se desaplica un pago en VEF cuyo asiento no proviene de un cruce de anticipo
- **THEN** no se altera el asiento del pago y la conciliación se elimina por el flujo nativo

#### Scenario: Desconciliar un cruce de anticipo actualiza payment_state

- **GIVEN** una factura conciliada por completo (o parcialmente) contra un cruce de anticipo
- **WHEN** se desconcilia ese cruce (`js_remove_outstanding_partial` / `cancel_advance_payment_transaction`, que delega en `account.partial.reconcile.unlink()`)
- **THEN** `payment_state` de la factura vuelve a `not_paid`, no queda congelado en `paid`/`partial`

### Requirement: Reaplicación de anticipo con IGTF cierra sin residuo

Cuando se desconcilia un pago con IGTF sobre una factura y luego se reaplica el anticipo resultante sobre esa misma factura, el sistema DEBE (MUST) reconocer el asiento "CRUCE DE ANTICIPO" como un pago real al decidir la tasa de conciliación (no la tasa de la fecha de la factura), y DEBE (MUST) absorber el IGTF con el sobrante del anticipo en vez de recortarlo de la línea de cuentas por cobrar/pagar, sin importar si hay o no brecha de fecha entre la factura y el pago original.

En consecuencia, la factura DEBE (MUST) cerrar en estado "pagada" con `amount_residual` en cero tras la reaplicación, sin generar un diferencial cambiario ni un residuo que no corresponda a una diferencia real de pago.

Adicionalmente, un pago que liquida el TOTAL de una factura en una moneda distinta a la de la compañía NO DEBE (MUST NOT) generar un asiento de diferencial cambiario cuando la única causa es el redondeo de la moneda de pago a su propia precisión (no una pérdida/ganancia cambiaria real).

#### Scenario: Reaplicar un anticipo con brecha de tasa entre factura y pago

- **WHEN** una factura en VEF se paga en USD con una fecha de pago distinta a la fecha de factura, se desconcilia el pago y se reaplica el mismo anticipo sobre la misma factura
- **THEN** la factura queda "pagada" con `amount_residual` en 0,00, sin el diferencial cambiario ficticio ni el residuo del tamaño del IGTF

#### Scenario: Pago completo sin brecha de fecha

- **WHEN** una factura en VEF se paga en su totalidad en USD, con o sin diferencia de tasa entre la fecha de la factura y la del pago
- **THEN** no se genera ningún asiento de diferencial cambiario espurio, y la factura cierra pagada

#### Scenario: Pago parcial, subpago o sobrepago genuinos

- **WHEN** el monto pagado difiere del residual de la factura por una cantidad que NO es un artefacto de redondeo de centavos (un pago a mitad de camino, un subpago o un sobrepago deliberados)
- **THEN** la factura refleja ese estado real ('partial' o el sobrante como anticipo/vuelto), sin que la comparación de tolerancia lo confunda con redondeo

#### Scenario: Cantidad decimal y precio de alta precisión

- **WHEN** la factura tiene una línea con cantidad decimal y precio unitario con más de 2 decimales
- **THEN** los tres comportamientos anteriores se sostienen igual que con montos "redondos"

### Requirement: Wizard de cancelación de cruces de anticipo

`move.action.cancel.advance.payment.wizard.action_confirm` DEBE (MUST) desconciliar y cancelar cada asiento de cruce seleccionado, desvincularlo del pago (`advanced_move_ids` y `origin_payment_advanced_payment_id`), y luego quitar el IGTF del asiento del pago original desconciliándolo; `action_cancel` cierra el wizard sin cambios. Igualmente, `action_cancel` y `action_draft` de un pago con cruces activos DEBEN (MUST) abrir este wizard antes de proceder.

#### Scenario: Confirmación del wizard

- **WHEN** el usuario confirma la cancelación de los cruces
- **THEN** los asientos de cruce quedan cancelados, desvinculados del pago, y el pago queda sin línea IGTF y desconciliado

#### Scenario: Cancelar un pago con anticipos aplicados

- **WHEN** se cancela un pago que tiene asientos de cruce activos
- **THEN** se abre el wizard de cancelación en lugar de cancelar directamente

### Requirement: Asiento de remanente por pago en divisa con excedente

Tras crear pagos con IGTF desde el wizard (`_create_payments`), cuando el monto del pago supera lo adeudado más el IGTF y el manejo de la diferencia no es `reconcile`, el sistema DEBE (MUST) crear y publicar un asiento "RESTANTE DE PAGO EN DIVISA (nombre del pago)" en el diario de cruces (`advance_payment_igtf_journal_id` de la compañía activa) marcado con `is_advance_move` y `origin_payment_advanced_payment_id`, cuyo importe es el residual de la línea por cobrar/pagar del pago (no la diferencia calculada) y que traslada ese residual a la cuenta de anticipo del partner, registrarlo en `advanced_move_ids` y conciliarlo con esa línea del pago, igual para clientes y proveedores. El signo del asiento sale de la línea abierta del pago. El asiento no se crea cuando ese residual es cero. Cuando algo más debe cobrarse todavía del asiento del pago (`_l10n_ve_defers_payment_surplus`), el asiento de remanente se crea después, solo por lo que quede.

#### Scenario: Pago mayor a la deuda

- **WHEN** un pago con IGTF excede el total adeudado y la diferencia se mantiene abierta
- **THEN** se publica el asiento de remanente por el residual de la contrapartida del pago contra la cuenta de anticipo del partner y queda vinculado en `advanced_move_ids`

#### Scenario: Contrapartida del pago sin residual

- **WHEN** la línea por cobrar/pagar del pago no tiene residual
- **THEN** no se crea ningún asiento de remanente

### Requirement: Registro de pagos multi-factura homogéneo

`action_register_payment` de `account.move.line` DEBE (MUST) rechazar la selección cuando las líneas pertenecen a más de un partner, a más de una moneda o a más de una compañía.

#### Scenario: Facturas de dos clientes

- **WHEN** se registran pagos sobre facturas de partners distintos
- **THEN** se lanza un error pidiendo seleccionar facturas de un solo contacto

#### Scenario: Facturas en monedas distintas

- **WHEN** las facturas seleccionadas tienen monedas diferentes
- **THEN** se lanza un error indicando que deben tener la misma moneda

### Requirement: Pasar a borrador desconcilia el asiento

`button_draft` de `account.move` DEBE (MUST) eliminar las líneas analíticas y remover todas las conciliaciones de las líneas del asiento antes de devolverlo a borrador.

#### Scenario: Factura conciliada a borrador

- **WHEN** se pasa a borrador una factura con pagos conciliados
- **THEN** las conciliaciones se eliminan y el asiento queda en borrador

### Requirement: Columna IGTF en los libros fiscales

El módulo DEBE (MUST) extender los libros de ventas y compras de `l10n_ve_invoice` con un grupo/columna "IGTF" que muestra el `foreign_igtf_amount` de `tax_totals` de cada documento cuando su `alter_bi_igtf` es mayor que cero (0 en caso contrario), con signo negativo únicamente en las notas de crédito (`out_refund` en el libro de ventas, `in_refund` en el de compras); los flags `not_show_igtf_sale_order` / `not_show_igtf_purchase_order` de la compañía del wizard (`company_id`, no la del entorno) suprimen el grupo de columnas IGTF del Excel.

#### Scenario: Factura con IGTF en el libro de ventas

- **WHEN** una factura del libro tiene IGTF aplicado
- **THEN** su línea muestra el monto del IGTF en la columna IGTF

#### Scenario: Columna oculta

- **WHEN** la compañía del wizard tiene `not_show_igtf_sale_order`
- **THEN** el libro de ventas se genera sin el grupo de columnas IGTF

### Requirement: Clasificación de líneas del pago con cuentas de anticipo

`_seek_for_lines` de `account.payment` DEBE (MUST) clasificar como contrapartida del pago las líneas cuyas cuentas sean por cobrar, por pagar o corrientes (`asset_receivable`, `liability_payable`, `liability_current`, `asset_current`) —o cuyo partner sea el de la compañía—, permitiendo que los pagos anticipados con cuenta puente se sincronicen correctamente con su asiento. La contrapartida se devuelve por asignación y no por acumulación: cuando el asiento tiene varias líneas que cumplen la condición, solo la última recorrida se devuelve como contrapartida, y las líneas de liquidez y de write-off se siguen acumulando.

#### Scenario: Pago anticipado con cuenta puente

- **WHEN** el asiento de un pago anticipado tiene su contrapartida en una cuenta corriente de anticipo
- **THEN** esa línea se reconoce como contrapartida y no como write-off

#### Scenario: Asiento con varias líneas candidatas

- **WHEN** el asiento del pago tiene más de una línea sobre cuentas por cobrar/pagar o corrientes
- **THEN** la clasificación devuelve como contrapartida solo la última de esas líneas

### Requirement: Las conversiones sin fecha usan el día del usuario

`l10n_ve_igtf.utils._convert_to_company_currency` y `_convert_to_external_currency` DEBEN (MUST) usar `fields.Date.context_today` cuando no reciben fecha, no `fields.Date.today()`.

#### Scenario: Conversión sin fecha

- **WHEN** se convierte un monto sin pasar fecha
- **THEN** la conversión usa el día del usuario

### Requirement: El segundo bloque de totales no muestra IGTF cuando el documento está en la moneda de la compañía

Los montos `foreign_igtf_*` de `tax_totals` están en la moneda de la compañía (VES); no existe ningún monto IGTF en la moneda alterna. Con el documento en la moneda de la compañía el widget `account-tax-ves-totals-field` muestra la moneda alterna, por lo que sus filas de IGTF (BI IGTF, IGTF, IGTF sugerido, Total con IGTF) NO DEBEN (MUST NOT) mostrarse: repetirían en VES lo que ya muestra el bloque nativo. Con el documento en otra moneda el bloque sigue mostrándolas en VES, y el bloque nativo las muestra en la moneda del documento.

#### Scenario: Factura en la moneda de la compañía

- **WHEN** se abre una factura en VEF con IGTF sugerido o aplicado
- **THEN** el segundo bloque (moneda alterna) no muestra filas de IGTF

#### Scenario: Factura en otra moneda

- **WHEN** se abre una factura en una moneda distinta a la de la compañía con IGTF sugerido o aplicado
- **THEN** el bloque nativo muestra el IGTF en la moneda del documento y el segundo bloque lo muestra en VES

#### Scenario: Orden de venta

- **WHEN** se abre una orden de venta (`sale.order`) en cualquier moneda
- **THEN** el segundo bloque no muestra filas de IGTF: el IGTF solo existe en facturas (`account.move`)

### Requirement: Vista previa del diferencial en el cruce de anticipos

El wizard de cruce de anticipos en Bs (solo se abre con «Ajuste de Conversión de moneda alterna» en Mixto) DEBE (MUST) mostrar el diferencial que creará cada opción, calculado en modo de vista previa sin dejar asientos ni esperar más de 1 s por bloqueos de otros usuarios, y exigir la casilla de confirmación antes de aplicar. En Activo y Desactivado el anticipo se aplica directo desde «Agregar», que muestra la revisión del diferencial de `l10n_ve_accountant`.

#### Scenario: Mixto, anticipo en Bs aplicado a una factura en USD

- **WHEN** se elige Ajuste de Conversión o Histórico en el wizard
- **THEN** el wizard muestra el diferencial de esa opción y, al aplicar, el asiento creado es el mostrado

#### Scenario: Activo o Desactivado

- **WHEN** se pulsa «Agregar» sobre el anticipo en Bs
- **THEN** no se abre el wizard de anticipos; se muestra la revisión del diferencial y, al aplicarla, el asiento creado es el mostrado

### Requirement: La configuración «Ajuste de Conversión de moneda alterna» reemplaza al check por defecto

Binaural Settings › Anticipos SHALL ofrecer la lista `revalorize_alter_mode` con Activo, Desactivado y Mixto, por
compañía, editable solo con permisos de Administración/Contabilidad, con valor por defecto «Desactivado» y nunca vacía
tras actualizar el módulo.

#### Scenario: Casos 1-4 — La lista reemplaza al check y guarda cada opción

- **THEN** No se muestra «Activar revalorización por defecto»; la lista muestra exactamente Activo, Desactivado y Mixto con su ayuda, y cada opción persiste tras refrescar.

#### Scenario: Caso 5 — Paso del check anterior a la lista

- **WHEN** se actualiza el módulo y la columna `revalorize_alter_mode` todavía no existe
- **THEN** `res.company._auto_init` la crea y copia el check anterior: marcado → «Activo», desmarcado → «Desactivado»; el campo `revalorize_payments_vef` se elimina y los pagos existentes no se modifican. No hay script de migración, así que no depende de la versión del manifiesto, y no vuelve a correr si la columna ya existe.

#### Scenario: Caso 6 — Restricción de acceso

- **THEN** Un usuario sin permisos no puede cambiar la configuración.

### Requirement: El check del anticipo reutiliza `keep_alter_value_vef`

`keep_alter_value_vef` (etiqueta «Conservar monto alterno histórico», nombre técnico sin cambios) SHALL significar:
marcado = el anticipo se aplica al alterno histórico; desmarcado = a la tasa mayor. SHALL mostrarse solo en anticipos
con diario en Bs: Activo nace marcado y de solo lectura, Desactivado desmarcado y oculto, Mixto nace marcado y es
editable. Un pago que no es anticipo SHALL nacer siempre desmarcado, sin importar la configuración; un pago creado por
código SHALL decidir su valor al crearse con sus propios datos (anticipo, moneda en Bs, modo distinto de Desactivado);
si el valor viene en los datos (retenciones, formularios) SHALL respetarse.

#### Scenario: Casos 7-12 — Visibilidad y valor por defecto según el modo

- **THEN** Con Activo el campo es visible, marcado y solo lectura; con Desactivado no aparece; con Mixto es visible, editable y nace marcado. Aplica a anticipos de cliente y de proveedor.

#### Scenario: Casos 13-15 — Pago normal, anticipo en USD y cambio de diario

- **THEN** El campo no aparece en un pago que no es anticipo ni en un anticipo con diario en USD; al cambiar el diario en borrador se muestra u oculta sin errores, y un pago normal siempre nace desmarcado.

#### Scenario: Pago creado por código (app móvil)

- **WHEN** se crea un anticipo en Bs con `create` y sin `keep_alter_value_vef` ni contexto de formulario
- **THEN** nace marcado en Activo y Mixto, desmarcado en Desactivado; un pago que no es anticipo nace desmarcado.

### Requirement: Un anticipo en Bs se aplica a la tasa que indica su check

Al aplicar un anticipo en Bs a una factura en otra moneda, el sistema SHALL aplicar siempre los Bs del anticipo; el
alterno es el histórico (check marcado) o el de la fecha mayor entre la «Fecha de tasa» de la factura y la fecha del
anticipo (check desmarcado). El wizard «Aplicar anticipo» SHALL abrirse solo con la compañía en Mixto; en Activo y
Desactivado se aplica directo. Un anticipo en USD o un crédito que no es anticipo SHALL aplicarse sin wizard.

#### Scenario: Casos 16-19 — Activo y Desactivado aplican directo

- **WHEN** se pulsa «Agregar» sobre el anticipo del caso base
- **THEN** No se abre el wizard. Con Activo se aplican 10.000,00 Bs al alterno histórico (11,25 USD; la factura queda con 10.000,00 Bs y 10,39 USD por pagar). Con Desactivado se aplican a la tasa mayor (10,82 USD; la factura queda con 10.000,00 Bs y 10,82 USD por pagar).

#### Scenario: Casos 20-26 — Mixto abre el wizard con dos opciones excluyentes

- **THEN** El wizard muestra monto fijo, tasa histórica, tasa de la factura y las dos opciones (histórico 11,25 USD, tasa mayor 10,82 USD), preseleccionando según el check del pago. Cancelar no aplica nada; el anticipo mayor que el saldo deja su remanente; dos anticipos pueden aplicarse con opciones distintas.

#### Scenario: Casos 27-30 — Proveedores, USD y créditos sin anticipo

- **THEN** El anticipo de proveedor en Bs sigue la misma regla; un anticipo en USD o un crédito que no es anticipo se aplica sin wizard con el comportamiento actual.

#### Scenario: Aplicación desde la app móvil

- **WHEN** la app llama `js_assign_outstanding_line` en el servidor
- **THEN** No hay wizard (lo abre solo el cliente web); se usa el check del propio pago.

### Requirement: Los anticipos son estáticos en Bs

El monto en Bs de un anticipo SHALL NOT cambiar con la tasa; solo su equivalente alterno. Desaplicar SHALL restaurar los
montos originales y un cambio de configuración SHALL NOT recalcular aplicaciones ya hechas ni cambiar los anticipos ya
registrados: la configuración solo define con qué valor nace el check de los anticipos nuevos, y al aplicar manda el
check del pago (también en los anticipos registrados antes de la tarea con el check cambiado a mano).

#### Scenario: Casos 31 y 35-37 — Estático, desaplicar y cambio de configuración

- **THEN** El anticipo se muestra siempre por 10.000,00 Bs; al desaplicar la factura vuelve a 20.000,00 Bs y 21,64 USD y se reversa la diferencia alterna; un cambio de configuración no recalcula lo ya aplicado.

#### Scenario: Caso 36 — Cambio de configuración antes de aplicar

- **WHEN** un anticipo se registra con un modo y la compañía cambia a otro antes de aplicarlo
- **THEN** Se aplica según el check con el que quedó el pago: uno registrado en Mixto con histórico y aplicado ya en Desactivado aplica 11,25 USD; uno registrado en Desactivado y aplicado ya en Activo aplica 10,82 USD. Los anticipos nuevos nacen con el check del modo vigente.

#### Scenario: Casos 32, 33 y 34 — Reglas por confirmar

- **THEN** Siguen pendientes de definición con Andreina; hoy la diferencia (0,43 USD) la registra el diferencial alterno existente y en Bs no se genera diferencia.

### Requirement: La factura digital imprime su fecha y su «Fecha de tasa»

El PDF SHALL mostrar la fecha de la factura y la tasa de su «Fecha de tasa», sin cambiar al reimprimir ni tras
aplicar un anticipo.

#### Scenario: Casos 38-40

- **THEN** El PDF muestra fecha 26/11/2026 y tasa 924,3534 (o 922,5637 si la Fecha de tasa es otra), con los totales en USD de la factura, también al reimprimir tras aplicar un anticipo.

### Requirement: Un pago en divisa sobre una factura en moneda de la compañía no se devalúa

El widget de créditos pendientes SHALL ofrecer, para un pago en divisa (USD, EUR...) sobre una factura en la moneda de
la compañía (Bs) cuya fecha sea igual o posterior a la de la factura, el saldo en Bs del propio apunte
(`abs(amount_residual)`), con la tasa contable del pago (la original, `abs(balance) / abs(amount_currency)`, si se aplica solo una parte; la del residual si se consume entero), y el
cruce SHALL aplicar exactamente ese monto. La divisa no se reconvierte a la tasa del día. Un pago anterior a la
factura conserva la valoración a la tasa de la factura (la fecha mayor).

#### Scenario: Pago en USD posterior o del mismo día que la factura en Bs

- **GIVEN** una factura de 4.000 Bs y un pago de 111,11 USD cuyo apunte fija 4.000,00 Bs (tasa implícita distinta de la del día por el redondeo a centavos)
- **WHEN** se aplica desde el widget
- **THEN** el widget muestra 4.000,00 (no 3.999,96), se aplican 4.000,00, la factura queda pagada, el pago queda sin residual y no se genera diferencial de cambio.

#### Scenario: Pago en USD anterior a la factura en Bs

- **THEN** No cambia: el widget lo valora a la tasa de la factura (la fecha mayor); si el pago vale más que la factura, el residual queda en el pago.

### Requirement: El widget ofrece el saldo en Bs cuando la diferencia con la divisa es solo redondeo

Sobre una factura en la moneda de la compañía, para un crédito en divisa anterior a la factura, el widget de créditos
pendientes SHALL mostrar el saldo en Bs del apunte, sin cambiar la tasa del cruce, cuando difiere del saldo en divisa a la tasa
de la factura en no más de media unidad mínima de la divisa x tasa: el core aplica en ese caso el saldo en Bs. Si el
crédito cubre la factura entera en su propia divisa, SHALL conservar el monto reconvertido (el core cierra la factura
y lleva los céntimos al diferencial).

#### Scenario: Crédito usado en parte, misma tasa en ambas fechas

- **GIVEN** un crédito de 133,17 USD a 949,2226 ya usado en 3.410,94 Bs (saldo 122.997,03 Bs / 129,58 USD)
- **WHEN** se aplica a una factura de 197.557,71 Bs con la misma tasa
- **THEN** el widget muestra y aplica 122.997,03 (no 123.000,26) sin diferencial de cambio.

#### Scenario: Tasas distintas

- **THEN** No cambia: se ofrece la divisa a la tasa de la factura y la brecha va al diferencial.
