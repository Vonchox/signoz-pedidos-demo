import json
import logging
import sys
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


class FormatoJSON(logging.Formatter):
    campos_base = set(logging.makeLogRecord({}).__dict__)

    def format(self, record):
        contexto = trace.get_current_span().get_span_context()
        datos = {
            "fecha": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "nivel": record.levelname,
            "servicio": record.name,
            "evento": record.getMessage(),
        }
        datos.update({k: v for k, v in vars(record).items() if k not in self.campos_base})
        if contexto.is_valid:
            datos["trace_id"] = f"{contexto.trace_id:032x}"
            datos["span_id"] = f"{contexto.span_id:016x}"
        if record.exc_info:
            datos["excepcion"] = self.formatException(record.exc_info)
        return json.dumps(datos, ensure_ascii=False)


class Telemetria:
    def __init__(self, servicio):
        recurso = Resource.create({
            "service.name": servicio,
            "service.namespace": "tienda-demo",
            "deployment.environment.name": "local",
        })

        trazas = TracerProvider(resource=recurso)
        trazas.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        self.tracer = trazas.get_tracer("tienda-demo")

        lector = PeriodicExportingMetricReader(OTLPMetricExporter())
        metricas = MeterProvider(resource=recurso, metric_readers=[lector])
        medidor = metricas.get_meter("tienda-demo")
        self.solicitudes = medidor.create_counter(
            "demo.solicitudes", description="Operaciones HTTP atendidas por servicio",
        )
        self.duracion = medidor.create_histogram(
            "demo.latencia", unit="ms", description="Duración de una operación HTTP",
        )

        proveedor_logs = LoggerProvider(resource=recurso)
        proveedor_logs.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
        self.logger = logging.getLogger(servicio)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False

        consola = logging.StreamHandler(sys.stdout)
        consola.setFormatter(FormatoJSON())
        self.logger.addHandler(consola)
        self.logger.addHandler(LoggingHandler(logger_provider=proveedor_logs))

    def evento(self, nivel, nombre, *, excepcion=False, **campos):
        self.logger.log(nivel, nombre, extra=campos, exc_info=excepcion)

    def medir(self, ruta, estado, duracion_ms):
        atributos = {"http.route": ruta, "http.response.status_code": estado}
        self.solicitudes.add(1, atributos)
        self.duracion.record(duracion_ms, atributos)
