# Casos de prueba — Ajuste de Conversión de moneda alterna en anticipos en Bs (tarea 88205)

> **Nota:** esta es la transcripción fiel de la hoja original, que describe el diseño inicial. El comportamiento
> implementado difiere en tres puntos (ver `proposal.md` y `specs/`): (1) **Activo** = check marcado = alterno
> histórico y **Desactivado** = tasa mayor (la hoja los tenía al revés); (2) el wizard solo se abre en **Mixto**
> (en Activo y Desactivado el anticipo se aplica directo); (3) Mixto nace con el check marcado, no desmarcado.

Importados de la hoja `Casos_de_Prueba_Revalorizar_Moneda_Alterna` (pestaña «Casos de Prueba», 40 casos) adjunta en el chatter del ticket. Transcritos de la vista de la hoja; la columna «Resultado Obtenido» está vacía en el origen. Odoo V19, localización Venezuela (`l10n_ve_igtf`).


## A. Configuración general - Binaural Settings

### Caso 1 — Reemplazo del check por la lista «Ajuste de Conversión de moneda alterna»

- **Precondición:** Staging con l10n_ve_base actualizado con el desarrollo de la tarea 88205. Usuario con permisos de Administración/Contabilidad.
- **Datos de entrada:** Usuario: Administrador. Ruta: Ajustes > Binaural Settings > Anticipos > «Ajuste de Conversión de moneda alterna».
- **Pasos:** 1. Ingresar a Ajustes > Binaural Settings. 2. Ubicar la sección «Anticipos». 3. Revisar los campos de la sección.
- **Resultado esperado:** No se muestra el check «Activar revalorización por defecto». Se muestra la lista «Ajuste de Conversión de moneda alterna» con exactamente tres opciones: Activo, Desactivado y Mixto, y su texto de ayuda.

### Caso 2 — Guardar la configuración en Activo

- **Precondición:** Lista visible en Binaural Settings.
- **Datos de entrada:** Valor: Activo.
- **Pasos:** 1. Seleccionar «Activo». 2. Guardar. 3. Refrescar y volver a la sección Anticipos.
- **Resultado esperado:** La lista muestra «Activo» después de refrescar. Sin errores.

### Caso 3 — Guardar la configuración en Desactivado

- **Precondición:** Lista visible en Binaural Settings.
- **Datos de entrada:** Valor: Desactivado.
- **Pasos:** 1. Seleccionar «Desactivado». 2. Guardar. 3. Refrescar y volver a la sección Anticipos.
- **Resultado esperado:** La lista muestra «Desactivado» después de refrescar. Sin errores.

### Caso 4 — Guardar la configuración en Mixto

- **Precondición:** Lista visible en Binaural Settings.
- **Datos de entrada:** Valor: Mixto.
- **Pasos:** 1. Seleccionar «Mixto». 2. Guardar. 3. Refrescar y volver a la sección Anticipos.
- **Resultado esperado:** La lista muestra «Mixto» después de refrescar. Sin errores.

### Caso 5 — Valor inicial al actualizar el módulo

- **Precondición:** Base de datos con el check anterior «Activar revalorización por defecto» marcado en una compañía y desmarcado en otra, antes de actualizar el módulo.
- **Datos de entrada:** Compañía 1: check anterior marcado. Compañía 2: check anterior desmarcado.
- **Pasos:** 1. Actualizar el módulo con el desarrollo. 2. Ingresar a Binaural Settings en cada compañía. 3. Revisar el valor de «Ajuste de Conversión de moneda alterna».
- **Resultado esperado:** Ninguna compañía queda con el campo vacío. El valor de cada compañía corresponde a la regla de migración definida en la tarea 88205 para el check anterior marcado o desmarcado. (Regla pendiente de definir.)

### Caso 6 — Restricción de acceso a la configuración por permisos

- **Precondición:** Existe un usuario sin permisos de Ajustes ni de configuración contable.
- **Datos de entrada:** Usuario estándar sin permisos de configuración contable.
- **Pasos:** 1. Iniciar sesión con el usuario sin permisos. 2. Intentar acceder a Ajustes > Binaural Settings. 3. Intentar cambiar «Ajuste de Conversión de moneda alterna».
- **Resultado esperado:** El sistema restringe el acceso a Ajustes o muestra el campo en solo lectura. El usuario no puede cambiar la configuración.


