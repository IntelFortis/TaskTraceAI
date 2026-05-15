"""RAG knowledge base — document loading, chunking, embedding, and semantic search.

Extends MemoryStore (ChromaDB) with ingestion pipeline and embedding abstraction.
"""

from .base import KnowledgeBase, KnowledgeResult, Document
from .loader import TextLoader, MarkdownLoader, CodeLoader, DirectoryLoader
from .splitter import RecursiveCharacterSplitter
from .embeddings import SentenceTransformerEmbeddings, create_embeddings

__all__ = [
    "KnowledgeBase", "KnowledgeResult", "Document",
    "TextLoader", "MarkdownLoader", "CodeLoader", "DirectoryLoader",
    "RecursiveCharacterSplitter",
    "SentenceTransformerEmbeddings", "create_embeddings",
]
