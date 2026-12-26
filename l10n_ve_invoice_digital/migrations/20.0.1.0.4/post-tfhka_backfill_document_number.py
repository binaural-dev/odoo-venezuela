def migrate(cr, version):
    """Guarda en ``tfhka_document_number`` el número de los documentos que ya
    estaban digitalizados cuando se creó el campo (tarea 90428).

    El número enviado fue el reservado, si lo había, o el del diario. Sin
    este dato, uno enviado con un número reservado en modo con pago (no se
    renombra) caería en ``sequence_number``, que no es el que conoce The
    Factory, para el PDF y la factura afectada de sus NC.
    """
    if not version:
        return

    cr.execute("""
        UPDATE account_move
        SET tfhka_document_number = COALESCE(
            NULLIF(tfhka_batch_document_number, 0), NULLIF(sequence_number, 0)
        )::varchar
        WHERE is_digitalized = true
          AND tfhka_document_number IS NULL
    """)
