## 1. l10n_ve_invoice_digital

- [x] 1.1 `services/tfhka_client.py`: una sola regla de fallo transitorio para todos los endpoints y el inicio de sesión
- [x] 1.2 `services/tfhka_service_base.py`: `_emit_once` y `_resolve_unconfirmed_emission`
- [x] 1.3 `models/tfhka_digitalization_mixin.py`: resolución manual; cancelados y borradores no se envían ni detienen la cola
- [x] 1.4 `services/tfhka_document_service.py`: registro atómico e intercambio de nombres solo con documentos en cola
- [x] 1.5 `tfhka_document_number`: número aceptado por TFHKA, usado en notas, retenciones y PDF
- [x] 1.6 `_get_issued_number`: se registra el número que devuelve TFHKA, no el enviado
- [x] 1.7 Asistente «Emitido por TFHKA», vistas de factura y retención, traducciones y migración `19.0.1.4.16`

## 2. l10n_ve_dispatch_guide_digital

- [x] 2.1 Emisión sin duplicados, resolución manual, número asignado por TFHKA y migración `19.0.1.2.4`

## 3. Verificación

- [x] 3.1 Suite completa de los dos módulos con `origin/19.0` integrada: 457 pruebas, 0 fallos; cobertura 91 % y 95 %
- [x] 3.2 Pre-commit con la configuración de GitHub
- [ ] 3.3 Demo de TFHKA: `transaccionId` devuelto, `codigo` 201 al repetir un número, 203 al consultar uno inexistente y número respetado
- [x] 3.4 Botones nuevos en pantalla: factura, retención IVA e ISLR, y guía de despacho
- [ ] 3.5 Visto bueno del responsable de la vertical al intercambio de nombres
