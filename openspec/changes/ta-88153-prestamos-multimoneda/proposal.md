## Why

El módulo de Préstamos de Odoo Enterprise (`account_loans`) trabaja solo en la moneda de la compañía (Bs): `account.loan.currency_id` es un related de la moneda de la compañía, el plan de amortización no muestra moneda alterna y no existe tratamiento del diferencial cambiario (ticket #88153, «Préstamos Bancarios: cálculo multimoneda con moneda alterna (Bs, USD, EUR) y diferencial cambiario»). Se necesita registrar un préstamo en Bs, USD o EUR con una moneda alterna, ver el plan y los totales en las dos monedas y generar los asientos de asignación, intereses, reclasificación y diferencial cambiario.

Además, el asiento de pago estándar de `account_loans` (Dr préstamo LP / Cr préstamo CP / Dr gasto) no encaja con la asignación en corto y largo plazo que pide la exigencia, y la vista previa estándar del asistente muestra el vencimiento un día antes (29/11 en lugar de 30/11) por un `datetime` formateado en la zona horaria del usuario.

## What Changes

- Addon nuevo `l10n_ve_accountant_loans` 19.0.1.0.0 (extensión, instalación manual, depende de `account_loans` y `l10n_ve_accountant`; NO depende de `l10n_ve_igtf`: un eventual puente `auto_install` para pagar cuotas con `account.payment` en divisa con IGTF queda como cambio aparte). Traducciones en `i18n/es_VE.po`.
- `account.loan`: `loan_currency_id` (Bs, USD o EUR; `currency_id` pasa a seguirla), `alternate_currency_id` (por defecto la moneda alterna de la compañía), `rate_currency_id`, `disbursement_rate`, `installment_rate_mode` (proyectada con devaluación / fija / BCV del día), `estimated_devaluation`, `rate_source`, `revaluation`, cuentas de pérdida y ganancia cambiaria, cuenta de desembolso opcional, importes alternos, `exchange_difference_total` y `duration_display`.
- `account.loan.line`: `rate`, `principal_alt`, `interest_alt`, `payment_alt`, `outstanding_balance_alt` (Float de 6 decimales, sin redondear, para que los totales alternos sumen cada cuota convertida a su tasa).
- Asistente `account.loan.compute.wizard`: moneda del préstamo y alterna, plazo en años o meses (pyloan solo admite años enteros: se calcula con años hacia arriba y se recorta a los meses pedidos), tasa al desembolso, modo de tasa de las cuotas y devaluación estimada; vista previa y plan con columnas alternas y fila de totales; la vista previa usa `date` y no `datetime` (corrige el 29/11 vs 30/11); `_absorb_principal_rounding` evita que el aniversario deje el principal 0,01 corto.
- Regla de tasas: el plan usa la tasa proyectada (o fija); los asientos usan la tasa BCV del día de la cuota (última disponible ≤ fecha) y `_post` recalcula las líneas y reemplaza `line.rate` al publicar.
- `action_confirm`: un préstamo sin moneda alterna ni divisa conserva el flujo estándar (`super`). Los demás generan asientos propios: asignación (se publica; Dr banco o cuenta de desembolso / Cr préstamo CP y LP según saldo), intereses por cuota, reclasificación LP→CP mensual con su reverso y diferencial cambiario (solo préstamos en divisa y revaluación distinta de «ninguna»). Los asientos programados quedan en borrador con `auto_post='at_date'`.
- Diferencial cambiario = saldo en divisa al inicio del período × (tasa del día − tasa del cierre anterior; en la primera cuota la del desembolso). Sube la tasa: pérdida; baja: ganancia. Se reparte CP/LP con el principal de las próximas 12 cuotas.
- `account.move`: `loan_entry_type`, `loan_installment_rate`, `loan_previous_rate` y override de `_post` (`_loan_refresh_before_post`). Es un override justificado: es el único punto por el que pasan el botón, el cron de autopublicación y la publicación programática.
- `action_cancel` y `action_set_to_draft`: revierten los asientos publicados y eliminan o cancelan los borradores (el estándar falla con `l10n_ve_accountant` porque un asiento publicado no se puede eliminar).
- Formulario, pestaña «Ajustes para préstamos» y lista del plan con los campos y columnas nuevos.

## Impact

- Specs afectadas: nueva capacidad `l10n_ve_accountant_loans` (ADDED). No se modifica ninguna spec existente.
- Código: solo el addon nuevo (`models/`, `wizard/`, `views/`, `i18n/`, `tests/`, `README.md`). No se toca `account_loans` (Enterprise) ni `l10n_ve_accountant`.
- Sin cambios de datos para instalaciones existentes: los préstamos sin moneda alterna siguen usando el flujo estándar.
- Hallazgo del estándar documentado: la vista previa del asistente de `account_loans` muestra el vencimiento un día antes con zona horaria America/Caracas; las líneas guardadas son correctas.
- Las pruebas crean su propia compañía en Bs porque la compañía de prueba por defecto está en USD.
- Pago de cuotas: el asiento de pago se registra por el extracto o el diario bancario (probado con conciliación de extracto). Pagar con `account.payment` en divisa con IGTF queda fuera (posible puente `auto_install` con `l10n_ve_igtf`).
