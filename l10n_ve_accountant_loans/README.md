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
* Asistente "Calcular": moneda, alterna, plazo en años o meses, tasa al desembolso, tasa de las
  cuotas (proyectada con devaluación / fija / BCV del día) y devaluación estimada. La previsualización
  y el plan muestran los montos en ambas monedas y una fila de totales.
* Ajustes para préstamos: cuentas de pérdida y ganancia cambiaria, fuente de la tasa, revaluación del
  saldo y cuenta de desembolso (opcional).

## Regla de tasas

La tasa proyectada (o fija) solo sirve para el plan de amortización. Los asientos usan la tasa BCV del
día de la cuota (la última anterior si ese día no hay) y, al publicar cada cuota, la tasa proyectada
de la línea se reemplaza por la real. Con fuente de tasa "manual" usan la escrita en la línea.

Las tasas son "moneda de la compañía por 1 unidad de la divisa" (888,1183 Bs por USD).

Los totales en moneda alterna suman cada cuota convertida con su propia tasa, sin redondear cada
fila (el total del Caso A es 96,24 USD aunque la suma de las filas redondeadas dé 96,26): por eso el
principal en alterna no es el monto prestado convertido al desembolso.

## Diferencial cambiario (solo préstamos en USD o EUR)

Por cuota: `saldo en divisa al inicio del período × (tasa del día de la cuota − tasa del cierre anterior)`.
En la primera cuota la tasa anterior es la del desembolso. Si la tasa sube es pérdida cambiaria; si
baja, ganancia. Se reparte entre corto plazo (principal de las próximas 12 cuotas) y largo plazo (el
resto) según el saldo de cada uno. Las líneas del préstamo llevan `amount_currency` 0 en divisa: es un
ajuste solo en Bs. Se calcula al publicar la cuota, con la tasa real; el asiento en borrador del
momento de confirmar lleva la proyectada.

Con "Revaluar saldo" en "No revaluar" no se genera diferencial (se usa la revaluación estándar de
Odoo) para no registrarlo dos veces. "Solo al cierre de mes" fecha el diferencial el último día del mes
de la cuota. Si la cuota se paga con otra tasa, la diferencia restante es diferencial realizado y la
genera la conciliación bancaria estándar. Un préstamo en Bs no genera diferencial: la alterna es solo
referencial (campos `foreign_debit`/`foreign_credit` de los apuntes, en USD o EUR).

## Asientos (al confirmar, en el diario del préstamo, con publicación automática "A la fecha")

| Asiento | Fecha | Líneas |
|---|---|---|
| Asignación (si hay cuenta de desembolso y no hay "Saltarse hasta") | desembolso, tasa al desembolso | Dr banco / Cr CP (principal de las próximas 12 cuotas) / Cr LP (resto) |
| Intereses | fecha de la cuota | Dr gasto por intereses / Cr CP |
| Diferencial cambiario | fecha de la cuota (o fin de mes) | pérdida: Dr pérdida / Cr CP y LP; ganancia: Dr CP y LP / Cr ganancia |
| Reclasificación LP → CP | fecha de la cuota | Dr LP / Cr CP por el principal de la cuota que entra en la ventana de 12 |

El pago de la cuota (Dr CP / Cr banco) se registra desde el diario del banco o se concilia con el
extracto contra la cuenta del préstamo. El asiento de intereses es el marcador de cada cuota
(`is_loan_payment_move`): el préstamo pasa a "cerrado" cuando todos están publicados.

### Qué genera el estándar

`account_loans` crea, por cuota, un asiento de pago (Dr LP principal / Cr CP pago / Dr gasto) y una
reclasificación mensual LP→CP con su reversa. Parte de que el préstamo está registrado en LP, así que
no es compatible con la asignación en CP/LP de este módulo (el pago contra LP quedaría en negativo en
un préstamo a 12 meses). Por eso los préstamos con moneda alterna o en divisa usan los asientos de
arriba; un préstamo sin moneda alterna (compañía sin `foreign_currency_id`) conserva el estándar.

## Hallazgos sobre el estándar

* **Fechas un día antes (29/11, 30/12, 27/02):** `pyloan` devuelve `datetime` a medianoche y el asistente
  estándar los pasa tal cual a `format_date`, que los convierte de UTC a la zona del usuario
  (`America/Caracas`, UTC-4) y los muestra un día antes. Las líneas guardadas sí quedan con la fecha
  correcta (el campo `Date` descarta la hora). Este módulo muestra la fecha de calendario.
* **Cancelar / volver a borrador:** el estándar borra los asientos publicados y `l10n_ve_accountant`
  lo impide ("no puede borrar un apunte publicado"). Aquí los publicados se revierten y los borradores
  se borran (o se cancelan si alguna vez se publicaron).
* **Pago "En el aniversario":** `pyloan` puede dejar la suma de los principales a centavos del monto y
  Odoo no deja confirmar; la última cuota absorbe esa diferencia.

## Pruebas

`odoo -d <db> -i l10n_ve,l10n_ve_accountant_loans --test-enable --test-tags=/l10n_ve_accountant_loans`

Cada prueba recorre el flujo completo (asistente con `Form` → aplicar → confirmar → publicación
automática → pago → cierre). Casos A, B y C; plazo en años y en meses; los dos tipos de pago; métodos
30E/360 y A/365F; tasa que sube, que baja y que cambia de sentido; revaluación mensual, al cierre de
mes y sin revaluar; tasa manual; pago desde un extracto bancario (account_accountant); cancelación;
traducciones es_VE.
