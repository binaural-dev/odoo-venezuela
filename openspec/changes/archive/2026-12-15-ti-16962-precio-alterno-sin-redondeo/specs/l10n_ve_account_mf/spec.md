## ADDED Requirements

### Requirement: Montos en Bs iguales a los de la máquina fiscal

En una compañía cuya moneda alterna es el Bs (por ejemplo, en USD) con `invoice_print_type = "fiscal"`, las facturas y notas de crédito de cliente en otra moneda DEBEN (MUST) calcular sus montos en Bs con el precio que imprime la máquina: el precio alterno menos el descuento de la línea, redondeado a los decimales del Flag 21 (`00` y `30`: 2; `01`: 3; `02`: 4), por la cantidad. El payload de impresión lleva ese mismo precio. No aplica a compañías en Bs, en forma libre, a facturas emitidas en Bs ni a las que crea el PdV.

#### Scenario: Compañía en USD con máquina fiscal

- **WHEN** se publica una factura de 1.000 × 11,21 USD con IVA 16 % incluido y tasa 849,564
- **THEN** el asiento en Bs queda en 8.210.008,62 de base, 1.313.601,38 de IVA y 9.523.610,00 de total, y el payload lleva 9.523,61

#### Scenario: Descuento

- **WHEN** la misma factura tiene 10 % de descuento
- **THEN** se redondea el precio neto (8.571,25) y el total es 8.571.250,00
