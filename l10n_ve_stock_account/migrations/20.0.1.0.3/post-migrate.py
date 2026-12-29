def migrate(cr, version):
    """The dispatch guides are numbered as GUIA. The counter and the issued numbers do not change."""
    cr.execute("""
        UPDATE ir_sequence
           SET prefix = 'GUIA'
         WHERE code = 'guide.number'
           AND prefix = 'GUIDE'
    """)
