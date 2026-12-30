# Proposal: reporte de donaciones otorgadas y recibidas en `l10n_ve_donation`

## Metadata

| Campo | Valor |
|---|---|
| Change ID | `ta-88359-reporte-donaciones` |
| Tarea | [Tarea 88359](https://binaural.odoo.com/odoo/action-341/88359) |
| Tipo | FEAT |
| Estado | Implementado |
| Módulo destino | `l10n_ve_donation` |
| Rama base | `updt_stg_donaciones` (trae 88342); destino final `maintenance-19.0` |
| Solicita | José Gregorio Hernandez (Producto) |
| Estimación | 20 h (nota 1125791); el asistente del PDF y las reversiones pueden moverla |

## Contexto

El módulo registra cada donación y emite su Recibo o Certificado, pero no junta las
donaciones de un período. Hoy hay que cruzar a mano la lista Inventario › Traslados ›
Donaciones (solo mercancía), Asientos con el filtro «Es Donación», el Libro mayor y el
Libro de Inventario.

## Decisiones

| Tema | Decisión | Por qué |
|---|---|---|
| Enfoque | Modelo de solo lectura `_auto = False` con `_table_query` (`UNION ALL` de 4 fuentes) y vistas estándar | La lista de Donaciones es `stock.picking` y no cubre dinero, extracto ni ventas. `account_reports` no da tabla dinámica ni gráfico ni columnas de texto por producto. Precedente: `retention.line.report` (`l10n_ve_payment_extension`) |
| Dependencias | Ninguna nueva | Las 4 fuentes ya están en el árbol del módulo |
| USD | Del monto guardado en el asiento o en el movimiento; la columna Tasa es la de esa operación | José, nota 1147966 (punto 1). Cuadra con el Libro mayor y con el Recibo |
| Reversión en otro período | Fila negativa en su propia fecha; original y reversión quedan «Revertida»; «Vigentes» oculta las dos | José, punto 2. Sin «Vigentes» el reporte cuadra siempre con el Libro mayor |
| Cuadre | Por cuenta contable, sin exigir cuentas configuradas | José, punto 3 |
| Activos fijos | Fuera | José, punto 4. Hoy solo hay un mensaje en el asiento de baja |
| Acceso | Contabilidad y Gestor de Donaciones; compañía activa | José, puntos 5 y 6. Sin trabajo de sucursales |
| PDF | Asistente «desde / hasta» (mes actual por defecto) abierto desde el menú del reporte | José, punto 7 |

## Cambia respecto a la tarea

La tarea decía que la reversión «no sale como fila aparte». Por la decisión 2 sale como
fila negativa con estado «Revertida» (REQ-DON-050).

## Fuera de alcance

IVA del retiro (88341), tope de ISLR, Libro de Inventario, donación de activos fijos,
trabajo de sucursales y datos propios de cada cliente (van en su módulo).
