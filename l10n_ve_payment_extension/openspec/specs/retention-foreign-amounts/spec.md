# Montos en moneda alterna de las retenciones

## Purpose
Dejar asentado que los campos `foreign_*` de las retenciones no se usan hoy.
Se van a eliminar o reutilizar cuando se hagan las retenciones indexadas.

## Requirements

### Requirement: Los campos foreign_* de las retenciones se ignoran
Ningún cambio, prueba o revisión SHALL corregir, verificar ni bloquearse por
los valores de `foreign_invoice_amount`, `foreign_retention_amount` y demás
campos `foreign_*` de las retenciones.

#### Scenario: Un monto alterno vacío o distinto
- **WHEN** un campo `foreign_*` de una retención queda en 0 o con otro valor
- **THEN** no se trata como fallo
