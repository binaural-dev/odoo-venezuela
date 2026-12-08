# Feat: configuración «Ajuste de Conversión de moneda alterna» (Activo / Desactivado / Mixto) en anticipos en Bs

Ticket Odoo: tarea 88205. Casos de prueba de origen (40): hoja `Casos_de_Prueba_Revalorizar_Moneda_Alterna`
(adjunta por Andreina Tortolero en el chatter del ticket el 2 dic. 2026); importados en `casos-de-prueba.md`.

## Why

Hoy el pago tiene el check «Activar revalorización» (`keep_alter_value_vef`) y en Binaural Settings existe
«Activar revalorización por defecto», pero no se puede definir a nivel de compañía si los anticipos en Bs se
aplican con su monto en $ histórico o revalorizado. Además hay anticipos que cambian su monto en Bs con el
tiempo (CASO: VEN-D10 pasó de 9,19 Bs a 9,24 Bs). Los anticipos deben quedar estáticos en Bs; lo único que
cambia es su equivalente en $.

## What Changes

- Binaural Settings › Anticipos: el check se reemplaza por la lista «Ajuste de Conversión de moneda alterna»
  (Activo, Desactivado, Mixto).
- Pago: `keep_alter_value_vef` se renombra «Ajuste de Conversión de moneda alterna»; solo visible con «Es anticipo» y
  diario en Bs (Activo: marcado y solo lectura; Desactivado: invisible; Mixto: desmarcado y editable).
- Factura: al pulsar «Agregar» sobre un anticipo en Bs se abre un wizard (Activo: solo revalorizado;
  Desactivado: solo histórico; Mixto: ambas, excluyentes, preselecciona según el pago).
- Factura digital impresa: usa la fecha de la factura y la tasa de su «Fecha de tasa».

## Decisiones pendientes (los casos 5, 32, 33, 34 y 36 dependen de ellas)

1. Regla de migración del check anterior a la lista.
2. Tratamiento de los anticipos ya registrados que cambian su monto en Bs.
3. Registro de la diferencia histórico vs. revalorizado (0,43 USD en el caso base) en el diferencial en moneda alterna.
4. Tasa de la opción revalorizada: «Fecha de tasa» de la factura (924,3534 → 10,82 USD) o la del día de aplicación (926,3592 → 10,79 USD).

## Referencia visual

Maqueta interactiva de cómo debe verse (datos del staging, no modifica Odoo):
https://claude.ai/artifact/YRcJkSdyF6BgXhXLeVDRq9 — título «Ajuste de Conversión de moneda alterna».

- **Binaural Settings › Anticipos:** la lista «Ajuste de Conversión de moneda alterna» con texto de ayuda («Los Bs del anticipo no cambian: lo que cambia es su equivalente en $»); el check anterior desaparece.
- **Pago:** fila «Ajuste de Conversión de moneda alterna» bajo «Es anticipo»: Activo = marcado y solo lectura; Desactivado = oculta; Mixto = desmarcada y editable. Se oculta si no es anticipo o el diario no está en Bs.
- **Factura, sección Anticipos:** botón «Agregar» por anticipo; abre el wizard «Aplicar anticipo · /2026/0084» con monto fijo (10.000,00 Bs), tasa histórica (889,2553), tasa de la factura (924,3534) y saldo de la factura. Activo: solo «Ajuste de Conversión» ($ 10,82); Desactivado: solo «Histórico» ($ 11,25); Mixto: radio con ambas, preseleccionando según el pago. Cada opción muestra «Se aplican 10.000,00 Bs. Por pagar después: 10.000,00 Bs · $ …» y la diferencia ($ 0,43) como diferencial cambiario en moneda alterna.
- **Tras aplicar:** línea «Pagado: Anticipo /2026/0084» con la opción usada; el anticipo sale de la lista.
- **Impresión:** fecha de emisión y «Tasa BCV (fecha tasa …)» tomadas de «Fecha de factura» y «Fecha de tasa», no del día de impresión.
