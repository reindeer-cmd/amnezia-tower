"""Health check and static dashboard entry routes."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from ...domain.models import HealthResponse

STATIC_DIR = Path(__file__).resolve().parents[3] / "static"
router = APIRouter()


@router.get("/healthz", response_model=HealthResponse, tags=["health"])
def healthz() -> dict[str, bool]:
    return {"ok": True}


@router.get("/", include_in_schema=False)
@router.get("/index.html", include_in_schema=False)
def dashboard_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")
