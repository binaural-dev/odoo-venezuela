# Manual de donaciones — retiro de inventario por donación (l10n_ve_donation 19.0.3.0.12)

*Sección para reemplazar la sección 7 y la observación M11 del manual (tarea 88341).*

## Configuración previa

1. En Binaural Settings, «Configuración Impuestos: Ventas/Compras», configure las alícuotas de ventas (exenta, general, reducida y extendida). Sin ellas el Libro de Ventas sale con todos los montos en cero.
2. En «Ajustes de guía de despacho», elija la «Cuenta de gasto por IVA de retiros por donación». Se recomienda un gasto propio («IVA por retiros de inventario por donación»), separado de 613000. No puede ser la cuenta del IVA débito fiscal.
3. Verifique que el diario de ventas de clientes esté configurado.

## Procedimiento

1. En la entrega de donación revise el «Valor de mercado unitario» de cada línea (propuesto con el precio de venta; no puede ser menor que el costo) y valide la entrega.
2. Si la salida es un retiro gravado, pulse «Crear factura». Se emite el documento a nombre de la empresa con número de control y la leyenda «Retiro de inventario por donación», y se registra el IVA: Debe cuenta configurada / Haber IVA débito fiscal. Los bienes exentos (por ejemplo, medicamentos) se emiten igual, sin IVA.
3. El uso del botón es opcional: sin él la salida queda como antes (asiento al costo y recibo) y no va al Libro de Ventas.
4. En el Libro de Ventas del mes el retiro aparece con su número de control, el RIF de la empresa, la base y el IVA.

## Anulación manual del documento de retiro (por ejemplo, si la entrega se devuelve)

El sistema no anula el documento automáticamente. Con un usuario de Contabilidad:

1. Abra el documento de retiro desde la entrega (botón de facturas) y anote su asiento de cierre (referencia «Closing of <número>», diario de operaciones varias).
2. Revierta el asiento de cierre (Acción > Revertir asiento). Esto vuelve a abrir la cuenta por cobrar del documento.
3. Anule el documento: use «Nota de crédito» sobre la factura de retiro (o restablézcala a borrador y cancélela si el período lo permite). Si emite nota de crédito, concílie su cuenta por cobrar con la del documento original.
4. Verifique que la cuenta configurada y el IVA débito fiscal del retiro queden en cero y que el documento ya no aparezca como vigente en el Libro de Ventas del período (o aparezca con su nota de crédito).
5. Después de anulado, la entrega puede tener un documento nuevo con «Crear factura».

> Nota: pasos 2 y 3 deben revisarse con Contabilidad antes de publicar el manual, porque dependen del cierre del período y de si la devolución de la entrega se registra en el mismo mes.
