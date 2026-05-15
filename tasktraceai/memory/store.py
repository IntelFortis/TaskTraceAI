"""Memory system — persistent knowledge across agent sessions.

Uses ChromaDB for vector search (similarity) + SQLite for structured metadata.
Falls back to in-memory JSON when ChromaDB is not available.
"""

import json
import time
from pathlib import Path
from typing import Any

from ..paths import resolve_data_path

class MemoryStore:
    """Hybrid memory store: vector search + full-text + structured metadata."""

    def __init__(self, persist_dir: str | None = None):
        self._chroma = None
        self._collection = None
        self._fallback: list[dict[str, Any]] = []

        if persist_dir is None:
            persist_dir = str(resolve_data_path("memory", is_dir=True))

        self._persist_dir = Path(persist_dir)
        self._persist_dir.mkdir(parents=True, exist_ok=True)

        self._init_chroma()

    def _init_chroma(self):
        try:
            import chromadb
            self._chroma = chromadb.PersistentClient(
                path=str(self._persist_dir / "chroma")
            )
            self._collection = self._chroma.get_or_create_collection(
                name="agent_memory",
                metadata={"hnsw:space": "cosine"},
            )
        except ImportError:
            # Fallback: load from JSON file
            fallback_path = self._persist_dir / "fallback.json"
            if fallback_path.exists():
                try:
                    self._fallback = json.loads(fallback_path.read_text())
                except json.JSONDecodeError:
                    self._fallback = []

    async def add(self, content: str, metadata: dict[str, Any] | None = None,
                  memory_type: str = "episodic") -> str:
        """Store a memory entry."""
        meta = metadata or {}
        meta["type"] = memory_type
        meta["timestamp"] = time.time()
        mem_id = f"mem_{int(time.time() * 1000)}"

        if self._collection is not None:
            self._collection.add(
                ids=[mem_id],
                documents=[content],
                metadatas=[meta],
            )
        else:
            self._fallback.append({
                "id": mem_id,
                "content": content,
                "metadata": meta,
            })
            self._save_fallback()

        return mem_id

    async def search(self, query: str, top_k: int = 5,
                     memory_type: str | None = None) -> list[dict[str, Any]]:
        """Semantic search over memories."""
        if self._collection is not None:
            where = {"type": memory_type} if memory_type else None
            results = self._collection.query(
                query_texts=[query],
                n_results=top_k,
                where=where,
            )
            memories = []
            if results["ids"] and results["ids"][0]:
                for i, mem_id in enumerate(results["ids"][0]):
                    memories.append({
                        "id": mem_id,
                        "content": results["documents"][0][i] if results["documents"] else "",
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "score": results["distances"][0][i] if results["distances"] else 0,
                    })
            return memories
        else:
            # Simple keyword search for fallback
            query_lower = query.lower()
            matches = []
            for mem in self._fallback:
                if query_lower in mem["content"].lower():
                    if memory_type and mem["metadata"].get("type") != memory_type:
                        continue
                    matches.append({**mem, "score": 0.5})
            return sorted(matches, key=lambda m: m.get("timestamp", 0), reverse=True)[:top_k]

    async def get_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        """Get most recent memories."""
        if self._collection is not None:
            results = self._collection.get()
            items = []
            if results["ids"]:
                for i in range(min(len(results["ids"]), limit)):
                    items.append({
                        "id": results["ids"][i],
                        "content": results["documents"][i] if results["documents"] else "",
                        "metadata": results["metadatas"][i] if results["metadatas"] else {},
                    })
            return sorted(items, key=lambda x: x["metadata"].get("timestamp", 0), reverse=True)[:limit]
        else:
            return sorted(self._fallback, key=lambda m: m["metadata"].get("timestamp", 0), reverse=True)[:limit]

    async def delete(self, mem_id: str) -> bool:
        """Delete a specific memory."""
        if self._collection is not None:
            self._collection.delete(ids=[mem_id])
            return True
        else:
            before = len(self._fallback)
            self._fallback = [m for m in self._fallback if m["id"] != mem_id]
            self._save_fallback()
            return len(self._fallback) < before

    async def clear(self) -> None:
        """Clear all memories."""
        if self._collection is not None:
            self._chroma.delete_collection("agent_memory") if self._chroma else None
            self._collection = self._chroma.create_collection("agent_memory")
        else:
            self._fallback = []
            self._save_fallback()

    def _save_fallback(self):
        (self._persist_dir / "fallback.json").write_text(json.dumps(self._fallback, ensure_ascii=False, indent=2))
