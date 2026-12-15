## ADDED Requirements

### Requirement: REQ-DON-041 · Valor declarado de la mercancía recibida en donación
Cada línea de una recepción de donación de una compañía con cuentas de donaciones recibidas DEBE (MUST) llevar un valor unitario declarado (`stock.move.donation_price_unit`, en la unidad de medida de la línea y en la moneda de la compañía), y ese valor DEBE ser el valor del movimiento, de su asiento de valoración y del costo promedio. El valor se resuelve en `_get_value_from_quotation`, el lugar de la cadena de valoración del core donde va el precio de un documento (la orden de compra, en una compra): después del valor manual, las facturas de proveedor y la producción, y antes de las devoluciones y del costo del producto. Una recepción de donación con productos almacenables NO DEBE (MUST NOT) validarse con una línea sin valor declarado mayor que 0, salvo que la línea sea «Sin valor fiable» (REQ-DON-043). Al elegir el producto, el valor declarado se propone con el costo del producto, para cambiarlo por el del documento del donante. Dos líneas del mismo producto con distinto valor declarado NO DEBEN (MUST NOT) fusionarse. En una compañía sin cuentas de donaciones recibidas la recepción es una recepción normal: el valor declarado, el soporte y la marca «Sin valor fiable» NO DEBEN (MUST NOT) aceptarse en silencio, se rechazan al validar. Las devoluciones, las entregas de donación y las recepciones normales no cambian.

#### Scenario: Producto sin costo recibido con valor declarado
- **Dado** un producto nunca comprado (costo 0) y una recepción de donación de 10 unidades declaradas a 3.000, con su soporte
- **Cuando** se valida
- **Entonces** el movimiento vale 30.000, el asiento de donación es Debe Inventario y Haber la cuenta de donaciones recibidas por 30.000, y el costo promedio se recalcula con ese valor

#### Scenario: El valor declarado reemplaza el costo del producto
- **Dado** un producto con costo 5.000 y una recepción de 10 unidades declaradas a 4.000
- **Cuando** se valida
- **Entonces** el movimiento vale 40.000 y no 50.000

#### Scenario: Línea sin valor declarado
- **Dado** una línea con valor declarado vacío, 0 o negativo, que no es «Sin valor fiable»
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso del valor unitario declarado de ese producto y el traslado no cambia de estado

#### Scenario: Unidad de medida distinta a la del producto
- **Dado** una línea de 1 docena declarada a 12.000
- **Cuando** se valida
- **Entonces** el movimiento vale 12.000, el valor declarado es por unidad de la línea

#### Scenario: Compañía sin cuentas de donaciones recibidas
- **Dado** una compañía sin cuentas de donaciones recibidas y una recepción con valor declarado
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de que esos campos solo son para una compañía que recibe donaciones

### Requirement: REQ-DON-042 · Soporte del valor declarado
Una recepción de donación con productos almacenables de una compañía con cuentas de donaciones recibidas DEBE (MUST) tener, para validarse, un tipo de soporte (`stock.picking.donation_support_type`: acta o carta de donación firmada, factura de compra del donante, cotización, lista de precios o avalúo) y al menos un documento adjunto (`donation_support_attachment_ids`). El avalúo es para activos fijos de valor significativo y es solo un tipo de soporte: no crea el activo fijo. Cualquier documento adjunto cumple, el módulo no valida su contenido. El soporte es por recepción, no por línea.

#### Scenario: Sin soporte
- **Dado** una recepción con valor declarado y sin tipo de soporte o sin documento adjunto
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de indicar el tipo de soporte y adjuntar el documento

#### Scenario: Más de un documento
- **Dado** una recepción con tipo de soporte y dos documentos adjuntos
- **Cuando** se valida
- **Entonces** se valida sin error

### Requirement: REQ-DON-043 · Línea sin valor fiable
Una línea de una recepción de donación PUEDE (MAY) marcarse «Sin valor fiable» (`donation_no_reliable_value`) con una justificación obligatoria (`donation_no_value_reason`): sus unidades entran al inventario con valor 0 y NO DEBEN (MUST NOT) generar asiento de valoración. La marca NO DEBE (MUST NOT) permitirse en un producto que se compra (`purchase_ok`), ni en uno que ya tiene costo y, o bien se costea con costo estándar, o bien tiene existencia (`standard_price` distinto de 0 y `cost_method = standard` o `qty_available` mayor que 0 en la compañía), porque las unidades sin valor diluirían el costo promedio o aparecerían valoradas al costo estándar sin asiento. En una recepción con líneas valoradas y líneas sin valor fiable, el asiento solo lleva las líneas valoradas.

#### Scenario: Unidades sin valor
- **Dado** una línea de 5 unidades «Sin valor fiable» con justificación, de un producto que no se compra
- **Cuando** se valida la recepción
- **Entonces** el stock sube 5, el movimiento vale 0 y la línea no tiene asiento

#### Scenario: Sin justificación
- **Dado** una línea «Sin valor fiable» con la justificación vacía o solo espacios
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de escribir la justificación

#### Scenario: Producto que se compra
- **Dado** una línea «Sin valor fiable» de un producto con «Puede comprarse»
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de que cambiaría su costo promedio

#### Scenario: Producto con existencia valorada
- **Dado** un producto que no se compra, con costo promedio 100 y 10 unidades en existencia, y una línea «Sin valor fiable» de 10 unidades
- **Cuando** se intenta validar
- **Entonces** se rechaza con el aviso de que ya tiene existencia valorada o costo estándar, y el costo sigue en 100

#### Scenario: Producto con costo estándar
- **Dado** un producto con costo estándar 100 y una línea «Sin valor fiable» de 5 unidades
- **Cuando** se intenta validar
- **Entonces** se rechaza con el mismo aviso, aunque no haya existencia

#### Scenario: Producto sin costo ni existencia
- **Dado** un producto que no se compra, sin costo y sin existencia
- **Cuando** se valida una línea «Sin valor fiable»
- **Entonces** las unidades entran con valor 0 y sin asiento

#### Scenario: Recepción mixta
- **Dado** una recepción con una línea valorada en 30.000 y otra «Sin valor fiable»
- **Cuando** se valida
- **Entonces** el asiento vale 30.000 y la segunda línea queda sin asiento

### Requirement: REQ-DON-044 · El certificado y el recibo muestran el valor declarado
El Certificado de Donación de una recepción valorada con el valor declarado DEBE (MUST) mostrar las columnas «Valor unitario declarado» y «Valor de la donación», con el total como «Valor de la donación»; una línea sin valor fiable se muestra como «Sin valor declarado». Una recepción validada antes de este cambio, sin valor declarado, y las entregas conservan «Costo unitario» y «Total al costo».

#### Scenario: Certificado de una recepción valorada
- **Dado** una recepción validada con 10 unidades declaradas a 3.000
- **Cuando** se imprime el Certificado
- **Entonces** muestra 3.000,00 como valor unitario declarado y 30.000,00 como valor de la donación, sin «Costo unitario»

#### Scenario: Recepción anterior al cambio
- **Dado** una recepción validada sin valor declarado
- **Cuando** se imprime el Certificado
- **Entonces** muestra «Costo unitario» con el valor con que se valoró

#### Scenario: Entrega
- **Dado** una entrega de donación
- **Cuando** se imprime su Recibo
- **Entonces** muestra «Costo unitario», igual que antes
