"""Document loaders — extract text from various file formats."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import Document


class TextLoader:
    """Load plain text files."""
    async def load(self, source: str) -> list[Document]:
        path = Path(source)
        content = path.read_text(encoding="utf-8", errors="replace")
        return [Document(content=content, source=source, metadata={"type": "text"})]


class MarkdownLoader:
    """Load markdown files."""
    async def load(self, source: str) -> list[Document]:
        path = Path(source)
        content = path.read_text(encoding="utf-8", errors="replace")
        return [Document(content=content, source=source, metadata={"type": "markdown"})]


class CodeLoader:
    """Load source code files."""
    async def load(self, source: str) -> list[Document]:
        path = Path(source)
        content = path.read_text(encoding="utf-8", errors="replace")
        return [Document(
            content=content, source=source,
            metadata={"type": "code", "language": path.suffix.lstrip(".")},
        )]


class DirectoryLoader:
    """Recursively load all supported files from a directory."""
    SUPPORTED = {".txt", ".md", ".py", ".js", ".ts", ".go", ".rs", ".html", ".css", ".json", ".yaml", ".yml"}

    async def load(self, source: str) -> list[Document]:
        from .loader import TextLoader, MarkdownLoader, CodeLoader

        documents: list[Document] = []
        root = Path(source)

        for file_path in root.rglob("*"):
            if not file_path.is_file():
                continue
            suffix = file_path.suffix.lower()
            if suffix not in self.SUPPORTED:
                continue

            loader: Any
            if suffix == ".md":
                loader = MarkdownLoader()
            elif suffix in (".py", ".js", ".ts", ".go", ".rs"):
                loader = CodeLoader()
            else:
                loader = TextLoader()

            docs = await loader.load(str(file_path))
            documents.extend(docs)

        return documents
