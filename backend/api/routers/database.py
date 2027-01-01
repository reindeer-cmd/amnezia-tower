"""Tower database metadata, export and import routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from ...application.database import DatabaseUseCases
from ...domain.errors import AppError
from ...domain.models import DatabaseEnvelope, JobEnvelope
from ..dependencies import get_database_use_cases

MAX_IMPORT_BYTES = 256 * 1024 * 1024
router = APIRouter(prefix="/api/db", tags=["database"])


@router.get("", response_model=DatabaseEnvelope)
def database_info(use_cases: DatabaseUseCases = Depends(get_database_use_cases)) -> dict:
    return {"database": use_cases.info()}


@router.get("/export")
def export_database(use_cases: DatabaseUseCases = Depends(get_database_use_cases)) -> Response:
    data, filename, version = use_cases.export()
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Tower-Schema-Version": str(version),
        },
    )


@router.post("/import", status_code=202, response_model=JobEnvelope)
async def import_database(
    request: Request,
    use_cases: DatabaseUseCases = Depends(get_database_use_cases),
) -> dict:
    declared = request.headers.get("content-length")
    if declared:
        try:
            if int(declared) > MAX_IMPORT_BYTES:
                raise AppError("Database file is too large (max 256 MB)", 413)
        except ValueError:
            pass
    raw = await request.body()
    if len(raw) > MAX_IMPORT_BYTES:
        raise AppError("Database file is too large (max 256 MB)", 413)
    return {"job": use_cases.submit_import(raw)}
