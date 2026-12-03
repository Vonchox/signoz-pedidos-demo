import argparse
import json
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def ejecutar(url, escenario, esperado):
    cuerpo = json.dumps({"producto": "CUADERNO", "cantidad": 2, "escenario": escenario}).encode()
    solicitud = Request(f"{url}/pedidos", cuerpo, {"Content-Type": "application/json"})
    inicio = perf_counter()
    try:
        respuesta = urlopen(solicitud, timeout=10)
    except HTTPError as error:
        respuesta = error
    with respuesta:
        estado = respuesta.status
        datos = json.load(respuesta)
    duracion_ms = round((perf_counter() - inicio) * 1000, 1)
    print(json.dumps({"escenario": escenario, "http": estado, "duracion_ms": duracion_ms,
                      **datos}, ensure_ascii=False))
    if estado != esperado or len(datos.get("trace_id", "")) != 32:
        raise SystemExit(f"Respuesta inesperada para {escenario}, se esperaba HTTP {esperado} y trace_id")


def main():
    parser = argparse.ArgumentParser(description="Ejecuta los tres escenarios de pedidos")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--repeticiones", type=int, default=1)
    args = parser.parse_args()
    if args.repeticiones < 1:
        parser.error("--repeticiones debe ser positivo")
    for _ in range(args.repeticiones):
        for escenario, estado in (("exito", 201), ("lento", 201), ("error", 502)):
            ejecutar(args.url.rstrip("/"), escenario, estado)


if __name__ == "__main__":
    main()
