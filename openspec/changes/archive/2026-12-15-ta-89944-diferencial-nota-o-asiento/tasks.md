## 1. Elección del usuario

- [x] 1.1 Campo «Registrar diferencial como» en el asistente de pago (también en lote)
- [x] 1.2 Campo en la revisión de «Agregar» y de la conciliación bancaria
- [x] 1.3 Volver a ensayar y mostrar cuando cambia la opción
- [x] 1.4 Disponibilidad: configuración y contacto que permite la nota

## 2. Proveedores

- [x] 2.1 Ajuste por defecto de proveedores
- [x] 2.2 ND con pérdida y NC con ganancia, publicadas en el diario de compras
- [x] 2.3 Número de factura del proveedor editable en la nota publicada (el de control, con el asistente del punto 4)
- [x] 2.4 Reversión al desconciliar

## 3. Pruebas y traducciones

- [x] 3.1 `test_exchange_mode_89944` con `Form`
- [x] 3.2 Traducciones es_VE

## 4. Número de control de la nota de proveedor

- [x] 4.1 Campo opcional en la revisión de «Pagar» y «Agregar» (una factura de proveedor con nota)
- [x] 4.2 Aviso en la factura de origen, botón en la nota y asistente para asignarlo
- [x] 4.3 Pruebas y traducciones es_VE

## 5. Fecha de la nota, secuencia de NC de proveedor y traducciones (QA)

- [x] 5.1 Nota fechada como el diferencial: fecha del cruce y `_get_accounting_date` del diario de la nota (bloqueo y secuencia)
- [x] 5.2 NC de proveedor: exige la secuencia de notas de crédito del diario de compras
- [x] 5.3 Traducciones es_VE de la revisión de «Pagar» y «Agregar» (`l10n_ve_accountant`)
- [x] 5.4 Pruebas con `Form`: pago anterior a la factura, bloqueo de ventas y compras, diario sin secuencia, traducciones
- [x] 5.5 La revisión muestra fecha y diario de la nota y avisa el asiento del alterno aparte (`l10n_ve_accountant`)
- [x] 5.6 ND de diferencial en el diario «Débito» de su tipo (ventas o compras), NC en el diario de la factura; validación del diario de ND al ofrecer la nota, al emitir, al guardar los ajustes y al revertir, con pruebas
- [x] 5.7 La ND de proveedor se numera con la secuencia propia de diferencial de su diario de compras «Débito», como en clientes; se exige al ofrecer la nota, al emitir y al guardar los ajustes

## 6. Review del #1783

- [x] 6.1 La nota no toma número de ND/NC ni número de control durante el ensayo (`_l10n_ve_skip_external`), con pruebas de los contadores, también al cambiar de opción
- [x] 6.2 La nota se revierte al quitar el cruce de una nota de crédito (proveedor y cliente)
- [x] 6.3 Diario «Débito» de clientes: también exige la secuencia de NC al ofrecer y al emitir la nota
- [x] 6.4 Producto de la nota: impuesto de compra Exento al guardar los ajustes, al ofrecer y al emitir la nota de proveedor
- [x] 6.5 Pendientes del #1740: docstring de `_l10n_ve_skip_external` y casilla de revisión con el texto antes del check
