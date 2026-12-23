## 1. Corrección

- [x] 1.1 Formato de cantidades y montos según el idioma, y alineación a la derecha, `l10n_ve_stock/report/inventory_valuation_report.xml`.
- [x] 1.2 Quitar la celda de más de la fila de totales.
- [x] 1.3 Calcular y redondear `total_qty` en `generate_report`, `l10n_ve_stock/wizard/stock_quantity_history.py`.

## 2. Pruebas

- [x] 2.1 Formato en español y en inglés, símbolo de la moneda, alineación y fila de totales en las cuatro combinaciones de columnas opcionales, `l10n_ve_stock/tests/test_stock_quantity_history.py`.
- [x] 2.2 Cantidad total redondeada, y totales iguales con y sin «Excluir productos en 0».

## 3. Spec

- [x] 3.1 Agregar el requisito de formato del PDF a `openspec/specs/l10n_ve_stock/spec.md`.
