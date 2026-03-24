"""
Manus Clone - Main Application
AI Agentic System with full resource access
"""

import os
import sys
import asyncio
import logging
from contextlib import asynccontextmanager
try:
    from fastapi import APIRouter, Request, HTTPException, UploadFile, File, WebSocket
    from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
except ImportError:
    # Stub for testing without fastapi installed
    class _Stub:
        def __init__(self, *a, **kw): pass
        def __call__(self, *a, **kw): return self
        def get(self, *a, **kw): return lambda f: f
        def post(self, *a, **kw): return lambda f: f
        def delete(self, *a, **kw): return lambda f: f
        def websocket(self, *a, **kw): return lambda f: f
    APIRouter = _Stub
    Request = _Stub
    HTTPException = Exception
    UploadFile = _Stub
    File = _Stub
    WebSocket = _Stub
    StreamingResponse = _Stub
    JSONResponse = _Stub
    FileResponse = _Stub

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration

from app.api import (
    text_editor_routes,
    screen_routes,
    file_routes,
    terminal_routes,
    browser_routes,
    webdev_routes,
    deploy_routes,
    slide_routes,
    email_routes,
    image_routes,
    skills_routes,
    utility_routes,
    auth_routes,
    agent_routes,
)
from app.core.config import settings
from app.core.auth import RSAAuth
from app.services.terminal import TerminalManager
from app.services.browser import BrowserManager
from app.services.file import FileManager
from app.services.mcp_server import MCPServer

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

trace.set_tracer_provider(TracerProvider())
try:
    otlp_exporter = OTLPSpanExporter(endpoint=settings.otel_endpoint)
    trace.get_tracer_provider().add_span_processor(BatchSpanProcessor(otlp_exporter))
except Exception as e:
    logger.warning(f"Failed to initialize OTLP exporter: {e}")

sentry_sdk.init(
    dsn=settings.sentry_dsn, integrations=[FastApiIntegration()], traces_sample_rate=1.0
)

terminal_manager = TerminalManager()
browser_manager = BrowserManager()
file_manager = FileManager()
rsa_auth = RSAAuth()

# FIX #1: MCPServer now receives the shared managers instead of creating new ones
mcp_server = MCPServer(
    terminal_manager=terminal_manager,
    browser_manager=browser_manager,
    file_manager=file_manager,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Manus Clone Runtime...")

    await terminal_manager.initialize()
    await browser_manager.initialize()
    await mcp_server.start()

    # FIX #1: inject managers into app.state so all routes share the same instances
    app.state.terminal_manager = terminal_manager
    app.state.browser_manager = browser_manager
    app.state.file_manager = file_manager
    app.state.mcp_server = mcp_server
    app.state.rsa_auth = rsa_auth

    logger.info("Manus Clone Runtime started successfully")

    from app.services.scheduler import scheduler
    await scheduler.start()
    yield

    logger.info("Shutting down Manus Clone Runtime...")
    await browser_manager.cleanup()
    await mcp_server.stop()
    logger.info("Manus Clone Runtime stopped")


app = FastAPI(
    title="Manus Clone Runtime",
    version="2.0.28",
    description="AI Agentic System with full resource access",
    lifespan=lifespan,
)

# FIX #6: restrict CORS to known domains in production; wildcard only in dev
_allowed_origins = (
    ["*"]
    if settings.app_env != "PROD"
    else [f"https://{d}" for d in settings.app_domain.split(",")]
    if hasattr(settings, "app_domain") and settings.app_domain
    else ["*"]
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path

    if path in ["/healthz", "/version", "/has-fuse"]:
        return await call_next(request)

    if (
        path.startswith("/code-server")
        or path.startswith("/neko")
        or path.startswith("/vnc")
    ):
        return await call_next(request)

    auth_result = await rsa_auth.verify_request(request)
    if not auth_result.valid:
        return JSONResponse(
            status_code=401,
            content={"detail": "RSA unauthorized", "reason": auth_result.reason},
        )

    request.state.auth = auth_result
    request.state.sandbox_id = settings.sandbox_id
    request.state.session_id = auth_result.session_id

    return await call_next(request)


app.include_router(file_routes.router, prefix="/file", tags=["File"])
app.include_router(terminal_routes.router, prefix="/terminal", tags=["Terminal"])
app.include_router(browser_routes.router, prefix="/browser", tags=["Browser"])
app.include_router(webdev_routes.router, prefix="/webdev", tags=["WebDev"])
app.include_router(deploy_routes.router, prefix="/deploy", tags=["Deploy"])
app.include_router(slide_routes.router, prefix="/slide", tags=["Slide"])
app.include_router(email_routes.router, prefix="/gmail", tags=["Gmail"])
app.include_router(email_routes.router_outlook, prefix="/outlook", tags=["Outlook"])
app.include_router(image_routes.router, prefix="/image", tags=["Image"])
app.include_router(skills_routes.router, prefix="/skills", tags=["Skills"])
app.include_router(utility_routes.router, tags=["Utility"])
app.include_router(auth_routes.router, prefix="/code-server", tags=["Auth"])
app.include_router(agent_routes.router, prefix="/agent", tags=["Agent"])
app.include_router(text_editor_routes.router, tags=["TextEditor"])
app.include_router(screen_routes.router, tags=["Screen"])
app.include_router(auth_routes.router_neko, prefix="/neko", tags=["Auth"])
app.include_router(auth_routes.router_vnc, prefix="/vnc", tags=["Auth"])


@app.get("/healthz")
async def health_check():
    return {"status": "ok"}


@app.get("/version")
async def get_version():
    return {"version": "2.0.28"}


@app.get("/has-fuse")
async def check_fuse():
    return {"has_fuse": os.path.exists("/dev/fuse")}


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"detail": str(exc)})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8330, reload=False, workers=1)
