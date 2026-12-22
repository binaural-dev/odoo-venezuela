# ti-17095-mf-change-on-overpayment

Con vuelto en moneda nacional, el driver TFHKA manda los pagos como parciales `2XX` por lo entregado y deja que el `199` cierre: la máquina fiscal imprime el cambio. Antes cerraba con `1XX` (pago directo), que cobra el total exacto y se comía el vuelto. Ticket 17095.
