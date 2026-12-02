## Why

La máquina fiscal solo emite el IGTF (`E|U`) cuando el método de pago llega con un código entre 20 y 24. Al registrar pagos en dólares con IGTF usando el código por defecto ("01") el comprobante fiscal falla en la impresora, y el error aparece recién al imprimir (ticket 14332).

## What Changes

- Con IGTF activo, el diario (`l10n_ve_iot_mf`) y el método de pago del PdV (`l10n_ve_pos_mf`) rechazan, al guardar, un código de máquina fiscal fuera del rango 20 a 24 o no numérico.
- Con IGTF inactivo no se valida nada.
- La validación es opcional: si `l10n_ve_igtf` / `l10n_ve_pos_igtf` no están instalados, no se aplica (sin dependencias nuevas).
- Los mensajes de error pasan a texto fuente en inglés con traducción en `es_VE`.

## Impact

- Módulos: `l10n_ve_iot_mf` (17.0.0.2.6) y `l10n_ve_pos_mf`.
- Diarios y métodos de pago con IGTF activo que conserven el código "01" fallarán en su primer `write`: hay que reconfigurarlos con un código entre 20 y 24.
