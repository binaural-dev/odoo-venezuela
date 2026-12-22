Una tarea por unidad de trabajo. Orden de commits: [FEAT] por addon, [I18N], [DOCS], [TEST].

## T1. [FEAT] modelo `l10n_ve_donation.report` (5 fuentes con la reversión de mercancía)
- **Estado**: ✅ Hecho
- **Archivos**: `report/donation_report.py`, `security/ir.model.access.csv`, `security/ir_rule.xml`
- **Done when**: REQ-DON-046 a 050 y 053; sin doble conteo (traslado, asiento de valoración, extracto, venta); fecha de mercancía en hora de Caracas.

## T2. [FEAT] vistas, filtros, agrupaciones y menú
- **Estado**: ✅ Hecho
- **Archivos**: `report/donation_report_views.xml`
- **Done when**: REQ-DON-045 y 051 (lista, búsqueda, período, Excel); tabla dinámica y gráfico al final.

## T3. [FEAT] asistente y PDF «Resumen de donaciones»
- **Estado**: ✅ Hecho
- **Archivos**: `wizard/donation_report_wizard.py`, `report/donation_summary_*.xml`
- **Done when**: REQ-DON-052.

## T4. [I18N] es_VE · [DOCS] spec, versión · [TEST] pruebas
- **Estado**: ✅ Hecho
- **Done when**: las 11 aceptaciones de la tarea (con el cambio de reversión), cuadre contra el Libro mayor en las dos monedas, estándar/AVCO/FIFO, recepción con valor declarado y «sin valor fiable».
