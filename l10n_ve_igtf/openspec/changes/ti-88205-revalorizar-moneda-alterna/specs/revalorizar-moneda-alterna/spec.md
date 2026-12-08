# Spec delta: revalorizar-moneda-alterna

## ADDED Requirements

### Requirement: La configuración «Ajuste de Conversión de moneda alterna» reemplaza al check por defecto

Binaural Settings › Anticipos SHALL ofrecer una lista con Activo, Desactivado y Mixto, que persiste por compañía, es editable solo con permisos de Administración/Contabilidad y nunca queda vacía tras actualizar el módulo.

#### Scenario: Caso 1 — Reemplazo del check por la lista «Ajuste de Conversión de moneda alterna»

- **THEN** No se muestra el check «Activar revalorización por defecto». Se muestra la lista «Ajuste de Conversión de moneda alterna» con exactamente tres opciones: Activo, Desactivado y Mixto, y su texto de ayuda.

#### Scenario: Caso 2 — Guardar la configuración en Activo

- **THEN** La lista muestra «Activo» después de refrescar. Sin errores.

#### Scenario: Caso 3 — Guardar la configuración en Desactivado

- **THEN** La lista muestra «Desactivado» después de refrescar. Sin errores.

#### Scenario: Caso 4 — Guardar la configuración en Mixto

- **THEN** La lista muestra «Mixto» después de refrescar. Sin errores.

#### Scenario: Caso 5 — Valor inicial al actualizar el módulo

- **THEN** Ninguna compañía queda con el campo vacío. El valor de cada compañía corresponde a la regla de migración definida en la tarea 88205 para el check anterior marcado o desmarcado. (Regla pendiente de definir.)

#### Scenario: Caso 6 — Restricción de acceso a la configuración por permisos

- **THEN** El sistema restringe el acceso a Ajustes o muestra el campo en solo lectura. El usuario no puede cambiar la configuración.

### Requirement: El campo del pago depende de la configuración

`keep_alter_value_vef` SHALL llamarse «Ajuste de Conversión de moneda alterna» y mostrarse solo con «Es anticipo» y diario en Bs, en pagos de cliente y de proveedor: Activo marcado y solo lectura, Desactivado invisible, Mixto desmarcado y editable.

#### Scenario: Caso 7 — Etiqueta renombrada en pagos de cliente y de proveedor

- **THEN** En ambos formularios el campo (`keep_alter_value_vef`, vistas customer-payments y vendor-payments) se llama «Ajuste de Conversión de moneda alterna». No aparece en ningún lado «Activar revalorización».

#### Scenario: Caso 8 — Configuración Activo: anticipo de cliente con diario en Bs

- **THEN** El campo es visible, aparece marcado (true) y no se puede editar. Al confirmar, el pago queda guardado con keep_alter_value_vef = true.

#### Scenario: Caso 9 — Configuración Activo: anticipo de proveedor con diario en Bs

- **THEN** El campo es visible, marcado (true) y de solo lectura. Al confirmar, queda guardado con keep_alter_value_vef = true.

#### Scenario: Caso 10 — Configuración Desactivado: campo invisible

- **THEN** El campo no aparece en ninguno de los dos formularios. El pago se confirma sin errores.

#### Scenario: Caso 11 — Configuración Mixto: anticipo de cliente, valor por defecto y edición

- **THEN** El campo es visible, editable y arranca desmarcado (false). El primer pago queda con true y el segundo con false, según lo que eligió el usuario.

#### Scenario: Caso 12 — Configuración Mixto: anticipo de proveedor

- **THEN** El campo es visible, editable y arranca desmarcado. Al confirmar, queda guardado con el valor que marcó el usuario.

#### Scenario: Caso 13 — Pago que no es anticipo

- **THEN** En las tres configuraciones el campo «Ajuste de Conversión de moneda alterna» no aparece.

#### Scenario: Caso 14 — Anticipo con diario en USD

- **THEN** El campo no aparece en ninguna de las dos configuraciones.

#### Scenario: Caso 15 — Cambio de diario en un pago en borrador

