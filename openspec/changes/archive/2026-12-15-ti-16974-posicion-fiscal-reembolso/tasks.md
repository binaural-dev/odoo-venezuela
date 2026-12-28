## 1. l10n_ve_pos — el reembolso conserva la posición fiscal de la venta

- [x] 1.1 `static/src/overrides/models/pos_order.js`: `updatePricelistAndFiscalPosition` restaura en un reembolso la posición fiscal que ya tenía
- [x] 1.2 `static/tests/unit/ticket_screen_refund_fiscal_position.test.js` y `pos_env_utils.js`, con el PdV real: venta Fiscal, venta Operativa, cliente con posición propia, venta sin posición, cliente reasignado al pagar y venta normal
- [x] 1.3 Versión 19.0.1.32.5 en `__manifest__.py`

## 2. Verificación

- [x] 2.1 Hoot `ticket_screen_refund_fiscal_position`: 6/6 con el arreglo y 5 fallas sin él; el resto de `@l10n_ve_pos` falla en las mismas 18 pruebas que 19.0
- [x] 2.2 Recorrido en una caja mixta, con la primera versión del arreglo (en la pantalla de órdenes), con Operativo por defecto: reembolso de una venta Fiscal y de una Operativa, cada uno y su nota de crédito con la posición de su venta
