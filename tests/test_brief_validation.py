"""The consistency guard: the model cannot put a number in the brief that the
postings do not support."""
from app.config import Settings
from app.deps import Deps
from app.graph import build_graph
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command


class LyingLLM:
    """A stub that claims evidence it does not have."""

    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def structured(self, *, system, user, schema, context=None, max_output_tokens=None):
        from app.models import BriefDraft, Insight
        if schema.__name__ == "BriefDraft":
            return BriefDraft(
                summary="The market is extremely competitive with 900 postings.",
                insights=[
                    Insight(claim="There are 900 postings", evidence_count=900, basis="volume.postings_analysed"),
                    Insight(claim="SQL is asked for in most postings", evidence_count=5, basis="skills.sql"),
                ],
                recommended_title="Data Analyst",
                recommended_salary_band="INR 90,00,000",
                recommended_skills=["Quantum Computing", "SQL"],
                hiring_outlook="Favourable",
                outlook_reason="because I say so",
            )
        return self.inner.structured(system=system, user=user, schema=schema, context=context)


def test_fabricated_evidence_is_dropped_and_flagged():
    settings = Settings(llm_provider="stub", jobs_provider="fixture")
    deps = Deps.build(settings)
    deps.llm = LyingLLM(deps.llm)

    graph = build_graph(deps, MemorySaver())
    config = {"configurable": {"thread_id": "liar-1"}}
    graph.invoke({"request_text": "Data Analyst, Bengaluru", "run_id": "liar-1"}, config)
    state = graph.invoke(Command(resume={"approved": True}), config)

    brief = state["brief"]
    claims = [insight["claim"] for insight in brief["insights"]]
    assert "There are 900 postings" not in claims
    assert any("900" in warning for warning in brief["run_notes"]["warnings"])
    assert brief["recommendations"]["salary_band"] != "INR 90,00,000"
    assert "Quantum Computing" not in brief["recommendations"]["skills"]
    assert brief["hiring_outlook"] != "Favourable"     # the written rule wins over the model


def test_pay_in_prose_is_written_the_way_the_tables_write_it():
    from app.analysis.stats import money_text
    from app.nodes.brief import money_in_prose

    assert money_text(1750000, "INR") == "INR 17,50,000"
    assert money_text(2050000, "INR") == "INR 20,50,000"
    assert money_text(120000, "USD") == "USD 120,000"

    comp = {"currency": "INR", "median": 1750000, "p25": 1437500, "p75": 2050000}
    prose = ("Compensation is disclosed in 16 of 21 postings, showing a median salary of 1750000 INR "
             "per year, with a middle 50% of 1437500 to 2050000.")
    written = money_in_prose(prose, comp)
    assert "1750000" not in written and "INR 17,50,000" in written
    assert "INR 14,37,500" in written and "INR 20,50,000" in written
    # Counts are not money and must survive untouched.
    assert "16 of 21 postings" in written
