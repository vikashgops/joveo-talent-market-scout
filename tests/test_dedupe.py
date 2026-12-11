from app.analysis.dedupe import dedupe
from app.models import Posting


def make(**kwargs) -> Posting:
    base = dict(id="x", title="Data Analyst", company="Acme", location="Pune",
                description="short", created="2026-12-01T00:00:00Z")
    base.update(kwargs)
    return Posting(**base)


def test_same_title_and_company_is_one_posting():
    kept, removed = dedupe([make(id="1"), make(id="2")])
    assert len(kept) == 1 and removed == 1


def test_company_suffixes_do_not_defeat_the_fingerprint():
    kept, removed = dedupe([make(id="1", company="Acme"), make(id="2", company="Acme Inc")])
    assert len(kept) == 1 and removed == 1


def test_the_longest_description_wins():
    kept, _ = dedupe([make(id="1", description="short"), make(id="2", description="a much longer description")])
    assert kept[0].id == "2"


def test_different_titles_survive():
    kept, removed = dedupe([make(id="1", title="Data Analyst"), make(id="2", title="Business Analyst")])
    assert len(kept) == 2 and removed == 0


def test_matches_outside_the_window_are_not_duplicates():
    kept, removed = dedupe([make(id="1", created="2026-01-01T00:00:00Z"),
                            make(id="2", created="2026-11-01T00:00:00Z")], window_days=60)
    assert len(kept) == 2 and removed == 0
