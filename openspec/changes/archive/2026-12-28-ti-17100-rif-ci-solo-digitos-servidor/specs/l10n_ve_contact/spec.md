## ADDED Requirements

### Requirement: Identificación de contactos no venezolanos (criterio permanente)

Si el contacto no es venezolano, su identificación (`vat`) y su formato DEBEN (MUST) ser los nativos de Odoo. Solo el dato legal venezolano (RIF, cédula, pasaporte, prefijo, retenciones) es de Binaural y SOLO aplica a contactos con `country_id` igual a Venezuela (`base.ve`). Este criterio es permanente: vale para v19 y para v20 en adelante. Un contacto sin país no se trata como venezolano.

#### Scenario: Contacto extranjero con identificador nativo

- **WHEN** se guarda un contacto con país distinto de Venezuela y un `vat` con guiones, puntos o letras (p. ej. un NIT `900.123.456-7`)
- **THEN** se guarda sin error: este módulo no valida su formato

#### Scenario: Contacto sin país

- **WHEN** se guarda un contacto sin país y un `vat` con guion
- **THEN** se guarda sin error

### Requirement: Número del RIF/cédula solo con dígitos en el servidor

Para un contacto con país Venezuela y con `prefix_vat` y `vat`, la restricción `_check_vat_format_by_prefix` (`@api.constrains` sobre `prefix_vat` y `vat`) DEBE (MUST) rechazar con `ValidationError`, también por importación o API, un `vat` que no cumpla el formato de su prefijo (ticket 17100): con `V`, `E`, `J`, `G` o `C` el número solo admite dígitos (sin letras, puntos, guiones ni espacios, porque la letra va únicamente en `prefix_vat`); con `P` admite letras y dígitos, sin separadores. Un contacto sin `vat`, sin prefijo o con país distinto de Venezuela no se valida. La restricción solo corre al escribir `prefix_vat` o `vat`: los contactos ya guardados con letras no se corrigen solos y fallan en la próxima edición de su `vat`. Esta validación en el servidor reemplaza el límite del cambio 16093, que dejaba el formato solo en el widget `l10n_ve_vat` del navegador.

#### Scenario: Empresa venezolana con letra en el número

- **WHEN** se guarda un contacto Venezuela con prefijo `J` y `vat` `J8756432112` o `8756-432112`
- **THEN** se lanza `ValidationError` con un mensaje que indica que la letra va únicamente en el prefijo

#### Scenario: Persona venezolana con puntos

- **WHEN** se guarda un contacto Venezuela con prefijo `V` y `vat` `12.345.678`
- **THEN** se lanza `ValidationError`

#### Scenario: Pasaporte

- **WHEN** se guarda un contacto Venezuela con prefijo `P` y `vat` `AB123458`
- **THEN** se guarda; con `AB-123458` se lanza `ValidationError`
