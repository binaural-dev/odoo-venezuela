#!/usr/bin/env python3
"""Prueba manual de carrera: varios cajeros abren a la vez la misma caja.

Ticket: https://binaural.odoo.com/odoo/all-tickets/16394

Que prueba: N hilos, cada uno con su propia conexion XML-RPC y sincronizados con
una barrera, llaman a `pos.config.open_ui` sobre la misma caja sin sesion.
Luego se cuentan las `pos.session` de esa caja con state != 'closed' y
rescue != True.

ADVERTENCIA: usar SOLO sobre una copia desechable de la base. Entre rondas el
script CIERRA a la fuerza (escribe state='closed' por XML-RPC, sin asientos de
cierre) las sesiones abiertas de esa caja que no tienen pedidos, porque
pos.session no permite borrar por RPC.

Como comparar:
  1. Copiar la base de pruebas y levantar sobre la copia un Odoo con
     --workers=0 y l10n_ve_pos de origin/19.0 (sin el arreglo):
       odoo -d copia --db-filter='^copia$' --http-port=18998 --workers=0 \\
            --max-cron-threads=0 --addons-path=<addons con la linea base>
  2. Correr el script contra ese servidor:
       ODOO_PASSWORD=... python3 race_open_ui.py --url http://localhost:18998 \\
            --db copia --user admin --config-id 1 --rounds 10 --threads 3
  3. Detener el servidor, levantarlo igual pero con la rama del arreglo
     (actualizando antes la copia con -u l10n_ve_pos) y repetir el script.

Resultado esperado: sin el arreglo, rondas con mas de 1 sesion abierta; con el
arreglo, siempre 1. El codigo de salida es distinto de 0 si alguna ronda deja
mas de 1 sesion abierta.
"""

import argparse
import collections
import os
import sys
import threading
import xmlrpc.client


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:8069")
    parser.add_argument("--db", required=True)
    parser.add_argument("--user", default="admin")
    parser.add_argument(
        "--password",
        default=os.environ.get("ODOO_PASSWORD"),
        help="o variable de entorno ODOO_PASSWORD",
    )
    parser.add_argument("--config-id", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--threads", type=int, default=3)
    args = parser.parse_args()
    if not args.password:
        parser.error("falta --password o la variable ODOO_PASSWORD")
    return args


def main():
    args = parse_args()
    uid = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/common").authenticate(
        args.db, args.user, args.password, {}
    )
    if not uid:
        sys.exit("Autenticacion fallida")

    def call(proxy, model, method, *margs, **kwargs):
        return proxy.execute_kw(
            args.db, uid, args.password, model, method, list(margs), kwargs
        )

    admin = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/object", allow_none=True)
    rounds_with_bug = 0
    for number in range(1, args.rounds + 1):
        # Dejar la caja sin sesion: cerrar a la fuerza las abiertas sin pedidos.
        sessions = call(
            admin,
            "pos.session",
            "search",
            [("config_id", "=", args.config_id), ("state", "!=", "closed")],
        )
        used = {
            order["session_id"][0]
            for order in call(
                admin,
                "pos.order",
                "search_read",
                [("session_id", "in", sessions)],
                fields=["session_id"],
            )
        }
        empty = [sid for sid in sessions if sid not in used]
        if empty:
            call(admin, "pos.session", "write", empty, {"state": "closed"})

        barrier = threading.Barrier(args.threads)
        results = [None] * args.threads

        def worker(index):
            proxy = xmlrpc.client.ServerProxy(
                f"{args.url}/xmlrpc/2/object", allow_none=True
            )
            barrier.wait()
            try:
                call(proxy, "pos.config", "open_ui", [args.config_id])
                results[index] = "ok"
            except Exception as error:  # pylint: disable=broad-except
                lines = str(error).strip().splitlines()
                results[index] = "EXC " + (lines[-1][:150] if lines else "")

        threads = [
            threading.Thread(target=worker, args=(i,)) for i in range(args.threads)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        opened = [
            s
            for s in call(
                admin,
                "pos.session",
                "search_read",
                [("config_id", "=", args.config_id), ("state", "!=", "closed")],
                fields=["rescue"],
            )
            if not s["rescue"]
        ]
        bug = len(opened) > 1
        rounds_with_bug += bug
        sys.stdout.write(
            f"ronda {number} hilos={args.threads} abiertas={len(opened)} "
            f"{'BUG' if bug else 'ok'} resultados={dict(collections.Counter(results))}\n"
        )
    sys.stdout.write(
        f"RESUMEN: {rounds_with_bug}/{args.rounds} rondas con mas de 1 sesion abierta\n"
    )
    sys.exit(1 if rounds_with_bug else 0)


if __name__ == "__main__":
    main()
