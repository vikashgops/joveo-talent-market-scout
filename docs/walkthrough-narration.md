# Walkthrough narration script

Silent screen recording: `joveo-walkthrough.mp4` (2:01, 1280x720, no audio).
Say the lines below over the video. Timestamps are where each shot starts. Short sentences, normal
speaking pace; if a line runs long, finish the thought and let the next shot catch up rather than
rushing.

---

**0:00 - first page**
This is the Talent Market Scout Agent. You give it a role and a place, and it writes a market brief a
customer success manager can hand to a client. The pill at the top is honest about what is running:
the model is live, and the postings are recorded.

**0:08 - typing the request**
I'll ask for a Data Analyst in Bengaluru. That is a role, a comma and a place, so it reads the request
without a model call and plans the search straight away.

**0:13 - the plan pause**
Then it stops. Nothing is fetched until I approve the plan. Titles to search, the location, how far
back to look, how many postings to aim for. I can edit any of it.

**0:21 - approving, brief appears**
I approve, and it fetches, removes duplicates, reads every posting in batches, and writes the brief.

**0:37 - the numbers**
This is the same brief, opened from the recorded runs so the numbers stay put while I read them.
Every number here is computed in Python, not written by the model. Fifteen postings analysed, fifteen
distinct employers, sixty-seven per cent of them disclose pay.

**0:44 - the pay band**
The pay band is the middle fifty per cent: fourteen lakh sixty-two thousand five hundred to nineteen
lakh. The median is seventeen lakh fifty thousand. Written the way a person would say it, because the
same formatter writes the tables and the prose.

**0:58 - skills**
The skills table counts a skill once per posting and merges spellings, so Postgres and PostgreSQL are
one row. SQL appears in all fifteen postings.

**1:10 - insights**
Each insight carries a confidence tag, the number of postings behind it, and the statistic it rests
on. That is deliberate: a reviewer can check any claim against the postings.

**1:21 - the ambiguous request**
Now a vague one: Engineer, Texas. Engineering could be software or civil, and Texas could mean the
whole state or one city. So the graph pauses and asks two questions.

**1:31 - the clarify pause**
That pause is a real interrupt on a checkpointed thread. When I answer, the same run resumes with the
answers added to its state.

**1:50 - the repo**
Underneath it is one LangGraph state graph. These are the nodes, and these are the two conditional
edges: clarify or skip, and enough postings or broaden and fetch again, twice at most before it
continues and says so.

**1:56 - what is not built**
Two things are not finished, and they are written down in the README. There is no live jobs API key
yet, so the postings are recorded rather than fetched live. And run state is in memory, so on a
serverless host a paused run can be lost. The page detects that and offers a restart instead of
spinning.
