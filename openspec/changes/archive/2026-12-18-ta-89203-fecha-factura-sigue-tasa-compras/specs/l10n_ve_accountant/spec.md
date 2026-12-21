## MODIFIED Requirements

### Requirement: Fechas de la Nota de Crédito respecto a su documento origen

Al crear una Nota de Crédito con `account.move.reversal` (`_prepare_default_reversal`) sobre un documento facturable (`is_invoice(include_receipts=True)`), de cliente o de proveedor, el sistema DEBE (MUST):

- Tomar `invoice_date` (fecha de tasa) siempre del documento origen, nunca del wizard.
- Tomar `invoice_date_display` y `date` de la fecha del wizard, que por defecto es hoy (`fields.Date.context_today`) y es editable.
- Excepción en compras: si la compañía activa «En compras, la fecha de factura sigue a la fecha de tasa» (`l10n_ve_purchase_date_follows_rate`) y el origen es un documento de compra con `invoice_date` igual a `invoice_date_display`, la nota toma como `invoice_date_display` la fecha de tasa del origen (`account.move._l10n_ve_manual_note_document_date`); `date` sigue siendo la del wizard. Las notas que otros módulos crean por código con el contexto `l10n_ve_note_keeps_document_date` (IGTF) conservan la fecha del wizard.
- Validar con `account.move._l10n_ve_check_note_date` que esa fecha no sea anterior a `invoice_date_display` del origen (con `date` como resguardo) ni posterior a hoy; `reverse_moves` lanza `ValidationError` en caso contrario.
- Emitirse contra UNA sola factura: `default_get` y `reverse_moves` lanzan `UserError` cuando reciben más de un documento facturable.

Ticket #15594.

#### Scenario: Nota de Crédito con fecha entre el origen y hoy

- **WHEN** se revierte una factura con una fecha de wizard entre la de la factura y hoy
- **THEN** la nota queda con `invoice_date_display` y `date` iguales a esa fecha e `invoice_date` igual al de la factura

#### Scenario: Fecha por defecto del wizard

- **WHEN** se abre el wizard de reversión
- **THEN** `date` es hoy según la zona horaria del usuario

#### Scenario: Fecha anterior al origen o futura

- **WHEN** la fecha del wizard es anterior a la del origen o posterior a hoy
- **THEN** `reverse_moves` lanza `ValidationError`

#### Scenario: Wizard sobre varias facturas

- **WHEN** se abre o ejecuta el wizard de reversión con más de una factura seleccionada
- **THEN** se lanza `UserError`

#### Scenario: Nota manual de compra con la fecha de factura que sigue a la tasa

- **GIVEN** la compañía con `l10n_ve_purchase_date_follows_rate` activo y una factura de proveedor con fecha de tasa y fecha de factura iguales
- **WHEN** se crea la nota desde la factura con una fecha de wizard posterior
- **THEN** la nota queda con `invoice_date` e `invoice_date_display` iguales a la fecha de tasa de la factura y `date` igual a la del wizard

#### Scenario: Nota de compra que conserva la fecha del wizard

- **WHEN** la factura de proveedor tiene la fecha de tasa distinta de la de factura, el ajuste está apagado o la nota la crea IGTF con `l10n_ve_note_keeps_document_date`
- **THEN** `invoice_date_display` de la nota es la fecha del wizard, como antes

## ADDED Requirements

### Requirement: En compras, la fecha de factura sigue a la fecha de tasa

El ajuste de compañía «En compras, la fecha de factura sigue a la fecha de tasa» (`res.company.l10n_ve_purchase_date_follows_rate`, en Ajustes) DEBE (MUST) estar apagado por defecto. Con el ajuste activo, en documentos de compra (`is_purchase_document(include_receipts=True)`: factura, nota de crédito y recibo de proveedor):

- Al cambiar `invoice_date` (fecha de tasa) en el formulario, el onchange `_onchange_invoice_date_purchase_follows_rate` DEBE (MUST) copiarla a `invoice_date_display` (fecha de factura).
- `invoice_date_display` DEBE (MUST) quedar de solo lectura en el formulario (guardada con `force_save`), salvo para el grupo «Editar la fecha de factura y la fecha de tasa en compras» (`l10n_ve_accountant.group_edit_purchase_dates`), que puede editar las dos fechas por separado.
- La regla NO DEBE (MUST NOT) aplicarse a lo que se crea por código (otros módulos, integraciones): no hay validación al publicar ni cambios en `create`/`write`.
- Las notas creadas a mano desde una factura de compra siguen el requisito de fechas de la Nota de Crédito (y el de la Nota de Débito en `l10n_ve_invoice`).
- Ventas no cambian. Cada compañía (sucursal nativa o independiente) usa su propio ajuste.

Tarea #89203.

#### Scenario: La fecha de factura toma la fecha de tasa

- **GIVEN** el ajuste activo
- **WHEN** en una factura de proveedor se cambia la fecha de tasa
- **THEN** la fecha de factura toma la misma fecha y la tasa es la de esa fecha

#### Scenario: Usuario sin el grupo

- **WHEN** un usuario sin el grupo intenta editar la fecha de factura de una factura de proveedor en borrador
- **THEN** el campo es de solo lectura

#### Scenario: Usuario del grupo

- **WHEN** un usuario del grupo cambia la fecha de tasa y luego la fecha de factura
- **THEN** la factura guarda las dos fechas distintas

#### Scenario: Documento creado por código

- **WHEN** se crea por código una factura de proveedor con fecha de tasa y fecha de factura distintas
- **THEN** conserva las dos fechas
