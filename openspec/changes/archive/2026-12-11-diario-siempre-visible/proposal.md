## Why

Odoo (`odoo/odoo` 6dca29109, 24-10-2026, «compare journal origins in show_journal») corrigió `_compute_show_journal`: antes comparaba ids nuevos (`NewId`) y en una factura nueva el diario siempre se mostraba; ahora compara los registros originales y, si la compañía tiene un solo diario adecuado, lo oculta.

En la localización el diario define la serie, el libro fiscal y la numeración de la factura, y los usuarios siempre lo han visto. Además, los formularios de prueba (`Form`) no pueden escribir un campo invisible: el CI del PR #1733 reportó 36 pruebas rotas en `l10n_ve_accountant` (20) y `l10n_ve_igtf` (16) con «can't write on invisible field 'journal_id'».

## What Changes

- `_compute_show_journal` de `account.move` (`l10n_ve_accountant`): `show_journal` es siempre verdadero. Con eso la vista toma la misma rama que con varios diarios (diario y moneda juntos).
- Pruebas en `tests/test_show_journal_always.py` sobre una compañía propia (`TransactionCase`), con un solo diario del tipo.
- Versión de `l10n_ve_accountant`: 19.0.1.0.61. Sin textos nuevos ni migración.

## Impact

- **Specs afectadas**: `l10n_ve_accountant` (visibilidad del diario en la factura).
- **Código**: `l10n_ve_accountant/models/account_move.py`. Lo heredan todos los módulos que dependen de `l10n_ve_accountant`.
- **Qué ve el usuario**: el campo Diario aparece en la factura aunque la compañía tenga un solo diario de ese tipo, como antes del cambio del core.
- **Lo que no cambia**: con varios diarios la vista es la misma de siempre.

## References

- Commit del core: odoo/odoo 6dca29109
- PR: https://github.com/binaural-dev/odoo-venezuela/pull/1749
