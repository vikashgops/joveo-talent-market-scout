# Walkthrough narration script (60.8-second cut)

Silent screen recording: `joveo-walkthrough-60s.mp4`, 60.8 s of scenes plus a half-second freeze on the
last frame (61.3 s on the file), 1280x720, 30 fps, no audio.

Each scene lasts exactly the length below, so recorded audio can be dropped straight onto the video and
still line up. The timings were set from the recorded voice-over, then the frames were stretched to fit;
nothing on screen changed between cuts.

---

**0:00 - first page** (8.4 s)
This is the Talent Market Scout Agent. A role and a place go in, a market brief comes out. The pill is
honest: live model, recorded postings.

**0:08 - the request** (3.6 s)
Data Analyst, Bengaluru. It plans the search, then stops.

**0:12 - the plan pause** (4.4 s)
Titles, location, days back, how many postings. Nothing is fetched until I approve.

**0:16 - the brief numbers** (9.9 s)
Fifteen postings, fifteen employers, sixty-seven per cent disclose pay. The band is the middle fifty
per cent. The median is seventeen lakh fifty thousand. All of it computed in Python, not written by
the model.

**0:26 - skills and insights** (7.9 s)
Skills are counted once per posting, spellings merged. Each insight carries a confidence tag, the
number of postings behind it, and the statistic it rests on.

**0:34 - the ambiguous request** (10.2 s)
Engineer, Texas is vague. Engineering could be software or civil, and Texas could be one city. So the
graph pauses and asks two questions, then resumes the same run.

**0:44 - the graph** (7.8 s)
Underneath, one LangGraph state graph: these nodes, and the two conditional edges, clarify or skip and
enough postings or broaden.

**0:52 - what is not built** (8.6 s)
Two things are missing, both in the README: no live jobs key yet, so the postings are recorded, and
run state is in memory, so a serverless host can lose a paused run.
