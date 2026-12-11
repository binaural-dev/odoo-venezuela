## 1. l10n_ve_payment_extension — retenciones de entes públicos

- [x] 1.1 `utils/utils_public_entity.py`: tipos, bases del timbre y límites compartidos
- [x] 1.2 `res.company` / `res.config.settings`: diarios y valores por defecto con validación
- [x] 1.3 `res.partner`: ente público, agentes, tasas, base, jurisdicción y anticipo del contrato
- [x] 1.4 `account.move`: anticipo amortizado, tasas y base de la factura, cálculo por factura, botón de creación, pestañas y contadores
- [x] 1.5 `account.retention` / `account.retention.line` / `account.payment`: tipos nuevos, diarios, duplicados, número del comprobante, secuencia y nombre del asiento
- [x] 1.6 `retention.line.report`: tipos nuevos y filtros
- [x] 1.7 Vistas, menús y migración 19.0.2.3.0
- [x] 1.8 `tests/test_public_entity_retentions.py`
- [x] 1.9 `account.journal`: marca de diario de retención de entes públicos (cuenta de gasto en diarios de tipo banco), filtro en los diarios de clientes de Ajustes y error claro si el diario no tiene métodos de pago

## 2. Verificación

- [x] 2.1 Pruebas nuevas (20) y suite completa de `l10n_ve_payment_extension` (649) en base limpia con `l10n_ve`
- [x] 2.2 Revisión en el formulario: configurar diarios, marcar el ente, facturar, emitir ambas retenciones desde la factura y cobrar el neto
- [ ] 2.3 Confirmar con el cliente la base por defecto del timbre (anticipo vs. base − anticipo)
- [x] 2.4 Pruebas nuevas 21 y 22 y suite completa tras la marca del diario

## 3. Revisión del PR

- [x] 3.1 Cancelar la factura cancela sus comprobantes, salvo pago real
- [x] 3.2 El anticipo editado a mano no se recalcula
- [x] 3.3 Facturas a contactos del ente
- [x] 3.4 Compañía en USD: bolívares como monto maestro, onchange de la base en bolívares y pago en bolívares
- [x] 3.5 Fuera el lado proveedor: diarios, secuencias y tipo editable
- [x] 3.6 Pruebas: compañía USD, factura en USD en compañía VEF, base `advance`, números ficticios
