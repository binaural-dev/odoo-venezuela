## MODIFIED Requirements

### Requirement: Cross moves de compensación para métodos en divisa

Al cerrar la sesión, por cada método que pase `_is_cross_move_eligible` (`is_foreign_currency` o una moneda de cobro, tipo distinto de `pay_later`, sus dos diarios de cruce y una transitoria resoluble), el sistema DEBE (MUST) crear en `cross_account_journal` asientos que pasan el saldo de la transitoria del método a la cuenta real del `cross_journal`, con `foreign_debit`/`foreign_credit`, `not_foreign_recalculate` y la sesión en su `ref` y en la etiqueta de sus líneas. Los DEBE (MUST) publicar al crearlos, salvo que la compañía deje los cruces en borrador (`pos_post_cross_moves`, ver "Publicación de los cruces configurable").

#### Scenario: Método en divisa completo

- **WHEN** se cierra una sesión con pagos de un método `is_foreign_currency` con ambos diarios configurados
- **THEN** se crean asientos en `cross_account_journal`, publicados si la compañía publica los cruces, que acreditan la cuenta transitoria y debitan la cuenta real del `cross_journal` (o a la inversa para montos negativos), con la tasa del pago y `foreign_currency_id` también en el encabezado, sin `name` al crearlos: lo asigna el diario al publicarlos

#### Scenario: Configuración incompleta

- **WHEN** al método le falta `cross_account_journal` o `cross_journal`
- **THEN** no se crea ningún cross move para ese método y el cierre no falla (un método con moneda de cobro no se puede guardar así)

#### Scenario: Cuentas faltantes

- **WHEN** a un método con sus dos diarios le falta alguna cuenta que usa su cruce
- **THEN** la sesión no abre (change `l10n-ve-pos-cross-move-accounts-check`); en una sesión abierta antes, al cerrar, una transitoria que falte omite el cruce con un aviso en el log y una cuenta de las líneas de pago que falte da un error legible

#### Scenario: Cuentas del cruce

- **WHEN** se arma el cruce de un método
- **THEN** la transitoria es la que resuelve `_get_cross_transitory_account` (efectivo: `journal_id.default_account_id`; el resto: `outstanding_account_id` o la del diario; en ambos, como último recurso, la cuenta por cobrar del PdV de la compañía) y la real la `payment_account_id` de las líneas de pago entrantes o salientes del `cross_journal`, según el signo; con `use_suspense=True` el asiento va entre las cuentas transitorias de los dos diarios: una entrada/salida con el sentido invertido y una venta en efectivo como la salida que la lleva al diario real

#### Scenario: Método con moneda de cobro

- **WHEN** se cierra una sesión con pagos de un método con moneda de cobro y sus dos diarios
- **THEN** su cruce se crea como el de un método en divisa y la línea del diario real lleva como `amount_currency` lo cobrado en esa moneda

#### Scenario: Venta en efectivo en el diario de caja de la sesión

- **WHEN** se cierra una sesión con ventas en efectivo de un método en divisa cuyo diario es el de caja de la sesión (`cash_journal_id`, el que recibe las salidas de efectivo del core)
- **THEN** el cruce acredita la transitoria de ese diario (donde la salida de efectivo dejó el dinero en el debe) y debita la del `cross_journal`, y su línea de extracto entra al diario real

#### Scenario: Venta en efectivo en un diario al que no llegan salidas

- **WHEN** se cierra una sesión con ventas en efectivo de un método en divisa en otro diario (un segundo efectivo, o sin `binaural_pos_close`)
- **THEN** el cruce acredita la cuenta de ese diario, donde quedó la venta, y debita la transitoria del `cross_journal`; la cuenta del diario y su transitoria quedan en cero y la venta entra al diario real con su línea de extracto

#### Scenario: Cajero sin permisos contables

- **WHEN** el cruce lo dispara un usuario del PdV sin permisos contables
- **THEN** el asiento y su línea de extracto se crean y publican igual

#### Scenario: Etiqueta con la sesión

- **WHEN** se cierra la sesión `Caja 1/00050` con ventas combinadas de un método en divisa
- **THEN** la `ref` del cruce y la etiqueta de sus líneas son `Caja 1/00050 · Ventas · <método>`

### Requirement: Línea de extracto del cruce en el diario real

Al publicarse un cruce, por cada una de sus líneas sobre la Cuenta transitoria del `cross_journal` el sistema DEBE (MUST) crear en ese diario una línea de extracto, una sola vez, con el mismo monto en la moneda del diario, la misma alterna, el mismo socio, la fecha del cruce y su `ref` como etiqueta, y DEBE (MUST) conciliarla enseguida contra su línea del cruce, uno a uno, cuando esa transitoria permite conciliación y las dos suman cero en la moneda de la compañía; si no, la DEBE (MUST) dejar sin conciliar y sin error. NO DEBE (MUST NOT) crearla si esa transitoria es también la del diario del método.

#### Scenario: Salida de efectivo cruzada

- **WHEN** se cruza una salida de 70 $ del cajón a un `cross_journal` en USD con su propia Cuenta transitoria conciliable
- **THEN** el `cross_journal` tiene una línea de extracto de +70 $ con la etiqueta del cruce, conciliada contra la línea del cruce
- **AND** la Cuenta transitoria del `cross_journal` queda sin saldo ni partidas abiertas

