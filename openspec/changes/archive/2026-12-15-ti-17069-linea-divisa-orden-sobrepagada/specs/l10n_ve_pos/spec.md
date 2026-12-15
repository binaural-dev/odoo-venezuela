## MODIFIED Requirements

### Requirement: Captura de monto en divisa con liquidación exacta del adeudado

Cuando el cajero teclea el monto en divisa (`set_foreign_amount`), el sistema DEBE (MUST): si el monto en divisa cubre el adeudado en divisa (mismo signo e igual o mayor magnitud; comparación con la precisión de la moneda alterna vía `comp`/`isZero`), fijar el `amount` local EXACTAMENTE al restante local (más el sobrepago convertido, si existe), absorbiendo el ruido de redondeo cambiario; si es un pago parcial, aplicar la conversión matemática estricta `foreignToLocal`. El adeudado en divisa se deriva del restante LOCAL antes de esta línea, convertido una sola vez. Con la orden ya sobrepagada, ese adeudado es el vuelto por entregar, de signo contrario al total: un monto en divisa del otro signo es un pago nuevo y DEBE (MUST) valer su conversión estricta.

#### Scenario: Pago que cubre el total

- **WHEN** el monto en divisa tecleado es igual o mayor (dentro de la tolerancia de redondeo) al adeudado en divisa
- **THEN** el `amount` local de la línea queda en el restante local exacto y la orden queda saldada sin residuo de céntimos

#### Scenario: Pago parcial en divisa

- **WHEN** el monto en divisa tecleado es menor al adeudado
- **THEN** el `amount` local es la conversión estricta del monto tecleado

#### Scenario: Pago en divisa con la orden ya sobrepagada

- **WHEN** la orden tiene 12,77 $ de vuelto pendiente y el cajero teclea 20,50 en otra línea en divisa
- **THEN** la línea vale 20,50 $ y su conversión en bolívares, en positivo

#### Scenario: Salida mayor que el vuelto pendiente

- **WHEN** la orden tiene 12,77 $ de vuelto pendiente y el cajero teclea -20,00 en otra línea en divisa
- **THEN** la línea vale el vuelto local exacto más los 7,23 $ restantes convertidos, todo en negativo

(Antes: lo tecleado se comparaba con el adeudado solo en magnitud.)

### Requirement: Línea de pago en divisa precargada y editada en divisa

En la pantalla de pago, al agregar una línea con un método `is_foreign_currency` y con adeudado local distinto de cero, el sistema DEBE (MUST) precargar la línea con el adeudado local convertido a divisa (`set_foreign_amount`) y poblar el buffer numérico con ese monto en el separador decimal del locale y sin separador de miles (nunca `toFixed`, que rompe el parseo en `es_VE`). Para los métodos NO `is_foreign_currency` solo se reformatea, de la misma forma, el buffer que ya llenó el core. Si la orden ya está sobrepagada (adeudado local en cero), el core propone el vuelto y el buffer DEBE (MUST) quedar con ese vuelto en la moneda en que se teclea: en divisa para los métodos `is_foreign_currency` y en la moneda de la caja para los demás, con el mismo formato.

`updateSelectedPaymentline` se reescribe SOLO para los métodos `is_foreign_currency` (cualquier otro método delega íntegramente en `super()`), y antes de todo, si todas las líneas de pago están marcadas `paid`, agrega una línea nueva con el PRIMER método de la caja. En esa rama en divisa el monto tecleado pasa por `set_foreign_amount`, y el guard de máximo tiene esta forma exacta: solo actúa si ningún método de la caja es de tipo `cash`, y compara el monto TECLEADO EN DIVISA contra el límite en MONEDA LOCAL (`remainingDue + amount de la propia línea`) con la precisión de la moneda local (`pos.currency.comp`); al dispararse fija la línea en cero, repone en el buffer la magnitud del adeudado LOCAL con `toString()` (separador decimal punto) y muestra `showMaxValueError()`. Es decir el guard mezcla monedas: con la moneda local más débil que la divisa, un sobrepago real en divisa normalmente no lo dispara.

#### Scenario: Agregar método en divisa

- **WHEN** el cajero pulsa un método de pago marcado `is_foreign_currency` con adeudado pendiente
- **THEN** la línea nace con el adeudado expresado en divisa y el buffer queda con ese valor, con el separador decimal del locale y sin separador de miles

#### Scenario: Monto mayor al límite local sin efectivo configurado

- **WHEN** el cajero teclea en una línea en divisa un monto cuyo valor absoluto supera el adeudado expresado en MONEDA LOCAL y ningún método de la caja es de efectivo
- **THEN** se muestra el error de valor máximo, la línea se pone en cero y el buffer queda con la magnitud del adeudado local en formato `toString()`

#### Scenario: Sobrepago en divisa con moneda local débil

- **WHEN** el adeudado son 675 Bs (1 divisa) y el cajero teclea 10 en la línea en divisa, sin método de efectivo en la caja
- **THEN** el guard no se dispara (10 no supera 675) y `set_foreign_amount` procesa el monto por su rama de "cubre el adeudado" con el sobrepago convertido

#### Scenario: Segunda línea en divisa con la orden ya sobrepagada

- **WHEN** una orden de 11.249,43 Bs tiene un pago de 25 $, el cajero agrega otra línea en divisa, que nace en -12,77 $, y pulsa +50
- **THEN** la línea queda en 37,23 $ y su conversión en bolívares

#### Scenario: Línea en Bs con la orden ya sobrepagada

- **WHEN** el cajero agrega una línea en bolívares, que nace en -11.746,14, y pulsa borrar
- **THEN** la línea queda en -11.746,1

(Antes: con el adeudado local en cero, el buffer quedaba con el `amount.toString()` del core, en la moneda de la caja.)
