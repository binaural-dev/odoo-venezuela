## Why

Ticket 15739. Con la máquina fiscal usada solo desde
Contabilidad (sin PdV), una factura en USD de una compañía en Bs se imprime en dólares:
`account_move._mf_build_invoice_lines` decide por la moneda de la **compañía** y no por la
de la **factura**, y manda `price_unit` tal cual. La MF trabaja siempre en Bs. Es el mismo
caso que resuelve `binaural_pos_multicurrency_mf` (integra-addons) para el PdV.

## What Changes

Solo en una compañía en Bs (una compañía en USD ya manda Bs por `foreign_price` y no
cambia), cuando la factura está en otra moneda o en Bs:

- **Líneas**: el unitario en Bs es el precio neto de descuento × la tasa de la factura,
  redondeado con «Product Price». Es lo que va a la MF y de donde sale el asiento en
  Bs (solo facturas y notas de crédito de cliente con `invoice_print_type == 'fiscal'`,
  en borrador). Sin descuentos `q-` ni ítems partidos. Los montos en USD no cambian.
- **Facturas en Bs**: también se valoran como la MF, con tasa 1. Ticket 636 (MF-11, con
  descuentos): 9.028,50 en lugar de 9.028,51, porque la MF redondea el unitario neto
  (1.752,32) antes de multiplicar. Con IVA incluido la base va redondeada por alícuota
  (MF-17: 3.672,41 / 587,59, no 3.672,42 / 587,58) y las cantidades fraccionarias ya no
  desvían el total. En Bs cambian también los montos de la factura (`amount_currency`,
  subtotales de línea y totales); las facturas ya publicadas conservan su asiento.
- **Asiento como la MF**: base, IVA y total se calculan como la máquina (ítem sin
  redondear, IVA redondeado por alícuota en excluido, base redondeada en incluido, total
  redondeado una vez); lo que la MF no redondea se lleva a céntimos para que el asiento
  sume el total de la MF. Ticket 631: total 71.058,60 en lugar de 71.058,61.
- **Pagos**: lo conciliado en la moneda de la compañía (Bs); la diferencia en cambio no
  se envía; con la factura pagada completa los pagos suman el total de la factura.
- **IGTF y cierre** (toda compañía en Bs, también facturas en Bs): la MF cobra IGTF sobre
  los pagos con código de divisa (20-24) y solo cierra (`199`) si los pagos lo cubren. Se
  suma el IGTF al último pago en divisas (los de Bs van antes); un código de divisa en un
  diario que no cobra IGTF en Odoo impide imprimir; el saldo de una factura pagada en
  parte va como "01".
- **Documentos sin pagar completos**: ajuste de la compañía «Imprimir» (como hasta ahora,
  el saldo sale por el medio de pago 01) o «No imprimir hasta que esté pagada» (facturas y notas
  de débito, también a crédito).

## Impact

- `l10n_ve_account_mf` 19.0.1.4.0: `models/account_move.py`,
  `models/account_move_line.py`, `models/account_tax.py`, tests nuevos.
- Fuera de alcance: la NC de una orden del PdV impresa desde Contabilidad sigue tomando
  `pos.payment.amount` (en una caja en USD, dólares).
- Fuera de alcance: el driver salta los ítems con precio <= 0, así que el descuento global
  no llega a la MF.
- Riesgo: las facturas en Bs que genera el PdV en una compañía fiscal también se valoran
  como la MF; no se probó si la conciliación de sus pagos deja 0,01 abierto.
- Efecto conocido: si el total en Bs de la MF queda por debajo de USD × tasa, un pago en
  Bs por ese total deja $0,01 abierto.
