
import json
import logging
import os
import time

from datetime import datetime, timezone
from uuid import uuid4

from prometheus_fastapi_instrumentator import Instrumentator

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
    OTLPSpanExporter,
)

from opentelemetry.instrumentation.fastapi import (
    FastAPIInstrumentor,
)

from opentelemetry.instrumentation.httpx import (
    HTTPXClientInstrumentor,
)


def configure_telemetry(app, service_name):

    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
    )

    logger = logging.getLogger(service_name)

    resource = Resource.create({
        "service.name": service_name,
        "service.namespace": "verimlops-research",
    })

    provider = TracerProvider(resource=resource)

    exporter = OTLPSpanExporter(
        endpoint=os.getenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "http://otel-collector:4317",
        ),
        insecure=True,
    )

    provider.add_span_processor(
        BatchSpanProcessor(exporter)
    )

    trace.set_tracer_provider(provider)

    @app.middleware("http")
    async def request_logging(request, call_next):

        started = time.perf_counter()

        request_id = request.headers.get(
            "X-Request-ID"
        ) or str(uuid4())

        span_context = (
            trace.get_current_span().get_span_context()
        )

        trace_id = (
            format(span_context.trace_id, "032x")
            if span_context.is_valid
            else None
        )

        status_code = 500

        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response

        finally:
            if request.url.path not in {
                "/health/live",
                "/health/ready",
                "/metrics",
            }:
                logger.info(json.dumps({
                    "timestamp": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "service": service_name,
                    "request_id": request_id,
                    "trace_id": trace_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "latency_ms": round(
                        (time.perf_counter() - started)
                        * 1000,
                        3,
                    ),
                }))

    Instrumentator(
        excluded_handlers=[
            "/health/live",
            "/health/ready",
            "/metrics",
        ]
    ).instrument(app).expose(
        app,
        endpoint="/metrics",
        include_in_schema=False,
    )

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="health/live,health/ready,metrics",
    )

    HTTPXClientInstrumentor().instrument(
        tracer_provider=provider
    )
