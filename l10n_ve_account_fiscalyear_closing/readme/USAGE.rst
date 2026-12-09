Para realizar el cierre de un año fiscal en Venezuela:

1. Dirígete a *Contabilidad > Asesor > Cierres de año fiscal*.
2. Crea un nuevo registro e indica el año a cerrar (o selecciona una
   plantilla de cierre previamente configurada).
3. En cada configuración de asiento, activa "Cargar Cuentas" si deseas que
   el sistema complete automáticamente los mapeos de las cuentas de ingreso
   y gasto hacia la cuenta de resultados acumulados.
4. Presiona "Calcular". El sistema genera un asiento de cierre por cada
   cuenta con saldo, reflejando tanto el monto en Bolívares como en la
   moneda alterna configurada.
5. Revisa los asientos generados desde "Mostrar asientos" o "Mostrar líneas
   de asiento".
6. Si todo está correcto, presiona "Confirmar y contabilizar asientos" para
   publicar el cierre.
7. Para volver un cierre a borrador se usa siempre "Restablecer a
   borrador" (el botón "Cancelar" ya no se muestra, y pasar un cierre
   cancelado a borrador también exige el permiso).
   Si marcas "Bloquear período al publicar", al publicar el cierre la fecha
   de bloqueo para todos de la compañía pasa a ser la fecha final del cierre.
   Un cierre calculado o publicado vuelve a borrador con el botón
   "Restablecer a borrador", que ven los administradores de contabilidad y
   los usuarios del grupo "Restablecer cierres fiscales a borrador". Hay que
   indicar el motivo,
   que queda en el historial del cierre. Los asientos publicados se
   desconcilian y se cancelan (nunca se eliminan) y se recupera la fecha de
   bloqueo que tenía la compañía antes del cierre. No se puede restablecer
   si hay un cierre posterior publicado, si una fecha de bloqueo definitiva
   abarca los asientos o si alguien fijó a mano una fecha de bloqueo que
   los abarca.
8. Si la compañía tiene la fecha de cierre contable (lock date) activada
   para el período del cierre, el cálculo se detendrá con un mensaje claro
   en lugar de desplazar la fecha del asiento automáticamente.
9. No es posible crear dos cierres para la misma compañía cuyos rangos de
   fechas se solapen; sí es posible crear varios cierres no solapados
   dentro del mismo año (por ejemplo, uno por semestre).

Cierre fiscal automático
~~~~~~~~~~~~~~~~~~~~~~~~

1. En *Contabilidad > Ajustes > Períodos fiscales* indica la "Cuenta de
   resultado del cierre" por defecto.
2. Entra a *Contabilidad > Contabilidad > Cierre fiscal automático*. El
   período propuesto es el último ejercicio terminado, o empieza el día
   siguiente al último cierre. Puede durar como máximo 12 meses y puede ser
   más corto (por ejemplo, una compañía nueva).
3. La pestaña "Verificación" dice si se puede generar. No se puede si falta
   la cuenta de resultado, si otro cierre no cancelado abarca parte del
   período, si el período ya está bloqueado, si hay asientos en borrador,
   si falta la tasa de la moneda alterna del último día del período o si
   ninguna cuenta de ingreso o gasto tiene saldo.
4. La pestaña "Vista previa del asiento" muestra el saldo de cada cuenta de
   ingreso y gasto (todas, incluidas las que empiezan por 4) y el resultado
   en Bs y en moneda alterna.
5. "Generar cierre" crea el diario "Cierre Fiscal <año>" (código CF<aa>) si
   no se eligió uno, arma la configuración CF<año> con una línea por cuenta
   con saldo, calcula el cierre y lo deja Calculado. En el historial quedan
   el resultado del ejercicio y el saldo restante en las cuentas cerradas.
6. Con "Publicar al generar" el cierre se publica de una vez; con "Bloquear
   período al publicar" además la fecha de bloqueo pasa al último día del
   período.
