## Why

Con un pago en divisas (códigos 20-24) la impresora calcula el IGTF, lo suma al total y solo acepta el `199` si los pagos lo cubren. En la versión 17 una Dascom Tally 1140 se quedaba con la factura abierta por esa diferencia (ticket 15610); se corrigió cerrando con un pago directo (`1XX`), como en los ejemplos del manual TFHKA V8.5.0 (p. 35). Ese arreglo no está en 19.0 (ticket 17323).

## What Changes

- `l10n_ve_mf_base`: en una Tally 1140 (serial `Z6C`), si la orden trae `close_with_direct_payment`, los pagos en Bs. van primero y el último pago en divisas va como `1XX` antes del `199`.
- `l10n_ve_account_mf`: el payload trae `close_with_direct_payment` cuando lo que falta por cobrar es de verdad de ese pago: documento pagado completo y diarios en divisas que cobran IGTF.
- Versiones: `l10n_ve_mf_base` 19.0.1.3.2, `l10n_ve_account_mf` 19.0.1.4.3.

## Impact

- **Specs afectadas**: `l10n_ve_mf_base`, `l10n_ve_account_mf`.
- **Lo que no cambia**: los comandos de los demás modelos; el PdV y el kiosco, que no envían la opción; los pagos en Bs. Si no se pudo leer el serial, la secuencia es la de siempre.
- **Diferencia con la 17**: allá cierra el pago en divisas de mayor monto. Aquí, el último, porque lleva sumado el IGTF de todos.
- **Límites**: en una compañía en USD, una factura pagada en parte o con un diario sin IGTF sigue como hoy en la Tally 1140. El manual no dice cómo calcula la impresora el IGTF de varios pagos en divisas.
