## 1. Cambio

- [x] 1.1 `l10n_ve_mf_base`: `_foreignPaymentSequence` y serial de la impresora durante el documento
- [x] 1.2 `l10n_ve_account_mf`: `_mf_close_with_direct_payment` y la opción en `toDriverOrder`

## 2. Verificación

- [x] 2.1 Pruebas de `l10n_ve_mf_base`, `l10n_ve_pos_mf` y `l10n_ve_account_mf`: 109 de Python, y las de JavaScript de `l10n_ve_mf_base` y `l10n_ve_pos_mf`, sin fallos
- [ ] 2.2 Tally 1140 física: factura toda en divisas (compañía en Bs. y en USD), pago mixto, dos pagos en divisas y nota de crédito
- [ ] 2.3 Otro modelo físico: una factura en divisas y una en Bs. salen igual que antes
