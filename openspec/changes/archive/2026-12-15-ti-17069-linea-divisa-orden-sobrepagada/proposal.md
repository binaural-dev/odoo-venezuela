## Why

En la pantalla de pago del PdV, al agregar una línea cuando la orden ya está sobrepagada, el core propone el vuelto en
negativo. En un método en divisa el teclado quedaba con ese vuelto en bolívares. Caso de la caja: orden de 11.249,43 Bs
pagada con 25 $; la segunda línea de Efectivo USD sale en -12,77 $ / -11.746,14 Bs y, al pulsar +50, quedaba en
-11.696,14 $ en vez de 37,23 $.

Son dos causas:

- `addNewPaymentLine` solo recargaba el teclado con `localDueBefore !== 0`, y con la orden sobrepagada `remainingDue`
  vale 0. Quedaba lo que puso el core, `amount.toString()`: en Bs y con punto decimal. En los métodos en Bs, borrar una
  cifra dejaba "-11746.1", que en `es_VE` se lee como -117461.
- `set_foreign_amount` comparaba lo tecleado con lo adeudado sin mirar el signo. Con 12,77 $ de vuelto pendiente, teclear
  20,50 $ se tomaba como si cubriera ese vuelto y la línea valía -4.635,91 Bs en vez de 18.856,37.

## What Changes

- `l10n_ve_pos`: con la orden sobrepagada, el teclado se carga con el vuelto propuesto en la moneda en que se teclea: la
  divisa en los métodos en divisa, los bolívares en los demás. Con el separador decimal del idioma y sin el de miles.
- `set_foreign_amount` solo toma lo tecleado como cobertura de lo adeudado si tienen el mismo signo. Si no, la línea vale
  su conversión. Devolver más que el vuelto aumenta la salida.
- Prueba Hoot con el teclado del core y el `set_foreign_amount` reales.

## Non-goals

- Los métodos con moneda de cobro (EUR) ya cargan el teclado en su moneda, pero `setTenderAmount` pasa a negativo lo que se
  teclea en positivo con la orden sobrepagada. No se toca aquí.
- En un reembolso, un monto tecleado en positivo sigue quedando en negativo, también si ya se devolvió de más.

## Impact

- Módulo: `l10n_ve_pos`, solo JavaScript. Sin cambios de datos ni migración.
- Usuarios: cajeros que agregan otra línea de pago en una orden ya sobrepagada.
