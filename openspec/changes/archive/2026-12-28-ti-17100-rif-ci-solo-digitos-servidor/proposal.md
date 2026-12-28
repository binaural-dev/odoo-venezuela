## Why

Ticket https://binaural.odoo.com/odoo/helpdesk.ticket/17100: en Contactos, el campo del número de RIF/CI/PAS. guardaba letras con prefijo J (queda «J8756432109»), y también con G, C y P. Solo V y E se bloqueaban, y solo en el onchange. La limpieza a dígitos del cambio 16093 vive únicamente en el widget `l10n_ve_vat` del navegador: una importación, la API o un formulario sin el widget guardan cualquier cosa y dejan RIF mal formados («JJ…») en documentos fiscales y en el Libro de Ventas.

Criterio permanente aprobado por Saúl: si el contacto no es venezolano, su identificación y su formato son los nativos de Odoo; solo el dato legal venezolano aplica a contactos con país Venezuela.

## What Changes

- Nueva restricción `res.partner._check_vat_format_by_prefix`: para contactos con país Venezuela, el número solo admite dígitos con prefijo V, E, J, G o C, y letras y dígitos sin separadores con P. Mensajes con traducción es_VE.
- No valida a un contacto con país distinto de Venezuela ni sin país.
- Pruebas: casos del ticket, escritura sobre un contacto existente, pasaporte, extranjeros (NIT con guion, identificador con letras y espacios) y contacto sin país.
- Spec `l10n_ve_contact`: el criterio permanente y la validación en el servidor.
- Versión `l10n_ve_contact` 19.0.1.9.4. No se toca `depends`.

## Impact

- **Specs afectadas**: `l10n_ve_contact`.
- **Código**: `l10n_ve_contact/models/res_partner.py`, `tests/test_l1on_ve_contact.py`, `i18n/es_VE.po`.
- **Contradice el non-goal del 16093** («No se agrega una validación nueva en el servidor»), que queda reemplazado por este cambio.
- **Contactos ya guardados con letras**: ningún cambio los corrige solos; la restricción solo corre al escribir `vat` o `prefix_vat`. No bloquean el despliegue, pero fallarían en la próxima edición. La medición y la normalización están pendientes (ver el ticket).
- **Fuera de este cambio**: compatibilidad con `base_vat` (`_check_vat`, `_run_vat_checks`), campos fiscales solo para Venezuela y documentos legales para no venezolanos, que van en PRs aparte.
