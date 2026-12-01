## 1. Implementación

- [x] 1.1 Líneas a la MF en la moneda de la compañía cuando la factura está en otra moneda (`_mf_build_company_invoice_lines`, `_mf_company_unit_price`, `_mf_company_unit_rate`)
- [x] 1.2 Pagos a la MF en la moneda de la compañía (`_mf_build_company_payment_lines`)
- [x] 1.3 Tests de pagos y bloqueo (`tests/test_mf_invoice_currency.py`). El helper publica con `move_action_post_alert` (sin él, `l10n_ve_accountant` abre un aviso y la factura queda en borrador)
- [x] 1.4 Pagos que cierran el documento: IGTF en el último pago en divisas, bloqueo de código de divisa sin IGTF, saldo como "01", sin diferencia en cambio (`_mf_settle_payment_lines`)
- [x] 1.5 Ajuste `mf_unpaid_balance` de la compañía: imprimir o no imprimir hasta que esté pagada (`_mf_check_unpaid_balance`)
- [x] 1.6 Quitar el enfoque anterior: unitario hacia arriba, descuento `q-` (`_mf_company_item`) y última línea que absorbe el redondeo; `toDriverOrder` ya no depende de `discount_amount`
- [x] 1.7 Cálculo de la MF: grupos por alícuota, excluido/incluido y total redondeado una vez (`_mf_company_unit_groups`, `_mf_round_to_total`)
- [x] 1.8 Asiento en Bs como la MF, en borrador, en una sola escritura (`_mf_company_unit_amounts`, `_mf_sync_company_unit_amounts`, paso final de `_sync_dynamic_lines`)
- [x] 1.9 Ganchos: `account.move.line._price_included_split`, `_apply_product_real_portion`, `_prepare_product_base_line_for_taxes_computation` (`manual_total_excluded` / `manual_tax_amounts`)
- [x] 1.10 Tests (`tests/test_mf_company_unit_price.py`): unitario, alícuotas, descuentos, incluido, montos grandes y chicos, pagos, regresiones, borrador y tasa, NC, ticket 631
- [x] 1.11 Tests (`tests/test_mf_physical_scenarios.py`): los 18 escenarios de la MF física en los dos modos; scripts en `tests/mf_fisica/`

## 2. Verificación

- [ ] 2.1 MF física: factura en USD con IVA incluido y excluido, pagada en $ y en Bs; NC
