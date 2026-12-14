## ADDED Requirements

### Requirement: REQ-DON-045 · Menú, acceso y compañía del reporte
El reporte de donaciones DEBE (MUST) estar en Contabilidad › Reportes › «Donaciones» y verlo solo el grupo de Contabilidad y el Gestor de Donaciones (`group_donation_manager`). Como el Gestor tiene un privilegio propio, independiente de Contabilidad, y Odoo oculta un menú cuyo padre no se ve, el reporte DEBE (MUST) estar también en Inventario › Operaciones › Transferencias, junto a «Donaciones», como «Reporte de donaciones», para el Gestor de Donaciones con acceso a Inventario. Es de solo lectura y muestra únicamente la compañía activa: la compañía de cada fila es la del documento (`company_id`) y una regla de registro la limita.

#### Scenario: Gestor de Donaciones sin Contabilidad
- **Dado** un usuario interno con Gestor de Donaciones y Usuario de Inventario, sin ningún nivel de Contabilidad
- **Cuando** busca el menú
- **Entonces** ve Inventario › Operaciones › Transferencias › «Reporte de donaciones» y no ve el de Contabilidad

#### Scenario: Usuario sin permisos
- **Dado** un usuario sin Contabilidad ni Gestor de Donaciones
- **Cuando** busca el menú
- **Entonces** no lo ve

### Requirement: REQ-DON-046 · Qué donaciones entran
Entran las donaciones hechas o publicadas: entregas y recepciones de mercancía (traslados `done` con `is_donation` y sin `sale_id`), dinero otorgado y recibido (asientos manuales `posted`), líneas de extracto marcadas como donación y ventas de donación. NO DEBEN (MUST NOT) entrar borradores, traslados cancelados, ni los asientos de valoración de un traslado, ni el asiento del extracto como dinero aparte, ni la entrega de una venta como mercancía: cada hecho sale una sola vez.

#### Scenario: Sin doble conteo
- **Dado** una entrega de donación con su asiento de valoración y una línea de extracto conciliada como donación
- **Cuando** se abre el reporte
- **Entonces** la entrega sale una vez (como mercancía) y el extracto una vez (como dinero recibido)

### Requirement: REQ-DON-047 · Una fila por línea y columnas
En mercancía hay una fila por producto; en dinero, en extracto y en venta de donación, una por documento; en la venta de donación el Documento es el de la factura y el de su nota de crédito (la que mueve el Libro mayor), separados por coma. Las columnas son: Fecha, Tipo (Otorgada o Recibida), Forma (Mercancía, Dinero o Venta de donación), Documento, Contacto, RIF, Motivo o referencia, Producto, Cantidad (en la UdM del producto, con la UdM como columna), Monto en Bs, Tasa, Monto en USD, Cuenta contable, Con asiento (sí/no) y Estado. La fecha de la mercancía es la de validación en hora local, no en UTC.

#### Scenario: Traslado validado de noche
- **Dado** un traslado validado a las 21:00 de Caracas del último día del mes
- **Cuando** se filtra el mes
- **Entonces** aparece en ese mes

### Requirement: REQ-DON-048 · Contacto y RIF
El contacto es: en el dinero otorgado, el Beneficiario de la cabecera (no la empresa); en el dinero recibido, el donante de los apuntes; en mercancía, el contacto del traslado; en la venta, el cliente. El RIF es el del contacto comercial con su prefijo, igual que en el Recibo (`_get_donation_vat`).

#### Scenario: Donación otorgada en dinero
- **Dado** una donación en dinero otorgada de 9.285,45 Bs con Beneficiario Fundación Beneficiaria
- **Cuando** se abre el reporte
- **Entonces** el contacto es la fundación y el USD es $ 10,00

### Requirement: REQ-DON-049 · Monto, tasa y USD de la operación
El monto en Bs y el USD salen de lo guardado en el asiento (apunte de la cuenta de donación) o, si no hay asiento, del movimiento; la Tasa es la de esa operación y la de la línea de extracto es la de su fecha contable. En una compañía con moneda USD las columnas se invierten como en los documentos (`_compute_donation_amounts`). El USD NO es el costo alterno del inventario: es el equivalente a la tasa de la operación. Una recepción «sin valor fiable» sale con monto 0 y «Con asiento» = No.

#### Scenario: Recepción de mercancía
- **Dado** la recepción de 10 u de [DON-1] a 5.000,00 Bs con tasa 928,5454
- **Cuando** se abre el reporte
- **Entonces** la fila muestra 50.000,00 Bs, tasa 928,5454 y $ 53,85

### Requirement: REQ-DON-050 · Estado y reversiones
Una donación revertida y su reversión quedan marcadas «Revertida»; la reversión sale como fila de monto negativo en su propia fecha, no se descarta. El filtro «Vigentes» (activo por defecto) oculta ambas. La nota de crédito de una venta de donación NO es una reversión: es parte de la donación y no marca «Revertida». Sin el filtro «Vigentes», el total por cuenta contable de un período es igual al movimiento de esas cuentas en el Libro mayor, salvo los asientos que no son donaciones.

#### Scenario: Reversión en otro mes
- **Dado** una donación de noviembre revertida en diciembre
- **Cuando** se abre diciembre sin «Vigentes»
- **Entonces** sale la reversión como fila negativa y diciembre cuadra con el Libro mayor; con «Vigentes» no sale ninguna de las dos

### Requirement: REQ-DON-051 · Vistas, filtros y exportación
El reporte DEBE (MUST) tener lista, tabla dinámica y gráfico; selector de período con el mes actual por defecto; filtros Otorgadas, Recibidas, Mercancía, Dinero y Vigentes; agrupación por Tipo, Forma, Contacto, Mes, Cuenta y Producto; y exportar a Excel las mismas columnas y montos que se ven.

#### Scenario: Exportar lo filtrado
- **Dado** el reporte filtrado
- **Cuando** se exporta
- **Entonces** salen las mismas columnas y montos que en pantalla

### Requirement: REQ-DON-052 · Resumen de donaciones del período (PDF)
Desde el menú del reporte un asistente pide «desde / hasta» (mes actual por defecto) e imprime el «Resumen de donaciones del período»: la empresa y su RIF con prefijo, el período, los totales por tipo y forma en Bs y USD y el detalle por contacto. No depende de los filtros de la lista.

#### Scenario: Resumen del mes
- **Dado** las donaciones vigentes de un mes
- **Cuando** se imprime el resumen con el período por defecto
- **Entonces** sale la empresa con su RIF, el período, los totales por tipo y forma y el detalle por contacto

### Requirement: REQ-DON-053 · Extensión por fuente
Cada fuente DEBE (MUST) construirse en su propio método `_select_<fuente>()` (con sus `_from` y `_where`) para que el módulo de un cliente agregue columnas con `super()` sin tocar este módulo.

#### Scenario: Columna de un cliente
- **Dado** un módulo que extiende `_select_goods()` con una columna
- **Cuando** se abre el reporte
- **Entonces** la columna está en las filas de mercancía y no se modifica `l10n_ve_donation`