## B. Campo «Ajuste de Conversión de moneda alterna» en el pago

### Caso 7 — Etiqueta renombrada en pagos de cliente y de proveedor

- **Precondición:** Configuración en Activo o Mixto.
- **Datos de entrada:** Pago de cliente y de proveedor nuevos, con «Es anticipo» marcado y diario Banco (VEF).
- **Pasos:** 1. Contabilidad > Clientes > Pagos > Nuevo. 2. Marcar «Es anticipo» y elegir diario Banco (VEF). 3. Revisar la etiqueta y su texto de ayuda. 4. Repetir en Contabilidad > Proveedores > Pagos.
- **Resultado esperado:** En ambos formularios el campo (`keep_alter_value_vef`, vistas customer-payments y vendor-payments) se llama «Ajuste de Conversión de moneda alterna». No aparece en ningún lado «Activar revalorización».

### Caso 8 — Configuración Activo: anticipo de cliente con diario en Bs

- **Precondición:** Configuración = Activo.
- **Datos de entrada:** Cliente: VENTAS-DIF. Importe: 10.000,00 Bs. Diario: Banco (VEF). Es anticipo: marcado.
- **Pasos:** 1. Crear un pago de cliente. 2. Marcar «Es anticipo» y elegir diario Banco (VEF). 3. Intentar desmarcar «Ajuste de Conversión de moneda alterna». 4. Confirmar el pago.
- **Resultado esperado:** El campo es visible, aparece marcado (true) y no se puede editar. Al confirmar, el pago queda guardado con keep_alter_value_vef = true.

### Caso 9 — Configuración Activo: anticipo de proveedor con diario en Bs

- **Precondición:** Configuración = Activo.
- **Datos de entrada:** Proveedor de prueba. Importe: 10.000,00 Bs. Diario: Banco (VEF). Es anticipo: marcado.
- **Pasos:** 1. Crear un pago de proveedor. 2. Marcar «Es anticipo» y elegir diario Banco (VEF). 3. Intentar desmarcar el campo. 4. Confirmar el pago.
- **Resultado esperado:** El campo es visible, marcado (true) y de solo lectura. Al confirmar, queda guardado con keep_alter_value_vef = true.

### Caso 10 — Configuración Desactivado: campo invisible

- **Precondición:** Configuración = Desactivado.
- **Datos de entrada:** Pago de cliente y de proveedor con «Es anticipo» marcado y diario Banco (VEF).
- **Pasos:** 1. Crear un pago de cliente con «Es anticipo» y diario Banco (VEF). 2. Revisar el formulario. 3. Repetir con un pago de proveedor.
- **Resultado esperado:** El campo no aparece en ninguno de los dos formularios. El pago se confirma sin errores.

### Caso 11 — Configuración Mixto: anticipo de cliente, valor por defecto y edición

- **Precondición:** Configuración = Mixto.
- **Datos de entrada:** Cliente: VENTAS-DIF. Importe: 10.000,00 Bs. Diario: Banco (VEF). Es anticipo: marcado.
- **Pasos:** 1. Crear un pago de cliente con «Es anticipo» y diario Banco (VEF). 2. Revisar el valor inicial del campo. 3. Marcarlo y confirmar. 4. Crear otro pago igual, dejarlo desmarcado y confirmar.
- **Resultado esperado:** El campo es visible, editable y arranca desmarcado (false). El primer pago queda con true y el segundo con false, según lo que eligió el usuario.

### Caso 12 — Configuración Mixto: anticipo de proveedor

- **Precondición:** Configuración = Mixto.
- **Datos de entrada:** Proveedor de prueba. Importe: 10.000,00 Bs. Diario: Banco (VEF). Es anticipo: marcado.
- **Pasos:** 1. Crear un pago de proveedor con «Es anticipo» y diario Banco (VEF). 2. Revisar el valor inicial. 3. Marcar el campo y confirmar.
- **Resultado esperado:** El campo es visible, editable y arranca desmarcado. Al confirmar, queda guardado con el valor que marcó el usuario.

### Caso 13 — Pago que no es anticipo

