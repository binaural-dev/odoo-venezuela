## ADDED Requirements

### Requirement: Cambiar la lista de precios no modifica la orden guardada

El `onchange` de `pricelist_id` DEBE (MUST) recalcular los precios sobre el formulario en edición y no escribir en la orden guardada ni publicar mensajes antes de guardar.

#### Scenario: Cambio de lista de precios sin guardar

- **WHEN** se cambia la lista de precios de una orden guardada y no se guarda
- **THEN** la orden en base de datos conserva sus precios (`test_12`)
