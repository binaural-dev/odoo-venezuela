# Venezuela - Contabilidad - Préstamos multimoneda (`l10n_ve_accountant_loans`)

Extiende `account_loans` (Enterprise) sin modificarlo. Depende de `account_loans` y de
`l10n_ve_accountant` (moneda alterna `foreign_currency_id` de la compañía, tasas BCV por fecha en
`res.currency.rate` y los campos de moneda alterna de los apuntes). No depende de `l10n_ve_igtf`:
la cuota se paga desde el diario del banco o se concilia con el extracto, flujos donde el IGTF no
interviene. Si algún cliente paga cuotas con `account.payment` en divisa con IGTF activo, se
agrega un módulo puente `auto_install`.

## Qué cambia

* El préstamo se registra en Bs, USD o EUR (`loan_currency_id`) con una moneda alterna
  (`alternate_currency_id`). Una de las dos es siempre la de la compañía: en un préstamo en divisa la
  alterna es Bs; en un préstamo en Bs la alterna es USD o EUR (por defecto la de la compañía).
* Asistente "Calcular": moneda, alterna, plazo en años o meses, tasa al desembolso y tasa de las
  cuotas (fija, solo referencial del plan / BCV del día). La previsualización y el plan muestran todas las cuotas en ambas
  monedas y una fila de totales.
* Ajustes para préstamos: fuente de la tasa y cuenta de desembolso (opcional). Las cuentas de corto
  plazo (pasivo corriente) y largo plazo (pasivo no corriente) se filtran por tipo.

## Regla de tasas

En el plan, la tasa de las cuotas es la del desembolso (fija) o la BCV del día de cada cuota; en los
días que aún no tienen tasa se usa la última cargada (no hay devaluación estimada). Los asientos usan
la tasa BCV **exacta** del día de la cuota: sin ella no se publican (misma regla que el resto de la
localización) y, al publicar, la tasa de la línea del plan se reemplaza por la real. Con fuente de tasa
"manual" usan la escrita en la línea. Al aplicar y al confirmar se avisa, con la lista completa, si
falta la tasa de alguna cuota ya vencida; las futuras no importan.

Las tasas son "moneda de la compañía por 1 unidad de la divisa" (888,1183 Bs por USD).

Los totales en moneda alterna suman cada cuota convertida con su propia tasa, sin redondear cada
fila (el total del Caso A es 96,24 USD aunque la suma de las filas redondeadas dé 96,26): por eso el
principal en alterna no es el monto prestado convertido al desembolso.

## Diferencial cambiario

Este módulo **no genera asientos de diferencial cambiario**: en un préstamo en USD o EUR los apuntes
llevan el importe en la divisa (`amount_currency`) y la revaluación estándar de Odoo para moneda
extranjera registra la diferencia contra la tasa del día. Así no se registra dos veces (con el pago, la
conciliación bancaria genera el diferencial realizado). Un préstamo en Bs no tiene diferencial: la
alterna es solo referencial (`foreign_debit`/`foreign_credit` de los apuntes, en USD o EUR).

**Cuentas con moneda.** La revaluación estándar solo incluye las cuentas cuya moneda es distinta de la
de la compañía (las cuentas sin moneda quedan fuera del informe). Por eso, en un préstamo en divisa
las cuentas de corto y largo plazo deben tener la moneda del préstamo (una pareja de cuentas por
divisa): el formulario solo las ofrece así y al confirmar se avisa si no la tienen. Un préstamo en Bs
usa cuentas sin moneda. Se revalúa con el informe estándar de contabilidad (Informes > Ganancias y
pérdidas no realizadas por moneda) al cierre de cada mes.

**Largo plazo.** En un préstamo en divisa de más de 12 cuotas, cada reclasificación publicada se
concilia contra la deuda de largo plazo: Odoo registra la diferencia entre la tasa del desembolso y
la de la reclasificación. La cuenta pasa a ser conciliable y queda anotado en el chatter.

## Asientos (al confirmar, en el diario del préstamo, con publicación automática "A la fecha")

| Asiento | Fecha | Líneas |
|---|---|---|
| Asignación (si hay cuenta de desembolso y no hay "Saltarse hasta"; la cuenta debe estar en la moneda del préstamo o sin moneda) | desembolso, tasa al desembolso | Dr banco / Cr CP (principal de las próximas 12 cuotas) / Cr LP (resto) |
| Intereses (no se genera si el interés es 0) | fecha de la cuota | Dr gasto por intereses / Cr CP |
| Reclasificación LP → CP | fecha de la cuota | Dr LP / Cr CP por el principal de la cuota que entra en la ventana de 12 |

