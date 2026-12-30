## MODIFIED Requirements

### Requirement: Validaciones para imprimir una factura fiscal

`check_print_out_invoice()` DEBE (MUST) rechazar con `ValidationError` la impresión cuando: la factura ya tiene `mf_invoice_number`; viene de un pedido del PdV marcado «por verificar»; el estado es `draft` o `cancel`; la fecha de la factura no es el día actual según la zona horaria del usuario (`fields.Date.context_today`); la factura es a crédito (`is_credit`) y tiene pagos asociados (`amount_residual != amount_total`), salvo con la compañía en «No imprimir hasta que esté pagada»; o la compañía está en «No imprimir hasta que esté pagada» y la factura tiene saldo. Una factura sin líneas devuelve `{"valid": False}` con mensaje. (Antes: la factura a crédito con pagos se rechazaba siempre y no existía el ajuste de documentos sin pagar completos.)

#### Scenario: Factura ya impresa

- **WHEN** se intenta imprimir una factura que ya tiene `mf_invoice_number`
- **THEN** se lanza un error indicando que ya fue impresa

#### Scenario: Fecha distinta al día actual

- **WHEN** la fecha de la factura no coincide con la fecha de hoy en la zona horaria del usuario
- **THEN** se lanza un error y no se construye el payload

#### Scenario: Factura a crédito pagada, compañía en «No imprimir hasta que esté pagada»

- **WHEN** una factura a crédito ya está pagada completa y la compañía está en «No imprimir hasta que esté pagada»
- **THEN** se imprime con sus pagos

### Requirement: Construcción del payload de impresión

El payload de impresión DEBE (MUST) construirse con las claves heredadas del flujo IoT: `flag_21`, `company_id.name`, `partner_id` (`vat` en formato `prefix_vat-vat`, `name` normalizado NFKD sin acentos ni caracteres especiales vía `_normalize_product_name`, `address` = `street`, `phone`), `invoice_lines` y `payment_lines`.

Cada elemento de `invoice_lines` DEBE (MUST) llevar: `tax` (no `fiscal_code`) con el `fiscal_code` del primer impuesto de la línea (`account.tax.fiscal_code`, `0` si la línea no tiene impuestos), `price_unit`, `quantity`, `code` siempre `False` (el backend nunca envía código de producto, por lo que el driver nunca emite el bloque `|code|`) y `name` con el formato `[<default_code>] <nombre normalizado>` cuando la línea tiene producto, o el nombre de la línea normalizado cuando no. `price_unit` DEBE (MUST) ir en Bs, con el descuento porcentual de la línea dentro y sin descuentos por monto (`q-`) ni ítems partidos:

- compañía en Bs, factura en otra moneda: precio neto de descuento × la tasa de la factura (la «Tasa» del documento si está en la moneda alterna; la tasa cargada de esa moneda si es otra), redondeado con «Product Price»;
- compañía en Bs, factura en Bs: precio neto de descuento redondeado con «Product Price»;
- compañía en otra moneda: `foreign_price` con el descuento aplicado.

No se excluyen líneas de precio cero o negativo: el filtrado lo hace el driver.

Cada elemento de `payment_lines` DEBE (MUST) llevar `amount` y `payment_method`. El código se resuelve buscando un `account.journal` cuyo **nombre** coincida con el `journal_name` que trae el widget de pagos (`invoice_payments_widget`) y tomando su `payment_method`; si ninguna coincide, se usa `01`. El monto DEBE (MUST) ir en Bs:

- compañía en Bs, factura en otra moneda: lo conciliado en Bs de cada pago (sin conciliación, lo conciliado en la moneda de la factura × la tasa de la factura); con la factura pagada completa, el último pago se ajusta para que entre todos sumen el total en Bs de la factura;
- en los demás casos, los pagos cuya moneda no es `base.VEF` se multiplican por `foreign_inverse_rate` de la factura.

En una compañía en Bs la diferencia en cambio no se envía como pago, y los pagos se ordenan y completan como dice «Pagos que cierran el documento fiscal». Sin pagos registrados se envía una única línea `{amount: 0, payment_method: "01"}`.

(Antes: `price_unit` iba sin redondear y, en una compañía en Bs, en la moneda de la factura; los pagos en otra moneda se convertían con `foreign_inverse_rate` y la diferencia en cambio iba como un pago `01`.)

#### Scenario: Factura en USD de una compañía en Bs

