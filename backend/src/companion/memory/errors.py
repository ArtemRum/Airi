"""Ошибки Memory Engine. Коды едины для REST и внутренних вызовов."""

class MemoryError(Exception):
    code = "MEMORY_ERROR"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.code
        super().__init__(self.message)


class MemoryNotFoundError(MemoryError):
    code = "MEMORY_NOT_FOUND"


class MemoryDuplicateError(MemoryError):
    code = "MEMORY_DUPLICATE"


class MemoryValidationError(MemoryError):
    code = "MEMORY_INVALID"


class MemoryTargetNotFoundError(MemoryError):
    code = "MEMORY_TARGET_NOT_FOUND"


class MemoryRelationError(MemoryError):
    code = "MEMORY_RELATION_INVALID"


MEMORY_ERROR_STATUS: dict[str, int] = {
    "MEMORY_NOT_FOUND": 404,
    "MEMORY_TARGET_NOT_FOUND": 404,
    "MEMORY_DUPLICATE": 409,
    "MEMORY_RELATION_INVALID": 400,
    "MEMORY_INVALID": 400,
}
