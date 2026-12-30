## ADDED Requirements

### Requirement: Número de guía de la factura sin traslados sin guía
El campo `guide_number` de `account.move` (`_compute_guide_number`) DEBE (MUST) unir solo los números de guía de los traslados vinculados que tengan uno, y NO DEBE (MUST NOT) fallar cuando alguno no lo tiene (por ejemplo, el traslado de una donación, que no es guía de despacho).

#### Scenario: Traslado sin guía
- **WHEN** una factura se vincula a un traslado sin número de guía
- **THEN** `guide_number` queda vacío y no hay error

#### Scenario: Traslados con y sin guía
- **WHEN** una factura se vincula a un traslado con guía "G-1" y a otro sin guía
- **THEN** `guide_number` es "G-1"
