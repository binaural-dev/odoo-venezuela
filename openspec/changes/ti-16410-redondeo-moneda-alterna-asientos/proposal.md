## Why

En los asientos que no son facturas (pagos, cobros, asientos manuales) cada apunte convierte su balance en Bs. a la moneda alterna (USD) por separado y lo redondea a 2 decimales. Las líneas que traen su USD fijo (ajuste manual, como las que deja el reparto de un cobro entre varias facturas) también se redondean cada una por su lado. La suma de esos redondeos no coincide y el asiento queda descuadrado en USD aunque en Bs. cuadre. En la base de Maxcam (copia de producción al 08/12/2026), 2.707 de 44.130 pagos en Bs. no cuadran en USD: 2.602 por 0,01 y 104 por hasta 0,05. Todos usan una sola tasa por asiento, así que no es una diferencia cambiaria: es redondeo por línea. (Ticket #16410, grupo D; portal Maxcam #662.)

## What Changes

- `l10n_ve_accountant`: `_compute_foreign_debit_credit` junta, por asiento, el valor alterno **sin redondear** de cada apunte que convierte su balance a la tasa (`_get_non_invoice_foreign_value`). Al terminar, el nuevo `_balance_foreign_rounding` lleva la diferencia de redondeo al apunte convertido de mayor importe absoluto (la misma regla que usa Odoo para la distribución analítica), de modo que el asiento cuadre en USD.
- Las demás líneas del asiento (ajustes manuales, líneas en moneda alterna, `not_foreign_recalculate`) conservan su valor y las convertidas cuadran contra ellas, **solo si** difieren de la conversión exacta por redondeo. Si vienen de otra tasa, esa diferencia es real y no se esconde: las convertidas solo cuadran entre sí.

## Impact

- Specs afectadas: `l10n_ve_accountant` (nueva requirement "Los asientos que no son facturas cuadran en moneda alterna").
- Código: `l10n_ve_accountant/models/account_move_line.py`. Bump de manifest 19.0.1.1.4 → 19.0.1.1.6 (1.1.5 lo usa el PR del ticket #16185).
- No cambia ningún importe en Bs. Cambia el alterno de un solo apunte por asiento, y solo si estaba descuadrado por redondeo. Medido sobre los 2.707 pagos descuadrados de Maxcam (recálculo con rollback): cuadran 2.706, ningún apunte se movió más de 0,04 USD; el que queda (OB001/2026/3472, 1.559,28 USD en una línea de 0 Bs) es otra falla y no se toca.
- Los asientos ya publicados no se recalculan solos: se corrigen al volver a calcular sus líneas. Corregir el histórico sería un script aparte, a decidir.
