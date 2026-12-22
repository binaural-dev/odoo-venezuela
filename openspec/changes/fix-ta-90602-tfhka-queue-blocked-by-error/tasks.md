## 1. l10n_ve_invoice_digital — documento que detiene la cola

- [x] 1.1 `_tfhka_queue_blocker_domain`: `error`/`data_error` y no cancelado
- [x] 1.2 `_tfhka_notify_queue_blocked`: aviso único por documento que bloquea, en `tfhka_digitalization_error` y en el chatter, y registro en el log
- [x] 1.3 Los dos crons y el banner usan la regla
- [x] 1.4 Vistas de factura, retenciones IVA/ISLR y guía de despacho: el aviso se ve en cola
- [x] 1.5 Traducción es_VE; versión 20.0.1.0.1 de `l10n_ve_invoice_digital` y `l10n_ve_dispatch_guide_digital`
- [x] 1.6 Pruebas: cancelado en error no detiene (los dos crons), devuelto a borrador sí, aviso único con el nombre del que bloquea (los dos crons), la cola sigue tras reintentar, banner sin cancelados

## 2. Verificación

- [x] 2.1 Correr las pruebas de `l10n_ve_invoice_digital` y `l10n_ve_dispatch_guide_digital` (pasan las nuevas; fallan solo las 8 de multimoneda que ya fallaban en 20.0)
- [ ] 2.2 Staging (90602): con el FDT/2026/0001 cancelado en error, la hija se emite en menos de 2 minutos
- [ ] 2.3 Staging (90462): con A en error de datos, B muestra en pantalla que espera a A; al corregir A, salen las dos
