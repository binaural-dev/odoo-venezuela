## 1. l10n_ve_invoice — duplicados de proveedor

- [x] 1.1 Clave de duplicado por proveedor: control si lo hay; si no, número de factura entre las que no tienen control
- [x] 1.2 Validación al guardar (control o número) y al confirmar, también en lote; mensaje nuevo con traducción es_VE
- [x] 1.3 Ayuda del campo «Número de control» con traducción es_VE

## 2. Libros y retenciones

- [x] 2.1 Libro de Compras sin filtro de Número de Control; columna en blanco
- [x] 2.2 XML de ISLR con facturas sin Número de Control

## 3. Pruebas

- [x] 3.1 Pruebas con `Form` del control repetido con otro número, máquina fiscal, lote, canceladas, notas de crédito, sucursales nativas, compañía independiente, usuario restringido a una sucursal y ventas
- [x] 3.2 Libro de Compras con factura sin control (también consolidado con sucursales) y XML de ISLR
- [x] 3.3 Corrida en base limpia: l10n_ve_invoice e ISLR 327/327; l10n_ve_payment_extension y l10n_ve_exchange_difference 749/749 (base sin cambio 748/748)
