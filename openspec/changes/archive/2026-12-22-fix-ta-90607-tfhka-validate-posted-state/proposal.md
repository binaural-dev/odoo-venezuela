## Why

Hallazgo HC-05 de la validación V20 (tarea 90607, casos UNI-18 y DOC-01), que replica en TFHKA el ticket 16879 de V19. Llamado por RPC o desde una integración, `action_tfhka_generate_digital` encolaba un borrador (id 263) y una factura cancelada (id 264) sin ningún error. Desde la pantalla no pasa porque el botón se oculta si la factura no está publicada (`_compute_invisible_check`), pero ni el botón ni `_tfhka_enqueue_digitalization` revisaban el estado.

## What Changes

- `account.move._check_tfhka_posted_state`: si alguna factura del recordset no está publicada (borrador o cancelada, aunque ya tenga número), lanza un error que lista todas y no encola ninguna.
- Se llama primero en `action_tfhka_generate_digital`, antes de las validaciones de secuencia y de pago, para que el error de estado sea el que se ve.
- Override de `_tfhka_enqueue_digitalization` en `account.move` con la misma validación: cubre toda vía que encola una factura (botón, asistente de confirmación, lotes, hijas de terceros). No va en el mixin porque retenciones y guías de despacho tienen estados propios.
- `_tfhka_is_eligible_for_digitalization` exige `posted`: al confirmar una factura con hijas de terceros en borrador, `action_post` abre el asistente de terceros y la padre sigue en borrador. Encolarla ahí mostraba el error y deshacía la confirmación. Ese asistente la encola al publicarla (`binaural_third_party_invoice_digital`).
- El fixture de `test_tfhka_digitalization_mixin` publicaba con `action_post()` sin `move_action_post_alert`, que solo abre el asistente y deja la factura en borrador; ahora publica como el asistente.
- Traducción es_VE. Versión 20.0.1.0.2 de `l10n_ve_invoice_digital` (20.0.1.0.4 en la rama de despliegue).

La parte de Unidigital del hallazgo va por separado en `binaural_unidigital` (integra-addons #3626).

## Impact

- Specs afectadas: `l10n_ve_invoice_digital` (requisito nuevo: solo facturas publicadas entran a la cola).
- Código: `l10n_ve_invoice_digital/models/account_move.py`, `i18n/es_VE.po`, `__manifest__.py`, pruebas de `test_account_move.py` y fixture de `test_tfhka_digitalization_mixin.py`.
- Sin cambio para quien usa la pantalla: el botón ya se ocultaba fuera de `posted`.
