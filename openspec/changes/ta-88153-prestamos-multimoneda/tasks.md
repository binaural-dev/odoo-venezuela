## 1. Módulo y modelos

- [x] 1.1 Addon `l10n_ve_accountant_loans` 19.0.1.0.0 (depende de `account_loans` y `l10n_ve_accountant`)
- [x] 1.2 `account.loan`: moneda del préstamo y alterna, tasa al desembolso, modo de tasa, devaluación estimada, fuente de tasa, revaluación, cuentas cambiarias y de desembolso, importes alternos y total de diferencial
- [x] 1.3 `account.loan.line`: `rate` y principal, interés, pago y balance alternos sin redondear
- [x] 1.4 `account.move`: campos de tipo de asiento y tasas; `_post` recalcula con la tasa BCV del día y reemplaza `line.rate`

## 2. Asistente y plan

- [x] 2.1 Campos nuevos en el asistente y plazo en años o meses
- [x] 2.2 Vista previa y plan con columnas alternas, fila de totales y vencimientos como `date` (corrige 29/11 vs 30/11)
- [x] 2.3 `_absorb_principal_rounding` para el pago en el aniversario

## 3. Asientos

- [x] 3.1 Asignación, intereses, reclasificación LP→CP con reverso y diferencial cambiario (CP/LP por las próximas 12 cuotas)
- [x] 3.2 Préstamo sin alterna conserva el flujo estándar
- [x] 3.3 Cancelar y volver a borrador revierten lo publicado y eliminan o cancelan los borradores
- [x] 3.4 Validaciones previas a confirmar (`_check_multicurrency_requirements`)

## 4. Vistas, traducciones y documentación

- [x] 4.1 Formulario, pestaña de ajustes y lista del plan; asistente con los campos ordenados
- [x] 4.2 `i18n/es_VE.po` y `.pot` (`msgfmt -c` sin errores)
- [x] 4.3 `README.md` con la regla, los asientos y cómo correr las pruebas

## 5. Verificación

- [x] 5.1 34 pruebas en `/l10n_ve_accountant_loans` (plan, flujo de asientos con conciliación de extracto, diferencial, validaciones y traducción es_VE), también en instalación limpia
- [ ] 5.2 Repetir las pruebas sobre la base de la rama rebasada en `maintenance-19.0`
- [ ] 5.3 Navegador: casos A, B y C de la tarea con las tasas del 25/11/2026 (USD 888,1183 y EUR 989,7190)
- [ ] 5.4 Push de la rama y revisión del PR
- [ ] 5.5 Archivar el cambio (`openspec archive`) al cerrar el ticket (lo hace el líder)
