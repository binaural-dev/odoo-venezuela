# Spec delta: pos-self-order-kiosk-fiscal-print

## ADDED Requirements

### Requirement: El Kiosko espera el puerto de la máquina fiscal antes de imprimir

El sistema SHALL reintentar la conexión con la máquina fiscal durante un
margen acotado cuando el puerto no está disponible al momento de imprimir,
reimprimir o sacar la Z, porque otro proceso (el VPOS de Megasoft imprimiendo
el comprobante del pago) puede tenerlo tomado. El sistema SHALL reintentar
solo la conexión, nunca la impresión.

#### Scenario: El comprobante del pago todavía ocupa el puerto

- **GIVEN** una orden del Kiosko pagada con tarjeta, registrada y facturada,
  y el VPOS de Megasoft todavía imprimiendo el comprobante no fiscal
- **WHEN** el Kiosko intenta imprimir la factura fiscal y el primer
  `connect()` falla
- **THEN** reintenta la conexión cada 1,5 s y, cuando el puerto queda libre,
  imprime la factura una sola vez y libera el puerto

#### Scenario: El puerto no se libera dentro del margen

- **GIVEN** la máquina fiscal desconectada o el puerto tomado todo el tiempo
- **WHEN** se agotan los 10 intentos de conexión
- **THEN** la impresión termina con "Máquina fiscal no conectada", la orden
  queda sin número fiscal y se puede reimprimir desde el Debug MF, como antes

#### Scenario: La comprobación del Debug no espera

- **GIVEN** el panel Debug del Kiosko
- **WHEN** el técnico pulsa "Comprobar estado de conexión"
- **THEN** se hace un solo intento de conexión y se muestra el resultado
  enseguida
