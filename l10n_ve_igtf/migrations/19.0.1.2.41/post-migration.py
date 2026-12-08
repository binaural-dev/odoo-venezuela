"""Ticket 88205: «Revalorizar moneda alterna» (Activo / Desactivado / Mixto) reemplaza al check por defecto.

What: copia el check anterior (res_company.revalorize_payments_vef) a la lista nueva
    (res_company.revalorize_alter_mode) y calcula res_payment.revalorize_alter_vef como el inverso de
    keep_alter_value_vef:

    1. Check anterior marcado (los pagos nacían conservando el monto alterno)  -> Inactive (Desactivado).
    2. Check anterior desmarcado (los pagos nacían revalorizados)               -> Active (Activo).
    3. Cada pago: revalorize_alter_vef = NOT keep_alter_value_vef.

Why: el check se llamaba «Activar revalorización» pero marcarlo CONSERVABA el monto alterno histórico
    (keep_alter_value_vef = True usa la tasa de la fecha del pago); la lista nueva usa el sentido del nombre
    (Activo = revalorizado). Con esta correspondencia nada cambia para lo ya registrado ni para el
    comportamiento por defecto de cada compañía.

If it does not run: todas las compañías quedan en Activo y todos los pagos revalorizados, y los anticipos que
    conservaban su monto alterno pasan a revalorizarse.

How to revert: revalorize_alter_mode = 'inactive' donde revalorize_payments_vef sea true; y
    keep_alter_value_vef no se toca (el campo conserva su valor).
"""


def migrate(cr, version):
    cr.execute(
        """
        UPDATE res_company
           SET revalorize_alter_mode = CASE WHEN COALESCE(revalorize_payments_vef, false)
                                            THEN 'inactive' ELSE 'active' END
        """
    )
    cr.execute(
        """
        UPDATE account_payment
           SET revalorize_alter_vef = NOT COALESCE(keep_alter_value_vef, false)
        """
    )