- **Precondición:** Probar con la configuración en Activo, en Desactivado y en Mixto.
- **Datos de entrada:** Pago de cliente con diario Banco (VEF) y «Es anticipo» desmarcado.
- **Pasos:** 1. Crear un pago de cliente con diario Banco (VEF), sin marcar «Es anticipo». 2. Revisar el formulario. 3. Repetir con cada configuración.
- **Resultado esperado:** En las tres configuraciones el campo «Ajuste de Conversión de moneda alterna» no aparece.

### Caso 14 — Anticipo con diario en USD

- **Precondición:** Configuración en Activo y luego en Mixto. Existe un diario de banco en USD.
- **Datos de entrada:** Pago de cliente con «Es anticipo» marcado. Diario: Banco USD. Importe: 11,25 USD.
- **Pasos:** 1. Crear un pago de cliente con «Es anticipo» y diario Banco USD. 2. Revisar el formulario. 3. Repetir con la configuración en Mixto.
- **Resultado esperado:** El campo no aparece en ninguna de las dos configuraciones.

### Caso 15 — Cambio de diario en un pago en borrador

- **Precondición:** Configuración = Mixto.
- **Datos de entrada:** Pago de cliente en borrador con «Es anticipo» marcado.
- **Pasos:** 1. Elegir diario Banco (VEF) y marcar el campo. 2. Cambiar a diario Banco USD. 3. Volver a diario Banco (VEF).
- **Resultado esperado:** Con diario en Bs el campo es visible. Con diario en USD se oculta. Al volver a Bs se muestra de nuevo y no se generan errores al confirmar.


## C. Wizard al aplicar anticipo en factura (Activo y Desactivado)

### Caso 16 — Configuración Activo: el wizard muestra solo el monto revalorizado

- **Precondición:** Configuración = Activo. Anticipo y factura del mismo cliente, sin conciliar.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Abrir la factura INV/2026/0569. 2. En la sección Anticipos, pulsar «Agregar» sobre /2026/0084. 3. Revisar el wizard.
- **Resultado esperado:** Se abre el wizard. Muestra el monto del anticipo (10.000,00 Bs), la tasa histórica (889,2553), la tasa usada para revalorizar (924,3534) y una sola opción: revalorizado = 10,82 USD (10.000,00 ÷ 924,3534). No se ofrece la opción histórica.

### Caso 17 — Configuración Activo: aplicar el anticipo revalorizado

- **Precondición:** Caso anterior con el wizard abierto.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Pulsar «Aplicar» en el wizard. 2. Revisar el resumen de pagos y el saldo de la factura. 3. Revisar el anticipo /2026/0084.
- **Resultado esperado:** Se aplican 10.000,00 Bs. La factura queda con 10.000,00 Bs por pagar y 10,82 USD por pagar en moneda alterna. El anticipo sigue registrado por 10.000,00 Bs y queda totalmente aplicado.

### Caso 18 — Configuración Desactivado: el wizard muestra solo el monto histórico

- **Precondición:** Configuración = Desactivado. Anticipo y factura sin conciliar.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Abrir la factura INV/2026/0569. 2. Pulsar «Agregar» sobre /2026/0084. 3. Revisar el wizard.
- **Resultado esperado:** Se abre el wizard con una sola opción: histórico = 10.000,00 Bs y 11,25 USD (tasa 889,2553). No se ofrece la opción revalorizada.

### Caso 19 — Configuración Desactivado: aplicar el anticipo histórico

- **Precondición:** Caso anterior con el wizard abierto.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Pulsar «Aplicar». 2. Revisar el saldo de la factura en Bs y en USD. 3. Revisar el anticipo.
- **Resultado esperado:** Se aplican 10.000,00 Bs. La factura queda con 10.000,00 Bs por pagar y 10,39 USD por pagar (21,64 − 11,25). El anticipo sigue registrado por 10.000,00 Bs.

### Caso 20 — Cancelar el wizard

- **Precondición:** Cualquier configuración. Anticipo y factura sin conciliar.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Pulsar «Agregar» sobre /2026/0084. 2. Pulsar «Cancelar» en el wizard. 3. Revisar la factura.
- **Resultado esperado:** La factura sigue con 20.000,00 Bs y 21,64 USD por pagar. El anticipo /2026/0084 sigue disponible en la sección Anticipos por 10.000,00 Bs.

