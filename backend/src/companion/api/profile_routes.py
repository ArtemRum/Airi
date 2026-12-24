"""REST endpoints профиля Airi."""

from fastapi import APIRouter, Depends

from companion.api.deps import get_profile_service
from companion.schemas.profile import ProfileRead, ProfileUpdate
from companion.services.profile import ProfileService

router = APIRouter(prefix="/api/v1")


@router.get("/profile", response_model=ProfileRead)
async def get_profile(service: ProfileService = Depends(get_profile_service)) -> ProfileRead:
    return await service.get()


@router.put("/profile", response_model=ProfileRead)
async def update_profile(
    payload: ProfileUpdate,
    service: ProfileService = Depends(get_profile_service),
) -> ProfileRead:
    return await service.update(payload)