- **WHEN** se imprime una factura en USD de 5 × $ 2,32 con tasa 803,34
- **THEN** la línea del payload lleva 1.863,75 como `price_unit` y 5 como `quantity`

#### Scenario: Factura en Bs con descuento

- **WHEN** se imprime una factura en Bs con una línea de 2 × 1.999,00 y 12,34 % de descuento
- **THEN** la línea del payload lleva 1.752,32 como `price_unit`, no 1.752,3234

#### Scenario: Factura en moneda extranjera con descuento de línea

- **WHEN** la compañía no opera en VEF y una línea tiene 10 % de descuento
- **THEN** la línea del payload usa `foreign_price * 0.9` como precio unitario

#### Scenario: Pago en moneda distinta a VEF

- **WHEN** en una factura en Bs, o de una compañía en otra moneda, un pago del widget está en una moneda distinta de VEF
- **THEN** su monto se multiplica por `foreign_inverse_rate` de la factura

#### Scenario: Pagos de una factura en USD pagada completa

- **WHEN** una factura en USD de una compañía en Bs está pagada completa, con pagos a otra tasa
- **THEN** cada pago llega en Bs por lo conciliado, entre todos suman el total en Bs de la factura y la diferencia en cambio no se envía

#### Scenario: Diario no localizable por nombre

- **WHEN** el `journal_name` del widget de pagos no coincide con el nombre de ningún `account.journal`
- **THEN** la línea de pago sale con `payment_method = "01"`

## ADDED Requirements

### Requirement: Montos en Bs iguales a lo que imprime la máquina fiscal

En una compañía en Bs con `invoice_print_type = "fiscal"`, una factura o nota de crédito de cliente en borrador, en otra moneda o en Bs, DEBE (MUST) sumar en Bs lo mismo que imprime la MF con los unitarios del payload: cada ítem es unitario × cantidad sin redondear; con IVA excluido se redondea el IVA de cada alícuota; con IVA incluido, la base de cada alícuota (total ÷ (1 + tasa)), y el IVA sale por diferencia; el total es la suma exacta redondeada una vez.

#### Scenario: Factura en USD, IVA excluido (ticket 631)

- **WHEN** se valora la factura del ticket 631 (5 × 2,32 y 3 × 12,95 al 16 %, 1,5 × 7,49 al 8 % y 0,33 × 19,99 exento, en USD) a 919,8227
- **THEN** el IVA G es 7.424,81, el R 826,74 y el total 71.058,60, no 71.058,61

#### Scenario: Factura en Bs con descuento (ticket 636)

- **WHEN** se publica una factura en Bs de 3 × 1.000,00 −7,5 %, 2 × 1.999,00 −12,34 %, 4 × 749,00 −50 % y 1 × 555,00 −99 %, con IVA 16 % excluido
- **THEN** la base es 7.783,19, el IVA 1.245,31 y el total 9.028,50
- **AND** con IVA 16 % incluido el total es 7.783,19, la base 6.709,65 y el IVA 1.073,54

#### Scenario: Factura en Bs con IVA incluido (MF-17)

- **WHEN** se publica una factura en Bs de 4 × 333,00, 1 × 2.730,00 y 2 × 99,00 con IVA 16 % incluido
- **THEN** el total es 4.260,00, la base round(4.260,00 ÷ 1,16) = 3.672,41 y el IVA 587,59

#### Scenario: Cantidades fraccionarias con IVA incluido

- **WHEN** se publica una factura en Bs de dos líneas de 1,5 × 10,01 con IVA 16 % incluido
- **THEN** el total es 30,03 (la MF suma 15,015 + 15,015), no 30,04

### Requirement: Dónde se ven los montos de la máquina fiscal

Las líneas de producto, el IVA, la cuenta por cobrar y el bloque de totales DEBEN (MUST) mostrar los montos de la MF, también en el formulario antes de guardar. Lo que la MF no redondea (la base en excluido, el IVA en incluido) DEBE (MUST) llevarse a céntimos para que el documento sume su total. En una factura en otra moneda, los montos en esa moneda NO DEBEN (MUST NOT) cambiar; en una factura en Bs, el subtotal de cada línea y los totales de la factura son los del asiento.

#### Scenario: Céntimo de lo que la MF no redondea

- **WHEN** se publica la factura del ticket 631
- **THEN** la base R8 del asiento es 10.334,20 (la MF imprime 10.334,21) para que el asiento sume 71.058,60

#### Scenario: Subtotal de línea en Bs

- **WHEN** se publica la factura en Bs del ticket 636
- **THEN** el subtotal de la línea de 2 × 1.999,00 −12,34 % es 3.504,64

