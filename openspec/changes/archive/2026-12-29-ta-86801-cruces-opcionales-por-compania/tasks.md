## 1. l10n_ve_pos

- [x] 1.1 `res.company.pos_use_cross_moves` y Ajustes; "Publicar los cruces" depende de ella
- [x] 1.2 `_is_cross_move_eligible` la respeta
- [x] 1.3 Validaciones del método de pago condicionadas; formulario con los diarios obligatorios solo con la opción
- [x] 1.4 Al marcarla se revisan los métodos activos de la compañía
- [x] 1.5 Traducciones
- [x] 1.6 Ajustes en dos bloques: toda la compañía y la caja seleccionada (también l10n_ve_pos_mf y binaural_pos_website)
- [x] 1.7 Crear productos, Cantidad en 0, kits de otro almacén y código de barras estricto pasan de la caja a la compañía, con migración
- [x] 1.8 `access_button_mf` fuera de Ajustes: siempre activo en la caja (migración) y editable solo en el kiosco

## 2. Tests

- [x] 2.1 Ventas en banco, combinadas y en efectivo sin cruce; con la opción, los tres cruzan
- [x] 2.2 Decide la compañía de la sesión, no la activa
- [x] 2.3 La apertura no exige cuentas; un borrador anterior se publica con su línea
- [x] 2.4 Validaciones del método con y sin la opción, y al marcarla
- [x] 2.5 Cada bloque de Ajustes solo tiene campos de su dueño
- [x] 2.6 Hoot de «Cantidad en 0»: aviso, pago detenido, apagado y sin conexión
