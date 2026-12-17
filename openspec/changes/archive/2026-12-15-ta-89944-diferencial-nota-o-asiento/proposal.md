## Why

TA-89944: al pagar una factura («Pagar») o aplicar un pago pendiente («Agregar»), el diferencial cambiario se registra siempre igual, según el ajuste de la compañía, y la nota de débito/crédito solo existe para clientes. El usuario debe poder elegir en cada caso la nota o el asiento automático, en ventas y en compras.

Base: rama del #1740 (TA-88008), cuyo ensayo real detecta el diferencial antes de guardar.

## What Changes

- **Elección en la revisión:** `account.payment.register` y `l10n_ve.exchange.review.wizard` muestran «Registrar diferencial como» solo cuando la revisión encuentra diferencial. La elección viaja en el contexto `l10n_ve_exchange_mode` hasta `account.move._l10n_ve_exchange_wants_note`. Si el usuario la cambia, se ensaya otra vez y se muestra antes de guardar.
- **Valor por defecto:** el ajuste actual de clientes (`l10n_ve_exchange_use_nd_nc`) y uno nuevo de proveedores (`l10n_ve_exchange_use_nd_nc_vendor`). El producto, la tarifa y la validación del contacto se pueden configurar aunque ambos ajustes estén apagados: así la nota se ofrece como opción con el asiento por defecto.
- **Proveedores:** ND con pérdida, NC con ganancia, publicadas al momento, en Bs y 0 en USD. Toda ND va al diario «Es débito» de su tipo (compras en proveedores, ventas en clientes) y toda NC al diario de la factura con su secuencia de NC (QA, 2026-12-16). El número de control se puede completar con la nota publicada (vista de `l10n_ve_invoice`). Al desconciliar se revierten.
- **Decisiones con Contabilidad (usuario, 2026-12-15):** nota de proveedor publicada al momento; dos ajustes por defecto; en lote una sola elección para todas las facturas.

## Out of scope

- Vincular la nota de proveedor con la nota recibida del proveedor (tarea 89208, R5 de GNO).
- La conciliación bancaria automática (cron y modelos de enterprise) sigue con el valor por defecto, sin revisión.

En proveedores, el número de control de la nota se puede cargar (opcional) en la
revisión del pago. Si no se carga, la factura de origen muestra un aviso y la nota
un botón para asignarlo después.
