## Why

La máquina fiscal solo emite el IGTF (`E|U`) cuando el método de pago llega con un código entre 20 y 24. Al registrar pagos en dólares con IGTF usando el código por defecto ("01") o un código vacío el comprobante fiscal falla en la impresora (en factura el código vacío cae a "01" y no se emite `E|U`; en el PdV la línea de pago se descarta), y el error aparece recién al imprimir (ticket 14332).

## What Changes

- Con IGTF activo, el diario (`l10n_ve_iot_mf`) y el método de pago del PdV (`l10n_ve_pos_mf`) rechazan, al guardar, un código de máquina fiscal que no sea uno de 20, 21, 22, 23 o 24 (incluye vacío, no numérico y dígitos Unicode no ASCII). El conjunto `IGTF_FISCAL_CODES` se define una sola vez en `l10n_ve_iot_mf/constants.py` y `l10n_ve_pos_mf` lo reutiliza.
- Con IGTF inactivo no se valida nada.
- La validación es opcional: si `l10n_ve_igtf` / `l10n_ve_pos_igtf` no están instalados, no se aplica (sin dependencias nuevas).
- Los mensajes de error pasan a texto fuente en inglés con traducción en `es_VE`, y citan los nombres de campo que ve el usuario en pantalla.
- Los tests de `l10n_ve_igtf` y `l10n_ve_invoice_digital` que crean diarios con IGTF activo ahora asignan el Método de pago "20" (solo si el campo existe), para no chocar con la nueva validación.

## Impact

- Módulos: `l10n_ve_iot_mf` (17.0.0.2.6) y `l10n_ve_pos_mf` (17.0.2.0.2); tests de `l10n_ve_igtf` y `l10n_ve_invoice_digital` (sin cambio de versión).
- La validación no corre al actualizar el módulo. Los diarios y métodos de pago con IGTF activo que conserven el código "01" (o vacío) no se modifican: falla una escritura que toque `payment_method`, `code_fiscal_printer`, `is_igtf` o `apply_igtf`; mientras nadie los reconfigure siguen produciendo el error del ticket. Hay que reconfigurarlos con un código entre 20 y 24.
