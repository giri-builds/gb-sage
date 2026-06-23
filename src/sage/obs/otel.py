"""OpenTelemetry initialization and span helpers.

`init()` is idempotent and is called once per CLI invocation from the Typer
callback. If the OTel collector is unreachable, exporters fail open (errors
logged at debug level) so CLI commands still run.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Iterator

from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span

from sage.config import settings

_initialized = False
_logger = logging.getLogger("sage")


def _otlp_endpoint() -> str:
    return settings.otel_exporter_otlp_endpoint


def init(disable: bool | None = None) -> None:
    """Initialize OTel SDK. Safe to call multiple times — only the first call has effect.

    Set OTEL_DISABLE=1 (or pass disable=True) to skip — useful for tests and offline use.
    """
    global _initialized
    if _initialized:
        return
    if disable is None:
        disable = os.environ.get("OTEL_DISABLE") == "1"
    if disable:
        _initialized = True
        return

    resource = Resource.create({SERVICE_NAME: settings.otel_service_name})

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=_otlp_endpoint(), insecure=True))
    )
    trace.set_tracer_provider(tracer_provider)

    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=_otlp_endpoint(), insecure=True),
        export_interval_millis=10_000,
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    metrics.set_meter_provider(meter_provider)

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=_otlp_endpoint(), insecure=True))
    )
    set_logger_provider(logger_provider)

    handler = LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
    root = logging.getLogger()
    root.addHandler(handler)
    if root.level == logging.WARNING:
        root.setLevel(logging.INFO)

    _initialized = True
    _logger.debug("OTel initialized; endpoint=%s", _otlp_endpoint())


def shutdown() -> None:
    """Flush exporters before process exit. Best-effort."""
    try:
        provider = trace.get_tracer_provider()
        if hasattr(provider, "shutdown"):
            provider.shutdown()
    except Exception:
        pass
    try:
        provider = metrics.get_meter_provider()
        if hasattr(provider, "shutdown"):
            provider.shutdown()
    except Exception:
        pass


def tracer():
    return trace.get_tracer("gb-sage")


@contextmanager
def span(name: str, **attrs) -> Iterator[Span]:
    """Start a child span. Attributes set as span attributes; exceptions recorded."""
    with tracer().start_as_current_span(name) as s:
        for k, v in attrs.items():
            if v is None:
                continue
            try:
                s.set_attribute(k, v)
            except Exception:
                s.set_attribute(k, str(v))
        try:
            yield s
        except Exception as exc:
            s.record_exception(exc)
            s.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
            raise


def log() -> logging.Logger:
    return _logger
