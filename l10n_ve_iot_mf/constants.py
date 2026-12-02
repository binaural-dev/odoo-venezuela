# Códigos de forma de pago de la máquina fiscal con los que el driver emite el
# IGTF (`E|U`). Se declara como conjunto explícito (y no con `isdecimal()` +
# rango) para no aceptar dígitos Unicode no ASCII, como "٢٠".
IGTF_FISCAL_CODES = frozenset({"20", "21", "22", "23", "24"})
