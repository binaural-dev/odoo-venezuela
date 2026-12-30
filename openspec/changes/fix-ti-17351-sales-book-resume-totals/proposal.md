## Why

Ticket https://binaural.odoo.com/web#id=17351&model=helpdesk.ticket&view_type=form (referencia #17389,
punto LV-02): en el resumen del Libro de Ventas, «Total Ventas y Débitos Fiscales (Terceros)» suma desde
la primera fila del resumen. Repite las ventas propias y su total: con 1.000,00 propios y 5.410,00 de
terceros da 18.230,00.

`generate_book_resume` usaba la misma primera fila para todos los totales, y desde que
`binaural_third_party_invoice` agrega su sección el resumen tiene más de uno.

## What Changes

- Una fila del resumen puede llevar la marca `section_start`: es la cabecera de una sección con total
  propio, y el siguiente total suma desde la fila de abajo.
- Sin esa marca, un total suma desde el inicio del resumen, como antes.

## Impact

- **Módulo tocado:** `l10n_ve_invoice` (19.0.1.0.40 → 19.0.1.0.41).
- **Usuarios:** nada cambia solo con este módulo. La marca la pone `binaural_third_party_invoice`
  19.0.1.0.15, de `integra-addons` (mismo ticket). Los dos se despliegan juntos; este se fusiona primero.
- **Libro de compras y total propio de ventas:** conservan su fórmula.
- **Despliegue:** `-u l10n_ve_invoice`. Sin cambios de datos ni de vistas.
