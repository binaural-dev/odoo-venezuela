## MODIFIED Requirements

### Requirement: Razones de traslado permitidas según la operación

Un traslado con `is_return` DEBE (MUST) tener siempre `other_causes` entre las razones permitidas cuando la lista no está vacía (no se fuerza: el usuario puede cambiar el motivo y se conserva); el cómputo depende también de `is_return`.

#### Scenario: Devolución a proveedor

- **WHEN** el traslado de salida es una devolución (`is_return`)
- **THEN** `allowed_reason_ids` incluye `other_causes` y el motivo elegido por el usuario (p. ej. autoconsumo) se conserva

### Requirement: Determinación de guía de despacho

`_compute_is_dispatch_guide` NO DEBE (MUST NOT) marcar guía en las entradas (`incoming`): la devolución de cliente no consume número `GUIDE`. La devolución a proveedor (salida) con «Otras causas» sí es guía.

#### Scenario: Devolución de cliente con Otras causas

- **WHEN** una devolución de cliente (entrada) toma `other_causes`
- **THEN** `is_dispatch_guide` queda en `False` y no se consume `guide_number`

#### Scenario: Devolución a proveedor con Otras causas

- **WHEN** una devolución a proveedor (salida) toma `other_causes`
- **THEN** `is_dispatch_guide` queda en `True`

### Requirement: Marcado de devoluciones

El asistente `stock.return.picking` DEBE (MUST) crear la devolución con `is_return = True`, `transfer_reason_id` = `other_causes` y `other_causes_transfer_reason` = «Devolución» (texto fijo, sin traducir) mediante `_prepare_picking_default_values`; el cambio (exchange) NO DEBE (MUST NOT) recibirlos.

#### Scenario: Valores por defecto de la devolución

- **WHEN** se crea una devolución con el asistente
- **THEN** el traslado tiene motivo `other_causes` y texto «Devolución», a proveedor o de cliente

## ADDED Requirements

### Requirement: Motivo Otras causas en la guía impresa

La guía impresa DEBE (MUST), con motivo `other_causes` y texto, imprimir «<nombre del motivo>: <texto>» (p. ej. «Otras causas: Devolución»); con otro motivo imprime solo el nombre.

#### Scenario: Guía de una devolución

- **WHEN** se imprime la guía de una devolución a proveedor con «Otras causas» y texto «Devolución»
- **THEN** el Motivo de traslado dice «Otras causas: Devolución»
