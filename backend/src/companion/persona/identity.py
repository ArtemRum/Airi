"""Identity: устойчивая идентичность Airi на базе существующего профиля."""

from typing import Any

from companion.db.repositories import ProfileRepository
from companion.persona.repository import PersonaRepository
from companion.services.profile import DEFAULT_NAME, DEFAULT_PERSONA


async def load_identity(
    repository: PersonaRepository, profiles: ProfileRepository
) -> dict[str, Any]:
    """Имя и самоописание читаются из `profile` — единого источника правды."""
    profile = await profiles.get()
    obj = await repository.get_identity()
    return {
        "name": profile.name if profile and profile.name else DEFAULT_NAME,
        "self_description": (profile.persona if profile and profile.persona else DEFAULT_PERSONA),
        "role": obj.role,
        "values": list(obj.values_json or []),
        "principles": list(obj.principles_json or []),
        "boundaries": list(obj.boundaries_json or []),
        "quirks": list(obj.quirks_json or []),
        "self_concept": obj.self_concept,
    }


async def save_identity_fields(
    repository: PersonaRepository,
    profiles: ProfileRepository,
    identity: dict[str, Any],
) -> dict[str, Any]:
    """Пользовательское редактирование Identity; автоматический вызов запрещён."""
    profile_values: dict[str, Any] = {}
    if "name" in identity:
        name = str(identity["name"]).strip()
        if not name or len(name) > 60:
            raise ValueError("Имя должно содержать от 1 до 60 символов.")
        profile_values["name"] = name
    if "self_description" in identity:
        text = str(identity["self_description"]).strip()
        if not text or len(text) > 4000:
            raise ValueError("Самоописание должно содержать от 1 до 4000 символов.")
        profile_values["persona"] = text
    if profile_values:
        await profiles.save(profile_values)

    extra: dict[str, Any] = {}
    for key in ("role", "self_concept"):
        if key in identity:
            extra[key] = str(identity[key]).strip()[:2000]
    for key in ("values", "principles", "boundaries", "quirks"):
        if key in identity:
            raw = identity[key]
            if not isinstance(raw, list):
                raise ValueError(f"Поле {key} должно быть списком строк.")
            extra[f"{key}_json"] = [str(item).strip()[:300] for item in raw if str(item).strip()][
                :20
            ]
    if extra:
        await repository.update_identity(extra)
    return await load_identity(repository, profiles)
