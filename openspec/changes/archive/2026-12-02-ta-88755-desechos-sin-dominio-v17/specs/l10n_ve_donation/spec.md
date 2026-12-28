## ADDED Requirements

### Requirement: REQ-DON-036 · Acción nativa de Desechos sin el dominio de la versión 17
La versión 17 del módulo escribía el dominio `[('is_donation', '=', False)]` en la acción nativa `stock.action_stock_scrap` para separar los desechos de las donaciones por scrap. En 19 no hay donación por scrap ni campo `stock.scrap.is_donation`, y actualizar `stock` no limpia ese dominio porque su XML no lo declara. La migración `19.0.3.0.5` DEBE (MUST) vaciar el dominio de esa acción (como queda en una instalación nueva) solo si todavía es el que escribió el módulo; cualquier otro dominio NO DEBE (MUST NOT) tocarse.

#### Scenario: Base migrada desde la versión 17
- **Dado** que la acción de Desechos conserva `[('is_donation', '=', False)]` y abrir Inventario > Desechar o Fabricación > Desechar falla con `Invalid field stock.scrap.is_donation`
- **Cuando** se actualiza el módulo a `19.0.3.0.5`
- **Entonces** la acción queda sin dominio y los menús abren la lista de desechos

#### Scenario: Dominio puesto a propósito
- **Dado** que la acción de Desechos tiene otro dominio
- **Cuando** se actualiza el módulo
- **Entonces** el dominio se conserva
