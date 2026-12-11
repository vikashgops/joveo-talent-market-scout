from app.analysis.skills import canonicalise, count_skills


def test_aliases_collapse_to_one_canonical_name():
    assert canonicalise("Postgres") == "PostgreSQL"
    assert canonicalise("postgresql 14") == "PostgreSQL"
    assert canonicalise("psql") == "PostgreSQL"
    assert canonicalise("node") == "Node.js"
    assert canonicalise("sklearn") == "scikit-learn"


def test_a_skill_is_counted_once_per_posting():
    rows = count_skills({
        "p1": ["Postgres", "PostgreSQL", "SQL"],
        "p2": ["postgres", "SQL"],
        "p3": ["SQL"],
    }, total_postings=3, min_postings=1)
    by_skill = {row["skill"]: row for row in rows}
    assert by_skill["PostgreSQL"]["postings"] == 2
    assert by_skill["SQL"]["postings"] == 3
    assert set(by_skill["PostgreSQL"]["variants"]) == {"Postgres", "PostgreSQL", "postgres"}


def test_skills_below_the_reporting_floor_are_hidden():
    rows = count_skills({"p1": ["Rust"], "p2": ["SQL"], "p3": ["SQL"]}, total_postings=3, min_postings=2)
    assert [row["skill"] for row in rows] == ["SQL"]
