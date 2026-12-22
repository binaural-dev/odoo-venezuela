import re
import unicodedata


def normalize_name(value):
    """Nombre comparable: sin mayúsculas, acentos, puntuación ni espacios repetidos.

    «Barquisimeto», «BARQUISIMETO» y «CARACAS.» / «Caracas» deben dar el mismo
    resultado para detectar el mismo dato escrito de distintas formas.
    """
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[\W_]+", " ", text.casefold())
    return " ".join(text.split())
