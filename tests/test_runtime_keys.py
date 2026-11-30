import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pymongo.errors import AutoReconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
os.environ.setdefault("JWT_SECRET_KEY", "test-only-media-secret")

from app.api.routes import runtime_keys
from app.core.runtime_keys import MissingProviderKey, replace_overrides, runtime_value
from app.database import qdrant
from app.llm import llm_router
from app.services.auth_service import auth_service, get_current_user, require_admin
from app.services.database import DatabaseUnavailable
from app.services.runtime_key_store import RuntimeKeyStore


class Collection:
    def __init__(self):
        self.documents = {}

    def find(self, query):
        return self

    async def to_list(self, length):
        return list(self.documents.values())

    async def replace_one(self, query, data, *, upsert):
        self.documents[query["_id"]] = data

    async def delete_one(self, query):
        self.documents.pop(query["_id"], None)


@pytest.fixture
def keys_api(monkeypatch):
    collection = Collection()
    manager = SimpleNamespace(db=SimpleNamespace(runtime_provider_keys=collection))

    async def ensure_db():
        pass

    manager._ensure_db = ensure_db
    manager._require_db = lambda: None
    encryption_key = Fernet.generate_key().decode()
    store = RuntimeKeyStore(manager, encryption_key)
    monkeypatch.setattr(runtime_keys, "runtime_key_store", store)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-environment-key")

    user = {"id": "test-user", "is_admin": False}
    app = FastAPI()
    app.include_router(runtime_keys.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: user

    @app.exception_handler(DatabaseUnavailable)
    async def handle_unavailable(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=503)

    try:
        with TestClient(app) as client:
            yield client, app, store, collection, encryption_key
    finally:
        replace_overrides({})
        llm_router.reset_state()


PATH = "/api/admin/api-keys"


def test_non_admin_cannot_list_or_replace_credentials(keys_api):
    client, _, _, collection, _ = keys_api
    assert client.get(PATH).status_code == 403
    assert client.put(f"{PATH}/gemini", json={"values": {"GEMINI_API_KEY": "fake-replacement-key"}}).status_code == 403
    assert not collection.documents


def authorize(app):
    app.dependency_overrides[require_admin] = lambda: {"id": "test-admin"}


def test_put_refresh_and_delete_are_write_only_and_live(keys_api):
    client, app, store, collection, encryption_key = keys_api
    authorize(app)
    replacement = "fake-replacement-key"
    assert runtime_value("GEMINI_API_KEY") == ""
    result = client.put(f"{PATH}/gemini", json={"values": {"GEMINI_API_KEY": replacement}})
    assert result.status_code == 200, result.text
    assert result.json()["source"] == "mongodb"
    assert replacement not in result.text
    doc = collection.documents["gemini"]
    assert doc["updated_by"] == "test-admin"
    assert replacement not in repr(doc)
    assert replacement in Fernet(encryption_key).decrypt(doc["ciphertext"]).decode()
    assert runtime_value("GEMINI_API_KEY") == replacement

    # A second worker sees persisted overrides on refresh.
    worker = RuntimeKeyStore(store.database, encryption_key)
    replace_overrides({})
    asyncio.run(worker.refresh())
    assert runtime_value("GEMINI_API_KEY") == replacement
    assert replacement not in client.get(PATH).text

    assert client.delete(f"{PATH}/gemini").json()["source"] == "unset"
    assert runtime_value("GEMINI_API_KEY") == ""
    assert not collection.documents


def test_bad_input_and_failed_write_do_not_expose_or_apply_credentials(keys_api, monkeypatch):
    client, app, _, collection, _ = keys_api
    authorize(app)
    secret = "fake-invalid-secret"
    bad = client.put(f"{PATH}/gemini", json={"values": {"GEMINI_API_KEY": [secret]}})
    assert bad.status_code == 422
    assert secret not in bad.text
    bad = client.put(f"{PATH}/cloudinary", json={"values": {"CLOUDINARY_API_SECRET": secret}})
    assert bad.status_code == 422
    assert secret not in bad.text

    async def failed_write(*args, **kwargs):
        raise AutoReconnect(secret)

    monkeypatch.setattr(collection, "replace_one", failed_write)
    rollback = client.put(f"{PATH}/gemini", json={"values": {"GEMINI_API_KEY": secret}})
    assert rollback.status_code == 503
    assert secret not in rollback.text
    assert runtime_value("GEMINI_API_KEY") == ""


def test_llm_rotation_bypasses_old_cache_and_cooldown(keys_api, monkeypatch):
    client, app, _, _, _ = keys_api
    authorize(app)
    assert client.put(f"{PATH}/gemini", json={"values": {"GEMINI_API_KEY": "fake-original-key"}}).status_code == 200
    seen = []

    def complete(provider, model, messages, **options):
        seen.append(llm_router._api_key(provider))
        return "answer"

    monkeypatch.setattr(llm_router, "_create_completion", complete)
    assert llm_router.call_llm("doubt_answer", "test prompt") == "answer"
    llm_router._start_cooldown("gemini", 3600, "test")
    rotated = client.put(f"{PATH}/gemini", json={"values": {"GEMINI_API_KEY": "fake-replacement-key"}})
    assert rotated.status_code == 200
    assert llm_router.cooldown_remaining("gemini") == 0
    assert llm_router.call_llm("doubt_answer", "test prompt") == "answer"
    assert seen == ["fake-original-key", "fake-replacement-key"]


def test_admin_must_still_own_a_verified_clerk_email(keys_api, monkeypatch):
    client, app, _, _, _ = keys_api
    user = {"id": "admin-id", "clerk_id": "clerk-id", "email": "admin@example.org", "is_admin": True}
    app.dependency_overrides[get_current_user] = lambda: user
    verification = SimpleNamespace(status="unverified")

    async def get_user(*, user_id):
        assert user_id == user["clerk_id"]
        primary = SimpleNamespace(id="email-id", email_address=user["email"], verification=verification)
        return SimpleNamespace(primary_email_address_id=primary.id, email_addresses=[primary])

    monkeypatch.setattr(type(auth_service), "clerk", SimpleNamespace(users=SimpleNamespace(get_async=get_user)))
    assert client.get(PATH).status_code == 403
    verification.status = "verified"
    assert client.get(PATH).status_code == 200


def test_qdrant_recreates_client_on_rotation(keys_api, monkeypatch):
    client, app, _, _, _ = keys_api
    authorize(app)
    monkeypatch.setenv("QDRANT_API_KEY", "fake-environment-qdrant-key")
    monkeypatch.setattr(qdrant, "get_settings", lambda: SimpleNamespace(qdrant_url="https://example.org"))
    monkeypatch.setattr(qdrant, "_client", None)
    monkeypatch.setattr(qdrant, "_client_key", None)
    monkeypatch.setattr(qdrant, "QdrantClient", SimpleNamespace)

    with pytest.raises(MissingProviderKey, match="QDRANT_API_KEY"):
        qdrant.get_runtime_qdrant_client()
    assert client.put(f"{PATH}/qdrant", json={"values": {"QDRANT_API_KEY": "fake-original-qdrant-key"}}).status_code == 200
    original = qdrant.get_runtime_qdrant_client()
    assert original.api_key == "fake-original-qdrant-key"
    changed = client.put(f"{PATH}/qdrant", json={"values": {"QDRANT_API_KEY": "fake-replacement-qdrant-key"}})
    assert changed.status_code == 200
    rotated = qdrant.get_runtime_qdrant_client()
    assert rotated.api_key == "fake-replacement-qdrant-key"
    assert qdrant.get_runtime_qdrant_client() is rotated
    assert original.api_key == "fake-original-qdrant-key"


def test_clerk_secret_comes_from_mongo_and_rotates(keys_api, monkeypatch):
    from app.services import auth_service as auth_module

    client, app, _, _, _ = keys_api
    authorize(app)
    monkeypatch.setenv("CLERK_SECRET_KEY", "sk_test_unused_environment_key")
    monkeypatch.setattr(auth_module, "Clerk", SimpleNamespace)
    service = auth_module.AuthService()
    with pytest.raises(MissingProviderKey, match="CLERK_SECRET_KEY"):
        _ = service.clerk

    for key in ("sk_test_original", "sk_test_replacement"):
        result = client.put(f"{PATH}/clerk", json={"values": {"CLERK_SECRET_KEY": key}})
        assert result.status_code == 200
        assert key not in result.text
        assert service.clerk.bearer_auth == key

    assert client.delete(f"{PATH}/clerk").status_code == 409
