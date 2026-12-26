"""REST-управление памятью: просмотр, поиск, исправление, удаление, связи."""

import uuid

from fastapi import APIRouter, Depends, Query, status

from companion.api.deps import get_memory_service, get_resource_coordinator
from companion.memory.errors import MemoryNotFoundError
from companion.memory.service import MemoryService
from companion.resources.coordinator import (
    ActivityKind,
    ResourceCoordinator,
    track_foreground,
)
from companion.schemas.memory import (
    MemoryActionResult,
    MemoryAuditRead,
    MemoryContextItem,
    MemoryContextPreview,
    MemoryDiagnostics,
    MemoryDiaryEntryRead,
    MemoryImportRequest,
    MemoryImportResult,
    MemoryItemCreate,
    MemoryItemDetail,
    MemoryItemRead,
    MemoryItemUpdate,
    MemoryJobRead,
    MemoryKind,
    MemoryRelationCreate,
    MemoryRelationRead,
    MemoryRunRead,
    MemoryStatus,
    MemorySuggestionRead,
)

router = APIRouter(prefix="/api/v1/memory", tags=["memory"])


@router.get("", response_model=list[MemoryItemRead])
async def list_memory(
    kind: list[MemoryKind] | None = Query(default=None),
    status_filter: MemoryStatus | None = Query(default=None, alias="status"),
    session_id: uuid.UUID | None = None,
    min_importance: float | None = Query(default=None, ge=0.0, le=1.0),
    max_importance: float | None = Query(default=None, ge=0.0, le=1.0),
    query: str | None = Query(default=None, max_length=500),
    include_expired: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryItemRead]:
    return await memory.list(
        kinds=kind,
        status=status_filter,
        session_id=session_id,
        min_importance=min_importance,
        max_importance=max_importance,
        query=query,
        include_expired=include_expired,
        limit=limit,
        offset=offset,
    )


@router.get("/search", response_model=list[MemoryContextItem])
async def search_memory(
    q: str = Query(min_length=1, max_length=500),
    session_id: uuid.UUID | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    memory: MemoryService = Depends(get_memory_service),
    coordinator: ResourceCoordinator | None = Depends(get_resource_coordinator),
) -> list[MemoryContextItem]:
    """Гибридный поиск: FTS5 + embeddings + RRF, с деградацией до FTS5."""
    async with track_foreground(coordinator, ActivityKind.RECALL):
        return await memory.search(q, session_id, limit)


@router.get("/context", response_model=MemoryContextPreview)
async def preview_context(
    session_id: uuid.UUID,
    query: str = Query(min_length=1, max_length=4000),
    token_budget: int | None = Query(default=None, ge=100, le=4000),
    max_items: int | None = Query(default=None, ge=1, le=20),
    memory: MemoryService = Depends(get_memory_service),
    coordinator: ResourceCoordinator | None = Depends(get_resource_coordinator),
) -> MemoryContextPreview:
    """Предпросмотр блока, который уйдёт в LLM: ничего не сохраняется."""
    async with track_foreground(coordinator, ActivityKind.RECALL):
        context = await memory.build_context(
            query=query,
            session_id=session_id,
            token_budget=token_budget,
            max_items=max_items,
        )
    return MemoryContextPreview(
        session_id=session_id,
        query=query,
        items=context.items,
        prompt_block=context.prompt_block,
        estimated_tokens=context.estimated_tokens,
        token_budget=context.token_budget,
    )


@router.get("/core", response_model=list[MemoryItemRead])
async def list_core(
    limit: int = Query(default=20, ge=1, le=100),
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryItemRead]:
    return await memory.list(kinds=["core"], status="active", limit=limit)


@router.get("/prospective", response_model=list[MemoryItemRead])
async def list_prospective(
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryItemRead]:
    return await memory.list(kinds=["prospective"], limit=200)