"Saltarse hasta" incluye la fecha indicada: las cuotas con esa fecha o anteriores no generan asientos.
Tampoco se genera la asignación: la deuda inicial la registra Contabilidad (saldo de apertura) y los
pagos que la amortizan se concilian a mano contra ese saldo. La distribución analítica puesta en un
asiento en borrador se conserva al publicarlo.

Con **Diario de pago** (diario de banco) en Ajustes, la asignación y un asiento de **pago de cada
cuota** (Dr CP por principal + interés / Cr cuenta de pagos pendientes del diario, o su banco si no
tiene, a la tasa BCV del día de la cuota) se crean en ese diario. Ese asiento es el marcador de la
cuota (`is_loan_payment_move`): el balance pendiente baja y el préstamo se cierra cuando todos están
publicados. Al publicar la cuota, el pago **se concilia contra la deuda** (primero el interés de la
cuota y luego la asignación y reclasificaciones, de la más antigua): Odoo genera solo el
diferencial cambiario realizado. Después, el extracto bancario se concilia con la cuenta de pagos
pendientes (una diferencia de tasa entre la cuota y el movimiento real también la registra Odoo). La
cuenta de corto plazo pasa a ser conciliable. Sin diario de pago, el pago se registra desde el
extracto o el diario del banco contra la cuenta del préstamo y el marcador es el asiento de intereses.
En ese caso el préstamo no se cierra solo: el formulario muestra la **Deuda pendiente** y «Cerrar»
se rechaza hasta conciliar los pagos contra los asientos del préstamo. Sin diario de pago se exige la
cuenta de desembolso y no se admite «Saltarse hasta», porque la deuda no quedaría registrada.

### Qué genera el estándar

`account_loans` crea, por cuota, un asiento de pago (Dr LP principal / Cr CP pago / Dr gasto) y una
reclasificación mensual LP→CP con su reversa. Parte de que el préstamo está registrado en LP, así que
no es compatible con la asignación en CP/LP de este módulo (el pago contra LP quedaría en negativo en
un préstamo a 12 meses). Por eso los préstamos con moneda alterna o en divisa usan los asientos de
arriba; un préstamo sin moneda alterna (compañía sin `foreign_currency_id`) conserva el estándar.

## Instalación y cambios de moneda

Los préstamos que ya existían y no están en borrador quedan sin moneda alterna (flujo estándar). Un
préstamo con el plan calculado no admite cambiar de moneda: hay que reiniciarlo.

## Hallazgos sobre el estándar

* **Fechas un día antes (29/11, 30/12, 27/02):** `pyloan` devuelve `datetime` a medianoche y el asistente
  estándar los pasa tal cual a `format_date`, que los convierte de UTC a la zona del usuario
  (`America/Caracas`, UTC-4) y los muestra un día antes. Las líneas guardadas sí quedan con la fecha
  correcta (el campo `Date` descarta la hora). Este módulo muestra la fecha de calendario.
* **Cancelar / volver a borrador:** el estándar borra los asientos publicados y `l10n_ve_accountant`
  lo impide ("no puede borrar un apunte publicado"). Aquí los publicados se revierten y los borradores
  se borran (o se cancelan si alguna vez se publicaron). El reverso invierte también la moneda
  alterna, y un asiento que estuvo publicado nunca se borra al reiniciar el plan: se desliga de su
  cuota.
* **Pago "En el aniversario":** `pyloan` puede dejar la suma de los principales a centavos del monto y
  Odoo no deja confirmar; la última cuota absorbe esa diferencia.

## Pruebas

`odoo -d <db> -i l10n_ve,l10n_ve_accountant_loans --test-enable --test-tags=/l10n_ve_accountant_loans`

Cada prueba recorre el flujo completo (asistente con `Form` → aplicar → confirmar → publicación
automática → pago → cierre). Casos A, B y C; plazo en años y en meses; los dos tipos de pago; métodos
30E/360 y A/365F; tasa BCV y fija; plan con tasas futuras; tasa exacta al publicar; tasas pasadas
faltantes al aplicar; interés 0; "Saltarse hasta"; cuenta de desembolso en otra moneda; pago desde un
extracto bancario (account_accountant); cancelación; traducciones es_VE.
