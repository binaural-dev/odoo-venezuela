## ADDED Requirements

### Requirement: REQ-DON-037 · «Es Donación» solo donde corresponde
El campo `is_donation` del formulario de `account.move` DEBE (MUST) mostrarse solo en los asientos manuales (`move_type == 'entry'`) y en los documentos que ya están marcados como donación; en una factura, nota de crédito o nota de débito de cliente o de proveedor que no es donación NO DEBE (MUST NOT) aparecer. En un documento que no es asiento manual el campo es de solo lectura, y en el asiento manual solo se edita en borrador.

#### Scenario: Factura o nota normal
- **Dado** una factura de venta, una factura de proveedor o una nota de crédito o de débito que no es donación
- **Cuando** se abre
- **Entonces** «Es Donación» no aparece

#### Scenario: Factura y nota de crédito de una venta de donación
- **Dado** la factura de una venta de donación y su nota de crédito
- **Cuando** se abren
- **Entonces** «Es Donación» aparece marcado y de solo lectura

#### Scenario: Asiento manual
- **Dado** un asiento manual en borrador
- **Cuando** se abre
- **Entonces** «Es Donación» aparece y se puede editar, para registrar una donación en dinero

### Requirement: REQ-DON-038 · Tipos de donación fuera de los traslados normales
El selector «Tipo de operación» del formulario de traslados (`picking_type_domain`) NO DEBE (MUST NOT) ofrecer los tipos marcados `is_donation_picking_type` a un traslado que no es donación: un traslado hecho así no queda marcado como donación y se salta el destinatario, el motivo y los documentos. Un traslado que ya es donación (creado desde el menú Donaciones, desde la tarjeta de su tipo o desde un pedido de donación) DEBE (MUST) conservar la lista completa. Los tipos estándar, también los del almacén de donaciones, se siguen ofreciendo.

#### Scenario: Traslado normal
- **Dado** Inventario > Operaciones > Traslados > Nuevo
- **Cuando** se abre la lista «Tipo de operación», incluido «Buscar más…»
- **Entonces** no aparecen los tipos marcados como donación

#### Scenario: Menú Donaciones
- **Dado** el menú Donaciones
- **Cuando** se crea un traslado nuevo
- **Entonces** el selector ofrece solo los tipos marcados como donación y el traslado queda marcado como donación

#### Scenario: Traslado que ya es donación
- **Dado** un traslado marcado como donación
- **Cuando** se abre su formulario
- **Entonces** su tipo de donación sigue disponible

### Requirement: REQ-DON-039 · Formulario de donación por pasos y sin campos que no aplican
El formulario de un traslado que es donación (`is_donation`) NO DEBE (MUST NOT) mostrar «Es consignación», «Es devolución», «Es guía de despacho» ni «Fecha de Recepción», en ningún estado: una donación no es consignación, no se devuelve (REQ-DON-007), su certificado reemplaza a la guía de despacho y nadie la recibe después. Mientras la donación es un registro nuevo (sin guardar), el formulario DEBE (MUST) mostrar los campos por pasos, cada uno con lo que ya se puede llenar. Un traslado que no es donación NO DEBE (MUST NOT) cambiar. Ningún campo necesario para guardar o validar queda oculto en el paso en que se llena.

| Paso | Qué se ve |
|---|---|
| Al dar Nuevo | Tipo de operación, Fecha programada y Es Donación |
| Con el tipo | Entrega: Dirección de entrega, Ubicación de origen, Motivo de Donación y Motivo de traslado. Recepción: Recibir de y Ubicación de destino |
| Con la ubicación | Su dirección (Dirección de Origen o de Destino), solo si tiene una cargada |
| Con el destinatario o el donante (o, en una entrega, el motivo de donación) | Documento origen y las pestañas Operaciones, Información adicional y Nota |

#### Scenario: Donación nueva
- **Dado** Inventario > Operaciones > Traslados > Donaciones > Nuevo
- **Cuando** se abre
- **Entonces** solo se ven Tipo de operación, Fecha programada y Es Donación

#### Scenario: Entrega y recepción
- **Dado** una donación nueva
- **Cuando** se elige «Entrega de Donaciones»
- **Entonces** aparecen Dirección de entrega, Ubicación de origen, Motivo de Donación y Motivo de traslado «Donación»
- **Y** si se elige «Donaciones Recibidas» aparecen Recibir de y Ubicación de destino, sin los motivos

#### Scenario: Destinatario, donante o motivo
- **Dado** una donación nueva con el tipo elegido
- **Cuando** se elige el destinatario o el donante, o se escribe el motivo de una entrega
- **Entonces** aparecen Documento origen y las pestañas Operaciones, Información adicional y Nota, para poder cargar la mercancía

#### Scenario: Ubicación sin dirección
- **Dado** una ubicación sin dirección cargada
- **Cuando** se elige
- **Entonces** no aparece Dirección de Origen ni de Destino en blanco

#### Scenario: Donación ya guardada
- **Dado** una donación ya guardada, aunque sea un borrador sin destinatario ni motivo
- **Cuando** se abre
- **Entonces** se ve completa, como antes, sin «Es consignación», «Es devolución», «Es guía de despacho» ni «Fecha de Recepción»

#### Scenario: Traslado normal
- **Dado** Inventario > Operaciones > Traslados > Nuevo
- **Cuando** se abre
- **Entonces** se ve igual que antes, con «Es consignación» y «Es devolución»
