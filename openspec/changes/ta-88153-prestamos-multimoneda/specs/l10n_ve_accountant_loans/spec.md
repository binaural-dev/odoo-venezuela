## ADDED Requirements

### Requirement: Préstamo en Bs, USD o EUR con moneda alterna

El sistema DEBE (MUST) permitir que `account.loan` se registre en Bs, USD o EUR (`loan_currency_id`) con una moneda alterna (`alternate_currency_id`, por defecto la moneda alterna de la compañía), y `currency_id` DEBE (MUST) seguir a la moneda del préstamo. Un préstamo sin moneda alterna ni divisa DEBE (MUST) conservar sin cambios el flujo estándar de `account_loans`. El formulario DEBE (MUST) mostrar Cantidad prestada, Interés y Balance pendiente también en moneda alterna, la moneda, la tasa al desembolso, la duración («1 año (12 meses)») y, si el préstamo está en divisa, el total de diferencial cambiario.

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

El asistente DEBE (MUST) incluir Moneda del préstamo, Moneda alterna, Tasa al desembolso, Tasa de las cuotas (Proyectada con devaluación / Fija / BCV del día de la cuota) y Devaluación estimada, y permitir el plazo en años o meses; Pago y Método de composición DEBEN (MUST) seguir editables y respetarse en cualquier moneda. La vista previa y el plan DEBEN (MUST) mostrar, en la moneda del préstamo, Fecha, Principal, Interés, Pago y Balance y, en moneda alterna, Tasa, Principal, Interés, Pago y Balance, con una fila final de totales en ambas monedas. Los totales alternos DEBEN (MUST) sumar cada cuota convertida con su propia tasa, sin redondear fila a fila, por lo que el principal alterno NO ES (MUST NOT) igual al monto prestado convertido al desembolso. Los vencimientos de la vista previa DEBEN (MUST) mostrarse como fecha, sin desfase por zona horaria.

#### Scenario: Total alterno sin redondeo por fila

- **WHEN** se calcula el caso A con alterna USD, tasa de desembolso 888,1183 y devaluación estimada 2,5 % mensual
- **THEN** el principal total en USD es 96,24 y no 96,26

#### Scenario: Plazo en meses

- **WHEN** se indica un plazo de 12 meses
- **THEN** el plan tiene 12 cuotas aunque pyloan calcule con años enteros

#### Scenario: Vencimiento a fin de mes

- **WHEN** se calcula un préstamo con inicio el 24/11/2026 y pago a final del mes en la zona horaria America/Caracas
- **THEN** la primera cuota se muestra el 30/11/2026 y no el 29/11/2026

### Requirement: Tasa del plan y tasa de los asientos

La tasa proyectada o fija DEBE (MUST) usarse solo para el plan de amortización. Los asientos DEBEN (MUST) usar la tasa BCV del día de la cuota (última tasa disponible menor o igual a la fecha) y, al publicar cada asiento, `account.move._post` DEBE (MUST) recalcular las líneas con la tasa real y reemplazar `line.rate`.

#### Scenario: Publicación de una cuota con tasa distinta de la proyectada

- **WHEN** se publica el asiento de una cuota cuya tasa BCV del día difiere de la proyectada
- **THEN** el asiento y la línea del plan quedan con la tasa BCV real

### Requirement: Asientos del préstamo

Al confirmar un préstamo con moneda alterna o en divisa, el sistema DEBE (MUST) generar el asiento de asignación publicado (Dr banco o cuenta de desembolso / Cr préstamo corto plazo y largo plazo según el saldo, con corto plazo igual al principal de las próximas 12 cuotas) y, para cada cuota, los asientos de intereses (Dr gasto por intereses), de reclasificación LP→CP con su reverso y, solo si el préstamo está en divisa y la revaluación no es «ninguna», de diferencial cambiario, programados en borrador con `auto_post='at_date'`. Los asientos DEBEN (MUST) usar las cuentas y el diario de «Ajustes para préstamos», que incluye Cuenta de pérdida cambiaria, Cuenta de ganancia cambiaria, Fuente de la tasa y Revaluar saldo.

#### Scenario: Asignación del caso B

- **WHEN** se confirma el caso B con tasa de desembolso 910,3213
- **THEN** el asiento de asignación publicado debita el banco USD por 9.103.213,00 Bs (10.000,00 USD) y acredita el préstamo bancario CP por el mismo monto

#### Scenario: Préstamo sin alterna

- **WHEN** se confirma un préstamo sin moneda alterna ni divisa
- **THEN** se ejecuta el flujo estándar de `account_loans`

### Requirement: Diferencial cambiario

Para préstamos en USD o EUR con revaluación distinta de «ninguna», el diferencial de cada cuota DEBE (MUST) ser el saldo en divisa al inicio del período por (tasa BCV del día de la cuota menos tasa del cierre anterior); en la primera cuota la tasa anterior es la del desembolso. Si la tasa sube DEBE (MUST) registrarse pérdida cambiaria y si baja ganancia cambiaria, repartida entre corto y largo plazo según el saldo de cada uno. Las líneas del préstamo DEBEN (MUST) llevar importe en divisa 0 en el asiento de diferencial.

#### Scenario: La tasa sube

- **WHEN** la tasa BCV de la cuota es mayor que la del cierre anterior
- **THEN** el asiento debita la cuenta de pérdida cambiaria y acredita el préstamo, y `exchange_difference_total` lo acumula

#### Scenario: La tasa baja

- **WHEN** la tasa BCV de la cuota es menor que la del cierre anterior
- **THEN** el asiento acredita la cuenta de ganancia cambiaria

### Requirement: Validaciones, cancelación y vuelta a borrador

Antes de confirmar, el sistema DEBE (MUST) aplicar las validaciones del estándar y exigir las cuentas de largo plazo, corto plazo y gastos, el diario, la tasa al desembolso y, en préstamos en divisa con revaluación distinta de «ninguna», las cuentas de pérdida y ganancia cambiaria. Al cancelar o volver a borrador un préstamo con asientos propios, el sistema DEBE (MUST) revertir los asientos publicados y eliminar o cancelar los borradores, porque un asiento publicado no se puede eliminar con `l10n_ve_accountant`.

#### Scenario: Falta una cuenta requerida

- **WHEN** se confirma un préstamo en divisa con revaluación por cuota sin cuenta de pérdida cambiaria
- **THEN** se lanza un `UserError` que indica que necesita las cuentas de pérdida y ganancia cambiaria (o revaluación «no revaluar») y el préstamo sigue en borrador

#### Scenario: Volver a borrador

- **WHEN** se restablece a borrador un préstamo con la asignación publicada y cuotas en borrador
- **THEN** la asignación se revierte y los borradores se eliminan o cancelan

### Requirement: Traducciones es_VE

Todo texto visible nuevo (campos, selecciones, columnas, mensajes de error, vista previa y asientos) DEBE (MUST) tener su entrada en `i18n/es_VE.po`.

#### Scenario: Usuario en español

- **WHEN** un usuario con idioma es_VE abre el préstamo y el asistente
- **THEN** las etiquetas y mensajes del módulo aparecen en español
