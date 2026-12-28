## ADDED Requirements

### Requirement: Cierre directo de pagos en divisas en la Tally 1140

Cuando la impresora es una Tally 1140 (el serial leído antes del documento empieza por `Z6C`), la orden trae `close_with_direct_payment` y hay algún pago en divisas, el driver DEBE (MUST) enviar primero los pagos en Bs. y después los de divisas, con el último en divisas como pago directo (`1<método>`) y el `199` al final. En cualquier otro caso, incluido un serial que no se pudo leer, la secuencia NO DEBE (MUST NOT) cambiar.

#### Scenario: Pago mixto en una Tally 1140

- **WHEN** la impresora es `Z6C3000455` y la orden trae la opción y pagos 20, 01 y 22
- **THEN** se envían `201…`, `220…`, `122` y `199`

#### Scenario: Otro modelo

- **WHEN** la impresora no es una Tally 1140 y la orden trae la opción
- **THEN** todos los pagos van como `2XX` en el orden de la orden, seguidos del `199`

#### Scenario: Orden del PdV o del kiosco

- **WHEN** la orden no trae la opción
- **THEN** la secuencia es la de los demás modelos, también en una Tally 1140

## MODIFIED Requirements

### Requirement: Cierre vía 199 con pagos en divisas (IGTF)

El driver DEBE (MUST) clasificar los códigos de método de pago 20-24 como pago en divisas (`_isDivisaPaymentMethod`) y, cuando la orden contiene al menos uno (`_hasDivisaPayment`), enviar TODOS los pagos como comandos `2XX` individuales — sin agrupar por método, un comando por pago, omitiendo los de monto cero o negativo — y NO enviar ningún cierre directo `1XX`, dejando que el `199` final cierre el documento para que la impresora calcule el IGTF (secuencia obligatoria del manual IGTF TFHKA con Flag 50=01). La única excepción es el requisito «Cierre directo de pagos en divisas en la Tally 1140».

Los montos `2XX` se envían tal como los trae la orden: cuando hay pago en divisas, tras la fase 1 se lee `S25` únicamente para registrar el desglose en consola y su resultado se descarta — el driver NO suma el IGTF calculado por la impresora a ningún pago (`_adjustPaymentsWithIGTF` existe pero ninguna ruta lo invoca). Si la lectura del `S25` falla, la impresión continúa. Por lo tanto, cuando el IGTF hace que el total esperado por la impresora supere la suma de los `2XX` enviados, el `199` es rechazado con NAK y el documento no se cierra.

#### Scenario: Pago mixto nacional + divisa

- **WHEN** la orden tiene un pago con código 01 y otro con código 20
- **THEN** se envían dos comandos `2XX` (uno por pago) y ningún `1XX`; el cierre lo hace el `199`

#### Scenario: Dos pagos con el mismo método en divisa

- **WHEN** la orden tiene dos pagos con código 22
- **THEN** se envían dos comandos `222...` separados, sin sumar los montos

#### Scenario: IGTF leído pero no aplicado

- **WHEN** el `S25` devuelve un `igtfAmount` mayor que cero para el documento en curso
- **THEN** los comandos `2XX` conservan los montos originales de la orden y el monto del IGTF no se suma a ningún pago