@router.patch("/prospective/{item_id}", response_model=MemoryItemRead)
async def set_prospective_state(
    item_id: uuid.UUID,
    state: str = Query(pattern=r"^(pending|active|due|completed|cancelled|expired)$"),
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryItemRead:
    return await memory.set_prospective_state(item_id, state)


@router.get("/diary", response_model=list[MemoryDiaryEntryRead])
async def list_diary(
    limit: int = Query(default=50, ge=1, le=200),
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryDiaryEntryRead]:
    return [MemoryDiaryEntryRead(**entry) for entry in await memory.diary_entries(limit)]


@router.get("/suggestions", response_model=list[MemorySuggestionRead])
async def list_suggestions(
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemorySuggestionRead]:
    return [MemorySuggestionRead(**item) for item in await memory.suggestions()]


@router.post("/suggestions/{suggestion_id}/accept", response_model=MemoryActionResult)
async def accept_suggestion(
    suggestion_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryActionResult:
    result = await memory.resolve_suggestion(suggestion_id, True)
    return MemoryActionResult(detail=result)


@router.post("/suggestions/{suggestion_id}/reject", response_model=MemoryActionResult)
async def reject_suggestion(
    suggestion_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryActionResult:
    result = await memory.resolve_suggestion(suggestion_id, False)
    return MemoryActionResult(detail=result)


@router.get("/audit", response_model=list[MemoryAuditRead])
async def list_audit(
    item_id: uuid.UUID | None = None,
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryAuditRead]:
    return [MemoryAuditRead(**row) for row in await memory.audit_log(item_id)]


@router.get("/jobs", response_model=list[MemoryJobRead])
async def list_jobs(
    job_status: str | None = Query(default=None, alias="status"),
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryJobRead]:
    return [MemoryJobRead(**row) for row in await memory.jobs(job_status)]


@router.get("/runs", response_model=list[MemoryRunRead])
async def list_runs(
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryRunRead]:
    return [MemoryRunRead(**row) for row in await memory.runs()]


@router.get("/diagnostics", response_model=MemoryDiagnostics)
async def diagnostics(
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryDiagnostics:
    return MemoryDiagnostics(**await memory.search_diagnostics())


@router.post("/consolidations", response_model=MemoryActionResult)
async def start_consolidation(
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryActionResult:
    return MemoryActionResult(detail=await memory.enqueue_consolidation())


@router.post("/consolidations/run", response_model=MemoryActionResult)
async def run_consolidation(
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryActionResult:
    return MemoryActionResult(detail=await memory.consolidate())


@router.post("/reindex", response_model=MemoryActionResult)
async def reindex(
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryActionResult:
    return MemoryActionResult(detail=await memory.reindex_all())


@router.get("/export")
async def export_memory(
    memory: MemoryService = Depends(get_memory_service),
) -> dict[str, object]:
    return await memory.export_memory()


@router.post("/import", response_model=MemoryImportResult)
async def import_memory(
    payload: MemoryImportRequest,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryImportResult:
    result = await memory.import_memory(payload.model_dump())
    return MemoryImportResult(**result)


@router.delete("/all", response_model=MemoryActionResult)
async def forget_all(
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryActionResult:
    return MemoryActionResult(detail={"deleted": await memory.forget_all()})


@router.post("", response_model=MemoryItemRead, status_code=status.HTTP_201_CREATED)
async def create_memory(
    payload: MemoryItemCreate,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryItemRead:
    return await memory.create(payload)


@router.delete("/relations/{relation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_relation(
    relation_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> None:
    if not await memory.delete_relation(relation_id):
        raise MemoryNotFoundError("Связь не найдена.")


@router.get("/{item_id}", response_model=MemoryItemDetail)
async def get_memory(
    item_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryItemDetail:
    item = await memory.get(item_id)
    if item is None:
        raise MemoryNotFoundError("Воспоминание не найдено.")
    return item


@router.patch("/{item_id}", response_model=MemoryItemRead)
async def update_memory(
    item_id: uuid.UUID,
    payload: MemoryItemUpdate,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryItemRead:
    return await memory.update(item_id, payload)


@router.post("/{item_id}/archive", response_model=MemoryItemRead)
async def archive_memory(
    item_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryItemRead:
    return await memory.archive(item_id)


@router.post("/{item_id}/restore", response_model=MemoryItemRead)
async def restore_memory(
    item_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryItemRead:
    return await memory.restore(item_id)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(
    item_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> None:
    if not await memory.delete(item_id):
        raise MemoryNotFoundError("Воспоминание не найдено.")


@router.get("/{item_id}/relations", response_model=list[MemoryRelationRead])
async def list_relations(
    item_id: uuid.UUID,
    memory: MemoryService = Depends(get_memory_service),
) -> list[MemoryRelationRead]:
    return await memory.list_relations(item_id)


@router.post(
    "/{item_id}/relations",
    response_model=MemoryRelationRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_relation(
    item_id: uuid.UUID,
    payload: MemoryRelationCreate,
    memory: MemoryService = Depends(get_memory_service),
) -> MemoryRelationRead:
    return await memory.add_relation(item_id, payload)
