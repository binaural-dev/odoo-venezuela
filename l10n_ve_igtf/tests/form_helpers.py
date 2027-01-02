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


def assert_surplus_reconciled(test, payment, surplus):
    """The entry that moves the surplus to the advance account closes it on the receivable/payable
    of the payment: nothing stays open there."""
    lines = (payment.move_id | surplus).line_ids.filtered(
        lambda line: line.account_id == payment.destination_account_id)
    test.assertEqual(len(lines), 2, "Payment and surplus entry, one line each")
    test.assertEqual(lines.mapped("reconciled"), [True, True], "The surplus is left unreconciled")
    test.assertEqual(lines.mapped("amount_residual"), [0.0, 0.0])
    test.assertAlmostEqual(sum(surplus.line_ids.mapped("foreign_debit")),
                           sum(surplus.line_ids.mapped("foreign_credit")), 2, "Unbalanced alternate currency")
    test.assertTrue(all(line.foreign_debit or line.foreign_credit for line in surplus.line_ids),
                    "Surplus entry without alternate amounts")


def assert_not_offered_as_payment(test, invoice, payment):
    """The surplus is offered only as an advance, not as an outstanding payment too."""
    content = (invoice.invoice_outstanding_credits_debits_widget or {}).get("content", [])
    test.assertNotIn(payment.move_id.id, [item.get("move_id") for item in content])


def assert_surplus_applied(test, payment, surplus, left):
    """After applying the advance nothing is left loose: the advance keeps exactly `left` (in its
    currency) and what was used is reconciled against the invoice."""
    advance = surplus.line_ids.filtered(lambda line: line.account_id.is_advance_account)
    test.assertAlmostEqual(abs(advance.amount_residual_currency), left, 2)
    if not left:
        test.assertTrue(advance.reconciled, "The used advance is left open")
        test.assertAlmostEqual(advance.amount_residual, 0.0, 2)
    crosses = payment.advanced_move_ids - surplus
    partner = crosses.line_ids.filtered(lambda line: line.account_id == payment.destination_account_id)
    test.assertTrue(partner, "The advance was not applied")
    test.assertEqual(set(partner.mapped("reconciled")), {True}, "The cross entry is left unreconciled")
