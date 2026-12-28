from odoo.fields import Binary

_core_convert_to_cache = Binary.convert_to_cache


def convert_to_cache(self, value, records, validate=True):
    """Treat a named file without content as an empty value.

    Odoo 20 sends binary values as ``{filename, content}``. When the file of
    an attachment is missing from the filestore, the content is empty but the
    name is kept, and the core method reads ``filename`` on ``None``. That
    makes every onchange of a form showing the field fail, Settings included.
    """
    if isinstance(value, dict) and "content" in value and not value["content"]:
        return None
    return _core_convert_to_cache(self, value, records, validate)


Binary.convert_to_cache = convert_to_cache
