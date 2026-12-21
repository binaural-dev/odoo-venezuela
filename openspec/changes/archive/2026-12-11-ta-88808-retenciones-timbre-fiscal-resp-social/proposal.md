## Why

Cuando una empresa le vende a un ente público, el ente le descuenta del pago, además del IVA, el impuesto de Timbre Fiscal (1x1000, estadal) y el aporte del Compromiso de Responsabilidad Social (Ley de Contrataciones Públicas). La localización solo maneja retenciones de IVA, ISLR y municipales, así que esos descuentos no se pueden registrar con su comprobante y la factura no queda conciliada contra lo que el ente pagó.

La tasa máxima del timbre es 1 por mil (LOCAPTEM, Gaceta 6.755, 2023). El porcentaje de Responsabilidad Social lo fija cada contrato, entre 1 % y 5 %. Ejemplo real usado para validar: una orden de pago de un ente con cuatro facturas de un contrato con anticipo del 50 % y Responsabilidad Social del 3 %; el sistema reproduce al céntimo los montos de su comprobante.

## What Changes

- Dos tipos nuevos de retención: `stamp` (Timbre Fiscal 1x1000) y `social_resp` (Responsabilidad Social), con su comprobante, su secuencia, su pago y su asiento, igual que las municipales.
- Compañía y Ajustes: diarios de ambos tipos para clientes, y valores por defecto (tasa del timbre, base del timbre y porcentaje de Responsabilidad Social), con sus límites.
- Contacto: ente público, agente del timbre (jurisdicción, tasa, base), agente de Responsabilidad Social (porcentaje) y porcentaje de anticipo del contrato. No hay modelo de contrato.
- Factura de cliente: anticipo amortizado, tasas y base copiadas del contacto y editables; botones para crear la retención de cada tipo; pestañas y botones inteligentes.
- Cálculo por factura: timbre = round(base × tasa / 1000, 2) con base elegible (base − anticipo por defecto, anticipo, base imponible o total); Responsabilidad Social = round(base imponible × % / 100, 2). La base imponible excluye el monto exento.
- El número del comprobante de estos tipos no exige 14 dígitos (el ente usa su orden de pago).
- Facturas a contactos del ente: se retienen en el comprobante del ente.
- Cancelar la factura cancela sus comprobantes de estos tipos, salvo que ya tenga un pago real.
- Compañía cuya moneda no es el bolívar: el monto en bolívares manda y el pago de la retención se hace en bolívares, para cuadrar con el comprobante del ente.
- Reporte de análisis de retenciones: incluye y filtra los tipos nuevos.
- Migración 19.0.2.3.0: crea vacías las columnas guardadas nuevas para no calcularlas registro por registro al actualizar.

## Impact

- **Specs afectadas**: `l10n_ve_payment_extension` (6 requisitos nuevos, 4 modificados).
- **Código**: `models/{account_move,account_retention,account_retention_line,account_payment,res_company,res_config_settings,res_partner}.py`, `utils/utils_public_entity.py`, `report/retention_line_report.py`, vistas de factura, contacto, ajustes, menús y `views/account_retention_public_entity.xml`.
- **Lo que no cambia**: IVA, ISLR y municipal. El reporte de análisis abre filtrado por IVA, como se veía antes.
- **Fuera de alcance (fase 2)**: el lado proveedor, cuando la compañía es el ente que retiene y declara ante el SAT estadal (pasivos por enterar y reporte mensual por jurisdicción). No se agregan diarios de proveedor hasta esa fase.
- **Pendiente funcional**: confirmar que la base por defecto del timbre es la base imponible menos el anticipo amortizado; con un anticipo del 50 % ambas opciones dan el mismo monto.
