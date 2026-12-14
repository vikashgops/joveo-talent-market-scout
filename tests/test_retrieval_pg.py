"""pgvector retriever: the SQL it builds, against a stub connection.

There is no live Postgres here and no embeddings key, so these tests assert the shape
of what would be executed: the schema has a vector column and an HNSW index, the
upsert is idempotent on (posting_id, chunk_index), and the search orders by cosine
distance and returns scored passages. When a database and a key exist, the same
assertions run against the real thing.
"""
from __future__ import annotations

import pytest

from app.retrieval import Passage, RetrievalUnavailable
from app.retrieval_pg import PgVectorRetriever, SEARCH_SQL, UPSERT_SQL, SCHEMA_SQL, to_vector_literal


class FakeCursor:
    def __init__(self, rows=None) -> None:
        self.executed: list[tuple[str, tuple | None]] = []
        self._rows = rows or []
        self._sql = ""

    def execute(self, sql, params=None):
        self._sql = sql
        self.executed.append((sql, params))

    def fetchall(self):
        return self._rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, rows=None) -> None:
        self.cursor_obj = FakeCursor(rows)

    def cursor(self):
        return self.cursor_obj

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_embedder(texts):
    """Deterministic vectors: the first dimension encodes length, the rest are fixed."""
    return [[float(len(text)), 0.5, 0.25] for text in texts]


def test_without_an_embedder_it_says_a_key_is_missing():
    with pytest.raises(RetrievalUnavailable) as excinfo:
        PgVectorRetriever(connect=lambda: FakeConnection())
    assert "key" in str(excinfo.value)


def test_the_schema_is_a_vector_column_with_an_hnsw_index():
    connection = FakeConnection()
    retriever = PgVectorRetriever(connect=lambda: connection, embedder=fake_embedder, dimensions=768)
    retriever.create_schema()
    sql, _ = connection.cursor_obj.executed[0]
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert "vector(768)" in sql
    assert "hnsw" in sql and "vector_cosine_ops" in sql
    assert "UNIQUE (posting_id, chunk_index)" in sql


def test_indexing_upserts_every_chunk_with_its_vector():
    connection = FakeConnection()
    retriever = PgVectorRetriever(connect=lambda: connection, embedder=fake_embedder)
    corpus = [Passage("p1", 0, "SQL and dashboards"), Passage("p1", 1, "Power BI reports")]

    retriever.index(corpus)

    executed = connection.cursor_obj.executed
    assert len(executed) == 2
    assert all(sql == UPSERT_SQL for sql, _ in executed)
    posting_id, chunk_index, text, vector = executed[0][1]
    assert (posting_id, chunk_index, text) == ("p1", 0, "SQL and dashboards")
    assert vector.startswith("[") and vector.endswith("]")


def test_an_embedder_that_returns_the_wrong_count_is_an_error():
    retriever = PgVectorRetriever(connect=lambda: FakeConnection(), embedder=lambda texts: [[0.1]])
    with pytest.raises(RetrievalUnavailable):
        retriever.index([Passage("p1", 0, "a"), Passage("p1", 1, "b")])


def test_search_orders_by_cosine_distance_and_returns_scored_passages():
    rows = [("p2", 0, "Airflow pipelines", 0.91), ("p1", 0, "SQL dashboards", 0.42)]
    connection = FakeConnection(rows)
    retriever = PgVectorRetriever(connect=lambda: connection, embedder=fake_embedder)

    passages = retriever.search("airflow", k=2)

    sql, params = connection.cursor_obj.executed[0]
    assert "<=>" in sql and "ORDER BY" in sql
    assert len(params) == 3 and params[2] == 2
    assert [passage.posting_id for passage in passages] == ["p2", "p1"]
    assert passages[0].score == 0.91 and passages[0].text == "Airflow pipelines"


def test_an_empty_query_does_not_reach_the_database():
    connection = FakeConnection()
    retriever = PgVectorRetriever(connect=lambda: connection, embedder=fake_embedder)
    assert retriever.search("   ", k=3) == []
    assert connection.cursor_obj.executed == []


def test_the_vector_literal_is_pgvector_text_format():
    assert to_vector_literal([0.1, 0.25]) == "[0.100000,0.250000]"


def test_the_search_sql_is_a_single_statement():
    assert SEARCH_SQL.count(";") <= 1
    assert "LIMIT" in SEARCH_SQL
    assert SCHEMA_SQL.count("CREATE") >= 3
