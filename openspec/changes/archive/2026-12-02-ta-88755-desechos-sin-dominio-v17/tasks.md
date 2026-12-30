## 1. l10n_ve_donation — migración de la acción de Desechos

- [x] 1.1 `migrations/19.0.3.0.5/post-migration.py`: vacía el dominio de `stock.action_stock_scrap` solo si es el de la versión 17 (tuplas o listas)
- [x] 1.2 `tests/test_migration_scrap_action.py`: dominio viejo vaciado, variante con listas, otro dominio intacto, dominio ilegible intacto, acción inexistente, instalación nueva sin dominio
- [x] 1.3 Versión del manifest a `19.0.3.0.5`
- [x] 1.4 REQ-DON-036 en la copia de la spec del módulo (`l10n_ve_donation/openspec/specs/`)

## 2. Verificación

- [x] 2.1 `/l10n_ve_donation` completo en base nueva: 229 pruebas, 0 fallos
- [x] 2.2 Migración ejecutada sobre una base migrada desde 17 con el dominio viejo: la acción queda sin dominio y la lista de desechos abre
