## ADDED Requirements

### Requirement: Aviso de configuración en el diario digital

El formulario de `account.journal` DEBE (MUST) mostrar un aviso con lo que le falta al diario para la facturación digital (`digital_invoice_warning`, calculado y sin guardar). El aviso NO DEBE (MUST NOT) impedir guardar el diario ni confirmar documentos, y NO DEBE (MUST NOT) aparecer en un diario que ninguna imprenta activa en su compañía procesa. Cada módulo de imprenta declara cuáles diarios son suyos y de cuáles diarios de banco o caja informa los cobros.

En un diario de venta digital avisa de:

- **Alícuotas del libro de ventas:** falta la general, la reducida o la extendida en la compañía. La reducida y la extendida no hacen falta si están ocultas, y la exenta nunca. En una sucursal del mismo RIF que su matriz se miran las de la matriz, que son las del libro consolidado.
- **Secuencia de notas de crédito:** el diario no tiene una propia, o tiene el mismo prefijo y el mismo sufijo que la de facturas, comparados como están escritos.

En un diario de banco o caja cuyos cobros se informan a la imprenta avisa de los métodos de pago entrantes sin cuenta de pago.

#### Scenario: Diario digital sin alícuotas

- **GIVEN** una compañía sin alícuota general, reducida ni extendida de ventas, y ninguna oculta
- **WHEN** se abre un diario de venta digital
- **THEN** el aviso nombra la compañía y las tres alícuotas que faltan
- **AND** el diario se puede guardar

#### Scenario: Alícuotas ocultas en el libro

- **WHEN** la compañía tiene la alícuota general y oculta la reducida y la extendida
- **THEN** el diario no muestra aviso por las alícuotas

#### Scenario: Notas de crédito con el nombre de las facturas

- **WHEN** la secuencia de notas de crédito tiene el mismo prefijo y sufijo que la de facturas
- **THEN** el aviso indica que una nota y una factura pueden llamarse igual, y desaparece al cambiar uno de los dos

#### Scenario: Diario nuevo sin guardar

- **WHEN** se crea un diario con secuencia propia de notas de crédito y todavía no se ha guardado
- **THEN** no se avisa por esa secuencia, porque se crea al guardar

#### Scenario: Método de pago sin cuenta

- **WHEN** un diario de caja cuyos cobros se informan a la imprenta tiene un método de pago entrante sin cuenta de pago
- **THEN** el aviso nombra el método y dice que sus pagos no generan asiento

#### Scenario: Diario que no es digital

- **WHEN** a un diario que no es digital le faltan alícuotas, secuencia o cuentas
- **THEN** no se muestra ningún aviso
