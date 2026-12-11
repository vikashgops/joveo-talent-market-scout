from app.analysis.stats import (MIN_POSTINGS_FOR_BAND, compensation_stats, confidence_for,
                                outlook_rule, percentile, salary_band_text, volume_stats)
from app.models import Posting


def test_percentiles_interpolate():
    values = [10, 20, 30, 40]
    assert percentile(values, 0.5) == 25
    assert percentile(values, 0.25) == 17.5
    assert percentile(values, 0.75) == 32.5
    assert percentile([], 0.5) is None


def test_confidence_is_assigned_from_evidence_not_opinion():
    assert confidence_for(20, 30)[0] == "High"
    assert confidence_for(6, 30)[0] == "Medium"
    assert confidence_for(2, 30)[0] == "Low"
    # 20 postings but only a third of the pool is not "strong, consistent evidence"
    assert confidence_for(20, 80)[0] == "Medium"


def test_band_is_withheld_below_the_publish_floor():
    postings = [Posting(id=str(i), title="Analyst", company=f"C{i}", location="Pune",
                        raw_salary="INR 10 - 12 LPA") for i in range(3)]
    stats = compensation_stats(postings, "in")
    assert stats["postings_disclosed"] == 3
    assert "below the" in (stats["note"] or "")
    assert "too few" in salary_band_text(stats)


def test_disclosure_share_and_median():
    postings = [Posting(id=str(i), title="Analyst", company=f"C{i}", location="Pune",
                        raw_salary="INR 10 - 12 LPA") for i in range(4)]
    postings += [Posting(id=f"n{i}", title="Analyst", company=f"N{i}", location="Pune") for i in range(4)]
    stats = compensation_stats(postings, "in")
    assert stats["postings_disclosed"] == 4
    assert stats["share_disclosed"] == 0.5
    assert stats["median"] == 1_100_000


def test_outlook_rule_is_deterministic():
    thin = {"postings_analysed": 8, "distinct_employers": 4, "top_employers": []}
    label, reason = outlook_rule(thin, {"postings_disclosed": 0, "share_disclosed": 0}, [])
    assert label == "Hard to fill" and reason
