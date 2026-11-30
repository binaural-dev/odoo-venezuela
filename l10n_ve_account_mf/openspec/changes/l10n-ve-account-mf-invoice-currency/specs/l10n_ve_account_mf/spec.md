## ADDED Requirements

### Requirement: Documento fiscal en la moneda de la compañía para facturas en otra moneda
El documento que se envía a la máquina fiscal desde Contabilidad para una factura en otra moneda de una compañía en Bs SHALL ir en Bs, con cada línea por su monto en el asiento (base si el impuesto es excluido, total con IVA si es incluido); las facturas en Bs y las de una compañía en otra moneda (que ya van en Bs por `foreign_price`) no cambian.

#### Scenario: Impuesto excluido
- **WHEN** se imprime una factura en USD de 5 × $ 2,32 con IVA 16 % excluido y tasa 803,34
- **THEN** la MF recibe 5 × 1.863,75 con un descuento por monto de 0,01 sobre el ítem
- **AND** la base impresa (9.318,74) es igual a la del asiento

#### Scenario: Impuesto incluido
- **WHEN** se imprime una factura en USD de 1 × $ 12,45 con IVA 16 % incluido y tasa 803,34
- **THEN** la MF recibe el total con IVA en Bs (10.001,58), no la base

#### Scenario: Pagos
- **WHEN** la factura en USD está pagada completa
- **THEN** cada pago llega en Bs por lo conciliado en la moneda de la compañía y entre todos suman el total de la factura
- **AND** la diferencia en cambio no se envía como pago

#### Scenario: Factura en la moneda de la compañía
- **WHEN** se imprime una factura en Bs
- **THEN** el documento se arma igual que antes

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
