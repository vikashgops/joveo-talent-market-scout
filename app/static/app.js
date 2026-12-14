const STEPS = ["intake", "clarify", "plan", "fetch", "analyse", "brief"];
const $ = (id) => document.getElementById(id);
let runId = null;

// A shared demo can be gated with one token. It arrives as ?k=... on the link, is
// kept in session storage, and is sent as a header on the two calls that cost work.
const ACCESS_KEY = (() => {
  const fromUrl = new URLSearchParams(location.search).get("k");
  if (fromUrl) { try { sessionStorage.setItem("scout-k", fromUrl); } catch (e) {} return fromUrl; }
  try { return sessionStorage.getItem("scout-k") || ""; } catch (e) { return ""; }
})();

function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  if (ACCESS_KEY) headers["X-Demo-Token"] = ACCESS_KEY;
  return headers;
}

async function readJson(response) {
  let body = null;
  try { body = await response.json(); } catch (e) { body = null; }
  if (response.status === 401) throw new Error("this demo needs an access token: open the link that ends with ?k=...");
  if (response.status === 429) throw new Error((body && body.detail) || "the demo is busy; try again in a minute");
  if (!response.ok) throw new Error((body && body.detail) || `request failed (${response.status})`);
  return body;
}

const EXAMPLES = ["Data Analyst, Bengaluru", "Engineer, Texas", "Product Designer, London", "Data Engineer, Pune"];

