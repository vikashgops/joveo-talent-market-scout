# Walkthrough narration script (93-second cut)

Silent screen recording: `joveo-walkthrough.mp4`, 1:33, 1280x720, no audio.
Timestamps are where each shot starts. Short sentences, normal pace; the video is cut to the sentence,
not the other way round.

---

**0:00 - first page**
This is the Talent Market Scout Agent. A role and a place go in, a market brief comes out. The pill is
honest: live model, recorded postings.

**0:08 - the request**
Data Analyst, Bengaluru. It plans the search, then stops.

**0:14 - the plan pause**
Titles, location, days back, how many postings. Nothing is fetched until I approve.

**0:23 - the brief**
Fifteen postings, fifteen employers, sixty-seven per cent disclose pay. The band is the middle fifty
per cent. The median is seventeen lakh fifty thousand. All of it computed in Python, not written by
the model.

**0:40 - skills and insights**
Skills are counted once per posting, spellings merged. Each insight carries a confidence tag, the
number of postings behind it, and the statistic it rests on.

**0:58 - the ambiguous request**
Engineer, Texas is vague. Engineering could be software or civil, and Texas could be one city. So the
graph pauses and asks two questions, then resumes the same run.

**1:21 - the graph**
Underneath, one LangGraph state graph: these nodes, and the two conditional edges, clarify or skip and
enough postings or broaden.

**1:26 - what is not built**
Two things are missing, both in the README: no live jobs key yet, so the postings are recorded, and
run state is in memory, so a serverless host can lose a paused run.
