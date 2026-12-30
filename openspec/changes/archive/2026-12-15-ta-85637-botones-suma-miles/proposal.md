## Why

En la pantalla de pago del PdV, los botones +10/+20/+50 multiplican el monto por 100 cuando el pago propuesto es de
mil o más y el idioma usa la coma decimal. Con una orden de 11.249,43 Bs en `es_VE`, agregar un pago en efectivo y
pulsar +50 deja la línea en 1.124.993,00 en vez de 11.299,43.

Causa: `l10n_ve_pos` carga el teclado con el monto formateado, "11.249,43", con separador de miles. El core, al sumar,
cambia el primer "." del texto por el separador decimal del idioma (`number_buffer_service.js`, `_updateBuffer`). Queda
"11,249,43", que se lee como 1124943. Pasa igual en los métodos en divisa y en los de una tercera moneda de cobro.

## What Changes

- `l10n_ve_pos`: el monto propuesto se carga en el teclado con el separador decimal del idioma y sin el de miles
  ("11249,43"). Cubre los métodos en Bs, en divisa, con moneda de cobro, y el tope de la moneda de cobro sin efectivo.
  La línea de pago se sigue mostrando con separador de miles.
- La función que lo hace (`setBufferAmount`) queda exportada para los módulos que cargan el teclado por su cuenta.
- Prueba Hoot con el teclado real del core.

## Non-goals

- `binaural_pos_retencion_iva` y `binaural_pos_multicurrency` (`integra-addons`) cargan el teclado con el mismo
  formato. Se corrigen en su repositorio.
- El tope de un método en divisa sin efectivo sigue cargando el teclado con `toString()`.

## Impact

- Módulo: `l10n_ve_pos`, solo JavaScript de la pantalla de pago. Sin cambios de datos ni migración.
- Usuarios: cajeros con el idioma en español que usan +10/+20/+50 sobre pagos de mil o más.
