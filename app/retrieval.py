"""Retrieval over the postings corpus.

The brief used to be written from computed statistics alone. This adds the evidence
underneath them: the postings are chunked, indexed, and the few passages that answer
the question are retrieved and handed to the brief prompt, instead of the whole
corpus or nothing.

Two design choices worth defending in an interview:

- **BM25 in pure Python, no key.** Retrieval that needs an API key cannot run in CI,
  cannot run on a reviewer's laptop, and cannot be regression-tested. BM25 over the
  postings is deterministic, fast, and good at exactly the query shape here: short
  queries over short documents with distinctive skill vocabulary.
- **A pluggable seam.** ``Retriever`` is the interface. ``BM25Retriever`` is the
  implementation that ships. ``EmbeddingRetriever`` is the same interface with a
  model call behind it: adding it changes one factory line, not the graph. Until an
  embeddings key exists, asking for it raises a clear error rather than silently
  falling back to BM25.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.]*")

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in",
    "into", "is", "it", "its", "of", "on", "or", "our", "that", "the", "their", "this",
    "to", "we", "will", "with", "you", "your", "who", "what", "not", "but", "all", "any",
}


class RetrievalUnavailable(RuntimeError):
    """The requested retriever needs something this deployment does not have."""


@dataclass(frozen=True)
class Passage:
    """One indexed chunk: which posting it came from, its text, and its rank score."""
    posting_id: str
    chunk_index: int
    text: str
    score: float = 0.0


def tokenize(text: str) -> list[str]:
    """Lowercase tokens, minus stopwords, minus sentence-final punctuation.

    The trailing dot matters: "dbt." at the end of a sentence and "dbt" in the middle
    are the same term, and leaving the dot on splits the vocabulary in two.
    """
    tokens: list[str] = []
    for raw in TOKEN_RE.findall((text or "").lower()):
        token = raw.strip(".")
        if token and token not in STOPWORDS:
            tokens.append(token)
    return tokens


def chunk_text(text: str, size: int = 900, overlap: int = 120) -> list[str]:
    """Split on paragraph-ish boundaries, then hard-split anything still too long.

    Overlap keeps a requirement that straddles a boundary retrievable from both sides.
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = max(text.rfind("\n", start, end), text.rfind(". ", start, end))
            if boundary > start + size // 2:
                end = boundary + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [chunk for chunk in chunks if chunk]


def build_corpus(postings: Iterable[dict[str, Any]], *, size: int = 900,
                 overlap: int = 120) -> list[Passage]:
    """Every posting, chunked, with the title and company kept on each chunk."""
    corpus: list[Passage] = []
    for posting in postings:
        posting_id = str(posting.get("id") or "")
        header = " ".join(part for part in (posting.get("title"), posting.get("company"),
                                            posting.get("location")) if part)
        for index, chunk in enumerate(chunk_text(posting.get("description") or "", size, overlap)):
            corpus.append(Passage(posting_id=posting_id, chunk_index=index,
                                  text=f"{header}. {chunk}".strip()))
    return corpus


class Retriever(Protocol):
    name: str

    def index(self, corpus: list[Passage]) -> None: ...

    def search(self, query: str, k: int = 6) -> list[Passage]: ...


class BM25Retriever:
    """Okapi BM25. k1 and b are the usual defaults; nothing here is tuned to the eval."""

    name = "bm25"

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.corpus: list[Passage] = []
        self._tokens: list[list[str]] = []
        self._frequencies: list[dict[str, int]] = []
        self._doc_frequency: dict[str, int] = {}
        self._average_length = 0.0

    def index(self, corpus: list[Passage]) -> None:
        self.corpus = list(corpus)
        self._tokens = [tokenize(passage.text) for passage in self.corpus]
        self._frequencies = []
        self._doc_frequency = {}
        for tokens in self._tokens:
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            self._frequencies.append(counts)
            for token in counts:
                self._doc_frequency[token] = self._doc_frequency.get(token, 0) + 1
        total = sum(len(tokens) for tokens in self._tokens)
        self._average_length = total / len(self._tokens) if self._tokens else 0.0

    def _idf(self, token: str) -> float:
        documents = len(self._tokens)
        frequency = self._doc_frequency.get(token, 0)
        return math.log(1 + (documents - frequency + 0.5) / (frequency + 0.5))

    def search(self, query: str, k: int = 6) -> list[Passage]:
        terms = tokenize(query)
        if not terms or not self.corpus:
            return []
        scored: list[Passage] = []
        for position, frequencies in enumerate(self._frequencies):
            length = len(self._tokens[position]) or 1
            score = 0.0
            for term in terms:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                norm = self.k1 * (1 - self.b + self.b * length / (self._average_length or 1))
                score += self._idf(term) * (frequency * (self.k1 + 1)) / (frequency + norm)
            if score > 0:
                passage = self.corpus[position]
                scored.append(Passage(posting_id=passage.posting_id, chunk_index=passage.chunk_index,
                                      text=passage.text, score=round(score, 4)))
        scored.sort(key=lambda passage: passage.score, reverse=True)
        return scored[:max(1, k)]


class EmbeddingRetriever:
    """The same interface with a model call behind it. Needs an embeddings key.

    Not wired to a provider on purpose: the point of the seam is that the graph does
    not change when it is, and that nothing here pretends to be a vector search until
    it actually is one.
    """

    name = "embeddings"

    def __init__(self, settings: Any = None) -> None:
        self.settings = settings

    def index(self, corpus: list[Passage]) -> None:
        raise RetrievalUnavailable(
            "the embeddings retriever needs an embeddings key; set RETRIEVER=bm25 "
            "(the default) or provide GOOGLE_API_KEY and implement EmbeddingRetriever.index")

    def search(self, query: str, k: int = 6) -> list[Passage]:  # pragma: no cover - unreachable
        raise RetrievalUnavailable("the embeddings retriever is not configured")


RETRIEVERS = {"bm25": BM25Retriever, "embeddings": EmbeddingRetriever, "pgvector": None}


def get_retriever(name: str = "bm25", settings: Any = None) -> Retriever:
    try:
        factory = RETRIEVERS[name]
    except KeyError:
        raise RetrievalUnavailable(
            f"unknown retriever {name!r}; choose one of {', '.join(sorted(RETRIEVERS))}") from None
    if name == "pgvector":
        # Prepared, not live: needs PGVECTOR_DSN and an embeddings key.
        from .retrieval_pg import PgVectorRetriever, connect_from_dsn

        dsn = getattr(settings, "pgvector_dsn", None)
        if not dsn:
            raise RetrievalUnavailable(
                "RETRIEVER=pgvector needs PGVECTOR_DSN (a Postgres or Neon connection string) "
                "and an embeddings key; set RETRIEVER=bm25 to run without either")
        return PgVectorRetriever(connect=connect_from_dsn(dsn), embedder=None)
    if name == "embeddings":
        return factory(settings)
    return factory()


def retrieve_for_brief(postings: list[dict[str, Any]], query: str, *, retriever_name: str = "bm25",
                       k: int = 6, size: int = 900, overlap: int = 120,
                       settings: Any = None) -> tuple[list[Passage], dict[str, Any]]:
    """Index the postings and return the passages worth quoting, plus a log summary."""
    corpus = build_corpus(postings, size=size, overlap=overlap)
    retriever = get_retriever(retriever_name, settings)
    retriever.index(corpus)
    passages = retriever.search(query, k=k)
    summary = {
        "retriever": retriever.name,
        "corpus_chunks": len(corpus),
        "passages": len(passages),
        "top_score": passages[0].score if passages else 0.0,
        "query": query[:160],
    }
    return passages, summary
