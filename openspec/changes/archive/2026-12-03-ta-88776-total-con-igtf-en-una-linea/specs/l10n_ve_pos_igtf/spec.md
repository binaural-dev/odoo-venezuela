## MODIFIED Requirements

### Requirement: Captura en divisa consciente del IGTF

`set_foreign_amount` de la línea de pago DEBE (MUST), cuando la orden está a facturar y hay contexto IGTF (método `apply_igtf` o deuda IGTF acumulada), calcular el adeudado como base de factura pendiente más deuda IGTF (excluyendo la propia línea, vía `_igtfBaseState`), y si el monto en divisa tecleado lo cubre, fijar el monto local EXACTO (`dueLocal` más el sobrepago convertido) sin ida y vuelta de conversión; en cualquier otro caso delega en el comportamiento de `l10n_ve_pos`.

Si lo tecleado es ese adeudado MÁS el IGTF que genera la propia línea (venta con método `apply_igtf` que cubre la base pendiente, el "TOTAL a Pagar con IGTF" en una sola línea), el monto local DEBE (MUST) ser la base pendiente más la deuda IGTF más el IGTF del PdV, exactos, sin convertir el IGTF tecleado. DEBE (MUST) aceptar tanto la suma de las partes ya convertidas como la conversión del total, que pueden diferir en un céntimo. El IGTF propio DEBE (MUST) salir del mismo cálculo por línea que usa `update_igtf` (`_igtfLineAmount`). En un reembolso con IGTF fijo la línea no genera IGTF propio, y un monto tecleado sin signo se toma como salida. Lo adeudado en divisa y el sobrepago DEBEN (MUST) convertirse con las conversiones de la orden de `l10n_ve_pos` (`_convertOrderAmount`, `_convertForeignOrderAmount`): en un reembolso, a la tasa de la venta original.

#### Scenario: Pagar deuda IGTF en divisa

- **WHEN** el cajero teclea en divisa el monto que cubre la base pendiente más la deuda IGTF
- **THEN** el monto local de la línea queda exactamente en el restante local sin ruido de redondeo cambiario

#### Scenario: Total con IGTF tecleado en una sola línea (tarea 88776)

- **GIVEN** una venta de 9.983,01 Bs. a 924,3534 Bs./$ con IGTF 299,49 Bs. ($ 0,32) y "TOTAL a Pagar con IGTF" $ 11,12
- **WHEN** el cajero teclea $ 11,12 en Efectivo $
- **THEN** la línea vale 10.282,50 Bs., no queda restante y "Validar" se habilita

#### Scenario: Reembolso tecleado otro día

- **GIVEN** un reembolso cuya venta original se cobró a 36,5 Bs./$ y hoy la tasa es 40 Bs./$
- **WHEN** el cajero teclea en divisa lo adeudado que muestra la pantalla (a la tasa de la venta)
- **THEN** la línea vale exactamente lo adeudado en Bs., sin devolver de más

### Requirement: Captura en una moneda de cobro consciente del IGTF

Al teclear un pago en una tercera moneda de cobro (`setTenderAmount` de `l10n_ve_pos`) con la orden a facturar y contexto IGTF (método con `apply_igtf` o deuda IGTF acumulada), lo adeudado DEBE (MUST) ser el mismo restante que usa la captura en divisa: la base de factura pendiente más la deuda IGTF, sin el IGTF que generará la línea. Si lo tecleado es ese restante MÁS el IGTF que genera la propia línea, la línea DEBE (MUST) valer en la caja la base pendiente más el IGTF del PdV, exactos (por partes o por la conversión del total); si es más, lo tecleado convertido.

#### Scenario: Pago en euros que cubre la base pendiente y la deuda IGTF

- **WHEN** la orden tiene deuda IGTF de un pago anterior y el cajero cobra en euros lo que se propone
- **THEN** la línea vale exactamente la base pendiente más la deuda IGTF, sin ruido de conversión

#### Scenario: Total con IGTF tecleado en euros

- **GIVEN** una venta de 9.983,01 Bs. a 1.011,7325 Bs./€ con IGTF 299,49 Bs.
- **WHEN** el cajero teclea € 10,16 o € 10,17 en Efectivo EUR
- **THEN** la línea vale 10.282,50 Bs. y no queda restante

### Requirement: Panel de estado de pago con desglose IGTF

Cuando alguna línea de pago usa un método `apply_igtf`, o cuando la orden es un reembolso con IGTF fijo distinto de cero, el panel de estado de la pantalla de pago DEBE (MUST) mostrar la base imponible (`bi_igtf`), el IGTF generado, su equivalente foráneo y el renglón fijo "TOTAL a Pagar con IGTF" calculado como total de factura más el porcentaje sobre la factura COMPLETA (`get_total_with_igtf`, valor de referencia que no varía con lo pagado). En un reembolso con IGTF fijo, el total de referencia es el total más el IGTF fijo (con su alterno), no el porcentaje sobre el total; su alterno usa el IGTF convertido a la tasa de la venta original, la misma de los pagos del reembolso. Además, cada línea de pago con `include_igtf` muestra su recargo en formato "local / foráneo".

#### Scenario: Método IGTF seleccionado

- **WHEN** el cajero agrega una línea con un método `apply_igtf`
- **THEN** aparece el bloque con BI IGTF, IGTF, Foreign IGTF y el total de referencia con IGTF

#### Scenario: Reembolso con IGTF fijo y método sin IGTF

- **WHEN** el cajero reembolsa con Efectivo Bs. una orden que cobró IGTF
- **THEN** aparece el bloque de desglose con el IGTF a devolver
