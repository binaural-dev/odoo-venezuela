# Unidad tributaria indexada para ISLR

## Why

Con la reforma del COT, desde el 31/12/2026 la unidad tributaria es la tasa oficial BCV de la moneda de mayor valor. El sustraendo de ISLR cambia con ella y no quedaba historial.

## What Changes

- La unidad tributaria se genera desde las tasas USD/EUR.
- Las líneas ISLR usan la unidad y el porcentaje de la fecha contable.
- Historial de sustraendos por tarifa.
- La marca «Activa» deja de mostrarse y de restringir la edición.

## Non-goals

- Ajuste mensual por INPC previsto desde 2029: hasta implementarlo, las tasas siguen fijando la unidad.
- Diferencial cambiario sobre lo retenido y sustraendo repetido en notas de débito (pendientes de criterio contable).
- IVA y retención municipal (no usan la unidad tributaria).
- Porcentajes cambiados antes de instalar: no se pueden reconstruir.
