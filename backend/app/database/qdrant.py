import logging
import threading
from typing import Any, Dict, Optional
from qdrant_client import QdrantClient

from app.core.config import get_settings
from app.core.runtime_keys import MissingProviderKey, require_runtime_values

logger = logging.getLogger("textbook_rag.qdrant")


_client_lock = threading.Lock()
_client: Optional[QdrantClient] = None
_client_key: Optional[str] = None


def get_runtime_qdrant_client() -> QdrantClient:
    """Reuse the live client until its credential changes."""
    global _client, _client_key
    settings = get_settings()
    with _client_lock:
        (api_key,) = require_runtime_values("QDRANT_API_KEY")
        if not settings.qdrant_url:
            raise ConnectionError("QDRANT_URL is not configured")
        if _client is None or api_key != _client_key:
            _client = QdrantClient(url=settings.qdrant_url, api_key=api_key, timeout=60)
            _client_key = api_key
        return _client


class QdrantDatabase:
    """Manages Qdrant vector database connections, queries, and chunk retrieval."""

    def __init__(self, client: Optional[QdrantClient] = None) -> None:
        self.settings = get_settings()
        self._client = client

    def get_client(self) -> QdrantClient:
        """Lazily initialize and return the QdrantClient instance."""
        if self._client is not None:
            return self._client
        return get_runtime_qdrant_client()

    def get_collection_info(self) -> Dict[str, Any]:
        """Get diagnostic information about the Qdrant collection."""
        collection_name = self.settings.qdrant_collection or "textbook_chunks"
        try:
            client = self.get_client()
            collections = client.get_collections().collections
            names = [c.name for c in collections]
            exists = collection_name in names
            point_count = 0
            if exists:
                info = client.get_collection(collection_name)
                point_count = getattr(info, "points_count", 0) or 0
            return {
                "collection_name": collection_name,
                "exists": exists,
                "points_count": point_count,
                "all_collections": names,
            }
        except MissingProviderKey:
            raise
        except Exception as exc:
            logger.warning(f"Could not retrieve Qdrant collection info: {exc}")
            return {"collection_name": collection_name, "exists": False, "error": str(exc)}


qdrant_db = QdrantDatabase()
