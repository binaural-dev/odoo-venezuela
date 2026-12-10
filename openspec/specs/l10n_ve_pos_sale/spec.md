# l10n_ve_pos_sale

## Purpose

Puentea `l10n_ve_sale`, `l10n_ve_pos` y `pos_sale` para las órdenes de venta que se liquidan en el Punto de Venta: completa en moneda alterna el reporte de Análisis de Ventas (`sale.report`) para las líneas del PdV y da la trazabilidad orden de venta → factura del PdV → pagos del PdV, que `pos_sale` no enlaza porque no llena `sale_line_ids` en la factura del PdV y el PdV concilia con asientos misceláneos, sin `account.payment`. Spec inicial creada con el ticket #15226; los requisitos del reporte en moneda alterna quedan pendientes de documentar.

## Requirements

### Requirement: Factura del PdV visible desde la orden de venta

`sale.order` DEBE (MUST) contar en `invoice_count` y abrir con `action_view_invoice` las facturas, notas de crédito y recibos de las órdenes del PdV que liquidaron sus líneas (`pos_order_line_ids` y sus reembolsos), además de las de `sale`. NO DEBE (MUST NOT) llenar `sale_line_ids` en la factura del PdV ni cambiar `invoice_ids`, para no duplicar `qty_invoiced`, `untaxed_amount_invoiced` ni `amount_unpaid` que `pos_sale` ya suma desde las líneas del PdV.

#### Scenario: Orden de venta facturada en el PdV

- **WHEN** una orden de venta se cobra y factura en el PdV
- **THEN** `invoice_count` es 1, el botón Facturas abre esa factura y `qty_invoiced` sigue igual a la cantidad liquidada

#### Scenario: Reembolso en el PdV

- **WHEN** la orden del PdV se reembolsa con factura
- **THEN** el botón Facturas lista la factura y la nota de crédito

#### Scenario: Vendedor sin grupo del PdV

- **WHEN** un usuario de Ventas sin grupo del PdV abre la orden de venta
- **THEN** ve el botón Facturas con la factura del PdV

### Requirement: Pagos del PdV visibles desde la factura

`account.move` DEBE (MUST) exponer `pos_payment_count` (los `pos.payment` de sus órdenes del PdV, leídos en sudo) y `action_view_pos_payments`, que abre esos pagos (el formulario si es uno). El botón se muestra solo al grupo usuario del PdV, en facturas, notas de crédito y recibos de cliente con pagos del PdV.

#### Scenario: Factura cobrada en el PdV

- **WHEN** una factura del PdV está pagada
- **THEN** `payment_count` es 0 y el botón Pagos del PdV abre su `pos.payment`, con la sesión abierta o cerrada

### Requirement: Orden de venta visible desde la factura del PdV

`sale_order_count` y `action_view_source_sale_orders` de `account.move` DEBEN (MUST) incluir la orden de venta de origen de las líneas de sus órdenes del PdV.

#### Scenario: Factura del PdV de una orden de venta

- **WHEN** se abre la factura del PdV de una orden de venta
- **THEN** el botón Órdenes de venta abre esa orden
