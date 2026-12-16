"""Ticket 88205: «Ajuste de Conversión de moneda alterna» (Activo / Desactivado / Mixto) reemplaza al check por defecto.

What: copia el check anterior (res_company.revalorize_payments_vef) a la lista nueva
    (res_company.revalorize_alter_mode):

    1. Check marcado (los pagos nacían conservando el monto alterno histórico)  -> Active (Activo).
    2. Check desmarcado (los pagos nacían con la tasa de la fecha mayor)          -> Inactive (Desactivado).

Why: Activo y Desactivado conservan el sentido del check anterior, así que nada cambia para lo ya registrado
    ni para el comportamiento por defecto de cada compañía. El pago conserva su check (keep_alter_value_vef).

If it does not run: todas las compañías quedan en Desactivado (valor por defecto) y las que tenían el check
    marcado pasan a revalorizar en vez de conservar el histórico.

How to revert: revalorize_payments_vef = (revalorize_alter_mode = 'active').
"""


def migrate(cr, version):
    cr.execute(
        """
        UPDATE res_company
           SET revalorize_alter_mode = CASE WHEN COALESCE(revalorize_payments_vef, false)
                                            THEN 'active' ELSE 'inactive' END
        """
    )
