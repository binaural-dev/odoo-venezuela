## ADDED Requirements

### Requirement: REQ-DON-050 · Cuenta de gasto por IVA de retiros por donación
La compañía DEBE (MUST) tener el ajuste «Cuenta de gasto por IVA de retiros por donación» (`res.company.donation_withdrawal_vat_account_id`), en «Ajustes de guía de despacho», que acepta una cuenta de cualquier tipo. El ajuste NO DEBE (MUST NOT) guardarse con una cuenta de IVA débito fiscal (las de las líneas de impuesto de los impuestos de venta de la compañía).

#### Scenario: Cuenta de gasto
- **WHEN** se elige una cuenta de gasto propia
- **THEN** se guarda

#### Scenario: Cuenta del IVA débito fiscal
- **WHEN** se elige la cuenta del IVA débito fiscal
- **THEN** no se guarda y el mensaje explica que el débito fiscal no se registraría

### Requirement: REQ-DON-051 · Valor de mercado de la entrega de donación
Cada línea de una entrega de donación sin venta DEBE (MUST) llevar el «Valor de mercado unitario» (`stock.move.donation_market_value`, en la unidad de la línea y la moneda de la compañía), propuesto con el precio de venta del producto al elegirlo y editable: guardar la entrega NO DEBE (MUST) devolverlo al precio de venta. La entrega NO DEBE (MUST NOT) validarse con una línea sin valor de mercado o con un valor menor que el costo unitario. El asiento de la donación y el recibo siguen al costo.

La validación DEBE (MUST) aplicarse a toda entrega de donación, se use o no «Crear factura», y el mensaje DEBE (MUST) indicar los montos en la moneda de la compañía, que la entrega no se valida hasta corregir el valor en la columna «Valor de mercado unitario» de la línea, y que el valor se propone con el precio de venta del producto.

#### Scenario: Valor de mercado menor que el costo
- **WHEN** se intenta validar una entrega con valor de mercado menor que el costo, aunque no se vaya a usar «Crear factura»
- **THEN** no se valida y el mensaje indica los dos montos, dónde corregirlo y que el valor se propone con el precio de venta

#### Scenario: Valor de mercado vacío
- **WHEN** se intenta validar una entrega con una línea sin valor de mercado
- **THEN** no se valida y el mensaje indica que es obligatorio en toda entrega de donación

#### Scenario: Valor propuesto
- **WHEN** se agrega un producto a la entrega
- **THEN** el valor de mercado es su precio de venta

### Requirement: REQ-DON-052 · Documento de retiro de inventario por donación
El botón «Crear factura» de una entrega de donación validada y sin venta DEBE (MUST) emitir una factura a nombre de la propia compañía (su razón social y RIF), con número de control, la leyenda «Retiro de inventario por donación», una línea por producto con cantidad, valor de mercado e impuesto del producto, y NO DEBE (MUST NOT) generar nota de crédito, ingreso por venta ni cuenta por cobrar abierta. DEBE (MUST) generar el asiento Debe cuenta configurada / Haber IVA débito fiscal por el IVA del retiro, aparte del asiento de la donación. El documento NO DEBE (MUST NOT) llevar costo de venta: la salida del inventario ya quedó en el asiento de la donación, así que el documento no DEBE (MUST NOT) volver a acreditar el inventario. Un producto exento DEBE (MUST) emitirse igual, sin asiento de IVA y sin tocar la cuenta configurada. Un producto gravado sin cuenta configurada NO DEBE (MUST NOT) crear el documento y el mensaje DEBE (MUST) pedir configurarla. Una entrega NO DEBE (MUST NOT) tener dos documentos de retiro vigentes. Validar la entrega por sí solo no emite el documento.

#### Scenario: Producto gravado al 16 %
- **WHEN** se valida una entrega de 2 u (costo 5.000, valor de mercado 20.000) y se usa «Crear factura»
- **THEN** el documento tiene base 40.000,00 e IVA 6.400,00, el asiento es Debe cuenta configurada 6.400,00 / Haber IVA débito fiscal 6.400,00 y el asiento de la donación sigue en 10.000,00

#### Scenario: Producto exento
- **WHEN** se crea el documento de un producto exento
- **THEN** sale con base exenta y el efecto neto en contabilidad es cero

#### Scenario: Sin costo de venta
- **WHEN** se crea el documento de retiro de un producto almacenable con valoración automática
- **THEN** no tiene líneas de costo de venta y el saldo del inventario no cambia respecto del asiento de la donación

#### Scenario: Botón en la entrega validada
- **WHEN** se valida una entrega de donación sin venta
- **THEN** el botón «Crear factura» aparece en la entrega hasta que se crea el documento de retiro

#### Scenario: Facturación automática
- **WHEN** corre la facturación automática de entregas pendientes (cron) y hay entregas de donación validadas
- **THEN** no se emite el documento de retiro: solo se emite con el botón «Crear factura»

#### Scenario: Entrega validada antes del valor de mercado
- **WHEN** una entrega de donación ya validada tiene una línea sin valor de mercado
- **THEN** el botón «Crear factura» no se muestra, porque solo produciría un error

#### Scenario: Varias entregas
- **WHEN** se usa «Crear factura» en varias entregas de donación a la vez
- **THEN** se devuelven los documentos de todas, no solo el último

#### Scenario: Sin usar el botón
- **WHEN** se valida una entrega y no se usa «Crear factura»
- **THEN** queda el asiento al costo y el recibo, y la salida no aparece en el Libro de Ventas

#### Scenario: Sin cuenta configurada
- **WHEN** se usa «Crear factura» con un producto gravado y sin cuenta configurada
- **THEN** no se crea y el mensaje pide configurarla

### Requirement: REQ-DON-053 · Libro de Ventas y recibo con el retiro
El documento de retiro DEBE (MUST) aparecer en el Libro de Ventas con su número de control, el RIF de la compañía, la base (valor de mercado) y el IVA, y el exento como venta interna no gravada. El saldo del mes de la cuenta configurada DEBE (MUST) ser igual al débito fiscal de los retiros. El recibo de donación DEBE (MUST) mantener sus montos al costo y, si hay documento de retiro, mostrar su referencia.

#### Scenario: Recibo con documento de retiro
- **WHEN** se imprime el recibo de una entrega con documento de retiro
- **THEN** los montos siguen al costo y se muestra la referencia del documento

#### Scenario: Retiro exento en el Libro de Ventas
- **WHEN** se genera el Libro de Ventas con la alícuota exenta configurada y un retiro exento de 900,00
- **THEN** el retiro aparece con su número de control, ventas totales 900,00 y ventas no gravadas 900,00, y suma 900,00 en «Ventas Internas no Gravadas»

### Requirement: REQ-DON-054 · Diario y referencia del documento de retiro
La compañía DEBE (MUST) poder elegir el «Diario del retiro por donación» (`res.company.donation_withdrawal_journal_id`, un diario de operaciones varias), en «Ajustes de guía de despacho», donde se registra el asiento de cierre del documento de retiro. Sin diario configurado DEBE (MUST) usarse el primer diario de operaciones varias de la compañía. El recibo DEBE (MUST) leer la referencia del documento mediante `donation_withdrawal_reference`, que un usuario de inventario sin acceso a contabilidad puede ver.

#### Scenario: Diario configurado
- **WHEN** se configura el diario y se crea el documento de retiro
- **THEN** el asiento de cierre queda en ese diario

#### Scenario: Usuario de inventario
- **WHEN** un usuario con solo permisos de inventario imprime el recibo de una entrega con documento de retiro
- **THEN** el recibo muestra la referencia del documento sin error de acceso
