## MODIFIED Requirements

### Requirement: Fechas de la Nota de Débito respecto a su documento origen

Una Nota de Débito es la misma transacción que su origen. Al crearla (`account.debit.note.create_debit`, `_prepare_default_values`), el sistema DEBE (MUST):

- Tomar `invoice_date` (la "Fecha de Tasa" redefinida por `l10n_ve_accountant`/`l10n_ve_invoice`) siempre del documento origen, nunca del wizard.
- Tomar `invoice_date_display` y `date` de la fecha del wizard (`date`), que por defecto es hoy (`fields.Date.context_today`) y es editable.
- Excepción en compras: si la compañía activa «En compras, la fecha de factura sigue a la fecha de tasa» (`l10n_ve_purchase_date_follows_rate`) y el origen es un documento de compra con `invoice_date` igual a `invoice_date_display`, la nota toma como `invoice_date_display` la fecha de tasa del origen (`account.move._l10n_ve_manual_note_document_date`); `date` sigue siendo la del wizard. Las notas que otros módulos crean por código con el contexto `l10n_ve_note_keeps_document_date` (IGTF) conservan la fecha del wizard.
- Validar con `account.move._l10n_ve_check_note_date` (definido en `l10n_ve_accountant`) que esa fecha no sea anterior a `invoice_date_display` del origen (con `date` como resguardo) ni posterior a hoy; de lo contrario lanza `ValidationError`.
- Emitirse contra UN solo documento: `UserError` si el wizard recibe más de uno, tanto en `default_get` como en `create_debit`.

Aplica a cualquier documento facturable (`is_invoice(include_receipts=True)`), de cliente y de proveedor. Ticket #15594.

#### Scenario: Fecha de la nota entre el origen y hoy

- **WHEN** se crea una Nota de Débito con una fecha entre la del documento origen y hoy, ambas inclusive
- **THEN** `invoice_date_display` y `date` de la nota son esa fecha e `invoice_date` es la del origen

#### Scenario: Fecha por defecto del wizard

- **WHEN** se abre el wizard de Nota de Débito
- **THEN** `date` es hoy según la zona horaria del usuario

#### Scenario: Fecha anterior al origen

- **WHEN** la fecha del wizard es anterior a la fecha del documento origen
- **THEN** `create_debit` lanza `ValidationError` y no se crea ninguna nota

#### Scenario: Fecha futura

- **WHEN** la fecha del wizard es posterior a hoy
- **THEN** `create_debit` lanza `ValidationError` y no se crea ninguna nota

#### Scenario: Wizard sobre varias facturas

- **WHEN** se abre o ejecuta el wizard de Nota de Débito con más de un documento seleccionado
- **THEN** se lanza `UserError` y no se crea ninguna nota

#### Scenario: Nota manual de compra con la fecha de factura que sigue a la tasa

- **GIVEN** la compañía con `l10n_ve_purchase_date_follows_rate` activo y una factura de proveedor con fecha de tasa y fecha de factura iguales
- **WHEN** se crea la nota desde la factura con una fecha de wizard posterior
- **THEN** la nota queda con `invoice_date` e `invoice_date_display` iguales a la fecha de tasa de la factura y `date` igual a la del wizard

#### Scenario: Nota de compra que conserva la fecha del wizard

- **WHEN** la factura de proveedor tiene la fecha de tasa distinta de la de factura, el ajuste está apagado o la nota la crea IGTF con `l10n_ve_note_keeps_document_date`
- **THEN** `invoice_date_display` de la nota es la fecha del wizard, como antes
