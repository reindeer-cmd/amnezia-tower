"""Health check and static dashboard entry routes."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse

from ...domain.models import HealthResponse

STATIC_DIR = Path(__file__).resolve().parents[3] / "static"
router = APIRouter()


@router.get("/healthz", response_model=HealthResponse, tags=["health"])
def healthz() -> dict[str, bool]:
    return {"ok": True}


@router.get("/", include_in_schema=False)
@router.get("/index.html", include_in_schema=False)
def dashboard_index():
    index = STATIC_DIR / "index.html"
    if not index.is_file():
        return HTMLResponse(
            "<h1>Frontend assets are not built</h1><p>Run <code>npm run build</code> in <code>frontend/</code> or start via Docker Compose.</p>",
            status_code=503,
        )
    return FileResponse(index, media_type="text/html; charset=utf-8")
