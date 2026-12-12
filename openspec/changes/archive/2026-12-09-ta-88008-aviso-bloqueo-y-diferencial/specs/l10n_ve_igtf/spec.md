## ADDED Requirements

### Requirement: Vista previa del diferencial en el cruce de anticipos

El wizard de cruce de anticipos en Bs (solo se abre con «Ajuste de Conversión de moneda alterna» en Mixto) DEBE (MUST) mostrar el diferencial que creará cada opción, calculado en modo de vista previa sin dejar asientos ni esperar más de 1 s por bloqueos de otros usuarios, y exigir la casilla de confirmación antes de aplicar. En Activo y Desactivado el anticipo se aplica directo desde «Agregar», que muestra la revisión del diferencial de `l10n_ve_accountant`.

#### Scenario: Mixto, anticipo en Bs aplicado a una factura en USD

- **WHEN** se elige Ajuste de Conversión o Histórico en el wizard
- **THEN** el wizard muestra el diferencial de esa opción y, al aplicar, el asiento creado es el mostrado

#### Scenario: Activo o Desactivado

- **WHEN** se pulsa «Agregar» sobre el anticipo en Bs
- **THEN** no se abre el wizard de anticipos; se muestra la revisión del diferencial y, al aplicarla, el asiento creado es el mostrado
