from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, SecretStr

from app.core.runtime_keys import KEY_GROUPS
from app.services.auth_service import require_admin
from app.services.runtime_key_store import StoredKeys, runtime_key_store

Provider = Literal["clerk", "gemini", "groq", "openrouter", "sarvam", "qdrant", "vmake", "cloudinary", "gemini-pyq"]


class SecretInputRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                # The standard validation response includes invalid input values.
                raise HTTPException(status_code=422, detail="Invalid credential request") from None

        return handle


router = APIRouter(
    prefix="/admin/api-keys", tags=["admin / API keys"], route_class=SecretInputRoute,
)


class KeyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[str, SecretStr]


class KeyStatus(BaseModel):
    provider: str
    fields: tuple[str, ...]
    source: Literal["mongodb", "unset"]
    updated_at: datetime | None = None


def _status(provider: str, record: StoredKeys | None) -> KeyStatus:
    fields = KEY_GROUPS[provider]
    source = "unset"
    if record:
        source = "mongodb"
    return KeyStatus(provider=provider, fields=fields, source=source, updated_at=record.updated_at if record else None)


def _require_key_store() -> None:
    if not runtime_key_store.enabled:
        raise HTTPException(status_code=503, detail="Set RUNTIME_KEYS_ENCRYPTION_KEY to enable API key rotation")


@router.get("", response_model=list[KeyStatus])
async def list_keys(_: dict = Depends(require_admin)) -> list[KeyStatus]:
    """List supported providers, required fields, and credential sources. Values are never returned."""
    _require_key_store()
    groups = await runtime_key_store.refresh()
    return [_status(provider, groups.get(provider)) for provider in KEY_GROUPS]


@router.put("/{provider}", response_model=KeyStatus)
async def update_key(provider: Provider, update: KeyUpdate, admin: dict = Depends(require_admin)) -> KeyStatus:
    """Replace one provider's credentials using the exact fields from GET /admin/api-keys.

    Example for Gemini: {"values": {"GEMINI_API_KEY": "<new key>"}}.
    Send all three Cloudinary fields together. Send Gemini PYQ keys as a comma-separated string.
    """
    _require_key_store()
    fields = KEY_GROUPS[provider]
    if set(update.values) != set(fields):
        raise HTTPException(status_code=422, detail=f"Expected fields: {', '.join(fields)}")
    values = {name: update.values[name].get_secret_value().strip() for name in fields}
    if any(not value or len(value) > 8192 or any(ord(char) < 32 or ord(char) == 127 for char in value)
           for value in values.values()):
        raise HTTPException(status_code=422, detail="Credential values must be nonempty single-line strings")
    if provider == "gemini-pyq" and not all(key.strip() for key in values[fields[0]].split(",")):
        raise HTTPException(status_code=422, detail="Supply a comma-separated list of nonempty keys")
    if provider in {"gemini", "groq", "openrouter"} and len(values[fields[0]]) <= 10:
        raise HTTPException(status_code=422, detail="API key must be longer than 10 characters")
    record = await runtime_key_store.update(provider, values, admin["id"])
    return _status(provider, record)


@router.delete("/{provider}", response_model=KeyStatus)
async def delete_key(provider: Provider, admin: dict = Depends(require_admin)) -> KeyStatus:
    """Remove the stored credentials. Features that require them will report a missing-key error."""
    _require_key_store()
    if provider == "clerk":
        raise HTTPException(status_code=409, detail="Replace the Clerk secret to keep administrator access.")
    await runtime_key_store.delete(provider, admin["id"])
    return _status(provider, None)
