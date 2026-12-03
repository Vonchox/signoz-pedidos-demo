import json
import logging
import os
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from opentelemetry import propagate, trace

from app.http_json import EntradaInvalida, leer_json, servir


INVENTARIO_URL = os.getenv("INVENTARIO_URL", "http://inventario:8000").rstrip("/")
ESCENARIOS = {"exito", "lento", "error"}


def crear_pedido(peticion, _destino, request_id, tel, span):
    datos = leer_json(peticion)
    producto = datos.get("producto")
    cantidad = datos.get("cantidad")
    escenario = datos.get("escenario", "exito")
    if not isinstance(producto, str) or not producto or len(producto) > 40:
        raise EntradaInvalida("El campo producto debe ser un código de hasta 40 caracteres")
    if type(cantidad) is not int or cantidad < 1:
        raise EntradaInvalida("La cantidad debe ser un entero positivo")
    if not isinstance(escenario, str) or escenario not in ESCENARIOS:
        raise EntradaInvalida("Los escenarios son exito, lento y error")

    campos = {"producto": producto, "cantidad": cantidad, "escenario": escenario, "request_id": request_id}
    span.set_attributes(campos)
    tel.evento(logging.INFO, "pedido_recibido", **campos)
    parametros = urlencode({"producto": producto, "escenario": escenario})
    inicio = perf_counter()
    with tel.tracer.start_as_current_span(
        "GET inventario", kind=trace.SpanKind.CLIENT,
        attributes={"http.request.method": "GET", "server.address": "inventario", **campos},
    ) as llamada:
        cabeceras = {"X-Request-ID": request_id}
        propagate.inject(cabeceras)
        peticion_inventario = Request(f"{INVENTARIO_URL}/inventario?{parametros}", headers=cabeceras)
        try:
            with urlopen(peticion_inventario, timeout=5) as respuesta:
                llamada.set_attribute("http.response.status_code", respuesta.status)
                stock = json.load(respuesta)["stock"]
        except HTTPError as error:
            llamada.set_attribute("http.response.status_code", error.code)
            llamada.set_status(trace.StatusCode.ERROR)
            error.close()
            if error.code == 404:
                return 404, {"error": "Producto no encontrado"}
            tel.evento(logging.ERROR, "pedido_fallo_inventario", estado_inventario=error.code, **campos)
            return 502, {"error": "Inventario devolvió un error"}
        except (URLError, TimeoutError) as error:
            llamada.set_status(trace.StatusCode.ERROR)
            llamada.record_exception(error)
            tel.evento(logging.ERROR, "pedido_sin_respuesta_inventario", excepcion=True, **campos)
            return 502, {"error": "Inventario no respondió"}

    duracion_ms = round((perf_counter() - inicio) * 1000, 1)
    if duracion_ms >= 700:
        tel.evento(logging.WARNING, "pedido_inventario_lento", duracion_ms=duracion_ms, **campos)
    if stock < cantidad:
        tel.evento(logging.WARNING, "pedido_sin_stock", stock=stock, **campos)
        return 409, {"error": "Stock insuficiente", "stock": stock}

    pedido_id = uuid4().hex[:12]
    span.set_attribute("pedido_id", pedido_id)
    tel.evento(logging.INFO, "pedido_confirmado", pedido_id=pedido_id, **campos)
    return 201, {"pedido_id": pedido_id, "producto": producto, "cantidad": cantidad, "escenario": escenario}


if __name__ == "__main__":
    servir("pedidos", 8000, "POST", "/pedidos", crear_pedido)