### Caso 21 — Anticipo mayor que el saldo de la factura

- **Precondición:** Configuración = Activo. Factura nueva del mismo cliente por un monto menor al anticipo.
- **Datos de entrada:** Anticipo: 10.000,00 Bs (tasa 889,2553). Factura de prueba: 5.000,00 Bs, Fecha de tasa del día.
- **Pasos:** 1. Abrir la factura de 5.000,00 Bs. 2. Pulsar «Agregar» sobre el anticipo. 3. Aplicar. 4. Revisar la factura y el anticipo.
- **Resultado esperado:** Se aplican 5.000,00 Bs y la factura queda pagada. El anticipo conserva un remanente de 5.000,00 Bs, que sigue apareciendo en otras facturas por 5.000,00 Bs.


## D. Wizard en configuración Mixto

### Caso 22 — Mixto: el wizard ofrece las dos opciones

- **Precondición:** Configuración = Mixto. Anticipo creado con «Ajuste de Conversión de moneda alterna» desmarcado.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Abrir la factura INV/2026/0569. 2. Pulsar «Agregar» sobre /2026/0084. 3. Revisar las opciones del wizard.
- **Resultado esperado:** El wizard muestra dos opciones: revalorizado = 10,82 USD e histórico = 11,25 USD. Solo se puede seleccionar una. Viene preseleccionada la histórica, porque el pago tiene el campo desmarcado.

### Caso 23 — Mixto: preselección cuando el pago tiene el campo marcado

- **Precondición:** Configuración = Mixto. Anticipo de cliente en Bs creado con «Ajuste de Conversión de moneda alterna» marcado.
- **Datos de entrada:** Anticipo de prueba: 10.000,00 Bs, diario Banco (VEF), campo marcado. Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Abrir la factura. 2. Pulsar «Agregar» sobre el anticipo. 3. Revisar qué opción está preseleccionada.
- **Resultado esperado:** Viene preseleccionada la opción revalorizada. La opción histórica sigue disponible para elegirla.

### Caso 24 — Mixto: el usuario cambia de opción y aplica revalorizado

- **Precondición:** Configuración = Mixto. Anticipo con el campo desmarcado (preselección histórica).
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Pulsar «Agregar» sobre /2026/0084. 2. Cambiar la selección a «Ajuste de Conversión». 3. Aplicar. 4. Revisar los saldos.
- **Resultado esperado:** Solo queda seleccionada la opción revalorizada. Se aplican 10.000,00 Bs y la factura queda con 10.000,00 Bs y 10,82 USD por pagar.

### Caso 25 — Mixto: aplicar la opción histórica

- **Precondición:** Configuración = Mixto.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Pulsar «Agregar» sobre /2026/0084. 2. Dejar seleccionada «Histórico». 3. Aplicar.
- **Resultado esperado:** Se aplican 10.000,00 Bs. La factura queda con 10.000,00 Bs y 10,39 USD por pagar.

### Caso 26 — Mixto: dos anticipos en la misma factura con opciones distintas

- **Precondición:** Configuración = Mixto. Dos anticipos en Bs del mismo cliente, con tasas históricas distintas.
- **Datos de entrada:** Anticipo 1: 5.000,00 Bs. Anticipo 2: 5.000,00 Bs. Factura de prueba: 20.000,00 Bs.
- **Pasos:** 1. Agregar el anticipo 1 eligiendo «Ajuste de Conversión». 2. Agregar el anticipo 2 eligiendo «Histórico». 3. Revisar el resumen de pagos de la factura.
- **Resultado esperado:** Cada aplicación muestra sus Bs y el monto en USD de la opción elegida. El saldo en Bs de la factura queda en 10.000,00 Bs. El saldo en USD es el total en USD de la factura menos la suma de ambos montos en USD.


## E. Anticipos de proveedor y casos fuera de la regla

### Caso 27 — Anticipo de proveedor en Bs con configuración Activo

- **Precondición:** Configuración = Activo. Anticipo de proveedor en Bs y factura de proveedor en Bs del mismo proveedor, con tasas distintas.
- **Datos de entrada:** Anticipo de proveedor de prueba en Bs, diario Banco (VEF). Factura de proveedor de prueba en Bs.
- **Pasos:** 1. Abrir la factura de proveedor. 2. Pulsar «Agregar» sobre el anticipo. 3. Revisar el wizard y aplicar.
- **Resultado esperado:** Se abre el wizard con solo el monto revalorizado (Bs del anticipo ÷ tasa de la factura). Al aplicar, el saldo en Bs baja por los Bs del anticipo y el saldo en USD baja por el monto revalorizado.

