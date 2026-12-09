"""Hybrid semantic + keyword Code RAG index powered by Qdrant and FastEmbed."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from rag.ast_chunker import CodeChunk, chunk_repository

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class Embedder(Protocol):
    """Protocol for text embedding backends."""

    @property
    def dimension(self) -> int: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


@lru_cache(maxsize=2)
def _load_fastembed_model(model_name: str):
    """Cache the ONNX FastEmbed model across repeated index builds."""
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=model_name)


class FastEmbedder:
    """CPU-fast ONNX semantic embedder backed by ``fastembed``."""

    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL) -> None:
        self.model_name = model_name
        self._model = _load_fastembed_model(model_name)
        sample = next(iter(self._model.embed(["dimension probe"])))
        self._dim = len(sample)

    @property
    def dimension(self) -> int:
        return self._dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return [vec.tolist() for vec in self._model.embed(texts)]


class HashEmbedder:
    """Deterministic zero-network token-hash embedder for offline unit tests."""

    def __init__(self, dim: int = 256) -> None:
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = _tokenize(text)
        if not tokens:
            return vec
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self._dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


def _tokenize(text: str) -> list[str]:
    """Split snake_case and camelCase identifiers into lowercase search tokens."""
    raw_tokens = _TOKEN_RE.findall(text)
    expanded: list[str] = []
    for tok in raw_tokens:
        lower = tok.lower()
        expanded.append(lower)
        # Split snake_case and camelCase parts for better lexical recall
        camel_parts = re.sub(r"([a-z])([A-Z])", r"\1_\2", tok).lower().split("_")
        for part in camel_parts:
            if part and part != lower:
                expanded.append(part)
    return expanded


def _lexical_score(query: str, chunk: CodeChunk) -> float:
    """Compute lightweight identifier + keyword overlap score in [0, 1]."""
    q_tokens = set(_tokenize(query))
    if not q_tokens:
        return 0.0

    symbol_tokens = set(_tokenize(f"{chunk.file_path} {chunk.symbol} {chunk.signature}"))
    body_tokens = set(_tokenize(f"{chunk.docstring} {chunk.source}"))

    symbol_hits = len(q_tokens & symbol_tokens) / len(q_tokens)
    body_hits = len(q_tokens & body_tokens) / len(q_tokens)

    # Exact symbol substring match gets a strong bonus
    exact_bonus = 0.25 if chunk.symbol.lower() in query.lower() else 0.0
    return min(1.0, 0.55 * symbol_hits + 0.45 * body_hits + exact_bonus)


@dataclass(frozen=True)
class SearchResult:
    """Ranked Code RAG hit returned by ``CodeIndex.search``."""

    chunk: CodeChunk
    score: float
    semantic_score: float
    lexical_score: float

    def to_dict(self) -> dict[str, object]:
        data = self.chunk.to_dict()
        data["score"] = round(self.score, 4)
        data["semantic_score"] = round(self.semantic_score, 4)
        data["lexical_score"] = round(self.lexical_score, 4)
        return data


class CodeIndex:
    """In-memory or disk-backed Qdrant hybrid code retriever."""

    COLLECTION_NAME = "repomedic_code_chunks"

    def __init__(
        self,
        embedder: Embedder | None = None,
        persist_path: str | Path | None = None,
        semantic_weight: float = 0.7,
        lexical_weight: float = 0.3,
        allow_fallback: bool = True,
    ) -> None:
        if embedder is not None:
            self._embedder: Embedder = embedder
        else:
            try:
                self._embedder = FastEmbedder()
            except Exception:
                if not allow_fallback:
                    raise
                self._embedder = HashEmbedder()
        if persist_path is not None:
            self._client = QdrantClient(path=str(persist_path))
        else:
            self._client = QdrantClient(":memory:")
        self._semantic_weight = semantic_weight
        self._lexical_weight = lexical_weight
        self._chunks: list[CodeChunk] = []
        self._chunk_by_idx: dict[int, CodeChunk] = {}

    @property
    def chunks(self) -> list[CodeChunk]:
        return list(self._chunks)

    def index_chunks(self, chunks: list[CodeChunk]) -> int:
        """Embed and upsert ``chunks`` into Qdrant, replacing any prior collection."""
        self._chunks = list(chunks)
        self._chunk_by_idx = {}

        if self._client.collection_exists(self.COLLECTION_NAME):
            self._client.delete_collection(self.COLLECTION_NAME)

        self._client.create_collection(
            collection_name=self.COLLECTION_NAME,
            vectors_config=VectorParams(
                size=self._embedder.dimension,
                distance=Distance.COSINE,
            ),
        )

        if not chunks:
            return 0

        vectors = self._embedder.embed([c.embedding_text for c in chunks])
        points: list[PointStruct] = []
        for idx, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            self._chunk_by_idx[idx] = chunk
            points.append(
                PointStruct(
                    id=idx,
                    vector=vector,
                    payload=chunk.to_dict(),
                )
            )

        self._client.upsert(collection_name=self.COLLECTION_NAME, points=points)
        return len(points)

    def index_repository(self, repo_path: str | Path) -> int:
        """Chunk all Python files in ``repo_path`` and index them into Qdrant."""
        chunks = chunk_repository(repo_path)
        return self.index_chunks(chunks)

    def search(
        self,
        query: str,
        top_k: int = 5,
        exclude_tests: bool = False,
    ) -> list[SearchResult]:
        """Hybrid semantic (Qdrant cosine) + lexical search over indexed AST chunks."""
        if not self._chunks or top_k <= 0:
            return []

        query_vec = self._embedder.embed([query])[0]
        candidate_limit = min(len(self._chunks), max(top_k * 4, 20))
        response = self._client.query_points(
            collection_name=self.COLLECTION_NAME,
            query=query_vec,
            limit=candidate_limit,
        )

        scored: list[SearchResult] = []
        seen_ids: set[int] = set()
        for point in response.points:
            idx = int(point.id)
            seen_ids.add(idx)
            chunk = self._chunk_by_idx[idx]
            if exclude_tests and Path(chunk.file_path).name.startswith("test_"):
                continue
            sem_score = max(0.0, float(point.score))
            lex_score = _lexical_score(query, chunk)
            combined = self._semantic_weight * sem_score + self._lexical_weight * lex_score
            scored.append(
                SearchResult(
                    chunk=chunk,
                    score=combined,
                    semantic_score=sem_score,
                    lexical_score=lex_score,
                )
            )

        # Also check chunks not in top semantic candidates in case of exact symbol match
        for idx, chunk in self._chunk_by_idx.items():
            if idx in seen_ids:
                continue
            if exclude_tests and Path(chunk.file_path).name.startswith("test_"):
                continue
            lex_score = _lexical_score(query, chunk)
            if lex_score > 0.35:
                combined = self._lexical_weight * lex_score
                scored.append(
                    SearchResult(
                        chunk=chunk,
                        score=combined,
                        semantic_score=0.0,
                        lexical_score=lex_score,
                    )
                )

        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:top_k]

    def close(self) -> None:
        self._client.close()
