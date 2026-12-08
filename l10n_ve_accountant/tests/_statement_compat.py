import inspect


def statement_field_mismatch(env):
    """True si Enterprise usa account.bank.statement.line.sanitized_account_number
    pero el community instalado no lo define (imágenes desalineadas): crear
    líneas de extracto falla en _retrieve_partner, ajeno a este módulo."""
    line = env["account.bank.statement.line"]
    if "sanitized_account_number" in line._fields:
        return False
    try:
        src = inspect.getsource(type(line)._retrieve_partner)
    except (AttributeError, OSError, TypeError):
        return False
    return "sanitized_account_number" in src


MISMATCH_MSG = (
    "Enterprise requiere account.bank.statement.line.sanitized_account_number "
    "y el community no lo define (versiones desalineadas)"
)