### Caso 28 — Anticipo de proveedor en Bs con configuración Mixto

- **Precondición:** Configuración = Mixto.
- **Datos de entrada:** Anticipo de proveedor de prueba en Bs con el campo desmarcado. Factura de proveedor de prueba en Bs.
- **Pasos:** 1. Pulsar «Agregar» sobre el anticipo. 2. Revisar las opciones. 3. Aplicar la opción histórica.
- **Resultado esperado:** El wizard muestra las dos opciones con la histórica preseleccionada. Al aplicar, el saldo en USD baja por el monto histórico del anticipo.

### Caso 29 — Anticipo con diario en USD: sin wizard

- **Precondición:** Configuración en Activo y Mixto.
- **Datos de entrada:** Anticipo de cliente de prueba: 11,25 USD, diario Banco USD. Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Abrir la factura. 2. Pulsar «Agregar» sobre el anticipo en USD.
- **Resultado esperado:** No se abre el wizard. El anticipo se aplica con el comportamiento actual.

### Caso 30 — Crédito que no es anticipo: sin wizard

- **Precondición:** Cualquier configuración. La factura tiene créditos pendientes.
- **Datos de entrada:** Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD. Crédito pendiente: INV/2026/0567 por 10.000,00 Bs.
- **Pasos:** 1. Abrir la factura. 2. En Créditos pendientes, pulsar «Agregar» sobre INV/2026/0567.
- **Resultado esperado:** No se abre el wizard. El crédito se aplica con el comportamiento actual.


## F. Anticipos estáticos, diferencial y cambios de configuración

### Caso 31 — El monto en Bs del anticipo no cambia con la tasa

- **Precondición:** Anticipo sin aplicar. Existe una tasa nueva cargada para hoy.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Tasa del día distinta a 889,2553 (ej.: 926,3592 del 27/11/2026).
- **Pasos:** 1. Abrir una factura del cliente VENTAS-DIF. 2. Revisar el monto de /2026/0084 en la sección Anticipos. 3. Repetir al día siguiente, con una tasa nueva cargada.
- **Resultado esperado:** El anticipo se muestra siempre por 10.000,00 Bs. Lo único que cambia entre días es su equivalente revalorizado en USD dentro del wizard.

### Caso 32 — Anticipos existentes que hoy cambian su monto en Bs

- **Precondición:** Desarrollo instalado. Anticipos registrados antes del cambio.
- **Datos de entrada:** Anticipo CASO: VEN-D10 (VENTAS-DIF) (pasó de 9,19 Bs a 9,24 Bs en el widget).
- **Pasos:** 1. Abrir la factura INV/2026/0569. 2. Revisar el monto de CASO: VEN-D10 en la sección Anticipos hoy y al día siguiente.
- **Resultado esperado:** El monto en Bs de CASO: VEN-D10 sigue la regla definida en la tarea 88205 para anticipos ya registrados. Si la regla es dejarlos estáticos, el monto (…) (Regla pendiente de definir.) [texto cortado en la hoja: verificar]

### Caso 33 — Registro de la diferencia entre histórico y revalorizado

- **Precondición:** Configuración = Activo o Mixto, aplicando la opción revalorizada.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD. Diferencia esperada: 11,25 − 10,82 = 0,43 USD.
- **Pasos:** 1. Aplicar /2026/0084 en INV/2026/0569 con la opción revalorizada. 2. Revisar los apuntes contables generados en moneda alterna. 3. Revisar el reporte de diferencial cambiario en moneda alterna.
- **Resultado esperado:** La diferencia de 0,43 USD queda registrada según la regla definida en la tarea 88205 para el diferencial cambiario en moneda alterna. En Bs no se genera diferencia. (Regla pendiente de definir.)

### Caso 34 — Tasa usada para revalorizar

