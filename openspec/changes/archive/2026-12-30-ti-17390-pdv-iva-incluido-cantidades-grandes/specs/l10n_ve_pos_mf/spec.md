## ADDED Requirements

### Requirement: Total con IVA incluido igual al de la máquina fiscal

En una caja con `mf_unit_base` activo, una orden con IVA incluido DEBE (MUST) valorarse como la imprime la máquina fiscal: el unitario neto de descuento va a 2 decimales, la base de cada unidad es round(unitario ÷ (1 + tasa), 4) y se multiplica por la cantidad; la base de cada alícuota se redondea una vez, el total es la suma exacta redondeada una vez y el IVA sale por diferencia. Una línea en el mínimo fiscal vale completa su monto (0,01).

#### Scenario: 1.000 × 4,25 al 8 % (MF 747)

- **WHEN** se cobra en Caja 1 una orden de 1.000 × 4,25 con el 8 % incluido
- **THEN** la caja exige 4.250,02, y la orden y su factura quedan con base 3.935,20, IVA 314,82 y total 4.250,02

#### Scenario: 5.000 × 4,26 al 16 % (MF 748)

- **WHEN** se cobra una orden de 5.000 × 4,26 con el 16 % incluido
- **THEN** la base es 18.362,00, el IVA 2.937,92 y el total 21.299,92

#### Scenario: Descuento por línea

- **WHEN** la orden lleva 1.000 × 4,26 al 16 % con 10 % de descuento
- **THEN** la máquina recibe 3,83 por unidad y el total es 3.829,97

#### Scenario: Venta chica

- **WHEN** una orden sin descuentos suma hasta 76 unidades, en cantidades enteras y con precios de 2 decimales
- **THEN** el total es precio × cantidad

#### Scenario: Orden sin IVA incluido

- **WHEN** todas las líneas de la orden tienen el IVA aparte o son exentas
- **THEN** los montos son los del core, sin cambios

### Requirement: Mismos montos en la caja, la orden, la factura y el cierre

Los montos de esa orden DEBEN (MUST) repartirse en céntimos entre las líneas, de modo que sumen el total, y ser los mismos en la pantalla, el pago exigido, la orden, la factura y el asiento de cierre. El cálculo de la caja (`unit_amounts/mf_unit_amounts.js`) y el del servidor (`account.tax._mf_compute_unit_amounts`) DEBEN (MUST) dar el mismo resultado.

#### Scenario: Varias alícuotas y un exento (MF 745)

- **WHEN** la orden lleva 1.000 y 5.000 × 4,26 al 16 %, 1.000 × 4,25 al 8 %, 1.000 × 4,25 al 31 % y 1.000 × 4,25 exento
- **THEN** la base es 33.463,90, el IVA 4.846,05 y el total 38.309,95, y las líneas de la factura suman esos montos

#### Scenario: Reembolso

- **WHEN** se reembolsa completa la orden de 1.000 × 4,25 al 8 %
- **THEN** la nota de crédito queda por 4.250,02
- **AND** un reembolso de 400 unidades vale 1.700,01

### Requirement: Cajas que se valoran como la máquina fiscal

`pos.config.mf_unit_base` (calculado, sin almacenar) DEBE (MUST) ser verdadero solo si la caja y su compañía trabajan en VEF, la caja imprime por máquina fiscal (`access_button_mf`) y no usa facturación digital. NO DEBE (MUST NOT) depender de que la máquina esté conectada. Una orden operativa (`isOperative`) no va a la máquina y usa el cálculo del core.

#### Scenario: Caja en dólares

- **WHEN** la caja trabaja en USD y la compañía en Bs
- **THEN** `mf_unit_base` es falso y la orden se calcula como antes

#### Scenario: Máquina desconectada

- **WHEN** se cobra en una caja que aplica sin la máquina conectada
- **THEN** el total es el mismo que con la máquina conectada, y la orden pendiente se imprime después con ese total

### Requirement: Marca de la orden cobrada como la máquina fiscal

Al cobrar, cada línea DEBE (MUST) quedar marcada con `mf_unit_base` en `extra_tax_data`, y desde ahí la caja y el servidor deciden por la marca y no por la configuración. La línea de factura lleva la marca y los montos fijos, y NO DEBE (MUST NOT) rehacerse en `l10n_ve_accountant` mientras conserve precio, cantidad, descuento e impuesto.

#### Scenario: Orden cobrada antes del cambio

- **WHEN** el servidor factura o cierra una orden ya cobrada cuyas líneas no tienen la marca
- **THEN** conserva los montos con que se cobró

#### Scenario: Línea de factura editada

- **WHEN** se cambia la cantidad de una línea en una copia de la factura
- **THEN** la línea pierde los montos fijos y se calcula como una factura normal
