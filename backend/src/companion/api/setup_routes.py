"""REST Airi Setup Wizard."""

from fastapi import APIRouter, Depends

from companion.api.deps import get_setup_service
from companion.setup.schemas import (
    DraftRequest,
    SetupApplyRequest,
    SetupApplyResponse,
    SetupPreviewResponse,
    SetupStatusResponse,
)
from companion.setup.service import SetupService

router = APIRouter(prefix="/api/v1/setup", tags=["setup"])


@router.get("", response_model=SetupStatusResponse)
async def get_setup_status(
    service: SetupService = Depends(get_setup_service),
) -> SetupStatusResponse:
    return await service.status()


@router.patch("/draft", response_model=SetupStatusResponse)
async def save_setup_draft(
    payload: DraftRequest,
    service: SetupService = Depends(get_setup_service),
) -> SetupStatusResponse:
    return await service.save_draft(payload.answers, payload.step)


@router.delete("/draft", response_model=SetupStatusResponse)
async def clear_setup_draft(
    service: SetupService = Depends(get_setup_service),
) -> SetupStatusResponse:
    return await service.clear_draft()


@router.post("/skip", response_model=SetupStatusResponse)
async def skip_setup(service: SetupService = Depends(get_setup_service)) -> SetupStatusResponse:
    return await service.skip()


@router.post("/preview", response_model=SetupPreviewResponse)
async def preview_setup(
    payload: SetupApplyRequest,
    service: SetupService = Depends(get_setup_service),
) -> SetupPreviewResponse:
    return await service.preview(payload.answers)


@router.post("", response_model=SetupApplyResponse)
async def apply_setup(
    payload: SetupApplyRequest,
    service: SetupService = Depends(get_setup_service),
) -> SetupApplyResponse:
    return await service.apply(payload.answers)