function esc(text) {
  return String(text == null ? "" : text).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function money(value, currency) {
  if (value == null) return "n/a";
  return `${currency} ${Math.round(value).toLocaleString("en-IN")}`;
}

const STAGE_COPY = {
  new: "Reading the request",
  intake: "Reading the request into role, location and seniority",
  clarify: "Checking whether the request is specific enough",
  planned: "Planning the search",
  fetched: "Filtering and de-duplicating postings",
  analysed: "Reading every posting, in batches",
  done: "Writing the brief",
};

function stageFromSnapshot(snap) {
  const pending = (snap.pending && snap.pending[0] && snap.pending[0].value) || null;
  if (snap.brief) return "brief";
  if (pending && pending.stage === "clarify") return "clarify";
  if (pending && pending.stage === "plan") return "plan";
  if (snap.stage === "analysed" || snap.stage === "done") return "brief";
  if (snap.stage === "fetched" || snap.postings_found > 0) return "analyse";
  if (snap.stage === "planned") return "fetch";
  return "intake";
}

let clock = null;

function beginProgress(label) {
  stopClock();
  const started = Date.now();
  $("spinner").classList.remove("hidden");
  $("status-line").textContent = label;
  $("progress-note").textContent = "A live run reads every posting in batches; on the recorded dataset that takes about ten seconds, and an identical repeat search comes back from cache.";
  const tick = () => {
    const seconds = Math.round((Date.now() - started) / 1000);
    $("elapsed").textContent = seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
    if (seconds === 20) $("progress-note").textContent = "Still working. A batched run on 200 postings takes longer than a small one.";
    if (seconds === 45) $("progress-note").textContent = "Still working. On a free model tier a rate limit can slow this down; the run notes will say if a step fell back.";
  };
  tick();
  clock = setInterval(tick, 1000);
}

function stopClock() {
  if (clock) clearInterval(clock);
  clock = null;
  const spinner = $("spinner");
  if (spinner) spinner.classList.add("hidden");
}

function showError(message) {
  stopClock();
  $("progress-card").classList.remove("hidden");
  $("status-line").innerHTML = `<span class="error">${esc(message)}</span>`;
  $("progress-note").innerHTML = `The run stopped. Nothing was saved. <button class="ghost inline" id="retry">Try again</button>`;
  const retry = $("retry");
  if (retry) retry.addEventListener("click", () => startRun());
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function runLost() {
  stopClock();
  $("progress-card").classList.remove("hidden");
  $("status-line").innerHTML = `<span class="error">This run stopped reporting progress.</span>`;
  $("progress-note").innerHTML = "The demo host can move a run onto a fresh instance, which loses the run it was holding. Nothing is lost on your side: start again, and a repeat of the same search is answered from cache in about a second. <button class=\"primary\" type=\"button\" id=\"retry\">Start again</button>";
  const retry = $("retry");
  if (retry) retry.addEventListener("click", () => { $("progress-card").classList.add("hidden"); startRun(); });
}

async function follow(id, first) {
  let snap = first;
  const started = Date.now();
  let lastStage = snap.stage;
  let lastChange = Date.now();
  while (Date.now() - started < 240000) {
    if (snap.error) { showError(snap.error); return; }
    // A snapshot taken while the graph is mid-flight can still carry the pause
    // the run just left, so only a settled run counts as paused or finished.
    if (!snap.busy && ((snap.pending || []).length || snap.brief)) break;
    $("status-line").textContent = STAGE_COPY[snap.stage] || "Working";
    await sleep(1200);
    const response = await fetch(`/api/runs/${id}`).catch(() => null);
    if (!response) break;
    // 404 means this instance has never heard of the run: its state went with
    // another instance, and polling forever would just look like a slow run.
    if (response.status === 404) { runLost(); return; }
    const next = await response.json().catch(() => null);
    if (!next) break;
    snap = next;
    if (snap.stage !== lastStage) { lastStage = snap.stage; lastChange = Date.now(); }
    if (Date.now() - lastChange > 30000) { runLost(); return; }
    renderStrip(stageFromSnapshot(snap));
  }
  stopClock();
  handleSnapshot(snap);
}

function renderStrip(stage) {
  const activeIndex = STEPS.indexOf(stage);
  $("strip").innerHTML = STEPS.map((step, index) => {
    const cls = index < activeIndex ? "done" : index === activeIndex ? "active" : "";
    return `<div class="step ${cls}"><div class="dot"></div>${step}</div>`;
  }).join("");
}

async function boot() {
  const health = await fetch("/api/health").then((r) => r.json()).catch(() => null);
  if (health) {
    const badges = [];
    const jobs = health.jobs || {};
    const noModel = Boolean(health.llm_stub_reason);
    const modelName = health.llm_model && health.llm_provider !== "stub" ? " · " + esc(health.llm_model) : "";
    // One quiet pill, and it must be true in every combination of the two keys.
    if (noModel && jobs.degraded) {
      badges.push(`<span class="badge warn">no-key demo · stub model, fixture data</span>`);
    } else if (!noModel && jobs.degraded) {
      badges.push(`<span class="badge warn">live model${modelName} · recorded postings</span>`);
    } else if (noModel && !jobs.degraded) {
      badges.push(`<span class="badge warn">live postings · stub model, no model key</span>`);
    } else {
      badges.push(`<span class="badge">live · ${esc(health.llm_provider)}${modelName} · ${esc(jobs.provider || "jobs")}</span>`);
    }
    $("badges").innerHTML = badges.join("");
    renderMode(health);
  }
  $("examples").innerHTML = EXAMPLES.map((example) =>
    `<span class="chip" data-example="${esc(example)}">${esc(example)}</span>`).join("");
  $("examples").addEventListener("click", (event) => {
    const chip = event.target.closest("[data-example]");
    if (chip) { $("request").value = chip.dataset.example; $("request").focus(); }
  });
  loadSamples();
  const params = new URLSearchParams(location.search);
  if (params.get("sample")) { await openSample(params.get("sample")); return; }
  if (params.get("request")) {
    $("request").value = params.get("request");
    if (params.get("auto") === "1") await startRun();
  }
}

function renderMode(health) {
  const jobs = health.jobs || {};
  const noModel = Boolean(health.llm_stub_reason);
  const noJobs = Boolean(jobs.degraded);
  if (!noModel && !noJobs) { $("mode-card").classList.add("hidden"); return; }
  const parts = [];
  if (noModel) parts.push("the model is a deterministic stub, not an LLM");
  if (noJobs) parts.push("postings come from a recorded fixture dataset, not a live job board");
  $("mode-card").classList.remove("hidden");
  const title = noModel && noJobs ? "This is the no-key demo"
    : noModel ? "Live postings, stub model"
    : noJobs ? "Live model, recorded postings"
    : "Everything live";
  const fixed = noModel && noJobs ? "the prose and the postings are fixed"
    : noModel ? "the postings are live and the prose is a fixed stub"
    : "the prose comes from the live model and the postings are recorded";
  $("mode-card").innerHTML = `
    <p class="eyebrow">What you are looking at</p>
    <h2>${title}</h2>
    <p class="hint">Right now ${parts.join(" and ")}. The graph, the statistics, the validator and the
    brief are the real ones: ${fixed}, which is why every number still traces back to a posting you can
    open.</p>
    <p class="hint">With a model key and a jobs key the same code runs live, and the header badge and
    each brief's run notes say which mode produced it.</p>`;
}

async function startRun() {
  const text = $("request").value.trim();
  if (text.length < 3) { $("request").focus(); return; }
  $("start").disabled = true;
  $("brief").classList.add("hidden");
  $("mode-card").classList.add("hidden");
  $("start-card").classList.add("compact");
  $("samples-card").classList.add("hidden");
  $("progress-card").classList.remove("hidden");
  $("pause-card").classList.add("hidden");
  renderStrip("intake");
  beginProgress("Reading the request and planning the search");
  try {
    const response = await fetch("/api/runs", {
      method: "POST", headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ request_text: text }),
    });
    const snap = await readJson(response);
    runId = snap.run_id;
    await follow(runId, snap);
  } catch (error) {
    showError(error.message || "the run could not start");
  } finally {
    $("start").disabled = false;
  }
}

