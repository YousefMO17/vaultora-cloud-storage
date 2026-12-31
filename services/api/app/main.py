"""HTTP layer: startup, middleware, routes and error responses."""

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import load_settings
from .errors import DependencyUnavailable, VaultoraError
from .limits import check_declared_length, upload_slot
from .observability import configure_logging, request_id_var
from .schemas import FileOut
from .services import build_services
from .upload_routes import router as upload_router

STATIC_DIR = Path(__file__).parent / "static"

log = logging.getLogger("vaultora")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Code before `yield` runs once at startup, code after it at shutdown."""
    configure_logging()
    settings = load_settings()
    services = build_services(settings)
    services.database.open()
    services.objects.ensure_bucket()

    app.state.settings = settings
    app.state.active_uploads = 0
    app.state.metadata = services.metadata
    app.state.objects = services.objects
    app.state.files = services.files
    app.state.uploads = services.uploads
    log.info("startup_complete")
    yield
    services.database.close()
    log.info("shutdown_complete")


app = FastAPI(title="Vaultora", version="0.2.0", lifespan=lifespan)
app.include_router(upload_router)


def error_response(exc: VaultoraError) -> JSONResponse:
    body = {"code": exc.code, "message": exc.message, "request_id": request_id_var.get()}
    return JSONResponse(status_code=exc.status, content={"error": body})


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Give every request an id, a log line and basic browser protections."""
    request_id = str(uuid4())
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    status = 500
    try:
        try:
            if request.method == "POST" and request.url.path == "/api/files":
                check_declared_length(request, request.app.state.settings.max_upload_bytes)
                with upload_slot(request.app.state):
                    response = await call_next(request)
            else:
                response = await call_next(request)
        except VaultoraError as exc:
            response = error_response(exc)
        except Exception:
            log.exception("unhandled_error")
            response = error_response(VaultoraError("Something went wrong on the server."))
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    finally:
        log.info(
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        request_id_var.reset(token)


@app.exception_handler(VaultoraError)
async def handle_vaultora_error(request: Request, exc: VaultoraError) -> JSONResponse:
    log.warning("request_failed", extra={"code": exc.code}, exc_info=exc.__cause__)
    return error_response(exc)


@app.post("/api/files", status_code=201)
def upload_file(request: Request, file: Annotated[UploadFile, File()]) -> FileOut:
    record = request.app.state.files.upload(file.filename, file.content_type, file.file)
    return FileOut.model_validate(record)


@app.get("/api/files")
def list_files(request: Request) -> list[FileOut]:
    return [FileOut.model_validate(record) for record in request.app.state.files.list()]


@app.get("/api/files/{file_id}/content")
def download_file(request: Request, file_id: UUID) -> StreamingResponse:
    record, chunks = request.app.state.files.download(file_id)
    return StreamingResponse(
        chunks,
        media_type="application/octet-stream",
        headers={
            "Content-Length": str(record.size_bytes),
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(record.original_name)}",
            "X-File-SHA256": record.sha256,
        },
    )


@app.get("/health/live")
def live() -> dict[str, str]:
    """The process can answer. Says nothing about its dependencies."""
    return {"status": "alive"}


@app.get("/health/ready")
def ready(request: Request) -> JSONResponse:
    """Can this process do useful work right now? Checks both stores."""
    checks: dict[str, str] = {}
    for name, store in (
        ("database", request.app.state.metadata),
        ("object_store", request.app.state.objects),
    ):
        try:
            store.ping()
            checks[name] = "ok"
        except DependencyUnavailable:
            checks[name] = "unavailable"
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ready" if healthy else "not_ready", "checks": checks},
    )


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
