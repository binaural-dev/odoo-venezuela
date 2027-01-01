## 1. Módulo y modelos

- [x] 1.1 Addon `l10n_ve_accountant_loans` 19.0.1.0.4 (depende de `account_loans` y `l10n_ve_accountant`)
- [x] 1.2 `account.loan`: moneda del préstamo y alterna, tasa al desembolso, modo de tasa (fija o BCV), fuente de tasa, cuenta de desembolso, importes alternos; cuentas CP/LP filtradas por tipo
- [x] 1.3 `account.loan.line`: `rate` y principal, interés, pago y balance alternos sin redondear
- [x] 1.4 `account.move`: campos de tipo de asiento y tasas; `_post` recalcula con la tasa BCV del día y reemplaza `line.rate`

## 2. Asistente y plan

- [x] 2.1 Campos nuevos en el asistente y plazo en años o meses
- [x] 2.2 Vista previa y plan con columnas alternas, fila de totales y vencimientos como `date` (corrige 29/11 vs 30/11)
- [x] 2.3 La vista previa y el plan guardado absorben igual el redondeo de pyloan
- [x] 2.4 Vista previa con todas las cuotas, columnas autoajustadas, tasa con la precisión «Tasa» con formato local y diálogo extra-large
- [x] 2.5 Al aplicar, validar que existan las tasas de las cuotas ya vencidas

## 3. Asientos

- [x] 3.1 Asignación, intereses (no con interés 0) y reclasificación LP→CP sin reverso (CP/LP por las próximas 12 cuotas)
- [x] 3.2 Préstamo sin alterna conserva el flujo estándar
- [x] 3.3 Cancelar y volver a borrador revierten lo publicado y eliminan o cancelan los borradores
- [x] 3.4 Validaciones previas a confirmar (`_check_multicurrency_requirements`, moneda de la cuenta de desembolso, tasas de las cuotas vencidas)
- [x] 3.5 «Saltarse hasta» incluye la fecha; tasa exacta del día al publicar
- [x] 3.7 Review del PR: el reverso invierte la alterna, «Saltarse hasta» cierra el préstamo, el largo plazo se concilia y los asientos publicados sobreviven a «Reiniciar»
- [x] 3.8 Sin Diario de pago: deuda pendiente visible y cierre solo con la deuda saldada
- [x] 3.9 Review del PR: «Reiniciar» conserva lo publicado también sin moneda alterna, los préstamos existentes siguen en el flujo estándar, monedas bloqueadas con plan calculado y el pago no concilia intereses de otra cuota
- [x] 3.6 Se quitan devaluación estimada, revaluar saldo, cuentas cambiarias y el asiento de diferencial (QA 02/12/2026)

## 4. Vistas, traducciones y documentación

- [x] 4.1 Formulario, pestaña de ajustes y lista del plan; asistente con los campos ordenados
- [x] 4.2 `i18n/es_VE.po` (`msgfmt -c` sin errores)
- [x] 4.3 `README.md` con la regla, los asientos y cómo correr las pruebas

## 5. Verificación

- [x] 5.1 80 pruebas en `/l10n_ve_accountant_loans`, todas con Form y con los casos de la hoja de la tarea (plan, flujo de asientos con conciliación de extracto, tasas, validaciones y traducción es_VE)
- [x] 5.1b Repetir las pruebas en una instalación limpia (`-i l10n_ve,l10n_ve_accountant_loans`)
- [x] 5.2 Repetir las pruebas sobre la base de la rama rebasada en `maintenance-19.0`
- [ ] 5.3 Navegador: casos A, B y C de la tarea con las tasas del 25/11/2026 (USD 888,1183 y EUR 989,7190)
- [x] 5.4 Push de la rama y revisión del PR
- [ ] 5.5 Archivar el cambio (`openspec archive`) al cerrar el ticket (lo hace el líder)
