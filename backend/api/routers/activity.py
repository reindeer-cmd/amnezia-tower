"""Legacy activity overview and Prometheus metrics routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse

from ...application.activity import ActivityService
from ..dependencies import get_activity_service

router = APIRouter(tags=["activity"])


@router.get("/api/overview")
def overview(
    range_key: str = Query("24h", alias="range"),
    service: ActivityService = Depends(get_activity_service),
):
    return service.overview(range_key)


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(service: ActivityService = Depends(get_activity_service)) -> PlainTextResponse:
    return PlainTextResponse(
        service.metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
