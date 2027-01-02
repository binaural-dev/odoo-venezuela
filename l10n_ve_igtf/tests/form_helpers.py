from itertools import count


_control_numbers = count(1)


def fill_control_number(form):
    """Vendor bills require a control number on screen, unique among the confirmed ones."""
    form.correlative = f"00-{next(_control_numbers):08d}"


def set_payment_amount(form, total):
    """Writes the amount of a payment in the payment wizard `Form`.

    With IGTF the total to pay (`amount`) is locked in the view: what the
    user edits is the Amount (`amount_without_difference`, without IGTF). This
    function writes to the field that the view leaves editable: if `amount` is
    locked, it writes the amount that gives `total` when its IGTF is added (total divided by
    1 + %); otherwise (payment without IGTF, or IGTF charged separately with a debit note, where
    the amount is already the principal), it writes `amount` as is.
    """
    if form._get_modifier("amount", "readonly"):
        factor = 1.0 + (form.igtf_percentage or 0.0) / 100.0
        form.amount_without_difference = form.currency_id.round(total / factor)
        if form.currency_id.compare_amounts(form.amount, total) != 0:
            # overpayment: the principal already covers debt and IGTF, the total is the principal itself
            form.amount_without_difference = total
    else:
        form.amount = total


def disable_inherited_tests(cls):
    """Class decorator: a test class that inherits only the fixtures of another test class
    must not run that class's tests again. Every inherited ``test_*`` method is replaced by
    ``None`` (the loader skips it); the class's own tests are left alone."""
    for name in dir(cls):
        if (name.startswith("test_") and name not in cls.__dict__
                and callable(getattr(cls, name))):
            setattr(cls, name, None)
    return cls
