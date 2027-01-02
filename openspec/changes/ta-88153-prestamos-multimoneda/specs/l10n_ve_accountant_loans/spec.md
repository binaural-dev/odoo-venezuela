## ADDED Requirements

### Requirement: Préstamo en Bs, USD o EUR con moneda alterna

El sistema DEBE (MUST) permitir que `account.loan` se registre en Bs, USD o EUR (`loan_currency_id`) con una moneda alterna (`alternate_currency_id`, por defecto la moneda alterna de la compañía), y `currency_id` DEBE (MUST) seguir a la moneda del préstamo. Un préstamo sin moneda alterna ni divisa DEBE (MUST) conservar sin cambios el flujo estándar de `account_loans`. El formulario DEBE (MUST) mostrar Cantidad prestada, Interés y Balance pendiente también en moneda alterna, la moneda, la tasa al desembolso, y la duración («1 año (12 meses)», una sola vez).

Las monedas de un préstamo con el plan calculado NO DEBEN (MUST NOT) poder cambiarse: hay que reiniciarlo primero, porque las tasas y los montos del plan pertenecen a esas monedas. Al instalar el módulo, los préstamos existentes que no están en borrador DEBEN (MUST) quedar sin moneda alterna y seguir con el flujo estándar.

#### Scenario: Cambio de moneda con el plan calculado

- **WHEN** se intenta cambiar la moneda de un préstamo en EUR cuyo plan ya está calculado
- **THEN** se lanza un error que pide reiniciar el préstamo

#### Scenario: Instalación con préstamos en proceso

- **WHEN** se instala el módulo con un préstamo estándar en proceso
- **THEN** el préstamo queda sin moneda alterna y conserva el flujo estándar

#### Scenario: Préstamo en Bs con alterna USD

- **WHEN** se calcula un préstamo de 100.000,00 Bs al 1 % a 1 año, inicio 24/11/2026, pago a final del mes y 30E/360, con alterna USD
- **THEN** la cuota es 8.378,54 Bs, la primera cuota tiene 8.361,87 Bs de principal y 16,67 Bs de interés y los totales son 100.000,00 / 474,75 / 100.474,75 Bs

#### Scenario: Préstamo en USD con alterna Bs

- **WHEN** se calcula un préstamo de 10.000,00 USD al 12 % a 12 meses con la misma fecha, pago y método
- **THEN** la cuota es 888,49 USD y los totales son 10.000,00 / 571,97 / 10.571,97 USD

#### Scenario: Préstamo en Bs con alterna EUR

- **WHEN** se calcula el préstamo del caso A con alterna EUR
- **THEN** el cálculo en Bs no cambia y las columnas alternas se expresan en EUR con la tasa EUR de cada cuota

### Requirement: Asistente de cálculo y plan en ambas monedas

El asistente DEBE (MUST) incluir Moneda del préstamo, Moneda alterna, Tasa al desembolso y Tasa de las cuotas («Fija (referencial del plan)» / BCV del día de la cuota; NO existen «Proyectada con devaluación» ni «Devaluación estimada»), y permitir el plazo en años o meses; Pago y Método de composición DEBEN (MUST) seguir editables y respetarse en cualquier moneda. La vista previa y el plan DEBEN (MUST) mostrar todas las cuotas (no solo las primeras y las últimas) con, en la moneda del préstamo, Fecha, Principal, Interés, Pago y Balance y, en moneda alterna, Tasa (con la precisión «Tasa» y formato local), Principal, Interés, Pago y Balance, con una fila final de totales en ambas monedas, y DEBEN (MUST) cerrar en 0 igual que el plan guardado (la última cuota absorbe los centavos que deja el redondeo). Al aplicar, el sistema DEBE (MUST) exigir la tasa BCV exacta de cada cuota ya vencida y listar todas las fechas sin tasa; las futuras no la necesitan. Los totales alternos DEBEN (MUST) sumar cada cuota convertida con su propia tasa, sin redondear fila a fila, por lo que el principal alterno NO ES (MUST NOT) igual al monto prestado convertido al desembolso. Los vencimientos de la vista previa DEBEN (MUST) mostrarse como fecha, sin desfase por zona horaria.

#### Scenario: Total alterno sin redondeo por fila

- **WHEN** se calcula el caso A con alterna USD y tasa BCV del día de cada cuota (888,1183 al desembolso y +2,5 % mensual en las tasas cargadas)
- **THEN** el principal total en USD es 96,24 y no 96,26

#### Scenario: Plazo en meses

- **WHEN** se indica un plazo de 12 meses
- **THEN** el plan tiene 12 cuotas aunque pyloan calcule con años enteros

#### Scenario: Vencimiento a fin de mes

- **WHEN** se calcula un préstamo con inicio el 24/11/2026 y pago a final del mes en la zona horaria America/Caracas
- **THEN** la primera cuota se muestra el 30/11/2026 y no el 29/11/2026

