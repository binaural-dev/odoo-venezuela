## 1. l10n_ve_invoice_digital — solo facturas publicadas

- [x] 1.1 `_check_tfhka_posted_state`: error que lista las facturas no publicadas, sin encolar ninguna
- [x] 1.2 Se llama primero en `action_tfhka_generate_digital`
- [x] 1.3 Override de `_tfhka_enqueue_digitalization` en `account.move`
- [x] 1.4 Fixture de `test_tfhka_digitalization_mixin`: publicar con `move_action_post_alert`
- [x] 1.5 Traducción es_VE; versión 20.0.1.0.2
- [x] 1.6 Pruebas: borrador, cancelada numerada, borrador en modo con pago, lote mixto, encolado directo y factura publicada
- [x] 1.7 `_tfhka_is_eligible_for_digitalization` exige `posted`: confirmar una factura con hijas de terceros en borrador no la publica todavía, y encolarla ahí deshacía la confirmación. Pruebas: borrador y publicada a la vez, y asistente que no publica

## 2. Verificación

- [x] 2.1 Pruebas de `l10n_ve_invoice_digital` en 20.0 y en la rama de despliegue: pasan las nuevas; fallan solo las 8 de multimoneda que ya fallaban en 20.0. Sin la validación, fallan las 5 de bloqueo
- [x] 2.2 Staging TFHKA V20 (anderson-v20): borrador y cancelada por RPC dan error, sin llamadas en `tfhka.api.log`; una publicada sale normal. Validado por Anderson el 21/12 con la 20.0.1.0.4 de la rama de despliegue