async function resume(payload) {
  if (!runId) return;
  $("pause-card").classList.add("hidden");
  $("progress-card").classList.remove("hidden");
  beginProgress("Fetching postings and reading each one");
  try {
    const response = await fetch(`/api/runs/${runId}/resume`, {
      method: "POST", headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ payload }),
    });
    const snap = await readJson(response);
    await follow(runId, snap);
  } catch (error) {
    showError(error.message || "the run could not continue");
  }
}

function handleSnapshot(snap) {
  stopClock();
  if (snap.error) { showError(snap.error); return; }
  const pending = (snap.pending && snap.pending[0] && snap.pending[0].value) || null;
  renderStrip(stageFromSnapshot(snap));
  if (pending && pending.stage === "clarify") {
    renderClarify(snap, pending);
    return;
  }
  if (pending && pending.stage === "plan") {
    renderPlan(snap, pending);
    return;
  }
  if (snap.brief) {
    $("progress-card").classList.add("hidden");
    $("pause-card").classList.add("hidden");
    renderBrief(snap);
    return;
  }
  $("status-line").textContent = snap.next && snap.next.length ? "Working" : "Finished";
}

function renderClarify(snap, payload) {
  $("progress-card").classList.add("hidden");
  const questions = payload.questions || [];
  $("pause-card").classList.remove("hidden");
  $("pause-card").innerHTML = `
    <p class="eyebrow">Paused for you</p>
    <h2>One thing before I search</h2>
    <p class="hint">${questions.length} question${questions.length === 1 ? "" : "s"}: the search changes a lot depending on the answer.</p>
    <p class="next">Next: you answer, I draft a search plan, and nothing is fetched until you approve it.</p>
    <form id="clarify-form">
      ${questions.map((q, index) => `
        <div class="q">
          <p>${esc(q.question)}</p>
          <small>${esc(q.why_it_matters)}${q.example_answer ? " · e.g. " + esc(q.example_answer) : ""}</small>
          <input type="text" name="${esc(q.id || "q" + (index + 1))}" placeholder="${esc(q.example_answer || "Your answer")}">
        </div>`).join("")}
      <div class="actions">
        <button class="primary" type="submit">Send answers</button>
        <button class="ghost" type="button" id="skip">Search anyway</button>
      </div>
    </form>`;
  $("clarify-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const data = new FormData(event.target);
    const answers = {};
    for (const [key, value] of data.entries()) if (String(value).trim()) answers[key] = String(value).trim();
    resume({ answers });
  });
  $("skip").addEventListener("click", () => resume({ answers: {} }));
}

function renderPlan(snap, payload) {
  $("progress-card").classList.add("hidden");
  const plan = payload.plan || {};
  $("pause-card").classList.remove("hidden");
  $("pause-card").innerHTML = `
    <p class="eyebrow">Paused for you</p>
    <h2>Approve the search plan</h2>
    <p class="hint">Nothing is fetched until you approve. Edit anything that looks wrong.</p>
    ${snap.plan_cached ? `<p class="hint cached-note">This plan is reused from an identical search a moment ago, so no model call was made to plan it again.</p>` : ""}
    <p class="next">Next: I fetch postings, read every one in batches, and write the brief. On the recorded dataset that takes about ten seconds; an identical search within ten minutes comes back from cache.</p>
    <form id="plan-form">
      <div class="plan-grid">
        <div class="full">
          <label>Titles to search (comma separated)</label>
          <input type="text" name="titles" value="${esc((plan.title_variants || []).join(", "))}">
        </div>
        <div>
          <label>Location</label>
          <input type="text" name="location" value="${esc(plan.location || "")}">
        </div>
        <div>
          <label>Days back</label>
          <input type="text" name="days" value="${esc(plan.date_range_days || 30)}">
        </div>
        <div>
          <label>Target postings</label>
          <input type="text" name="target" value="${esc(plan.target_postings || 15)}">
        </div>
        <div>
          <label>Country</label>
          <input type="text" name="country" value="${esc(plan.country_code || "in")}">
        </div>
      </div>
      <div class="actions">
        <button class="primary" type="submit">Approve and fetch</button>
        <button class="ghost" type="button" id="reject">Change the plan</button>
      </div>
    </form>`;
  $("plan-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const data = new FormData(event.target);
    const edited = {
      title_variants: String(data.get("titles") || "").split(",").map((t) => t.trim()).filter(Boolean),
      location: String(data.get("location") || "").trim(),
      country_code: String(data.get("country") || "in").trim().toLowerCase(),
      date_range_days: parseInt(data.get("days"), 10) || 30,
      target_postings: parseInt(data.get("target"), 10) || 15,
      rationale: plan.rationale || "approved by the user",
    };
    resume({ approved: true, plan: edited });
  });
  $("reject").addEventListener("click", () => resume({ approved: false }));
}

