# Facturas de prueba para la máquina fiscal (MF) física

Scripts de `odoo shell` (no son tests: no hay `__init__.py` y no se importan).

- `crear_facturas.py`: busca o crea lo necesario (cliente «TEST MF» con RIF,
  impuestos de venta 16/8/31/0 con `fiscal_code` 1/2/3/0 en el modo elegido,
  productos «Producto 16 (G)», «Producto 8 (R)», «Producto 31 (A)»,
  «Producto exento (E)» y «Descuento (DISC)», diarios por `payment_method` y
  moneda, plazo de 30 días) y crea las facturas de hoy. Si falta algo
  imprescindible (tasa USD de hoy o de ayer, impuesto, diario) lo dice y se
  detiene; no inventa cuentas.
- `verificar_facturas.py`: simula la MF sobre el payload de
  `check_print_out_invoice` y compara con el asiento. Una fila por factura,
  OK o FALLA con el motivo.

## Uso

Edita `MODO` al inicio de `crear_facturas.py`: `"incluido"` o `"excluido"`.
Decide qué impuestos llevan TODAS las facturas y debe coincidir con el modo de
la MF (ver más abajo).

```
docker exec -i <contenedor> odoo shell -c /home/odoo/.config/odoo.conf -d <base> --no-http < crear_facturas.py
docker exec -i <contenedor> odoo shell -c /home/odoo/.config/odoo.conf -d <base> --no-http < verificar_facturas.py
```

Los ids se guardan en `MF_IDS` (variable de entorno) o, por omisión, en
`mf_ids.json` junto al script; con `shell` por stdin no hay `__file__`, así que
usa un directorio montado en `MF_IDS` y `MF_PAYLOADS` (payloads, por omisión
`mf_payloads.json`). Pásalas con `docker exec -e MF_IDS=/ruta -i ...`.

### Solo algunos escenarios

`MF_SOLO` con las claves separadas por coma crea solo esos escenarios (por ejemplo,
las facturas en Bs: `-e MF_SOLO=MF-11,MF-12,MF-17`). `verificar_facturas.py` revisa
las que estén en el JSON de ids.

### Ensayo sin dejar datos

`MF_DRY_RUN=1` crea y verifica en la misma transacción y hace rollback al
final; no hace commit ni escribe JSON. Corre los dos como uno:

```
cat crear_facturas.py verificar_facturas.py | docker exec -e MF_DRY_RUN=1 -i <contenedor> odoo shell -c /home/odoo/.config/odoo.conf -d <base> --no-http
```

## Escenarios

Montos y pagos: ver listas `S01`–`S06` y `S15` en `crear_facturas.py`.

| MF | Escenario |
|----|-----------|
| 01, 07 | USD, impuestos mixtos (S01), contado sin pago |
| 02, 08 | USD, impuestos mezclados (S02), pagada en USD (IGTF no aplica: diario «03») |
| 03, 09 | USD, descuentos por línea (S03), pagada en Bs «01» |
| 04, 10 | USD, descuento global (S04), pago mixto USD 30 + Bs |
| 05 | USD, precios chicos (S05), pago parcial USD 5 |
| 06 | USD, montos grandes (S06), pagada en Bs con fecha de ayer |
| 11 | Bs ×100, descuentos por línea (S03), pagada en Bs «02» |
| 12 | Bs ×100, impuestos mezclados (S02), sin pago |
| 14 | USD, impuestos mezclados (S02), a crédito 30 días |
| 15 | USD, lista propia (S15), pagada en USD |
| 16 | USD, S15, pago USD 10 y resto en Bs |
| 17 | Bs ×100, S15, pagada en USD |
| 18 | USD, S15, pago parcial USD 5 |
| 19 | USD, S15, pago parcial Bs 1000 |

(No existe MF-13.)

Lo que se imprimió en la MF física, con sus tickets y lo que se aprendió, está en
`RESULTADOS.md`.

## Qué se espera

OK en todas las facturas, salvo MF-04 y MF-10. La simulación usa: ítem =
unitario de 2 decimales × cantidad sin redondear; suma exacta por alícuota; en
excluido se redondea el IVA, en incluido la base de cada unidad va a 4
decimales (lección 5 de `RESULTADOS.md`); el total es la suma exacta redondeada una vez; se saltan los ítems con precio ≤ 0, como el driver.

## Fuera de alcance

- MF-04 y MF-10 llevan descuento global (líneas negativas que el driver no
  manda): no se imprimen y la verificación sale FALLA a propósito.

## Modo de la MF

En el comando `PT` el tipo 1 es excluida y el 2 incluida; en el estado S3 es al
revés (1 = incluido, 2 = excluido, manual TFHKA §19.3). Confirmar con S3 e
imprimir MF-01: en incluido, total 62.807,05 a tasa 919,8227; en excluido,
71.058,60.
