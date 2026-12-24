"""REST-управление Persona Engine: идентичность, характер, состояние, инициатива."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends

from companion.api.deps import get_persona_service
from companion.persona.service import PersonaService
from companion.schemas.persona import (
    AdaptationConfigPatch,
    AffectConfigPatch,
    IdentityPatch,
    InitiativePatch,
    TraitPatch,
    trait_name,
)

router = APIRouter(prefix="/api/v1/persona", tags=["persona"])


@router.get("", response_model=dict[str, Any])
async def get_persona(service: PersonaService = Depends(get_persona_service)) -> dict[str, Any]:
    return await service.get_configuration()


@router.get("/snapshot", response_model=dict[str, Any])
async def get_snapshot(service: PersonaService = Depends(get_persona_service)) -> dict[str, Any]:
    return await service.snapshot()


@router.patch("/identity", response_model=dict[str, Any])
async def patch_identity(
    payload: IdentityPatch,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.update_identity(payload)


@router.get("/traits", response_model=list[dict[str, Any]])
async def get_traits(
    service: PersonaService = Depends(get_persona_service),
) -> list[dict[str, Any]]:
    return await service.list_traits()


@router.patch("/traits/{trait}", response_model=dict[str, Any])
async def patch_trait(
    trait: str,
    payload: TraitPatch,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.update_trait(trait_name(trait), payload)


@router.post("/traits/{trait}/reset", response_model=dict[str, Any])
async def reset_trait(
    trait: str,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.reset_trait_adjustment(trait_name(trait))


@router.post("/traits/{trait}/restore-baseline", response_model=dict[str, Any])
async def restore_trait(
    trait: str,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.restore_trait_baseline(trait_name(trait))


@router.get("/state", response_model=dict[str, Any])
async def get_state(service: PersonaService = Depends(get_persona_service)) -> dict[str, Any]:
    return await service.get_state()


@router.post("/state/reset", response_model=dict[str, Any])
async def reset_state(service: PersonaService = Depends(get_persona_service)) -> dict[str, Any]:
    return await service.reset_affect()


@router.patch("/affect/config", response_model=dict[str, Any])
async def patch_affect_config(
    payload: AffectConfigPatch,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.update_affect_config(payload)


@router.get("/initiative", response_model=dict[str, Any])
async def get_initiative(
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.get_initiative()


@router.patch("/initiative", response_model=dict[str, Any])
async def patch_initiative(
    payload: InitiativePatch,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.update_initiative(payload)


@router.get("/adaptation", response_model=dict[str, Any])
async def get_adaptation(service: PersonaService = Depends(get_persona_service)) -> dict[str, Any]:
    return (await service.get_configuration())["adaptation"]


@router.patch("/adaptation/config", response_model=dict[str, Any])
async def patch_adaptation_config(
    payload: AdaptationConfigPatch,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.update_adaptation_config(payload)


@router.get("/proposals", response_model=list[dict[str, Any]])
async def get_proposals(
    service: PersonaService = Depends(get_persona_service),
) -> list[dict[str, Any]]:
    return await service.list_proposals()


@router.post("/proposals/{proposal_id}/accept", response_model=dict[str, Any])
async def accept_proposal(
    proposal_id: uuid.UUID,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.accept_proposal(proposal_id)


@router.post("/proposals/{proposal_id}/reject", response_model=dict[str, Any])
async def reject_proposal(
    proposal_id: uuid.UUID,
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return await service.reject_proposal(proposal_id)


@router.get("/history", response_model=list[dict[str, Any]])
async def get_history(
    service: PersonaService = Depends(get_persona_service),
) -> list[dict[str, Any]]:
    return await service.history()


@router.post("/reset-adjustments", response_model=dict[str, Any])
async def reset_adjustments(
    service: PersonaService = Depends(get_persona_service),
) -> dict[str, Any]:
    return {"reset_count": await service.reset_all_adjustments()}
