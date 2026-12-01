## ADDED Requirements

### Requirement: Documento fiscal en la moneda de la compañía para facturas en otra moneda
En una compañía en Bs con `invoice_print_type == 'fiscal'`, las facturas y notas de crédito de cliente en otra moneda SHALL enviarse a la máquina fiscal en Bs, con el unitario igual al precio neto de descuento × la tasa de la factura (`foreign_rate` si está en la moneda alterna; la tasa de la moneda si es otra), redondeado con «Product Price», sin descuentos por monto ni ítems partidos. El asiento en Bs SHALL salir de esos mismos unitarios; los montos en la moneda de la factura no cambian. Las de una compañía en otra moneda (que ya van en Bs por `foreign_price`), las de forma libre y los reversos no cambian.

#### Scenario: Impuesto excluido
- **WHEN** se imprime una factura en USD de 5 × $ 2,32 con IVA 16 % excluido y tasa 803,34
- **THEN** la MF recibe 5 × 1.863,75 sin descuento por monto
- **AND** la base del asiento es 9.318,75

#### Scenario: Impuesto incluido
- **WHEN** se imprime una factura en USD de 1 × $ 12,45 con IVA 16 % incluido y tasa 803,34
- **THEN** la MF recibe el total con IVA en Bs como unitario, no la base

#### Scenario: Pagos
- **WHEN** la factura en USD está pagada completa
- **THEN** cada pago llega en Bs por lo conciliado en la moneda de la compañía y entre todos suman el total de la factura
- **AND** la diferencia en cambio no se envía como pago

### Requirement: Facturas en Bs valoradas como la máquina fiscal
En una compañía en Bs con `invoice_print_type == 'fiscal'`, las facturas y notas de crédito de cliente en Bs SHALL valorarse como la MF, con el unitario igual al precio neto de descuento redondeado con «Product Price». Como la moneda de la factura es la de la compañía, el subtotal de cada línea, los totales y `amount_currency` SHALL ser los del asiento. Las facturas ya publicadas conservan su asiento.

#### Scenario: Descuento por línea (ticket 636)
- **WHEN** se imprime una factura en Bs de 2 × 1.999,00 con 12,34 % de descuento, entre otras líneas, con IVA 16 % excluido
- **THEN** la MF recibe 1.752,32 como unitario y el subtotal de la línea es 3.504,64
- **AND** el total de la factura es 9.028,50, como el ticket de la MF

#### Scenario: IVA incluido sin descuento (MF-17)
- **WHEN** se publica una factura en Bs de 4 × 333,00, 1 × 2.730,00 y 2 × 99,00 con IVA 16 % incluido
- **THEN** la base es round(4.260,00 ÷ 1,16) = 3.672,41 y el IVA 587,59

#### Scenario: Factura publicada antes del cambio
- **WHEN** se abre o se imprime una factura en Bs publicada con el cálculo anterior
- **THEN** su asiento y su bloque de totales no cambian

### Requirement: Asiento en Bs calculado como la máquina fiscal
El asiento en Bs de estos documentos SHALL sumar lo que imprime la MF: el ítem es unitario × cantidad sin redondear; en impuesto excluido se redondea el IVA de cada alícuota y no la base; en incluido se redondea la base (total ÷ (1 + tasa)) y el IVA sale por diferencia; el total es la suma exacta redondeada una vez. Lo que la MF no redondea SHALL llevarse a céntimos con el mayor residuo para que el asiento sume el total de la MF. Solo en borrador; las líneas de producto, IVA y cuenta por cobrar se escriben juntas. El bloque de totales SHALL mostrar las bases del asiento.

#### Scenario: Ticket 631
- **WHEN** se valora el documento del ticket 631 a 919,8227
- **THEN** el IVA G es 7.424,81, el R 826,74 y el total 71.058,60 (no 71.058,61)
- **AND** la base R8 es 10.334,20

#### Scenario: Nota de crédito y reversos
- **WHEN** se crea una nota de crédito de cliente en otra moneda
- **THEN** se valora igual que una factura
- **AND** la NC copiada de una factura conserva los saldos de la factura

#### Scenario: Documento que la MF no imprime
- **WHEN** el documento tiene redondeo de efectivo, descuento por pronto pago o un impuesto no porcentual
- **THEN** el asiento queda como lo calculó Odoo

#### Scenario: IVA incluido y bloque de totales
- **WHEN** una factura tiene líneas con IVA incluido
- **THEN** `l10n_ve_accountant` usa la misma base por línea y el IVA es total menos base

### Requirement: Pagos que cierran el documento fiscal
En una compañía en Bs, los pagos que se envían a la máquina fiscal desde Contabilidad SHALL sumar lo que la máquina cobra para cerrar el documento (`199`): el total más el IGTF que ella calcula sobre los pagos en divisas (códigos 20-24). Un pago con código de divisa cuyo diario no cobra IGTF en Odoo SHALL impedir la impresión.

#### Scenario: Pago en divisas con IGTF
- **WHEN** la factura se pagó una parte en Bs y el resto con un diario IGTF en divisas (código 20)
- **THEN** el pago en Bs va primero y el de divisas al final, con el IGTF (3 % de lo pagado en divisas) sumado

#### Scenario: Código de divisa sin IGTF
- **WHEN** un pago usa un diario con código 20-24 que no cobra IGTF en Odoo
- **THEN** la impresión se rechaza con un mensaje que nombra el diario

#### Scenario: Factura pagada en parte
- **WHEN** la factura tiene pagos pero no está pagada completa y la compañía está en «Imprimir»
- **THEN** el saldo va como pago "01" y los pagos suman el total de la factura

#### Scenario: Diferencia en cambio en una factura en Bs
- **WHEN** una factura en Bs tiene una diferencia en cambio conciliada
- **THEN** la diferencia no se envía como pago

### Requirement: Documentos sin pagar completos
La compañía SHALL elegir qué hace la impresión fiscal con una factura o nota de débito que no está pagada completa: «Imprimir» (el saldo sale por el medio de pago 01, como hasta ahora) o «No imprimir hasta que esté pagada». Las notas de crédito no se bloquean.

#### Scenario: No imprimir hasta que esté pagada
- **WHEN** la compañía está en «No imprimir hasta que esté pagada» y la factura no tiene pagos o está pagada en parte
- **THEN** la impresión se rechaza con un mensaje que dice que falta el pago

#### Scenario: Factura a crédito pagada
- **WHEN** la compañía está en «No imprimir hasta que esté pagada» y una factura a crédito ya está pagada completa
- **THEN** se imprime con sus pagos
