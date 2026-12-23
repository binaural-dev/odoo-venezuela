## Why

Tarea 90435, a partir de la validación V20 (HT-01, HT-06, HT-08 y HT-09): varios errores de facturación digital vienen de una configuración incompleta que Odoo acepta sin decir nada. Se descubren después, en la imprenta o en el libro de ventas, y el mensaje no dice qué configurar.

- **HT-09:** sin la alícuota general, reducida o extendida en la compañía, el libro de ventas deja fuera esos montos sin avisar.
- **HT-08:** un diario sin secuencia propia de notas de crédito, o con el mismo prefijo que la de facturas, puede dar el mismo nombre a una nota y a una factura.
- **HT-06:** un pago cuyo método no tiene cuenta no genera asiento y no llega a la imprenta.
- **HT-01:** con la URL del portal en vez de la de la API, generar el token de The Factory mostraba un error técnico de Python.

## What Changes

- `l10n_ve_invoice`: aviso en el formulario del diario (`digital_invoice_warning`, calculado y sin guardar) con lo que falta. Es solo un aviso: no impide guardar ni confirmar. Cada imprenta dice cuáles diarios son suyos (`_is_digital_invoice_journal`) y de cuáles informa los cobros (`_reports_payments_to_printer`).
- `l10n_ve_invoice_digital`: declara sus diarios para el aviso; la respuesta del token que no es JSON pide revisar la URL, queda en el registro de llamadas y conserva el token anterior.

## Impact

- **Módulos:** `l10n_ve_invoice` (20.0.1.0.3), `l10n_ve_invoice_digital` (20.0.1.0.6). En `integra-addons`, `binaural_unidigital` amplía el mismo aviso y requiere esta versión de `l10n_ve_invoice`.
- **Datos:** ninguno. El campo no se guarda y no hay migración.
- **Usuarios:** quien abra un diario digital mal configurado ve un recuadro amarillo. El de una sucursal del mismo RIF mira las alícuotas de su matriz, que son las del libro consolidado.
