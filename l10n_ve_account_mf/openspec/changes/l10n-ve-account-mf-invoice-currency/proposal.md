## Why

Ticket 15739. Con la máquina fiscal usada solo desde
Contabilidad (sin PdV), una factura en USD de una compañía en Bs se imprime en dólares:
`account_move._mf_build_invoice_lines` decide por la moneda de la **compañía** y no por la
de la **factura**, y manda `price_unit` tal cual. La MF trabaja siempre en Bs. Es el mismo
caso que resuelve `binaural_pos_multicurrency_mf` (integra-addons) para el PdV.

## What Changes

Solo en una compañía en Bs, cuando la factura está en otra moneda (una compañía en USD
ya manda Bs por `foreign_price` y no cambia; las facturas en
Bs no cambian):

- **Líneas**: el monto de la línea en la moneda de la compañía tal como quedó en el
  asiento. Con impuesto excluido, la base (`balance`); con impuesto incluido, el total
  con IVA a la tasa de la factura. El unitario se redondea hacia arriba al céntimo y el
  exceso se descuenta con `q-` sobre el ítem (`discount_amount`).
- **Pagos**: lo conciliado en la moneda de la compañía (Bs); la diferencia en cambio no
  se envía; con la factura pagada completa el último pago absorbe el redondeo.
- **IGTF y cierre** (toda compañía en Bs, también facturas en Bs): la MF cobra IGTF sobre
  los pagos con código de divisa (20-24) y solo cierra (`199`) si los pagos lo cubren. Se
  suma el IGTF al último pago en divisas (los de Bs van antes); un código de divisa en un
  diario que no cobra IGTF en Odoo impide imprimir; el saldo de una factura pagada en
  parte va como "01".
- **Documentos sin pagar completos**: ajuste de la compañía «Imprimir» (como hasta ahora,
  el saldo sale por el medio de pago 01) o «No imprimir hasta que esté pagada» (facturas y notas
  de débito, también a crédito).
- `toDriverOrder` (backend Web Serial) pasa `discount_amount` al driver.

## Impact

- `l10n_ve_account_mf` 19.0.1.4.0: `models/account_move.py`,
  `static/src/backend/mf_webserial_service.js`, tests nuevos.
- Fuera de alcance: la NC de una orden del PdV impresa desde Contabilidad sigue tomando
  `pos.payment.amount` (en una caja en USD, dólares).
