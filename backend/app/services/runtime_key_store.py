"""Encrypt provider credentials before writing them to MongoDB."""
import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from cryptography.fernet import Fernet, InvalidToken
from pymongo.errors import PyMongoError

from app.core.config import get_settings
from app.core.runtime_keys import KEY_GROUPS, replace_overrides
from app.services.database import DatabaseManager, DatabaseUnavailable, database

logger = logging.getLogger(__name__)
POLL_SECONDS = 5


@dataclass(frozen=True)
class StoredKeys:
    values: dict[str, str] = field(repr=False)
    updated_at: datetime
    updated_by: str


class RuntimeKeyStore:
    def __init__(self, database_manager: DatabaseManager, encryption_key: str):
        self.database = database_manager
        self.cipher = Fernet(encryption_key.encode()) if encryption_key else None
        self._lock = asyncio.Lock()
        self._groups: dict[str, StoredKeys] = {}

    @property
    def enabled(self) -> bool:
        return self.cipher is not None

    async def _collection(self):
        await self.database._ensure_db()
        self.database._require_db()
        return self.database.db.runtime_provider_keys

    def _publish(self) -> None:
        replace_overrides({
            name: value for group in self._groups.values() for name, value in group.values.items()
        })

    async def refresh(self) -> dict[str, StoredKeys]:
        async with self._lock:
            try:
                collection = await self._collection()
                documents = await collection.find({"_id": {"$in": list(KEY_GROUPS)}}).to_list(len(KEY_GROUPS))
                groups = {}
                for doc in documents:
                    name = doc["_id"]
                    group, values = json.loads(self.cipher.decrypt(doc["ciphertext"]))
                    if group != name or set(values) != set(KEY_GROUPS[name]):
                        raise ValueError("invalid stored credential group")
                    updated_at = doc["updated_at"].replace(tzinfo=timezone.utc)
                    groups[name] = StoredKeys(values, updated_at, doc["updated_by"])
            except (InvalidToken, ValueError, TypeError, KeyError, AttributeError, PyMongoError):
                raise DatabaseUnavailable("Could not load provider credentials") from None
            self._groups = groups
            self._publish()
            return groups.copy()

    async def update(self, group: str, values: dict[str, str], actor: str) -> StoredKeys:
        record = StoredKeys(values, datetime.now(timezone.utc), actor)
        ciphertext = self.cipher.encrypt(json.dumps([group, values]).encode())
        async with self._lock:
            try:
                collection = await self._collection()
                await collection.replace_one(
                    {"_id": group},
                    {"_id": group, "ciphertext": ciphertext, "updated_at": record.updated_at, "updated_by": actor},
                    upsert=True,
                )
            except PyMongoError:
                raise DatabaseUnavailable("Could not save provider credentials") from None
            self._groups[group] = record
            self._publish()
        logger.info("Provider credential override updated for %s by %s", group, actor)
        return record

    async def delete(self, group: str, actor: str) -> None:
        async with self._lock:
            try:
                collection = await self._collection()
                await collection.delete_one({"_id": group})
            except PyMongoError:
                raise DatabaseUnavailable("Could not remove provider credentials") from None
            self._groups.pop(group, None)
            self._publish()
        logger.info("Provider credential override removed for %s by %s", group, actor)

    async def watch(self) -> None:
        while True:
            await asyncio.sleep(POLL_SECONDS)
            try:
                await self.refresh()
            except DatabaseUnavailable:
                logger.warning("Provider credentials could not be refreshed. Keeping the last loaded keys.")


runtime_key_store = RuntimeKeyStore(database, get_settings().runtime_keys_encryption_key.get_secret_value())



async def load_keys_for_cli() -> None:
    if not runtime_key_store.enabled:
        raise RuntimeError("RUNTIME_KEYS_ENCRYPTION_KEY is required to load provider credentials from MongoDB.")
    await database.connect()
    try:
        await runtime_key_store.refresh()
    finally:
        await database.close()