- **Precondición:** Configuración = Activo. La factura tiene Fecha de tasa 26/11/2026 y el anticipo se aplica otro día, con una tasa distinta.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD. Tasa del día de aplicación (ej.: 926,3592).
- **Pasos:** 1. Aplicar /2026/0084 en INV/2026/0569 un día posterior al 26/11/2026. 2. Revisar la tasa y el monto revalorizado del wizard.
- **Resultado esperado:** El wizard usa la tasa definida en la tarea 88205: con la Fecha de tasa de la factura (924,3534) da 10,82 USD; con la tasa del día (926,3592) da 10,79 USD. (Regla pendiente de definir.)

### Caso 35 — Desaplicar un anticipo

- **Precondición:** Anticipo /2026/0084 aplicado a INV/2026/0569 con la opción revalorizada.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. En el resumen de pagos de la factura, desconciliar el anticipo. 2. Revisar la factura y la sección Anticipos.
- **Resultado esperado:** La factura vuelve a 20.000,00 Bs y 21,64 USD por pagar. El anticipo vuelve a aparecer por 10.000,00 Bs y 11,25 USD históricos. Se reversa cualquier diferencia registrada en moneda alterna.

### Caso 36 — Cambio de configuración con anticipos sin aplicar

- **Precondición:** Anticipo creado con configuración Mixto y el campo desmarcado. Luego se cambia la configuración a Activo.
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF).
- **Pasos:** 1. Cambiar la configuración de Mixto a Activo y guardar. 2. Abrir el pago /2026/0084 y revisar el campo. 3. Abrir INV/2026/0569 y pulsar «Agregar» sobre el anticipo.
- **Resultado esperado:** El pago y el wizard siguen la regla definida en la tarea 88205. Si la regla es usar la configuración vigente al aplicar, el wizard muestra solo el revalorizado (10,82 USD). (Regla pendiente de definir.)

### Caso 37 — Cambio de configuración con anticipos ya aplicados

- **Precondición:** Anticipo /2026/0084 aplicado en INV/2026/0569 con configuración Activo (10,82 USD).
- **Datos de entrada:** Anticipo /2026/0084 (VENTAS-DIF): 10.000,00 Bs, 31/10/2026, tasa 889,2553 = 11,25 USD, diario Banco (VEF). Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, fecha de factura y Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Cambiar la configuración a Desactivado y guardar. 2. Revisar la factura y sus saldos.
- **Resultado esperado:** La factura mantiene 10.000,00 Bs y 10,82 USD por pagar. La aplicación ya hecha no se recalcula.


## G. Impresión de la factura digital

### Caso 38 — Imprimir en un día con tasa distinta a la Fecha de tasa

- **Precondición:** Existe tasa para el 26/11/2026 (924,3534) y para el día de impresión (ej.: 27/11/2026, 926,3592).
- **Datos de entrada:** Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Abrir INV/2026/0569 un día posterior al 26/11/2026. 2. Imprimir la factura digital. 3. Revisar fecha y tasa en el PDF.
- **Resultado esperado:** El PDF muestra fecha 26/11/2026 y tasa 924,3534. Los montos en USD coinciden con la factura (total 21,64 USD).

### Caso 39 — Factura con Fecha de tasa distinta a la fecha de factura

- **Precondición:** Factura de prueba con fecha de factura y Fecha de tasa en días distintos, cada uno con su tasa cargada.
- **Datos de entrada:** Factura de prueba en Bs. Fecha de factura: 26/11/2026. Fecha de tasa: 25/11/2026 (tasa 922,5637).
- **Pasos:** 1. Publicar la factura. 2. Imprimir la factura digital. 3. Revisar fecha y tasa en el PDF.
- **Resultado esperado:** El PDF muestra la fecha de factura (26/11/2026) y la tasa de la Fecha de tasa (922,5637).

### Caso 40 — Reimprimir después de aplicar un anticipo

- **Precondición:** Anticipo /2026/0084 aplicado en INV/2026/0569.
- **Datos de entrada:** Factura INV/2026/0569 (VENTAS-DIF): 20.000,00 Bs, Fecha de tasa 26/11/2026, tasa 924,3534 = 21,64 USD.
- **Pasos:** 1. Aplicar el anticipo con cualquier opción. 2. Imprimir de nuevo la factura digital.
- **Resultado esperado:** El PDF sigue mostrando fecha 26/11/2026 y tasa 924,3534. Los totales de la factura no cambian.
