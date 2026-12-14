## 1. l10n_ve_account_mf — payload en Bs

- [x] 1.1 `models/account_move.py`: líneas en Bs para facturas en otra moneda y en Bs (`_mf_build_invoice_lines`, `_mf_build_company_invoice_lines`, `_mf_company_unit_price`, `_mf_company_unit_rate`); se quita el enfoque anterior de unitario hacia arriba con `q-` (`_mf_company_item`)
- [x] 1.2 `models/account_move.py`: pagos por lo conciliado en Bs, sin la diferencia en cambio (`_mf_build_payment_lines`, `_mf_build_company_payment_lines`)
- [x] 1.3 `static/src/backend/mf_webserial_service.js`: `toDriverOrder` pasa `discount_amount` al driver si viene

## 2. l10n_ve_account_mf — montos como los de la MF

- [x] 2.1 `models/account_move.py`: cálculo de la MF por alícuota y total redondeado una vez (`_mf_company_unit_groups`, `_mf_round_to_total`); qué documentos se valoran así (`_mf_company_unit_valued`, `_mf_bs_valued`, `_mf_product_lines`)
- [x] 2.2 `models/account_move.py`: asiento en borrador en una sola escritura, con `amount_currency` y subtotales en las facturas en Bs (`_mf_company_unit_amounts`, `_mf_sync_company_unit_amounts`, `_sync_dynamic_lines`); montos fijos para el bloque de totales (`_prepare_product_base_line_for_taxes_computation`)
- [x] 2.3 `models/account_move_line.py`: misma base del IVA incluido para `l10n_ve_accountant` (`_price_included_split`) y sin reparto de la porción real (`_apply_product_real_portion`)
- [x] 2.4 `models/account_tax.py`: el resumen del formulario no se rehace línea por línea en una factura en Bs valorada así (`_fix_price_included_summary_from_base_lines`)
- [x] 2.5 `models/account_move.py`, `models/account_move_line.py`: grupos de la MF calculados una vez por estado de la factura, en la caché del cursor con la firma de sus líneas (`_mf_company_unit_cached`, `_mf_company_unit_signature`, `_mf_company_unit_line_amounts`, `modified` → `_mf_unit_groups_touch`); el Bs sin consulta (`_mf_vef`)

## 3. l10n_ve_account_mf — pagos y documentos sin pagar

- [x] 3.1 `models/account_move.py`: orden de pagos, IGTF en el último pago en divisas, bloqueo de un código de divisa sin IGTF y saldo como `01` (`_mf_settle_payment_lines`)
- [x] 3.2 `models/res_company.py`, `models/res_config_settings.py`, `views/res_config_settings.xml`, `i18n/es_VE.po`: ajuste `mf_unpaid_balance`; `models/account_move.py`: `_mf_check_unpaid_balance` en factura y nota de débito
- [x] 3.3 Versión 19.0.1.4.0 en `__manifest__.py`

## 4. Pruebas

- [x] 4.1 `tests/common.py`: compañía en Bs fiscal, impuestos, diarios y la MF simulada (`mf_simulate`)
- [x] 4.2 `tests/test_mf_invoice_currency.py`: pagos, IGTF, saldo y documentos sin pagar
- [x] 4.3 `tests/test_mf_company_unit_price.py`: facturas en otra moneda (unitario, alícuotas, descuentos, IVA incluido, montos grandes y chicos, pagos, borrador y tasa, NC, ticket 631, regresiones)
- [x] 4.4 `tests/test_mf_bs_unit_price.py`: facturas en Bs (ticket 636 en los dos modos, cantidad 1 y mayor, fracciones, alícuotas, pago, borrador, NC, MF-17, formulario, regresiones); rendimiento: con 100 líneas, los grupos se calculan las mismas veces que con 10 (`test_15`) y las consultas son las de la factura sin valorar, con `assertQueryCount` (`test_16`)
- [x] 4.5 `tests/test_mf_physical_scenarios.py`: los 18 escenarios de la MF física en los dos modos de IVA; scripts y resultados en `tests/mf_fisica/`

## 5. Verificación

- [x] 5.1 Suite de `l10n_ve_account_mf` en base limpia: 53 pruebas, 0 fallos (14-12, con las facturas del PdV fuera y el rendimiento); con los modelos anteriores fallan los casos del asiento. `/l10n_ve_accountant`: 509, 0 fallos
- [x] 5.2 MF física con IVA excluido e incluido: facturas en USD y en Bs, pagadas en $ y en Bs (`tests/mf_fisica/RESULTADOS.md`, MF 631–659)
- [x] 5.3 MF física: nota de crédito total de una factura en USD (NC 71 sobre la 688, 14-12), igual que la factura ítem por ítem (`tests/mf_fisica/RESULTADOS.md`)
- [x] 5.4 Factura generada desde el PdV: queda fuera del cálculo de la MF (`_mf_from_pos`), con los montos de Odoo contra los que concilian los pagos de la orden (`test_11b_pos_invoice_unchanged`)
