## ADDED Requirements

### Requirement: La tarifa de la factura solo cambia con el cliente

Una factura que ya tiene tarifa DEBE (MUST) conservarla al cambiar el diario o la compañía; la tarifa solo DEBE (MUST) recalcularse cuando cambia el cliente, o cuando la tarifa pertenece a una compañía que no es la de la factura ni una de sus padres. La tarifa y la factura DEBEN (MUST) tener la misma divisa, por lo que la moneda y los precios de las líneas no cambian al cambiar el diario.

#### Scenario: Cambio de diario en una factura creada desde un pedido en USD

- **WHEN** una factura en borrador con tarifa USD cambia a un diario sin moneda de otra sucursal, y el cliente web envía también `company_id` y `currency_id`
- **THEN** la tarifa, la moneda (USD) y los precios de las líneas no cambian y el guardado no falla

#### Scenario: Cambio de cliente

- **WHEN** se cambia el cliente de la factura
- **THEN** la tarifa se recalcula con la del nuevo cliente

#### Scenario: Cambio de cliente y luego de diario

- **WHEN** en la misma transacción se cambia el cliente y después el diario
- **THEN** el cambio de diario conserva la tarifa vigente

#### Scenario: Tarifa de una compañía no emparentada

- **WHEN** la tarifa de la factura pertenece a una compañía que no es la de la factura ni una de sus padres
- **THEN** la tarifa se recalcula
