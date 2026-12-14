"""Retrieval: chunking, ranking, and the seam an embeddings retriever drops into."""
from __future__ import annotations

import pytest

from app.retrieval import (BM25Retriever, EmbeddingRetriever, RetrievalUnavailable,
                           build_corpus, chunk_text, get_retriever, retrieve_for_brief, tokenize)

POSTINGS = [
    {"id": "p1", "title": "Data Analyst", "company": "Swiggy", "location": "Bengaluru",
     "description": "You will write SQL against our warehouse and build dashboards in Power BI."},
    {"id": "p2", "title": "Data Engineer", "company": "Zerodha", "location": "Bengaluru",
     "description": "Airflow, dbt and Snowflake. You will own the ingestion pipelines end to end."},
    {"id": "p3", "title": "Product Analyst", "company": "Meesho", "location": "Bengaluru",
     "description": "Experiment design and causal inference. Strong Python and stakeholder management."},
]


def test_tokenize_drops_stopwords_and_keeps_skill_shaped_tokens():
    tokens = tokenize("You will write SQL and use C++ with the team, plus dbt.")
    assert "sql" in tokens and "c++" in tokens and "dbt" in tokens
    assert "the" not in tokens and "with" not in tokens


def test_chunking_covers_the_text_and_respects_the_size():
    text = ("Requirement. " * 400).strip()
    chunks = chunk_text(text, size=300, overlap=50)
    assert len(chunks) > 1
    assert all(len(chunk) <= 300 for chunk in chunks)


def test_short_text_is_one_chunk():
    assert chunk_text("Short posting.") == ["Short posting."]
    assert chunk_text("") == []


def test_the_corpus_carries_the_header_onto_every_chunk():
    corpus = build_corpus(POSTINGS, size=40, overlap=10)
    assert {passage.posting_id for passage in corpus} == {"p1", "p2", "p3"}
    assert all("Bengaluru" in passage.text for passage in corpus)


def test_a_unique_term_retrieves_its_posting_first():
    retriever = BM25Retriever()
    retriever.index(build_corpus(POSTINGS))
    results = retriever.search("Airflow ingestion pipelines", k=3)
    assert results and results[0].posting_id == "p2"
    assert results[0].score > 0
    assert [r.score for r in results] == sorted([r.score for r in results], reverse=True)


def test_a_query_with_no_shared_term_returns_nothing():
    retriever = BM25Retriever()
    retriever.index(build_corpus(POSTINGS))
    assert retriever.search("marine biology fieldwork", k=3) == []


def test_an_empty_corpus_is_not_an_error():
    retriever = BM25Retriever()
    retriever.index([])
    assert retriever.search("SQL", k=3) == []


def test_the_factory_returns_bm25_by_default():
    assert get_retriever().name == "bm25"


def test_the_embeddings_retriever_says_it_needs_a_key_instead_of_pretending():
    retriever = get_retriever("embeddings")
    assert isinstance(retriever, EmbeddingRetriever)
    with pytest.raises(RetrievalUnavailable) as excinfo:
        retriever.index([])
    assert "key" in str(excinfo.value)


def test_an_unknown_retriever_names_the_choices():
    with pytest.raises(RetrievalUnavailable) as excinfo:
        get_retriever("vector")
    assert "bm25" in str(excinfo.value)


def test_pgvector_without_a_dsn_says_what_it_needs():
    from app.config import Settings

    settings = Settings.load()
    object.__setattr__(settings, "pgvector_dsn", None)
    with pytest.raises(RetrievalUnavailable) as excinfo:
        get_retriever("pgvector", settings)
    assert "PGVECTOR_DSN" in str(excinfo.value)


def test_retrieve_for_brief_returns_passages_and_a_summary():
    passages, summary = retrieve_for_brief(POSTINGS, "SQL dashboards", k=2)
    assert passages and passages[0].posting_id == "p1"
    assert summary["retriever"] == "bm25"
    assert summary["passages"] == len(passages)
    assert summary["corpus_chunks"] >= 3
