## Why

Ticket 15739 («Impresión por máquina fiscal por Contabilidad POS CAJA USD», #15777): imprimir por máquina fiscal, desde Contabilidad, una factura en USD u otra moneda de una compañía en Bs.

- La factura en USD se imprimía en dólares: `_mf_build_invoice_lines` decidía por la moneda de la compañía, no por la de la factura, y mandaba `price_unit` tal cual. Los pagos sí se convertían, así que líneas y pagos llegaban a la MF en monedas distintas. La MF trabaja siempre en Bs.
- Aun en Bs, Odoo y la MF no calculan igual. La MF redondea el unitario a 2 decimales y lo multiplica por la cantidad; suma cada alícuota exacta; redondea el IVA (excluido) o la base (incluido) una vez por alícuota, y el total una vez. Odoo redondea el total de cada línea y, con IVA incluido, `l10n_ve_accountant` también la base de cada línea. Resultado: 0,01 de diferencia en el total (MF 631: 71.058,60 contra 71.058,61; MF 636, factura en Bs con descuento: 9.028,50 contra 9.028,51) o en la base y el IVA (MF 654: 3.672,41 / 587,59 contra 3.672,42 / 587,58).
- Con pagos en divisas la MF cobra IGTF y solo cierra el documento si los pagos lo cubren; el payload no lo tenía en cuenta, y el saldo de una factura pagada en parte la dejaba sin cerrar.

## What Changes

- **Payload en Bs.** En una compañía en Bs, el unitario de cada línea es el precio neto de descuento × la tasa de la factura (en Bs, × 1), redondeado con «Product Price», sin descuentos por monto (`q-`) ni ítems partidos. Los pagos van por lo conciliado en Bs y la diferencia en cambio no se envía.
- **Montos como los de la MF.** Las facturas y notas de crédito de cliente en borrador, en otra moneda o en Bs, de una compañía en Bs que imprime por MF, se valoran con esos unitarios y con el cálculo de la MF: el asiento, la cuenta por cobrar y el bloque de totales suman lo que la MF imprime. En una factura en Bs también cambian el subtotal de cada línea y los totales de la factura.
- **Pagos que cierran el documento.** Primero los pagos en Bs, luego el saldo como `01` y al final las divisas, con el IGTF de todas en la última. Un código de divisa en un diario que no cobra IGTF en Odoo impide imprimir.
- **Documentos sin pagar completos.** Ajuste de la compañía: «Imprimir» (el saldo sale por el medio 01) o «No imprimir hasta que esté pagada».
- Pruebas: `test_mf_invoice_currency.py`, `test_mf_company_unit_price.py`, `test_mf_bs_unit_price.py` y `test_mf_physical_scenarios.py` (los 18 escenarios impresos en la MF física, en los dos modos de IVA). Scripts y resultados de la MF física en `tests/mf_fisica/`.
- Versión de `l10n_ve_account_mf`: 19.0.1.4.0.

## Impact

- **Specs afectadas**: `l10n_ve_account_mf` (validaciones y payload de impresión, montos en Bs, pagos, documentos sin pagar).
- **Código**: `l10n_ve_account_mf/models/account_move.py`, `account_move_line.py`, `account_tax.py`, `res_company.py`, `res_config_settings.py`, `views/res_config_settings.xml`, `static/src/backend/mf_webserial_service.js`, `i18n/es_VE.po`. Sin migración: las facturas publicadas no se recalculan.
- **Qué ve el usuario**: la factura en USD se imprime en Bs, y el total, la base y el IVA de la factura en Odoo son los del ticket de la MF, al céntimo. Las facturas en Bs de una compañía fiscal pueden cambiar 0,01 en sus totales respecto del cálculo anterior. Un ajuste nuevo en Facturación › Máquina Fiscal.
- **Lo que no cambia**: las facturas ya publicadas, las compras, las compañías en forma libre y las compañías en USD (ya mandan Bs por `foreign_price`).
- **PdV**: las facturas que genera el PdV no se valoran como la MF y quedan como antes; el alcance son las facturas de Contabilidad.
- **Fuera de alcance**: el descuento global (líneas negativas) no llega a la MF, porque el driver salta los ítems con precio ≤ 0; la NC de una orden del PdV impresa desde Contabilidad sigue tomando `pos.payment.amount`.
- **Efecto que viene de antes**: una factura en USD pagada en Bs por el total que propone el asistente puede quedar Parcial con $0,01 abierto y una diferencia en cambio. Pasa igual sin este cambio: los USD se redondean por línea y los Bs salen de unitario × tasa, así que la tasa implícita de la factura queda por debajo de la del día (MF-09: Odoo da 71.591,61 y la MF 71.591,63, contra 77,84 × 919,8227 = 71.599,00). El cambio solo mueve 0,02 el asiento.