function cacheAge(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  if (s < 90) return `${s} seconds`;
  const m = Math.round(s / 60);
  return m === 1 ? "a minute" : `${m} minutes`;
}

function renderBrief(snap) {
  const brief = snap.brief;
  const volume = brief.volume || {};
  const comp = brief.compensation || {};
  const band = comp.median && comp.postings_disclosed >= 5
    ? `${money(comp.p25, comp.currency)} \u2013 ${money(comp.p75, comp.currency)}`
    : "not published";
  const skills = (brief.skills || []).slice(0, 10);
  const maxCount = Math.max(1, ...skills.map((s) => s.postings));
  const notes = brief.run_notes || {};
  const failures = (notes.model_failures || []).length;

  $("brief").classList.remove("hidden");
  // The brief is the payload; the example chips only push it down the page.
  $("start-card").classList.add("compact");
  $("brief").innerHTML = `
    <section class="card">
      <p class="eyebrow">Market brief</p>
      <div class="brief-head">
        <h2>${esc(brief.request.role)} in ${esc(brief.request.location)}</h2>
        <p>${volume.postings_analysed} postings analysed from ${volume.postings_discovered} fetched \u00b7 source ${esc(notes.provider || "")}</p>
      </div>
      <p class="summary">${esc(brief.summary)}</p>
      ${snap.cached ? `<p class="hint cached-note">From cache: an identical search ran ${cacheAge(snap.cached.age_seconds)} ago and this is that brief, returned without another run.</p>` : ""}
      <div class="kpis">
        <div class="kpi"><div class="v">${volume.postings_analysed}</div><div class="k">postings</div></div>
        <div class="kpi"><div class="v">${volume.distinct_employers}</div><div class="k">employers</div></div>
        <div class="kpi"><div class="v">${Math.round((comp.share_disclosed || 0) * 100)}%</div><div class="k">disclose pay</div></div>
        <div class="kpi"><div class="v word">${esc(brief.hiring_outlook)}</div><div class="k">outlook</div></div>
      </div>
      <p class="hint">${esc(brief.outlook_reason)}</p>
      ${failures ? `
        <div class="banner">
          <strong>Degraded run.</strong> The live model failed ${failures} time(s);
          those steps used the deterministic fallback. Details in Run notes.
        </div>` : ""}
      <div class="actions">
        <a class="chip" href="/api/runs/${runId}/brief.md" target="_blank" rel="noopener">Download Markdown</a>
        <a class="chip" href="/api/runs/${runId}/brief.json" target="_blank" rel="noopener">Download JSON</a>
        <button class="ghost" onclick="location.reload()">New search</button>
      </div>
    </section>

    <section class="card">
      <h3>Pay</h3>
      ${comp.postings_disclosed
        ? `<div class="table-scroll"><table class="pay">
        <tr><th>Band (p25 \u2013 p75)</th><td class="num">${band === "not published" ? '<span class="muted-value">not published</span>' : band}</td></tr>
        <tr><th>Median</th><td class="num">${comp.median ? money(comp.median, comp.currency) : '<span class="muted-value">n/a</span>'}</td></tr>
        <tr><th>Disclosed</th><td class="num">${comp.postings_disclosed} of ${comp.postings_total}</td></tr>
      </table></div>`
        : `<p class="finding">No pay was published in any of the ${comp.postings_total} postings in this search.
           That is the finding, not a gap in the data: in this market employers are not posting pay, so this
           brief will not print a band rather than estimate one.</p>
           <p class="hint">Disclosure share: 0 of ${comp.postings_total} postings.</p>`}
      ${comp.note ? `<p class="hint">${esc(comp.note)}</p>` : ""}
    </section>

    <section class="card">
      <h3>Skills in demand</h3>
      <div class="table-scroll"><table class="skills">
        ${skills.map((s) => `<tr>
          <td>${esc(s.skill)}</td>
          <td class="bar-cell"><div class="bar"><span style="width:${Math.round((s.postings / maxCount) * 100)}%"></span></div></td>
          <td class="num">${s.postings}</td>
          <td class="num">${Math.round(s.share * 100)}%</td>
        </tr>`).join("") || `<tr><td>No skill met the reporting floor.</td></tr>`}
      </table></div>
    </section>

    <section class="card">
      <h3>Insights</h3>
      ${(brief.insights || []).map((insight) => `
        <div class="insight ${esc(insight.confidence)}">
          <div class="tagrow"><span class="conf ${esc(insight.confidence)}">${esc(insight.confidence)}</span>
          <span class="evidence">${insight.evidence_count} postings \u00b7 ${esc(insight.basis)}</span></div>
          <div>${esc(insight.claim)}</div>
          <div class="evidence">${esc(insight.confidence_reason)}</div>
        </div>`).join("")}
    </section>

    <section class="card">
      <h3>Recommendations</h3>
      <ul class="recs">
        <li><b>Job title to advertise</b>${esc(brief.recommendations.title)}</li>
        <li><b>Salary band</b>${esc(brief.recommendations.salary_band)}</li>
        <li><b>Lead the job description with</b>${esc((brief.recommendations.skills || []).join(", "))}</li>
      </ul>
    </section>

    <section class="card">
      <h3>Top employers</h3>
      <div class="table-scroll"><table class="employers">${(volume.top_employers || []).map((row) =>
        `<tr><td>${esc(row.company)}</td><td class="num">${row.postings}</td></tr>`).join("")}</table></div>
    </section>

    <section class="card">
      <details>
        <summary>Run notes (${(notes.warnings || []).length} warnings)</summary>
        <ul>
          <li>Discovered ${notes.postings_discovered}, analysed ${notes.postings_analysed}, broaden attempts ${notes.broaden_attempts}</li>
          ${(notes.questions_asked || []).map((q) => `<li>${esc(q.question)} \u2192 ${esc(q.answer)}</li>`).join("")}
          ${(notes.retrieval && notes.retrieval.retriever)
            ? `<li>Retrieval: ${esc(notes.retrieval.retriever)}, ${notes.retrieval.passages} passages from ${notes.retrieval.corpus_chunks} chunks, top score ${notes.retrieval.top_score}</li>`
            : ""}
          ${(notes.assumptions || []).map((a) => `<li>${esc(a)}</li>`).join("")}
          ${(notes.warnings || []).map((w) => `<li>${esc(w)}</li>`).join("")}
        </ul>
      </details>
    </section>`;
  $("samples-card").classList.remove("hidden");
}

