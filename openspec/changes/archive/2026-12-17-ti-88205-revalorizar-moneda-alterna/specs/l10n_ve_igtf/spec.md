# Spec delta: l10n_ve_igtf (tarea 88205)

Caso base (hoja de Andreina): factura en USD de 20.000,00 Bs = 21,64 USD (tasa de su «Fecha de tasa» 924,3534);
anticipo de 10.000,00 Bs a tasa 889,2553 = 11,25 USD; a la tasa mayor (924,3534) vale 10,82 USD.

## ADDED Requirements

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
(`abs(amount_residual)`), con la tasa contable del pago (`abs(amount_residual) / abs(amount_residual_currency)`), y el
cruce SHALL aplicar exactamente ese monto. La divisa no se reconvierte a la tasa del día. Un pago anterior a la
factura conserva la valoración a la tasa de la factura (la fecha mayor).

#### Scenario: Pago en USD posterior o del mismo día que la factura en Bs

- **GIVEN** una factura de 4.000 Bs y un pago de 111,11 USD cuyo apunte fija 4.000,00 Bs (tasa implícita distinta de la del día por el redondeo a centavos)
- **WHEN** se aplica desde el widget
- **THEN** el widget muestra 4.000,00 (no 3.999,96), se aplican 4.000,00, la factura queda pagada, el pago queda sin residual y no se genera diferencial de cambio.

#### Scenario: Pago en USD anterior a la factura en Bs

- **THEN** No cambia: el widget lo valora a la tasa de la factura (la fecha mayor); si el pago vale más que la factura, el residual queda en el pago.

## REMOVED Requirements

### Requirement: Revalorización de pagos en VEF configurable

**Reason:** el check de la compañía `revalorize_payments_vef` se reemplaza por la lista `revalorize_alter_mode` (Activo / Desactivado / Mixto).
**Migration:** ver «La configuración "Ajuste de Conversión de moneda alterna" reemplaza al check por defecto» y «El check del anticipo reutiliza `keep_alter_value_vef`».

## MODIFIED Requirements

### Requirement: Widget de anticipos pendientes en la factura

Solo cambia la última oración: la conversión respeta `keep_alter_value_vef` del pago: los pagos en VEF con la marca («Conservar monto alterno histórico») se convierten desde `amount_residual` a la fecha del pago (alterno histórico), y sin la marca desde `amount_residual_currency` a la fecha mayor entre la «Fecha de tasa» de la factura y el pago; cuando la línea ya está en la moneda de la factura se usa `amount_residual_currency` sin conversión.