#### Scenario: Entrada y salida en la misma sesión

- **WHEN** se cruzan una entrada de 50 $ y una salida de 70 $
- **THEN** el `cross_journal` tiene dos líneas de extracto, −50 $ y +70 $, una por cruce

#### Scenario: Cruce combinado con entradas y salidas

- **WHEN** un cruce combinado tiene una pata de entradas y otra de salidas en la transitoria del `cross_journal`
- **THEN** se crea una línea de extracto por pata y cada una se concilia contra la suya

#### Scenario: Transitoria sin conciliación

- **WHEN** la Cuenta transitoria del `cross_journal` no permite conciliación
- **THEN** la línea de extracto se crea sin conciliar y el cruce no falla

#### Scenario: Cruce a otra tasa

- **WHEN** el cruce va a una tasa distinta de la del día de la línea de extracto y no suman cero en la moneda de la compañía
- **THEN** la línea de extracto queda sin conciliar, para conciliarla a mano (Odoo crea la diferencia en cambio)

#### Scenario: Línea del cruce ya conciliada

- **WHEN** la línea del cruce ya está conciliada
- **THEN** no se vuelve a conciliar y la línea de extracto queda abierta

#### Scenario: Transitorias compartidas

- **WHEN** el diario del método y el `cross_journal` tienen la misma Cuenta transitoria
- **THEN** el cruce se crea y no se crea ninguna línea de extracto

## ADDED Requirements

### Requirement: Publicación de los cruces configurable

La compañía DEBE (MUST) tener la opción "Publicar los cruces del PdV" (`res.company.pos_post_cross_moves`), marcada por defecto. Marcada, el sistema DEBE (MUST) publicar cada cruce al crearlo. Desmarcada, DEBE (MUST) dejarlo en borrador, sin su línea de extracto en el diario real, y DEBE (MUST) crearla y conciliarla cuando el cruce se publica.

#### Scenario: Compañía nueva

- **WHEN** se crea una compañía
- **THEN** la opción viene marcada y sus cruces se publican al crearse

#### Scenario: Cruce en borrador

- **WHEN** la opción está desmarcada y se cruza una salida de efectivo
- **THEN** el cruce queda en borrador con su sesión y su método, y el `cross_journal` no tiene línea de extracto

#### Scenario: Contabilidad publica el borrador

- **WHEN** contabilidad publica ese cruce
- **THEN** se crea su línea de extracto en el `cross_journal`, conciliada contra él, y la transitoria queda en cero

#### Scenario: Publicado otra vez

- **WHEN** el cruce se pasa a borrador y se publica otra vez
- **THEN** sigue con una sola línea de extracto, conciliada

#### Scenario: Otra compañía activa

- **WHEN** contabilidad publica el borrador con otra compañía activa
- **THEN** la línea de extracto se crea en el `cross_journal` de la compañía del cruce, conciliada

### Requirement: Cruce cancelado o vuelto a borrador

Cuando un cruce publicado se pasa a borrador o se cancela, el sistema DEBE (MUST) borrar las líneas de extracto que creó en el diario real, lo que deshace su conciliación. Al publicarlo otra vez DEBE (MUST) crearlas con los montos que tenga entonces. Si una de esas líneas está en un extracto validado, el cruce NO DEBE (MUST NOT) cancelarse ni pasar a borrador.

#### Scenario: Cruce cancelado

- **WHEN** contabilidad cancela un cruce publicado
- **THEN** el diario real ya no tiene su línea de extracto y la transitoria queda en cero

#### Scenario: Monto cambiado en borrador

- **WHEN** el cruce se pasa a borrador, se le duplica el monto y se publica otra vez
- **THEN** el diario real tiene una sola línea de extracto, con el monto nuevo, conciliada

#### Scenario: Línea en un extracto validado

- **WHEN** la línea de extracto del cruce está en un extracto validado y se cancela el cruce
- **THEN** la operación falla, el cruce sigue publicado y la línea sigue en el extracto

### Requirement: Cruces en borrador de antes de la tarea 86801

Al actualizar a 19.0.1.33.0 el sistema DEBE (MUST) dejar en el log, por compañía, los cruces del PdV en borrador sin `pos_cross_session_id` (en el `cross_account_journal` de un método y con la sesión al inicio de su `ref`), separados en ventas —marcando las de efectivo que dejan en el debe la transitoria del diario del método, el signo de la 15219— y otros (entradas, salidas, diferencias). NO DEBE (MUST NOT) publicarlos ni cancelarlos.

#### Scenario: Borradores viejos

- **WHEN** una compañía tiene en borrador un cruce de venta en efectivo con el signo de la 15219 y uno de salida, ambos sin sesión ni método
- **THEN** la migración registra los dos en el log de esa compañía, la venta entre las ventas y marcada con el signo de la 15219, y la salida entre los otros
- **AND** los dos siguen en borrador

#### Scenario: Borrador nuevo

- **WHEN** un cruce en borrador tiene su sesión y su método
- **THEN** la migración no lo registra

