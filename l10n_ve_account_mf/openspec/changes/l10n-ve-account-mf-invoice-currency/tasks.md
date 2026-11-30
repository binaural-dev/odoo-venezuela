## 1. Implementación

- [x] 1.1 Líneas a la MF en la moneda de la compañía cuando la factura está en otra moneda (`_mf_build_company_invoice_lines`, `_mf_company_item`)
- [x] 1.2 Pagos a la MF en la moneda de la compañía (`_mf_build_company_payment_lines`)
- [x] 1.3 `toDriverOrder` pasa `discount_amount`
- [x] 1.4 Tests (`tests/test_mf_invoice_currency.py`): 14/14 sobre 19.0; cada test nuevo falla sin su arreglo. El helper publica con `move_action_post_alert` (sin él, `l10n_ve_accountant` abre un aviso y la factura queda en borrador)
- [x] 1.5 Pagos que cierran el documento: IGTF en el último pago en divisas, bloqueo de código de divisa sin IGTF, saldo como "01", sin diferencia en cambio (`_mf_settle_payment_lines`)
- [x] 1.6 Ajuste `mf_unpaid_balance` de la compañía: imprimir o no imprimir hasta que esté pagada (`_mf_check_unpaid_balance`)

## 2. Verificación

- [ ] 2.1 MF física: factura en USD con IVA incluido y excluido, pagada en $ y en Bs; NC