async function loadSamples() {
  const data = await fetch("/api/samples").then((r) => r.json()).catch(() => ({ samples: [] }));
  $("samples-card").classList.remove("hidden");
  if (!data.samples || !data.samples.length) {
    $("samples").innerHTML = `<p class="hint">No sample runs in the repo yet. Run a search above and its brief appears here.</p>`;
    return;
  }
  $("samples").innerHTML = data.samples.map((sample) => `
    <div class="sample">
      <div class="sample-main">
        <strong>${esc(sample.request.role)} in ${esc(sample.request.location)}</strong>
        <span class="hint">${sample.postings} postings · ${esc(sample.outlook || "")}</span>
      </div>
      <button data-sample="${esc(sample.name)}">Open brief</button>
    </div>`).join("");
  $("samples").addEventListener("click", (event) => {
    const button = event.target.closest("[data-sample]");
    if (button) openSample(button.dataset.sample);
  });
}

async function openSample(name) {
  let sample;
  try {
    const response = await fetch(`/api/samples/${name}`);
    if (!response.ok) throw new Error(`that sample could not be loaded (${response.status})`);
    sample = await response.json();
  } catch (error) {
    showError(error.message || "that sample could not be loaded");
    return;
  }
  runId = null;
  $("progress-card").classList.add("hidden");
  $("pause-card").classList.add("hidden");
  renderBrief({ brief: sample.brief, brief_markdown: sample.brief_markdown });
  $("brief").querySelector(".actions")?.remove();
}

$("start").addEventListener("click", startRun);
$("request").addEventListener("keydown", (event) => { if (event.key === "Enter") startRun(); });
boot();
