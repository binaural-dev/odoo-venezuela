## ADDED Requirements

### Requirement: Botones de suma rápida sobre el monto propuesto

En la pantalla de pago, los botones +10/+20/+50 DEBEN (MUST) sumar su valor al monto propuesto de la línea, en la
moneda en que se teclea (la de la caja, la divisa o la moneda de cobro), sin importar el tamaño del monto ni los
separadores del idioma. Para eso, el monto propuesto DEBE (MUST) cargarse en el teclado con el separador decimal del
idioma y sin separador de miles.

#### Scenario: Suma sobre un pago en Bs de más de mil

- **WHEN** el idioma es `es_VE`, la línea en Bs se propone en 11.249,43 y el cajero pulsa +50
- **THEN** la línea queda en 11.299,43

#### Scenario: Suma sobre un pago en divisa de más de mil

- **WHEN** el idioma es `es_VE`, la línea en divisa se propone en 1.234,56 y el cajero pulsa +10
- **THEN** la línea queda en 1.244,56 en divisa

#### Scenario: Teclear y borrar después de la propuesta

- **WHEN** la línea se propone en 11.249,43 y el cajero teclea una cifra, o pulsa borrar
- **THEN** la cifra reemplaza el monto propuesto, y borrar quita su última cifra (11.249,4)

## MODIFIED Requirements

### Requirement: Línea de pago en divisa precargada y editada en divisa

En la pantalla de pago, al agregar una línea con un método `is_foreign_currency` y con adeudado local distinto de cero, el sistema DEBE (MUST) precargar la línea con el adeudado local convertido a divisa (`set_foreign_amount`) y poblar el buffer numérico con ese monto en el separador decimal del locale y sin separador de miles (nunca `toFixed`, que rompe el parseo en `es_VE`). Para los métodos NO `is_foreign_currency` solo se reformatea, de la misma forma, el buffer que ya llenó el core.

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

(Antes: el buffer se poblaba con `formatForeignCurrency(..., false)` o `formatCurrency(..., false)`, con separador de miles.)
