## ADDED Requirements

### Requirement: REQ-DON-040 · Un asiento de valoración por cada traslado de donación
Al validar varios traslados de donación juntos (por ejemplo desde la lista de traslados), cada uno DEBE (MUST) generar su propio asiento de valoración, como si se validara solo: marcado `is_donation`, con solo los apuntes de su traslado y con el motivo del traslado como referencia (la recepción, que no tiene motivo, conserva el nombre del traslado). El core agrupa los movimientos validados juntos por compañía y contacto contable del traslado (`stock.move._create_account_move`), de modo que varios traslados con el mismo beneficiario, o todos sin beneficiario, quedaban en un solo asiento con los motivos mezclados, la sucursal de uno solo de ellos y sin poder revertir uno sin los demás. Las entregas que vienen de un pedido de donación siguen fuera de este flujo (REQ-DON-005). Los montos no cambian: el valor de cada movimiento se calcula antes de crear el asiento.

#### Scenario: Dos entregas al mismo beneficiario validadas juntas
- **Dado** dos entregas de donación para el mismo beneficiario, con motivos distintos
- **Cuando** se validan juntas desde la lista
- **Entonces** se generan dos asientos publicados y marcados `is_donation`, cada uno con los apuntes de su traslado y su motivo como referencia

#### Scenario: Dos entregas sin beneficiario
- **Dado** dos entregas de donación sin contacto, solo con motivo
- **Cuando** se validan juntas
- **Entonces** se generan dos asientos, cada uno con su motivo

#### Scenario: Una entrega y una recepción validadas juntas
- **Dado** una entrega y una recepción de donación con cuentas de recibidas
- **Cuando** se validan juntas
- **Entonces** son dos asientos: el de la recepción es una donación recibida y su referencia es el nombre del traslado

#### Scenario: Revertir uno del lote
- **Dado** dos donaciones validadas juntas y un Gestor de Donaciones
- **Cuando** revierte el asiento de una
- **Entonces** solo se crea esa reversión y el asiento de la otra queda intacto

#### Scenario: Entrega validada sola
- **Dado** una entrega de donación validada sola
- **Cuando** se revisa su asiento
- **Entonces** es uno solo, con su motivo en la referencia, igual que antes
