# Unidad tributaria indexada para ISLR

## Why

La reforma del Código Orgánico Tributario (Gaceta Oficial Extraordinaria 7.120 del 28/12/2026, vigente desde el 31/12/2026) ata la unidad tributaria al tipo de cambio oficial de la moneda de mayor valor del BCV hasta el 31/12/2028; desde 2029 prevé un reajuste mensual por INPC. Solo las retenciones de ISLR usan la unidad en este módulo, a través del sustraendo.

Sin este cambio:

- la unidad habría que cargarla a mano cada vez que cambia una tasa;
- una retención registrada con retraso tomaría el sustraendo de hoy y no el de su fecha;
- no quedaría historial de con qué unidad se calculó cada sustraendo.

El texto literal de la Gaceta no se ha verificado: la base son reseñas que coinciden entre sí.

## What Changes

- La unidad tributaria se genera desde las tasas USD/EUR desde el 31/12/2026 y deja de poder cargarse, editarse o borrarse a mano.
- Las líneas ISLR usan la unidad y el porcentaje de la fecha contable.
- Las retenciones anteriores al 31/12/2026 usan la última unidad publicada antes de esa fecha.
- Historial de sustraendos por tarifa.
- La marca «Activa» deja de mostrarse y de restringir la edición.

## Decisiones que no vienen de la ley

- Sin fecha final: desde 2029 las tasas siguen fijando la unidad hasta implementar el INPC.
- Solo se comparan USD y EUR.
- Las retenciones anteriores toman el último valor del modelo anterior, no el vigente en su fecha.
- Un borrador de cliente conserva los montos del comprobante recibido.

## Non-goals

- Ajuste mensual por INPC desde 2029.
- Diferencial cambiario sobre lo retenido y sustraendo repetido en notas de débito (pendientes de criterio contable).
- IVA y retención municipal (no usan la unidad tributaria).
- Porcentajes cambiados antes de instalar: no se pueden reconstruir.
