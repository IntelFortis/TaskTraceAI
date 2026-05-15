"""Text splitters — chunk documents for embedding."""

from __future__ import annotations

import re


class RecursiveCharacterSplitter:
    """Split text recursively by separators in priority order.

    Splits by: paragraph -> newline -> sentence -> space -> character.
    """

    SEPARATORS = ["\n\n", "\n", ". ", " ", ""]

    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 200):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split(self, text: str) -> list[str]:
        return self._split_recursive(text, self.SEPARATORS)

    def _split_recursive(self, text: str, separators: list[str]) -> list[str]:
        if not separators:
            return [text[i:i + self.chunk_size] for i in range(0, len(text), self.chunk_size - self.chunk_overlap)]

        sep = separators[0]
        remaining = separators[1:]

        if sep == "":
            return [text[i:i + self.chunk_size] for i in range(0, len(text), self.chunk_size - self.chunk_overlap)]

        parts = text.split(sep)
        chunks: list[str] = []
        current = ""

        for part in parts:
            candidate = (current + sep + part) if current else part
            if len(candidate) <= self.chunk_size:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                if len(part) > self.chunk_size:
                    chunks.extend(self._split_recursive(part, remaining))
                    current = ""
                else:
                    current = part

        if current:
            chunks.append(current)

        return chunks


class MarkdownSplitter:
    """Split markdown by headings, preserving section context."""

    def __init__(self, chunk_size: int = 1000):
        self.chunk_size = chunk_size

    def split(self, text: str) -> list[str]:
        sections = re.split(r"\n(?=#{1,3}\s)", text)
        chunks: list[str] = []
        for section in sections:
            if len(section) <= self.chunk_size:
                chunks.append(section)
            else:
                # Sub-split long sections
                sub = RecursiveCharacterSplitter(chunk_size=self.chunk_size)
                chunks.extend(sub.split(section))
        return chunks
