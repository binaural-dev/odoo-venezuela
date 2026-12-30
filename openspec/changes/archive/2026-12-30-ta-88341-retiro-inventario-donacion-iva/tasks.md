## 1. l10n_ve_donation — retiro de inventario por donación

- [x] 1.1 `models/res_company.py`, `models/res_config_settings.py`, `views/res_config_setting_views.xml`: cuenta de gasto por IVA y su validación
- [x] 1.2 `models/stock_move.py`: valor de mercado unitario y costo unitario
- [x] 1.3 `models/stock_picking.py`: validación del valor de mercado, `create_invoice` del retiro, documento de retiro
- [x] 1.4 `models/account_move.py`: marca del documento, asiento de cierre y exclusión del costo de venta (`_stock_account_prepare_realtime_out_lines_vals`)
- [x] 1.5 Vista de la entrega y recibo con la referencia
- [x] 1.6 Traducción a es_VE y versión del manifest (19.0.3.0.18)

## 2. l10n_ve_stock_account

- [x] 2.1 `_compute_guide_number` sin traslados sin guía; versión `19.0.2.1.7`

## 3. Pruebas

- [x] 3.1 `tests/test_donation_withdrawal.py`: gravado, sin nota de crédito, exento, sin botón, valor menor al costo (mensaje en inglés y es_VE), valor vacío, sin cuenta, cuenta de IVA débito fiscal, segundo documento, recibo, sin costo de venta, factura normal con costo de venta, Libro de Ventas gravado y exento
- [x] 3.2 `/l10n_ve_donation` y `/l10n_ve_stock_account`: 523 pruebas, 0 fallos
- [x] 3.3 Cobertura de los módulos tocados: binauralbot 90 % en el PR
- [ ] 3.4 En pantalla sobre el staging: Libro de Ventas del mes con alícuotas configuradas
- [ ] 3.5 Validación de Producto y de Contabilidad

## 4. Spec y manual

- [x] 4.1 REQ-DON-050 a REQ-DON-054 (este change), a continuación de REQ-DON-049
- [x] 4.2 Sección del manual de donaciones (`manual-seccion.md`) con el procedimiento manual de anulación

## 5. Correcciones de la revisión de código

- [x] 5.1 La facturación automática (cron) no emite el documento de retiro
- [x] 5.2 El botón «Crear factura» no se muestra con una línea validada sin valor de mercado
- [x] 5.3 Ajuste «Diario del retiro por donación» para el asiento de cierre
- [x] 5.4 `donation_withdrawal_reference` para el recibo (sin acceso a contabilidad)
- [x] 5.5 Traducciones es_VE de los textos nuevos
- [x] 5.6 Spec de `l10n_ve_stock_account` y numeración REQ-DON-050 a 054 (045 a 049 ya existían)
