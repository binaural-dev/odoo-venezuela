## MODIFIED Requirements

### Requirement: Base imponible del IGTF en modo nota de débito

La copia de `compute_bi_igtf` de `l10n_ve_igtf_note_debit` DEBE (MUST) usar la misma compuerta que `l10n_ve_igtf` (`_igtf_base_is_computable`) y NO DEBE (MUST NOT) decidir con `payment_state`: la base y el tope se calculan con saldo abierto, o con la factura publicada, no revertida y con conciliaciones. Una factura revertida sigue con los campos en cero.

#### Scenario: Factura pagada con `payment_state` desactualizado

- **WHEN** se recalcula la base de una factura con saldo cero, publicada y conciliada, cuyo `payment_state` aún figura `not_paid`
- **THEN** `bi_igtf` y `igtf_top_aply` se calculan y no quedan en cero

#### Scenario: Factura revertida

- **WHEN** se recalcula la base de una factura con `payment_state` `reversed`
- **THEN** los campos quedan en cero

### Requirement: IGTF sobre el importe en modo nota de débito

En modo `debit_note`, la reaplicación de pagos y anticipos, el tope y la base imponible DEBEN (MUST) seguir la misma regla de `l10n_ve_igtf`: el IGTF de cada nota de débito es el porcentaje del importe aplicado; el tope descuenta las notas de débito de IGTF vigentes de la factura; con «Incluir IGTF en el pago» desmarcado el monto del asistente es el importe puro.

#### Scenario: Pago parcial con IGTF desmarcado

- **WHEN** se paga un importe de 400 con «Incluir IGTF en el pago» desmarcado
- **THEN** el pago es de 400 y la nota de débito de IGTF es de 12,00
