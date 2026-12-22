# Feat: «Ajuste de Conversión de moneda alterna» (Activo / Desactivado / Mixto) en anticipos en Bs

Ticket Odoo: tarea 88205. Casos de prueba de origen (40): hoja `Casos_de_Prueba_Revalorizar_Moneda_Alterna`
(adjunta por Andreina Tortolero en el chatter del ticket el 2 dic. 2026); transcritos en `casos-de-prueba.md`.

## Why

Un anticipo en Bs (moneda de la compañía) aplicado a una factura en otra moneda (USD/EUR) puede valer dos montos
alternos: el del día del anticipo («histórico») o el de la tasa de la fecha mayor entre la «Fecha de tasa» de la
factura y la fecha del anticipo («tasa mayor»). Hasta ahora lo decidía el check del pago `keep_alter_value_vef`,
cuyo valor por defecto salía de un check de Binaural Settings (`revalorize_payments_vef`) y que se podía editar pago
por pago. No había forma de fijar el criterio por compañía. Además, el monto en Bs del anticipo NUNCA debe cambiar:
lo único que varía es su equivalente alterno.

## What Changes

- **Binaural Settings › Anticipos:** el check `revalorize_payments_vef` se reemplaza por la lista
  `revalorize_alter_mode` «Ajuste de Conversión de moneda alterna» (por defecto «Desactivado», igual que el check
  anterior desmarcado):
  - **Activo:** el check del anticipo nace marcado y de solo lectura → se aplica al alterno histórico.
  - **Desactivado:** el check del anticipo nace desmarcado y oculto → se aplica a la tasa mayor.
  - **Mixto:** el check nace marcado y es editable; al aplicar el anticipo aparece el wizard para cambiar la opción.
- **Pago:** se reutiliza `keep_alter_value_vef` (el nombre se conserva por migraciones y otros módulos; solo cambia
  la etiqueta a «Conservar monto alterno histórico», que dice lo que hace). Solo lo usan los anticipos en Bs; un pago que no es anticipo
  nace siempre desmarcado, sin importar la configuración (las retenciones lo fijan por su cuenta). Un pago creado por
  código (app móvil, importaciones) decide su valor al crearse con sus propios datos, sin depender del contexto del
  formulario.
- **Factura:** el wizard «Aplicar anticipo» solo se abre en modo Mixto. En Activo y Desactivado el anticipo se
  aplica directo, respetando lo ya configurado en el pago.
- **Diferencial cambiario alterno (`l10n_ve_accountant`):** se elimina la exclusión de las facturas en moneda alterna
  y queda un solo método: el neto alterno de ambas líneas conciliadas. Un pago en Bs contra una factura en USD ahora
  cierra también el libro alterno (antes quedaba un remanente alterno abierto, igual que en la base).
- **Factura digital impresa:** usa la fecha de la factura y la tasa de su «Fecha de tasa» (casos 38-40).

## Decisiones tomadas

1. **Paso del check anterior, sin script de migración:** `res.company._auto_init` crea la columna del modo y copia el
   check (marcado → «Activo», desmarcado → «Desactivado»); se elimina `revalorize_payments_vef`. Los pagos no se tocan.
   Al aplicar un anticipo manda el check del pago, no la compañía: los anticipos ya registrados conservan su resultado.
2. **Anticipos ya registrados:** sus Bs no cambian; solo se recalcula el alterno al aplicarlos.
3. **Diferencia histórico vs. tasa mayor (0,43 USD en el caso base):** la registra el diferencial alterno existente
   (EXCH nativo con su alterno o asiento alterno independiente); en Bs no hay diferencia.
4. **Tasa de la opción «tasa mayor»:** la de la fecha mayor entre «Fecha de tasa» de la factura y fecha del anticipo.
5. **Sin campos nuevos en el pago**, para no generar problemas al llegar a otros clientes.

- **Pago en divisa sobre factura en Bs (widget de pendientes):** el asistente de pago de la factura registra el pago a la
  tasa de la fecha de la factura y su apunte fija los Bs; el widget reconvertía la divisa a la tasa de la fecha mayor y
  mostraba/aplicaba otro monto (p. ej. 74.995,53 contra 75.000,00 Bs, o una pérdida falsa y un residual al ser el pago
  anterior). Decisión: con la fecha del pago igual o posterior a la factura se usa el saldo en Bs del apunte (la divisa
  no se devalúa); el pago anterior se queda como está (puede dejar residual en el pago y la factura cierra bien).

- **Fecha del asiento de diferencial (`l10n_ve_exchange_difference`):** el asiento lleva siempre la fecha que calcula el
  nativo; se retira `_l10n_ve_keep_exchange_entry_date`. Se deja en esta tarea porque el diferencial alterno de los
  anticipos pasa por ese asiento.

## Pendiente de confirmar con Andreina

Casos 32, 33, 34 y 36 de la hoja (reglas «pendientes de definir» en la tarea).

## Referencia visual

Maqueta interactiva (datos del staging, no modifica Odoo): https://claude.ai/artifact/YRcJkSdyF6BgXhXLeVDRq9. Describe
el diseño inicial; el comportamiento vigente es el de este documento.
