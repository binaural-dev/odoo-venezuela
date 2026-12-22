## 1. Driver (l10n_ve_mf_base)

- [x] 1.1 `_parseS2Data`: `amountDue` (quinto campo de S2)
- [x] 1.2 `printInvoice`: lectura de S2 solo con `has_change` y sin divisa
- [x] 1.3 `_changePaymentSequence` y su uso en `_appendPaymentCommands`
- [x] 1.4 Hoot: vuelto en un método, en varios, redondeo, sin vuelto, divisa y `_changePaymentSequence`

## 2. PdV (l10n_ve_pos_mf)

- [x] 2.1 `get_data_invoice` marca `has_change`; `_convertOrderForDriver` la pasa
- [x] 2.2 Hoot: vuelto de la orden, orden cuadrada, pago exacto y paso al driver

## 3. Verificación

- [x] 3.1 Hoot de los dos módulos en verde
- [x] 3.2 MF física (poscon2): 40 $ en código 19 sobre 33.748,29 → factura 700 con pago 36.792,90 y cambio 3.044,61; también 701 (Efectivo 35.000,00, cambio 1.251,71) y 702 (Tarjeta 20.000,00 + 19 por 27.591,62, cambio 2.593,90)
- [x] 3.3 MF física: pago exacto (698), mixto sin sobrepago (703) y NC (72) salen como antes, con `101` y sin `S2`; divisa con IGTF queda cubierta por Hoot (poscon2_db no tiene `l10n_ve_pos_igtf`)
- [x] 3.4 Reporte X y S4 después de ventas con vuelto: 01 = 126.855,79 (entregado − NC − cambios) y 19 = 64.384,52 (entregado); la MF descuenta el cambio del método 01

## 4. Revisión de odoo-venezuela#1820

- [x] 4.1 `_appendPaymentCommands` recibe el monto a pagar como argumento: solo `printInvoice` lo pasa, y las NC y ND no lo usan
- [x] 4.2 Hoot del driver: respuesta perdida del pago que cruza el total, S2 ilegible, dos pagos del mismo método, pago anterior que ya cubre y NC con monto a pagar
- [x] 4.3 Hoot de la caja: NC con pago negativo sin marca, y `change_real_pos.test.js` con el PdV real (`defineVePosModels`) hasta `pushToMF`
- [x] 4.4 Spec, propuesta, aviso de `_changePaymentSequence` y JSDoc de `_readS2Data` al día
