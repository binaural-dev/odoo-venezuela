"""Mark the documents whose last TFHKA submission got no answer, and use the TFHKA number in mail.

What: fills ``tfhka_sent_number`` on the invoices and retentions whose last
``/Emision`` call in ``tfhka.api.log`` has no definitive answer, and makes the
existing notification template show ``tfhka_document_number`` first.

Why: the field is new, so a document left in error before this version carries no
trace of the number it sent, and retrying it could issue it twice. The template is
``noupdate``, so updating the module does not change it on existing databases.

If it does not run: those documents are retried without asking TFHKA first, and the
mail keeps showing the Odoo name even when TFHKA issued another number.

How to revert: empty ``tfhka_sent_number`` on the documents, and remove
``object.tfhka_document_number or`` from the template's subject and body.
"""

from odoo import SUPERUSER_ID, api


def _use_tfhka_number_in_mail(env):
    """Replace only the original expression, to keep whatever the customer personalized."""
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
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["account.move"]._tfhka_backfill_sent_number()
    env["account.retention"]._tfhka_backfill_sent_number()
    _use_tfhka_number_in_mail(env)