- **THEN** Con diario en Bs el campo es visible. Con diario en USD se oculta. Al volver a Bs se muestra de nuevo y no se generan errores al confirmar.

### Requirement: Aplicar un anticipo en Bs abre un wizard (Activo y Desactivado)

Al pulsar «Agregar» sobre un anticipo en Bs, el sistema SHALL abrir un wizard con solo el monto revalorizado (Activo) o solo el histórico (Desactivado), y aplicar siempre los Bs del anticipo.

#### Scenario: Caso 16 — Configuración Activo: el wizard muestra solo el monto revalorizado

- **THEN** Se abre el wizard. Muestra el monto del anticipo (10.000,00 Bs), la tasa histórica (889,2553), la tasa usada para revalorizar (924,3534) y una sola opción: revalorizado = 10,82 USD (10.000,00 ÷ 924,3534). No se ofrece la opción histórica.

#### Scenario: Caso 17 — Configuración Activo: aplicar el anticipo revalorizado

- **THEN** Se aplican 10.000,00 Bs. La factura queda con 10.000,00 Bs por pagar y 10,82 USD por pagar en moneda alterna. El anticipo sigue registrado por 10.000,00 Bs y queda totalmente aplicado.

#### Scenario: Caso 18 — Configuración Desactivado: el wizard muestra solo el monto histórico

- **THEN** Se abre el wizard con una sola opción: histórico = 10.000,00 Bs y 11,25 USD (tasa 889,2553). No se ofrece la opción revalorizada.

#### Scenario: Caso 19 — Configuración Desactivado: aplicar el anticipo histórico

- **THEN** Se aplican 10.000,00 Bs. La factura queda con 10.000,00 Bs por pagar y 10,39 USD por pagar (21,64 − 11,25). El anticipo sigue registrado por 10.000,00 Bs.

#### Scenario: Caso 20 — Cancelar el wizard

- **THEN** La factura sigue con 20.000,00 Bs y 21,64 USD por pagar. El anticipo /2026/0084 sigue disponible en la sección Anticipos por 10.000,00 Bs.

#### Scenario: Caso 21 — Anticipo mayor que el saldo de la factura

- **THEN** Se aplican 5.000,00 Bs y la factura queda pagada. El anticipo conserva un remanente de 5.000,00 Bs, que sigue apareciendo en otras facturas por 5.000,00 Bs.

### Requirement: El wizard en Mixto ofrece ambas opciones excluyentes

Con Mixto el wizard SHALL mostrar revalorizado e histórico como opciones excluyentes, preseleccionando según el campo del pago.

#### Scenario: Caso 22 — Mixto: el wizard ofrece las dos opciones

- **THEN** El wizard muestra dos opciones: revalorizado = 10,82 USD e histórico = 11,25 USD. Solo se puede seleccionar una. Viene preseleccionada la histórica, porque el pago tiene el campo desmarcado.

#### Scenario: Caso 23 — Mixto: preselección cuando el pago tiene el campo marcado

- **THEN** Viene preseleccionada la opción revalorizada. La opción histórica sigue disponible para elegirla.

#### Scenario: Caso 24 — Mixto: el usuario cambia de opción y aplica revalorizado

- **THEN** Solo queda seleccionada la opción revalorizada. Se aplican 10.000,00 Bs y la factura queda con 10.000,00 Bs y 10,82 USD por pagar.

#### Scenario: Caso 25 — Mixto: aplicar la opción histórica

- **THEN** Se aplican 10.000,00 Bs. La factura queda con 10.000,00 Bs y 10,39 USD por pagar.

#### Scenario: Caso 26 — Mixto: dos anticipos en la misma factura con opciones distintas

- **THEN** Cada aplicación muestra sus Bs y el monto en USD de la opción elegida. El saldo en Bs de la factura queda en 10.000,00 Bs. El saldo en USD es el total en USD de la factura menos la suma de ambos montos en USD.

### Requirement: Los anticipos de proveedor y los casos fuera de la regla

Los anticipos de proveedor en Bs SHALL seguir la misma regla; un anticipo en USD o un crédito que no es anticipo SHALL aplicarse sin wizard.

#### Scenario: Caso 27 — Anticipo de proveedor en Bs con configuración Activo

