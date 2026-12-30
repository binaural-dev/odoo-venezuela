# Opción de base ISLR por subtotal del producto en clientes y proveedores (#16445)

## Por qué
La opción `islr_prioritize_product_subtotal_base` solo se aplicaba a facturas
de proveedor. En una factura de cliente con mercancía y un único servicio con
concepto ISLR se proponía siempre el subtotal completo.

## Qué cambia
- La misma opción aplica a facturas de cliente y de proveedor, leída de la
  compañía del documento.
- La base sigue siendo editable y se aceptan los dos criterios.

## Efecto en datos existentes
- Las compañías que ya tienen la opción activa pasan a recibir el subtotal del
  servicio también en clientes.
- Sin migración: las retenciones ya emitidas no se recalculan. Si se modifica
  una factura de cliente cuya retención se emitió con la base completa, se
  marcará como pendiente de resincronizar.

## También corrige
- Cancelar el asistente de confirmación de un documento de cliente ya no deja
  retenciones creadas con la factura en borrador (ISLR e IVA).
- El botón de retención ISLR de la factura abre la retención con sus líneas:
  solo se limpian las de facturas de otro contacto.

## Fuera de alcance
- Los campos `foreign_*` de las retenciones no se usan: se ignoran.
