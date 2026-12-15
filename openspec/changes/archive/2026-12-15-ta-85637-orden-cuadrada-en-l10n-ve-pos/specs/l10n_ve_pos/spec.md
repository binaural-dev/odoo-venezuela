## ADDED Requirements

### Requirement: Opción por caja para exigir el vuelto en cero

El modelo `pos.config` DEBE (MUST) disponer del campo booleano `require_zero_change`, desactivado por defecto, editable desde los Ajustes del Punto de Venta (sección Pagos) mediante el campo relacionado `res.config.settings.pos_require_zero_change`.

#### Scenario: Caja nueva

- **WHEN** se crea una caja del Punto de Venta
- **THEN** `require_zero_change` queda desactivado

#### Scenario: Activar la opción desde Ajustes

- **WHEN** un usuario marca «Exigir vuelto en cero para validar» en los Ajustes del Punto de Venta y guarda
- **THEN** la caja seleccionada queda con `require_zero_change = True`

### Requirement: La exigencia de vuelto en cero llega al frontend

El campo `require_zero_change` DEBE (MUST) cargarse en el frontend del Punto de Venta. Si el core devuelve la lista vacía en `pos.config._load_pos_data_fields` (todos los campos), se respeta; si otro módulo devuelve una lista explícita, se agrega `require_zero_change` una sola vez.

#### Scenario: Otro módulo define una lista explícita de campos

- **WHEN** un módulo instalado devuelve una lista explícita de campos de `pos.config`
- **THEN** la lista incluye `require_zero_change` sin duplicarlo

### Requirement: Validar solo con el pedido cuadrado

Con `require_zero_change` activo, el botón **Validar** de la pantalla de pago DEBE (MUST) permanecer deshabilitado mientras el vuelto del pedido sea distinto de cero según el redondeo de la moneda, además de las condiciones que ya exige el core (pedido pagado). Con la opción desactivada, el comportamiento es el del core.

#### Scenario: Opción desactivada (valor por defecto)

- **WHEN** la opción está desactivada y el cajero cobra 20,00 por un pedido de 10,00
- **THEN** **Validar** está habilitado y el pedido se puede validar con vuelto, como en el core

#### Scenario: Opción activa con vuelto distinto de cero

- **WHEN** la opción está activa y el cajero cobra 20,00 por un pedido de 10,00
- **THEN** **Validar** queda deshabilitado mientras haya 10,00 de vuelto pendiente

#### Scenario: Opción activa y monto exacto cobrado

- **WHEN** la opción está activa y el cajero cobra exactamente 10,00 por un pedido de 10,00
- **THEN** **Validar** está habilitado

#### Scenario: Opción activa y vuelto registrado

- **WHEN** la opción está activa, el cajero cobra 20,00 por un pedido de 10,00 y registra el vuelto con una línea de pago de -10,00
- **THEN** el vuelto queda en cero y **Validar** se habilita

#### Scenario: Opción activa con saldo restante

- **WHEN** la opción está activa y el pedido todavía tiene saldo restante
- **THEN** **Validar** sigue deshabilitado, como en el core

#### Scenario: Reembolso con vuelto pendiente

- **WHEN** la opción está activa y en un reembolso se devuelve más de lo que corresponde, dejando vuelto pendiente
- **THEN** **Validar** queda deshabilitado igual que en una venta, hasta que el vuelto quede en cero

### Requirement: Bloqueo de la validación por teclado con vuelto pendiente

Con `require_zero_change` activo y vuelto pendiente, cualquier intento de validar el pedido que no pase por el botón (teclado, acceso directo o una llamada a `validateOrder` desde otro módulo) DEBE (MUST) cortarse en `OrderPaymentValidation.askBeforeValidation`, antes de modificar el pedido, mostrando un aviso al cajero.

#### Scenario: Validación por teclado con vuelto pendiente

- **WHEN** la opción está activa, hay vuelto pendiente y el cajero intenta validar con el teclado o un acceso directo
- **THEN** se muestra el aviso «Vuelto pendiente» indicando que debe cobrar el monto exacto o registrar cómo se dará el vuelto, y el pedido no se valida

#### Scenario: Validación por teclado sin vuelto pendiente

- **WHEN** la opción está activa, el vuelto es cero y el cajero valida con el teclado
- **THEN** no se muestra el aviso y la validación continúa con el flujo del core

### Requirement: Absorción del módulo binaural_pos_orden_cuadrada

Al actualizar a `19.0.1.32.6`, `l10n_ve_pos` DEBE (MUST) quedarse con lo que era de `binaural_pos_orden_cuadrada`, que deja de existir en `integra-addons`, y quitar el registro de ese módulo, sin perder el valor de `require_zero_change` de cada caja.

#### Scenario: Base con el módulo anterior instalado y la opción activa

- **WHEN** se actualiza `l10n_ve_pos` en una base con `binaural_pos_orden_cuadrada` instalado y una caja con la opción activa
- **THEN** la caja conserva la opción activa, los Ajustes la muestran una sola vez y el módulo anterior ya no aparece instalado

#### Scenario: Base sin el módulo anterior

- **WHEN** se actualiza `l10n_ve_pos` en una base que nunca tuvo `binaural_pos_orden_cuadrada`
- **THEN** la opción queda disponible y desactivada en todas las cajas
