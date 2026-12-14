"""pgvector retrieval: the embeddings path, prepared and not yet switched on.

The keyless BM25 retriever in ``app/retrieval.py`` is what runs today. This module is
the same interface with a vector store behind it, written so that turning it on is a
configuration change rather than a rewrite:

    PGVECTOR_DSN=postgresql://...     (a Neon or Postgres connection string)
    RETRIEVER=pgvector
    EMBEDDINGS_MODEL=...             (needs an embeddings key)

What is honest about its state: the schema and the SQL are unit-tested against a stub
connection, and the code paths that build and execute the statements are covered. It
has **not** been run against a live Postgres, because there is no embeddings key and no
database to point it at yet. The moment both exist, `tests/test_retrieval_pg.py` says
what shape to assert against the real thing.

Two design notes worth defending:

- **Cosine distance with an HNSW index**, not exact scan: the corpus is thousands of
  chunks, and `vector_cosine_ops` with `hnsw` is the default that behaves well without
  tuning.
- **The embedder is injected.** Retrieval quality depends on the embedding model, so
  the retriever takes a callable rather than importing a vendor. That keeps this file
  testable with a fake embedder, and keeps the vendor choice in one place.
"""
from __future__ import annotations

from typing import Any, Callable, Sequence

from .retrieval import Passage, RetrievalUnavailable

SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS passages (
    id          bigserial PRIMARY KEY,
    posting_id  text        NOT NULL,
    chunk_index integer     NOT NULL,
    text        text        NOT NULL,
    embedding   vector(%(dimensions)s),
    UNIQUE (posting_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS passages_embedding_hnsw
    ON passages USING hnsw (embedding vector_cosine_ops);
"""

UPSERT_SQL = """
INSERT INTO passages (posting_id, chunk_index, text, embedding)
VALUES (%s, %s, %s, %s::vector)
ON CONFLICT (posting_id, chunk_index)
DO UPDATE SET text = EXCLUDED.text, embedding = EXCLUDED.embedding;
"""

SEARCH_SQL = """
SELECT posting_id, chunk_index, text, 1 - (embedding <=> %s::vector) AS score
FROM passages
ORDER BY embedding <=> %s::vector
LIMIT %s;
"""

Embedder = Callable[[Sequence[str]], list[list[float]]]


def to_vector_literal(vector: Sequence[float]) -> str:
    """pgvector's text input format: ``[0.1,0.2,...]``."""
    return "[" + ",".join(f"{float(value):.6f}" for value in vector) + "]"


class PgVectorRetriever:
    """Cosine similarity over a pgvector table, behind the same ``Retriever`` shape."""

    name = "pgvector"

    def __init__(self, connect: Callable[[], Any], embedder: Embedder | None = None,
                 dimensions: int = 768) -> None:
        if embedder is None:
            raise RetrievalUnavailable(
                "the pgvector retriever needs an embeddings key: pass an embedder, or "
                "set RETRIEVER=bm25 (the default) until one exists")
        self._connect = connect
        self._embedder = embedder
        self.dimensions = dimensions

    # -- schema ----------------------------------------------------------
    def create_schema(self) -> None:
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(SCHEMA_SQL % {"dimensions": self.dimensions})

    # -- Retriever interface ---------------------------------------------
    def index(self, corpus: list[Passage]) -> None:
        if not corpus:
            return
        vectors = self._embedder([passage.text for passage in corpus])
        if len(vectors) != len(corpus):
            raise RetrievalUnavailable(
                f"the embedder returned {len(vectors)} vectors for {len(corpus)} chunks")
        with self._connect() as connection:
            with connection.cursor() as cursor:
                for passage, vector in zip(corpus, vectors):
                    cursor.execute(UPSERT_SQL, (passage.posting_id, passage.chunk_index,
                                                passage.text, to_vector_literal(vector)))

    def search(self, query: str, k: int = 6) -> list[Passage]:
        if not query.strip():
            return []
        vector = to_vector_literal(self._embedder([query])[0])
        with self._connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(SEARCH_SQL, (vector, vector, max(1, k)))
                rows = cursor.fetchall()
        passages: list[Passage] = []
        for row in rows:
            posting_id, chunk_index, text, score = row[:4]
            passages.append(Passage(posting_id=str(posting_id), chunk_index=int(chunk_index),
                                    text=text, score=round(float(score), 4)))
        return passages


def connect_from_dsn(dsn: str):
    """A connect callable for psycopg, imported lazily so the dependency is optional."""
    try:
        import psycopg
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise RetrievalUnavailable(
            "the pgvector retriever needs psycopg: pip install -r requirements-pgvector.txt") from exc

    def connect():
        return psycopg.connect(dsn)

    return connect
