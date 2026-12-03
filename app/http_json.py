import json
import logging
import signal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import perf_counter
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from opentelemetry import propagate, trace

from app.telemetria import Telemetria


class EntradaInvalida(ValueError):
    pass


def leer_json(peticion):
    try:
        longitud = int(peticion.headers.get("Content-Length", "0"))
        if not 0 < longitud <= 16384:
            raise ValueError()
        datos = json.loads(peticion.rfile.read(longitud))
        if not isinstance(datos, dict):
            raise ValueError()
        return datos
    except (ValueError, UnicodeError) as error:
        raise EntradaInvalida("Se requiere un objeto JSON de hasta 16 KiB") from error


def obtener_request_id(cabeceras):
    try:
        return UUID(cabeceras.get("X-Request-ID", "")).hex
    except ValueError:
        return uuid4().hex


def servir(nombre, puerto, metodo, ruta, operacion):
    tel = Telemetria(nombre)

    class Handler(BaseHTTPRequestHandler):
        timeout = 8

        def log_message(self, *_):
            pass

        def responder(self, estado, datos):
            cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
            self.send_response(estado)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_GET(self):
            if self.path == "/salud":
                self.responder(200, {"estado": "ok", "servicio": nombre})
                return
            self.atender()

        def do_POST(self):
            self.atender()

        def atender(self):
            destino = urlsplit(self.path)
            if destino.path != ruta or self.command != metodo:
                self.responder(404, {"error": "Ruta no encontrada"})
                return

            request_id = obtener_request_id(self.headers)
            contexto = propagate.extract({k.lower(): v for k, v in self.headers.items()})
            inicio = perf_counter()
            with tel.tracer.start_as_current_span(
                f"{metodo} {ruta}", context=contexto, kind=trace.SpanKind.SERVER,
                attributes={"http.request.method": metodo, "http.route": ruta, "request_id": request_id},
            ) as span:
                try:
                    estado, datos = operacion(self, destino, request_id, tel, span)
                except EntradaInvalida as error:
                    tel.evento(logging.WARNING, "entrada_invalida", request_id=request_id, detalle=str(error))
                    estado, datos = 400, {"error": str(error)}
                except Exception as error:
                    span.record_exception(error)
                    tel.evento(logging.ERROR, "excepcion_interna", excepcion=True, request_id=request_id)
                    estado, datos = 500, {"error": "El servicio no pudo completar la operación"}

                duracion = (perf_counter() - inicio) * 1000
                span.set_attribute("http.response.status_code", estado)
                if estado >= 500:
                    span.set_status(trace.StatusCode.ERROR)
                tel.medir(ruta, estado, duracion)
                nivel = logging.ERROR if estado >= 500 else logging.WARNING if estado >= 400 else logging.INFO
                tel.evento(nivel, "solicitud_finalizada", request_id=request_id, ruta=ruta,
                           estado_http=estado, duracion_ms=round(duracion, 1))
                datos["request_id"] = request_id
                datos["trace_id"] = f"{span.get_span_context().trace_id:032x}"
                self.responder(estado, datos)

    def detener(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, detener)
    with ThreadingHTTPServer(("0.0.0.0", puerto), Handler) as servidor:
        servidor.serve_forever()