#### Scenario: Plan con tasas futuras sin cargar

- **WHEN** el plan tiene cuotas en fechas sin tasa BCV cargada
- **THEN** esas cuotas usan la última tasa cargada (no hay devaluación estimada) y el sistema solo exige tasa en las cuotas ya vencidas

#### Scenario: Faltan tasas pasadas al aplicar

- **WHEN** se pulsa Aplicar y alguna cuota ya vencida no tiene tasa BCV exacta
- **THEN** se lanza un error que lista las fechas sin tasa y no se escribe el plan

#### Scenario: Pago en el aniversario cierra en cero

- **WHEN** pyloan deja 0,01 de saldo con pago en el aniversario
- **THEN** la vista previa y el plan guardado absorben la diferencia en la última cuota y ambos cierran en 0,00

### Requirement: Tasa del plan y tasa de los asientos

La tasa fija o BCV del plan DEBE (MUST) usarse solo para el plan de amortización. Los asientos DEBEN (MUST) usar la tasa BCV **exacta** del día de la cuota y, al publicar cada asiento, `account.move._post` DEBE (MUST) recalcular las líneas con la tasa real y reemplazar `line.rate`. Sin tasa exacta del día el asiento NO DEBE (MUST NOT) publicarse (se lanza `UserError` y queda en borrador); no se usa la tasa de un día anterior. Con fuente de tasa manual los asientos usan la tasa escrita en la línea.

#### Scenario: Publicación de una cuota con tasa distinta de la del plan

- **WHEN** se publica el asiento de una cuota cuya tasa BCV del día difiere de la del plan
- **THEN** el asiento y la línea del plan quedan con la tasa BCV real

#### Scenario: Cuota sin tasa del día

- **WHEN** se publica el asiento de una cuota y no existe la tasa BCV de esa fecha
- **THEN** se lanza «There is no rate assigned…» y el asiento sigue en borrador

### Requirement: Asientos del préstamo

Al confirmar un préstamo con moneda alterna o en divisa, el sistema DEBE (MUST) generar el asiento de asignación publicado (Dr banco o cuenta de desembolso / Cr préstamo corto plazo y largo plazo según el saldo, con corto plazo igual al principal de las próximas 12 cuotas) y, para cada cuota, el asiento de intereses (Dr gasto por intereses; NO DEBE (MUST NOT) generarse si el interés es 0) y el de reclasificación LP→CP (sin reverso), programados en borrador con `auto_post='at_date'`. «Saltarse hasta» DEBE (MUST) incluir la fecha indicada: las cuotas con esa fecha o anteriores y la asignación no generan asientos, no cuentan en el balance pendiente y no impiden cerrar el préstamo. La cuenta de desembolso DEBE (MUST) estar en la moneda del préstamo o sin moneda. Un préstamo sin interés DEBE (MUST) pasar a «En proceso» al confirmar y contar cada cuota como atendida al llegar su fecha. Las cuentas de largo plazo y corto plazo DEBEN (MUST) filtrarse por pasivo no corriente y pasivo corriente, y los valores precargados de otro tipo DEBEN (MUST) descartarse.

#### Scenario: Asignación del caso B

- **WHEN** se confirma el caso B con tasa de desembolso 888,1183
- **THEN** el asiento de asignación publicado debita el banco USD por 8.881.183,00 Bs (10.000,00 USD) y acredita el préstamo bancario CP por el mismo monto

#### Scenario: Préstamo sin alterna

- **WHEN** se confirma un préstamo sin moneda alterna ni divisa
- **THEN** se ejecuta el flujo estándar de `account_loans`

#### Scenario: Saltarse hasta incluye la fecha

- **WHEN** «Saltarse hasta» es 30/11/2026 en el caso B con desembolso configurado
- **THEN** no se genera la asignación ni los asientos de la cuota del 30/11 y el primero es el del 31/12

#### Scenario: Cierre con una cuota saltada en la fecha indicada

- **WHEN** «Saltarse hasta» coincide con la fecha de la primera cuota y se publican las demás
- **THEN** esa cuota no cuenta en el balance pendiente y el préstamo pasa a «Cerrado»

#### Scenario: Préstamo con interés 0

- **WHEN** se confirma un préstamo al 0 %
- **THEN** no se genera ningún asiento de intereses y el préstamo queda «En proceso»

#### Scenario: Cuenta de desembolso en otra moneda

- **WHEN** se confirma un préstamo en EUR con una cuenta de desembolso en USD
- **THEN** se lanza un `UserError` que indica la moneda de la cuenta y del préstamo y no se crea ningún asiento

### Requirement: Sin diferencial cambiario propio

El módulo NO DEBE (MUST NOT) generar asientos de diferencial cambiario ni tener campos de revaluación, cuentas de pérdida o ganancia cambiaria ni devaluación estimada. En un préstamo en divisa los apuntes DEBEN (MUST) llevar el importe en la divisa (`amount_currency`) para que la revaluación estándar de Odoo para moneda extranjera registre la diferencia con la tasa del día y la conciliación bancaria genere el diferencial realizado, sin registrar nada dos veces.