- **THEN** Se abre el wizard con solo el monto revalorizado (Bs del anticipo ÷ tasa de la factura). Al aplicar, el saldo en Bs baja por los Bs del anticipo y el saldo en USD baja por el monto revalorizado.

#### Scenario: Caso 28 — Anticipo de proveedor en Bs con configuración Mixto

- **THEN** El wizard muestra las dos opciones con la histórica preseleccionada. Al aplicar, el saldo en USD baja por el monto histórico del anticipo.

#### Scenario: Caso 29 — Anticipo con diario en USD: sin wizard

- **THEN** No se abre el wizard. El anticipo se aplica con el comportamiento actual.

#### Scenario: Caso 30 — Crédito que no es anticipo: sin wizard

- **THEN** No se abre el wizard. El crédito se aplica con el comportamiento actual.

### Requirement: Los anticipos son estáticos en Bs

El monto en Bs de un anticipo SHALL NOT cambiar con la tasa; solo su equivalente en USD. Desaplicar SHALL restaurar los montos originales y un cambio de configuración SHALL NOT recalcular aplicaciones ya hechas.

#### Scenario: Caso 31 — El monto en Bs del anticipo no cambia con la tasa

- **THEN** El anticipo se muestra siempre por 10.000,00 Bs. Lo único que cambia entre días es su equivalente revalorizado en USD dentro del wizard.

#### Scenario: Caso 32 — Anticipos existentes que hoy cambian su monto en Bs

- **THEN** El monto en Bs de CASO: VEN-D10 sigue la regla definida en la tarea 88205 para anticipos ya registrados. Si la regla es dejarlos estáticos, el monto (…) (Regla pendiente de definir.) [texto cortado en la hoja: verificar]

#### Scenario: Caso 33 — Registro de la diferencia entre histórico y revalorizado

- **THEN** La diferencia de 0,43 USD queda registrada según la regla definida en la tarea 88205 para el diferencial cambiario en moneda alterna. En Bs no se genera diferencia. (Regla pendiente de definir.)

#### Scenario: Caso 34 — Tasa usada para revalorizar

- **THEN** El wizard usa la tasa definida en la tarea 88205: con la Fecha de tasa de la factura (924,3534) da 10,82 USD; con la tasa del día (926,3592) da 10,79 USD. (Regla pendiente de definir.)

#### Scenario: Caso 35 — Desaplicar un anticipo

- **THEN** La factura vuelve a 20.000,00 Bs y 21,64 USD por pagar. El anticipo vuelve a aparecer por 10.000,00 Bs y 11,25 USD históricos. Se reversa cualquier diferencia registrada en moneda alterna.

#### Scenario: Caso 36 — Cambio de configuración con anticipos sin aplicar

- **THEN** El pago y el wizard siguen la regla definida en la tarea 88205. Si la regla es usar la configuración vigente al aplicar, el wizard muestra solo el revalorizado (10,82 USD). (Regla pendiente de definir.)

#### Scenario: Caso 37 — Cambio de configuración con anticipos ya aplicados

- **THEN** La factura mantiene 10.000,00 Bs y 10,82 USD por pagar. La aplicación ya hecha no se recalcula.

### Requirement: La factura digital imprime su fecha y su «Fecha de tasa»

El PDF SHALL mostrar la fecha de la factura y la tasa de su «Fecha de tasa», sin cambiar al reimprimir ni tras aplicar un anticipo.

#### Scenario: Caso 38 — Imprimir en un día con tasa distinta a la Fecha de tasa

- **THEN** El PDF muestra fecha 26/11/2026 y tasa 924,3534. Los montos en USD coinciden con la factura (total 21,64 USD).

#### Scenario: Caso 39 — Factura con Fecha de tasa distinta a la fecha de factura

- **THEN** El PDF muestra la fecha de factura (26/11/2026) y la tasa de la Fecha de tasa (922,5637).

#### Scenario: Caso 40 — Reimprimir después de aplicar un anticipo

- **THEN** El PDF sigue mostrando fecha 26/11/2026 y tasa 924,3534. Los totales de la factura no cambian.
