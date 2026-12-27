def assert_debit_note_closed(test, invoice, payment, surplus=0.0, invoice_open=0.0):
    """Every receivable line of the invoice, the debit note and the payments is
    reconciled, except what the invoice still owes; the surplus is in the advance."""
    invoice.invalidate_recordset()
    notes = invoice.debit_note_ids.filtered("l10n_ve_igtf_note_debit_origin")
    test.assertEqual(notes.mapped("state"), ["posted"], "One posted debit note")
    test.assertEqual(notes.mapped("payment_state"), ["paid"], "Debit note left unpaid")
    test.assertAlmostEqual(invoice.amount_residual, invoice_open, 2)
    payments = test.env["account.payment"].search([("partner_id", "=", invoice.partner_id.id)])
    moves = invoice | notes | payments.move_id | payments.advanced_move_ids
    test.assertEqual(set(moves.mapped("state")), {"posted"}, "An entry is not posted")
    lines = moves.line_ids
    loose = lines.filtered(lambda l: l.account_id == payment.destination_account_id and not l.reconciled)
    test.assertFalse(loose - invoice.line_ids, "Loose line: %s" % (loose - invoice.line_ids).mapped("move_name"))
    advance = lines.filtered(lambda l: l.account_id.is_advance_account)
    test.assertAlmostEqual(-sum(advance.mapped("amount_residual_currency")), surplus, 2)