#### Scenario: Préstamo en USD

- **WHEN** se confirma y se publican las cuotas del caso B
- **THEN** solo existen asientos de asignación, intereses, reclasificación y pago (con Diario de pago), y la deuda en USD es el saldo real (9.131,51 USD tras la cuota 1)

### Requirement: Pago de la cuota y conciliación de la deuda

Con Diario de pago, el sistema DEBE (MUST) generar un asiento de pago por cuota (Dr préstamo corto plazo / Cr cuenta de pagos pendientes del diario, o su banco) y, al publicarlo, conciliarlo contra la deuda: primero contra el interés de su propia cuota y el resto contra la asignación y las reclasificaciones, NUNCA (MUST NOT) contra el interés de otra cuota. En un préstamo en divisa de más de 12 cuotas, cada reclasificación publicada DEBE (MUST) conciliarse contra la deuda de largo plazo, para que Odoo registre el diferencial realizado y la cuenta no quede con saldo en Bs sin saldo en divisa. Las cuentas que se concilian DEBEN (MUST) permitirlo; si el módulo lo activa, DEBE (MUST) dejar constancia en el chatter del préstamo. Sin Diario de pago, el diferencial de corto plazo se realiza al conciliar el pago desde el extracto.

Sin Diario de pago el préstamo NO DEBE (MUST NOT) cerrarse solo: DEBE (MUST) mostrar la «Deuda pendiente» (saldo sin conciliar de sus asientos en corto y largo plazo), permitir conciliar ambas cuentas y rechazar «Cerrar» mientras la deuda sea mayor que cero. Para que la deuda esté registrada, confirmar sin Diario de pago DEBE (MUST) exigir cuenta de desembolso y no admite «Saltarse hasta».

Al publicar un asiento del préstamo sus líneas se rearman con la tasa del día: la distribución analítica puesta en el borrador DEBE (MUST) conservarse.

Con «Saltarse hasta», la deuda inicial se registra fuera del módulo: los pagos que la amortizan se concilian a mano contra ese saldo.

#### Scenario: Cierre sin Diario de pago

- **WHEN** se publican todas las cuotas sin Diario de pago y se pulsa «Cerrar» con deuda sin conciliar
- **THEN** el préstamo sigue «En proceso» y se informa el monto pendiente; tras conciliar el pago se puede cerrar

#### Scenario: Largo plazo saldado

- **WHEN** se publican todas las cuotas de un préstamo de 10.000 USD a 24 meses con tasas distintas
- **THEN** la cuenta de largo plazo queda en 0 USD y 0 Bs

### Requirement: Validaciones, cancelación y vuelta a borrador

Antes de confirmar, el sistema DEBE (MUST) aplicar las validaciones del estándar y exigir las cuentas de largo plazo, corto plazo y gastos, el diario, la tasa al desembolso, la moneda de la cuenta de desembolso y la tasa BCV de las cuotas ya vencidas. Al cancelar o volver a borrador un préstamo con asientos propios, el sistema DEBE (MUST) revertir los asientos publicados y eliminar o cancelar los borradores, porque un asiento publicado no se puede eliminar con `l10n_ve_accountant`. El reverso DEBE (MUST) invertir también la moneda alterna. Un asiento que estuvo publicado NO DEBE (MUST NOT) borrarse al reiniciar el plan, recalcularlo o eliminar el préstamo: se desliga de su cuota. Esto vale también para los préstamos sin moneda alterna.

#### Scenario: Cancelar deja las cuentas en cero

- **WHEN** se cancela un préstamo confirmado, en Bs o en USD
- **THEN** cada cuenta queda en 0 en la moneda de la compañía, en la divisa y en la alterna

#### Scenario: Reiniciar conserva la historia

- **WHEN** se cancela, se restablece a borrador y se reinicia el préstamo
- **THEN** los asientos publicados y sus reversos siguen existiendo y el préstamo se puede confirmar de nuevo

#### Scenario: Falta una cuenta requerida

- **WHEN** se confirma un préstamo sin cuenta de gastos
- **THEN** se lanza un `UserError` «The loan accounts should be set.» y el préstamo sigue en borrador

#### Scenario: Volver a borrador

- **WHEN** se restablece a borrador un préstamo con la asignación publicada y cuotas en borrador
- **THEN** la asignación se revierte y los borradores se eliminan o cancelan

### Requirement: Traducciones es_VE

Todo texto visible nuevo (campos, selecciones, columnas, mensajes de error, vista previa y asientos) DEBE (MUST) tener su entrada en `i18n/es_VE.po`.

#### Scenario: Usuario en español

- **WHEN** un usuario con idioma es_VE abre el préstamo y el asistente
- **THEN** las etiquetas y mensajes del módulo aparecen en español
