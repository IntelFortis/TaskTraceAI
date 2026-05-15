"""KnowledgeBase — high-level RAG interface built on MemoryStore."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..memory.store import MemoryStore


@dataclass
class Document:
    """A document loaded from a source, ready for chunking."""
    content: str
    source: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class KnowledgeResult:
    """A single result from a knowledge query."""
    content: str
    source: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)


class KnowledgeBase:
    """Document ingestion, chunking, embedding, and semantic search.

    Usage:
        kb = KnowledgeBase(embedder=SentenceTransformerEmbeddings())
        kb.ingest("docs/", loader_type="directory")
        results = await kb.query("How does the agent loop work?")
    """

    def __init__(self, store: MemoryStore | None = None, embedder: Any = None):
        self._store = store or MemoryStore()
        self._embedder = embedder

    async def ingest(self, source: str, loader_type: str = "auto") -> int:
        """Load and index documents from a source. Returns chunk count."""
        from .loader import TextLoader, MarkdownLoader, CodeLoader, DirectoryLoader

        path = Path(source)

        loader: Any
        if loader_type == "auto":
            if path.is_dir():
                loader = DirectoryLoader()
            elif path.suffix == ".md":
                loader = MarkdownLoader()
            elif path.suffix in (".py", ".js", ".ts", ".go", ".rs"):
                loader = CodeLoader()
            else:
                loader = TextLoader()
        elif loader_type == "directory":
            loader = DirectoryLoader()
        elif loader_type == "markdown":
            loader = MarkdownLoader()
        elif loader_type == "code":
            loader = CodeLoader()
        else:
            loader = TextLoader()

        documents = await loader.load(str(path))
        return await self.ingest_docs(documents)

    async def ingest_docs(self, documents: list[Document]) -> int:
        """Chunk and embed a list of documents. Returns chunk count."""
        from .splitter import RecursiveCharacterSplitter

        splitter = RecursiveCharacterSplitter(chunk_size=1000, chunk_overlap=200)
        total = 0

        for doc in documents:
            chunks = splitter.split(doc.content)
            for i, chunk in enumerate(chunks):
                await self._store.add(
                    chunk,
                    metadata={**doc.metadata, "source": doc.source, "chunk_index": i},
                    memory_type="knowledge",
                )
                total += 1

        return total

    async def query(self, question: str, top_k: int = 5) -> list[KnowledgeResult]:
        """Semantic search for relevant knowledge chunks."""
        results = await self._store.search(question, top_k=top_k, memory_type="knowledge")
        return [
            KnowledgeResult(
                content=r.get("content", r.get("text", "")),
                source=r.get("metadata", {}).get("source", ""),
                score=r.get("score", 0.0),
                metadata=r.get("metadata", {}),
            )
            for r in results
        ]

    async def delete_source(self, source: str) -> int:
        """Delete all chunks from a specific source. Not fully implemented."""
        return 0
