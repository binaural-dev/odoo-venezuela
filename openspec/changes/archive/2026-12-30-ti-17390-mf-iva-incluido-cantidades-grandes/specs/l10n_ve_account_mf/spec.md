## ADDED Requirements

### Requirement: Imprimir varias facturas desde la lista

El menú Acciones de la lista de `account.move` DEBE (MUST) ofrecer «Imprimir en máquina fiscal», que imprime uno por uno, por orden de creación, los documentos seleccionados publicados, con impresión fiscal y sin número fiscal; los demás se omiten y se avisa cuántos son. Usa los mismos métodos de validación y guardado que los botones del formulario. Si Odoo no deja imprimir un documento, sigue con el próximo; si falla la máquina o no se guarda el número fiscal, DEBE (MUST) detenerse.

#### Scenario: Selección con una factura ya impresa

- **WHEN** se seleccionan tres facturas publicadas y una ya tiene número fiscal
- **THEN** se imprimen las otras dos y se avisa que se omite una

#### Scenario: Falla la máquina

- **WHEN** la máquina falla al imprimir la primera de tres facturas
- **THEN** no se imprimen las siguientes y el fallo queda registrado en el chatter de la primera

## MODIFIED Requirements

### Requirement: Montos en Bs iguales a lo que imprime la máquina fiscal

En una compañía en Bs con `invoice_print_type = "fiscal"`, una factura o nota de crédito de cliente en borrador, en otra moneda o en Bs, DEBE (MUST) sumar en Bs lo mismo que imprime la MF con los unitarios del payload: cada ítem es unitario × cantidad sin redondear; con IVA excluido se redondea el IVA de cada alícuota; con IVA incluido, la base de cada unidad es unitario ÷ (1 + tasa) redondeado a 4 decimales, la base de la alícuota es la suma de esa base × cantidad, redondeada una vez, y el IVA sale por diferencia; el total es la suma exacta redondeada una vez.

#### Scenario: Factura en USD, IVA excluido (ticket 631)

- **WHEN** se valora la factura del ticket 631 (5 × 2,32 y 3 × 12,95 al 16 %, 1,5 × 7,49 al 8 % y 0,33 × 19,99 exento, en USD) a 919,8227
- **THEN** el IVA G es 7.424,81, el R 826,74 y el total 71.058,60, no 71.058,61

#### Scenario: Factura en Bs con descuento (ticket 636)

- **WHEN** se publica una factura en Bs de 3 × 1.000,00 −7,5 %, 2 × 1.999,00 −12,34 %, 4 × 749,00 −50 % y 1 × 555,00 −99 %, con IVA 16 % excluido
- **THEN** la base es 7.783,19, el IVA 1.245,31 y el total 9.028,50
- **AND** con IVA 16 % incluido el total es 7.783,19, la base 6.709,65 y el IVA 1.073,54

#### Scenario: Factura en Bs con IVA incluido (MF-17)

- **WHEN** se publica una factura en Bs de 4 × 333,00, 1 × 2.730,00 y 2 × 99,00 con IVA 16 % incluido
- **THEN** el total es 4.260,00, la base 3.672,41 y el IVA 587,59

#### Scenario: Cantidades fraccionarias con IVA incluido

- **WHEN** se publica una factura en Bs de dos líneas de 1,5 × 10,01 con IVA 16 % incluido
- **THEN** el total es 30,03 (la MF suma 15,015 + 15,015), no 30,04

#### Scenario: Cantidad grande con IVA incluido (MF 735 y 737)

- **WHEN** se publica una factura en Bs de 1.000 × 4,26 con IVA 16 % incluido
- **THEN** la base es 3.672,40, el IVA 587,58 y el total 4.259,98, no 4.260,00
- **AND** 1.000 × 4,25 con IVA 8 % incluido da 3.935,20, 314,82 y 4.250,02

#### Scenario: Monto grande de una sola unidad (MF 740)

- **WHEN** se publica una factura en Bs de 1 × 9.523.610,00 con IVA 16 % incluido
- **THEN** el total es 9.523.610,00
