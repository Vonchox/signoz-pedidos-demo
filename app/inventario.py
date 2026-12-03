import logging
import os
from time import sleep
from urllib.parse import parse_qs

from app.http_json import EntradaInvalida, servir


CATALOGO = {"CUADERNO": 8, "LAPIZ": 24}
LATENCIA_MS = int(os.getenv("LATENCIA_SIMULADA_MS", "1200"))


def consultar(_peticion, destino, request_id, tel, span):
    parametros = parse_qs(destino.query)
    producto = parametros.get("producto", [""])[0]
    escenario = parametros.get("escenario", ["exito"])[0]
    if escenario not in {"exito", "lento", "error"}:
        raise EntradaInvalida("Escenario desconocido")

    campos = {"producto": producto, "escenario": escenario, "request_id": request_id}
    span.set_attributes(campos)
    tel.evento(logging.INFO, "inventario_consulta", **campos)
    if escenario == "lento":
        tel.evento(logging.WARNING, "inventario_latencia_simulada", espera_ms=LATENCIA_MS, **campos)
        sleep(LATENCIA_MS / 1000)
    if escenario == "error":
        aviso = RuntimeError("Fallo simulado al consultar el inventario")
        tel.evento(logging.ERROR, "inventario_fallo_simulado", detalle=str(aviso), **campos)
        raise aviso
    if producto not in CATALOGO:
        return 404, {"error": "Producto no encontrado"}

    stock = CATALOGO[producto]
    tel.evento(logging.INFO, "inventario_disponible", stock=stock, **campos)
    return 200, {"producto": producto, "stock": stock}


if __name__ == "__main__":
    servir("inventario", 8000, "GET", "/inventario", consultar)
