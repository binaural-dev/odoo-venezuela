from odoo import SUPERUSER_ID, api


def _use_tfhka_number_in_mail(env):
    """La plantilla es noupdate: en bases existentes se cambia aquí, y solo la
    expresión original, para conservar lo que el cliente haya personalizado."""
    template = env.ref(
        "l10n_ve_invoice_digital.mail_template_tfhka_digitalization_notification",
        raise_if_not_found=False,
    )
    if not template:
        return
    old = "object.sequence_number or object.name"
    env.cr.execute(
        """
        UPDATE mail_template
           SET subject = replace(subject::text, %(old)s, %(new)s)::jsonb,
               body_html = replace(body_html::text, %(old)s, %(new)s)::jsonb
         WHERE id = %(id)s
           AND concat(subject, body_html) NOT LIKE '%%tfhka_document_number%%'
        """,
        {"old": old, "new": "object.tfhka_document_number or " + old, "id": template.id},
    )


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["account.move"]._tfhka_backfill_sent_number()
    env["account.retention"]._tfhka_backfill_sent_number()
    _use_tfhka_number_in_mail(env)
