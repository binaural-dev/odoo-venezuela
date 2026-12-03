def set_payment_amount(form, total):
    """Escribe el monto de un pago en el `Form` del asistente de pago.

    Con IGTF el total a pagar (`amount`) está bloqueado en la vista: lo que el
    usuario edita es el Importe (`amount_without_difference`, sin IGTF). Esta
    función escribe en el campo que la vista deja editar: si `amount` está
    bloqueado, escribe el importe que da `total` al sumarle su IGTF (total entre
    1 + %); si no (pago sin IGTF, o IGTF cobrado aparte con nota de débito, donde
    el monto ya es el importe), escribe `amount` tal cual.
    """
    if form._get_modifier("amount", "readonly"):
        factor = 1.0 + (form.igtf_percentage or 0.0) / 100.0
        form.amount_without_difference = form.currency_id.round(total / factor)
        if form.currency_id.compare_amounts(form.amount, total) != 0:
            # pago de más: el importe ya cubre deuda e IGTF, el total es el importe mismo
            form.amount_without_difference = total
    else:
        form.amount = total
