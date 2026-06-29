"""Toy FastAPI service for the Module 11 Core Skills Drill.

Two endpoints (POST /echo, GET /sum) on an in-memory app. Your job:

  1. Declare three Prometheus metrics at module scope (requests_total,
     request_latency_seconds, inflight_requests).
  2. Implement three ASGI middlewares (RequestId, StructuredLogging, Metrics)
     and add them to the app in the correct order.
  3. Mount /metrics via prometheus_client.make_asgi_app().

The published Drill page is the canonical task list. The autograder verifies
the metrics surface, header behavior, and a JSON log line is emitted.
"""

from fastapi import FastAPI
from pydantic import BaseModel
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app
import uuid
import json
import logging
import time
import contextvars


requests_total = Counter(
    "requests_total",
    "Total HTTP requests",
    ["path", "status"]
)
request_latency_seconds = Histogram(
    "request_latency_seconds",
    "Request latency in seconds",
    ["path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10]
)
inflight_requests = Gauge(
    "inflight_requests",
    "In-flight requests"
)


request_id_var = contextvars.ContextVar("request_id_var", default="")


class RequestIdMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        request_id = uuid.uuid4().hex
        request_id_var.set(request_id)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                message["headers"].append((b"x-request-id", request_id.encode("latin-1")))
            await send(message)

        await self.app(scope, receive, send_wrapper)


class StructuredLoggingMiddleware:
    def __init__(self, app):
        self.app = app
        self.logger = logging.getLogger("app")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        if path in ("/metrics", "/metrics/"):
            await self.app(scope, receive, send)
            return

        start_time = time.time()
        response_status = None

        async def send_wrapper(message):
            nonlocal response_status
            if message["type"] == "http.response.start":
                response_status = str(message["status"])
            await send(message)

        await self.app(scope, receive, send_wrapper)

        elapsed = time.time() - start_time
        latency_ms = int(elapsed * 1000)
        self.logger.info(json.dumps({
            "ts": time.time(),
            "level": "INFO",
            "request_id": request_id_var.get(),
            "path": path,
            "status": response_status,
            "latency_ms": latency_ms
        }))


class MetricsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        # Skip /metrics requests entirely
        if path in ("/metrics", "/metrics/"):
            await self.app(scope, receive, send)
            return

        inflight_requests.inc()
        start_time = time.time()
        response_status = None

        try:
            async def send_wrapper(message):
                nonlocal response_status
                if message["type"] == "http.response.start":
                    response_status = str(message["status"])
                await send(message)

            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed = time.time() - start_time
            if response_status:
                requests_total.labels(path=path, status=response_status).inc()
                request_latency_seconds.labels(path=path).observe(elapsed)
            inflight_requests.dec()


class EchoRequest(BaseModel):
    message: str


app = FastAPI(title="M11 Drill — Toy FastAPI Service")


app.add_middleware(MetricsMiddleware)
app.add_middleware(StructuredLoggingMiddleware)
app.add_middleware(RequestIdMiddleware)


app.mount("/metrics", make_asgi_app())


# ---------------------------------------------------------------------------
# Endpoints (do not modify — these are what the autograder hits with traffic).
# ---------------------------------------------------------------------------


@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.message}


@app.get("/sum")
def sum_endpoint(a: int = 0, b: int = 0):
    return {"sum": a + b}
