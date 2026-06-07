# Copyright (c) 2026 OptimAIze.
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from optimaize_work_api.api.v1 import routes_agent, routes_health, routes_sandbox
from optimaize_work_api.core.auth import require_api_key
from optimaize_work_api.core.config import get_settings
from optimaize_work_api.core.errors import AuthError
from optimaize_work.sandbox.errors import OptimAIzeWorkError

settings = get_settings()

app = FastAPI(title=settings.api_title, version=settings.api_version)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(OptimAIzeWorkError)
async def handle_domain_error(_: Request, exc: OptimAIzeWorkError) -> JSONResponse:
    # Each domain error carries its own HTTP status hint (404/400/501/503/500).
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.exception_handler(AuthError)
async def handle_auth_error(_: Request, exc: AuthError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.get("/health")
def root_health() -> dict[str, str | bool]:
    return {"ok": True, "service": settings.api_title, "version": settings.api_version}


app.include_router(routes_health.router, prefix="/api/v1")
app.include_router(
    routes_sandbox.router, prefix="/api/v1", dependencies=[Depends(require_api_key)]
)
app.include_router(
    routes_agent.router, prefix="/api/v1", dependencies=[Depends(require_api_key)]
)


@app.on_event("shutdown")
def _cleanup_sandboxes() -> None:
    # Destroy any live sandboxes so no caged process trees outlive the server.
    from optimaize_work.sandbox.manager import get_manager

    get_manager().destroy_all()


# Serve the self-contained web UI (single index.html, no build step) from the
# same server, so `uvicorn ... main:app` gives both API and UI on one port.
_WEB_DIR = Path(__file__).resolve().parents[2] / "web"
if _WEB_DIR.exists():
    @app.get("/")
    def _ui_root() -> FileResponse:
        return FileResponse(str(_WEB_DIR / "index.html"))

    app.mount("/ui", StaticFiles(directory=str(_WEB_DIR), html=True), name="ui")
