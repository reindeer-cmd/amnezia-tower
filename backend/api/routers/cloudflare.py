"""Legacy global Cloudflare settings and Worker deployment routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...application.cloudflare import CloudflareUseCases
from ...domain.models import (
    CloudflareConfigUpdate,
    CloudflareDeployRequest,
    CloudflareEnvelope,
    JobEnvelope,
)
from ..dependencies import get_cloudflare_use_cases

router = APIRouter(prefix="/api/cloudflare", tags=["cloudflare"])


@router.get("", response_model=CloudflareEnvelope)
def get_cloudflare(use_cases: CloudflareUseCases = Depends(get_cloudflare_use_cases)) -> dict:
    return {"cloudflare": use_cases.get_global()}


@router.patch("", response_model=CloudflareEnvelope)
def patch_cloudflare(
    payload: CloudflareConfigUpdate,
    use_cases: CloudflareUseCases = Depends(get_cloudflare_use_cases),
) -> dict:
    return {"cloudflare": use_cases.update_global(payload)}


@router.post("", response_model=CloudflareEnvelope, include_in_schema=False)
def post_cloudflare(
    payload: CloudflareConfigUpdate,
    use_cases: CloudflareUseCases = Depends(get_cloudflare_use_cases),
) -> dict:
    return {"cloudflare": use_cases.update_global(payload)}


@router.post("/deploy", status_code=202, response_model=JobEnvelope)
def deploy_cloudflare(
    payload: CloudflareDeployRequest | None = None,
    use_cases: CloudflareUseCases = Depends(get_cloudflare_use_cases),
) -> dict:
    return {"job": use_cases.submit_deploy(payload)}


@router.post("/test", status_code=202, response_model=JobEnvelope)
def test_cloudflare(
    payload: CloudflareDeployRequest | None = None,
    use_cases: CloudflareUseCases = Depends(get_cloudflare_use_cases),
) -> dict:
    return {"job": use_cases.submit_test(payload)}