#### Scenario: Formulario antes de guardar

- **WHEN** se arma en el formulario una factura en Bs con descuentos, todavía sin guardar
- **THEN** el bloque de totales muestra los mismos montos que al guardarla

#### Scenario: Montos en USD

- **WHEN** se publica una factura en USD
- **THEN** sus montos en USD son los mismos que sin este cálculo; solo cambian los de Bs

### Requirement: Documentos que conservan el cálculo de Odoo

NO DEBEN (MUST NOT) recalcularse con el cálculo de la MF: las facturas ya publicadas, la nota de crédito creada por reverso (conserva los saldos de la factura), los documentos del PdV, las compras, las compañías en forma libre, las compañías en otra moneda y un documento con algo que la MF no imprime (varios impuestos en una línea, un impuesto no porcentual o que afecta la base de otro, redondeo de efectivo, descuento por pronto pago).

#### Scenario: Factura publicada antes del cambio

- **WHEN** se abre o se imprime una factura en Bs publicada con el cálculo anterior
- **THEN** su asiento y su bloque de totales no cambian

#### Scenario: Nota de crédito por reverso

- **WHEN** se crea la nota de crédito de una factura valorada como la MF
- **THEN** conserva los saldos de la factura; una nota de crédito hecha a mano se valora igual que una factura

#### Scenario: Factura del PdV

- **WHEN** el PdV crea la factura de una orden (`pos_order_ids`) en una compañía fiscal en Bs
- **THEN** queda como la calcula Odoo (9.028,51 en el ticket 636 con IVA excluido, 7.783,20 con IVA incluido) y los pagos de la orden la cierran como antes

#### Scenario: Forma libre

- **WHEN** la compañía imprime en forma libre
- **THEN** la factura en Bs con descuento queda como la calcula Odoo (9.028,51 en el ticket 636)

#### Scenario: Documento que la MF no imprime

- **WHEN** el documento tiene redondeo de efectivo, descuento por pronto pago o un impuesto no porcentual
- **THEN** el asiento queda como lo calcula Odoo

### Requirement: Pagos que cierran el documento fiscal

En una compañía en Bs, los pagos que se envían a la máquina fiscal desde Contabilidad DEBEN (MUST) sumar lo que la máquina cobra para cerrar el documento (`199`): el total más el IGTF que ella calcula sobre los pagos en divisas (códigos 20-24). Los pagos en Bs DEBEN (MUST) ir primero, el saldo después y los pagos en divisas al final, con el IGTF de todos sumado al último. Un pago con código de divisa cuyo diario no cobra IGTF en Odoo DEBE (MUST) impedir la impresión.

#### Scenario: Pago en divisas con IGTF

- **WHEN** la factura se pagó una parte en Bs y el resto con un diario IGTF en divisas (código 20)
- **THEN** el pago en Bs va primero y el de divisas al final, con el IGTF (3 % de lo pagado en divisas) sumado

#### Scenario: Código de divisa sin IGTF

- **WHEN** un pago usa un diario con código 20-24 que no cobra IGTF en Odoo
- **THEN** la impresión se rechaza con un mensaje que nombra el diario

#### Scenario: Factura pagada en parte

- **WHEN** la factura tiene pagos pero no está pagada completa y la compañía está en «Imprimir»
- **THEN** el saldo va como pago `01` y los pagos suman el total de la factura

#### Scenario: Diferencia en cambio en una factura en Bs

- **WHEN** una factura en Bs tiene una diferencia en cambio conciliada
- **THEN** la diferencia no se envía como pago

### Requirement: Documentos sin pagar completos

`res.company` DEBE (MUST) tener el ajuste `mf_unpaid_balance` para la impresión fiscal de una factura o nota de débito que no está pagada completa: «Imprimir» (por defecto: el saldo sale por el medio de pago 01, como hasta ahora) o «No imprimir hasta que esté pagada». Las notas de crédito NO DEBEN (MUST NOT) bloquearse.

#### Scenario: No imprimir hasta que esté pagada

- **WHEN** la compañía está en «No imprimir hasta que esté pagada» y la factura o nota de débito no tiene pagos o está pagada en parte
- **THEN** la impresión se rechaza con un mensaje que dice que falta el pago

#### Scenario: Imprimir con saldo

- **WHEN** la compañía está en «Imprimir» y la factura está pagada en parte
- **THEN** se imprime y el saldo sale por el medio de pago 01
