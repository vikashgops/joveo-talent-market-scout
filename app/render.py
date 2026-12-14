"""Markdown rendering of the brief.

Kept separate from the brief writer so the same brief can be rendered for the
UI, for the JSON download and for the samples folder without three formats
drifting apart.
"""
from __future__ import annotations

from .models import Brief


from .analysis.stats import money_text


def _money(value: float | None, currency: str) -> str:
    if value is None:
        return "n/a"
    return money_text(value, currency)


def render_markdown(brief: Brief) -> str:
    volume = brief.volume
    comp = brief.compensation
    lines: list[str] = []

    lines.append(f"# Talent market brief: {brief.request.role} in {brief.request.location}")
    lines.append("")
    lines.append(f"*Generated {brief.generated_at} · {volume.postings_analysed} postings analysed · "
                 f"source: {brief.run_notes.provider}*")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(brief.summary)
    lines.append("")

    lines.append("## Market at a glance")
    lines.append("")
    lines.append("| Measure | Value |")
    lines.append("| --- | --- |")
    lines.append(f"| Postings analysed | {volume.postings_analysed} (from {volume.postings_discovered} fetched) |")
    lines.append(f"| Posted in the last 7 days | {volume.posted_last_7_days} |")
    lines.append(f"| Posted in the last 30 days | {volume.posted_last_30_days} |")
    lines.append(f"| Distinct employers | {volume.distinct_employers} |")
    lines.append(f"| Pay disclosed | {comp.postings_disclosed} of {comp.postings_total} "
                 f"({comp.share_disclosed:.0%}) |")
    if comp.median:
        lines.append(f"| Median posted pay | {_money(comp.median, comp.currency)} a year "
                     f"(p25 {_money(comp.p25, comp.currency)}, p75 {_money(comp.p75, comp.currency)}) |")
    else:
        lines.append("| Median posted pay | too few disclosed salaries to publish a band |")
    lines.append(f"| Hiring outlook | **{brief.hiring_outlook}** |")
    lines.append("")
    lines.append(f"*{brief.outlook_reason}*")
    lines.append("")

    if comp.note:
        lines.append(f"> {comp.note}")
        lines.append("")

    lines.append("## Top employers")
    lines.append("")
    if volume.top_employers:
        for row in volume.top_employers:
            lines.append(f"- {row['company']}: {row['postings']} posting{'' if row['postings'] == 1 else 's'}")
    else:
        lines.append("- No employers identified")
    lines.append("")

    lines.append("## Skills in demand")
    lines.append("")
    if brief.skills:
        lines.append("| Skill | Postings | Share | Variants merged |")
        lines.append("| --- | --- | --- | --- |")
        for row in brief.skills[:12]:
            variants = ", ".join(row.variants[:3]) if row.variants else ""
            lines.append(f"| {row.skill} | {row.postings} | {row.share:.0%} | {variants} |")
    else:
        lines.append("No skill met the reporting floor.")
    lines.append("")

    lines.append("## Insights")
    lines.append("")
    for insight in brief.insights:
        lines.append(f"- **[{insight.confidence}]** {insight.claim} "
                     f"*(evidence: {insight.evidence_count} postings, {insight.basis})*")
        lines.append(f"  - Why {insight.confidence}: {insight.confidence_reason}")
    lines.append("")

    lines.append("## Recommendations")
    lines.append("")
    lines.append(f"- **Job title to advertise:** {brief.recommendations.title}")
    lines.append(f"- **Salary band:** {brief.recommendations.salary_band}")
    skills = brief.recommendations.skills or []
    lines.append(f"- **Lead the job description with:** {', '.join(skills)}")
    lines.append("")

    lines.append("## Run notes")
    lines.append("")
    notes = brief.run_notes
    lines.append(f"- Postings discovered: {notes.postings_discovered}, analysed: {notes.postings_analysed}")
    lines.append(f"- Broaden attempts: {notes.broaden_attempts}")
    lines.append(f"- Source: {notes.provider}")
    if notes.plan:
        lines.append(f"- Search plan: {', '.join(notes.plan.title_variants)} in {notes.plan.location} "
                     f"({notes.plan.date_range_days} days, country {notes.plan.country_code})"
                     f"{' — edited by the user' if notes.plan_edited_by_user else ''}")
    if notes.questions_asked:
        lines.append("- Questions asked and answers given:")
        for record in notes.questions_asked:
            lines.append(f"  - {record.question} -> {record.answer}")
    else:
        lines.append("- No clarifying questions were needed")
    if notes.assumptions:
        lines.append("- Assumptions and fallbacks:")
        for note in notes.assumptions:
            lines.append(f"  - {note}")
    if notes.warnings:
        lines.append("- Warnings from the consistency check:")
        for note in notes.warnings:
            lines.append(f"  - {note}")
    lines.append("")
    lines.append("*Pay figures are posted pay, not measured wages. Only about 14% of US online postings "
                 "disclose any pay, and disclosed ranges skew high in low-wage roles and low in high-wage "
                 "roles, so treat the band as what employers advertise, not what people earn.*")
    return "\n".join(lines)
