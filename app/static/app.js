const STEPS = ["intake", "clarify", "plan", "fetch", "analyse", "brief"];
const $ = (id) => document.getElementById(id);
let runId = null;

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

function stageFromSnapshot(snap) {
  const pending = (snap.pending && snap.pending[0] && snap.pending[0].value) || null;
  if (snap.brief) return "brief";
  if (pending && pending.stage === "clarify") return "clarify";
  if (pending && pending.stage === "plan") return "plan";
  if (snap.postings_found > 0) return "analyse";
  return "fetch";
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
    badges.push(`<span class="badge">data: ${esc(jobs.provider || "unknown")}</span>`);
    if (jobs.degraded) badges.push(`<span class="badge warn">offline fixture data</span>`);
    badges.push(`<span class="badge">model: ${esc(health.llm_provider)}${health.llm_model && health.llm_provider !== "stub" ? " · " + esc(health.llm_model) : ""}</span>`);
    if (health.llm_stub_reason) badges.push(`<span class="badge warn">stub model, no API key</span>`);
    $("badges").innerHTML = badges.join("");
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

async function startRun() {
  const text = $("request").value.trim();
  if (text.length < 3) { $("request").focus(); return; }
  $("start").disabled = true;
  $("brief").classList.add("hidden");
  $("samples-card").classList.add("hidden");
  $("progress-card").classList.remove("hidden");
  $("pause-card").classList.add("hidden");
  renderStrip("intake");
  $("status-line").textContent = "Reading the request and planning the search…";
  try {
    const response = await fetch("/api/runs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ request_text: text }),
    });
    const snap = await response.json();
    if (!response.ok) throw new Error(snap.detail || "run failed");
    runId = snap.run_id;
    handleSnapshot(snap);
  } catch (error) {
    $("status-line").innerHTML = `<span class="error">${esc(error.message)}</span>`;
  } finally {
    $("start").disabled = false;
  }
}

async function resume(payload) {
  if (!runId) return;
  $("pause-card").classList.add("hidden");
  $("progress-card").classList.remove("hidden");
  $("status-line").textContent = "Continuing…";
  try {
    const response = await fetch(`/api/runs/${runId}/resume`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload }),
    });
    const snap = await response.json();
    if (!response.ok) throw new Error(snap.detail || "resume failed");
    handleSnapshot(snap);
  } catch (error) {
    $("status-line").innerHTML = `<span class="error">${esc(error.message)}</span>`;
  }
}

function handleSnapshot(snap) {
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
  $("status-line").textContent = snap.next && snap.next.length ? "Working…" : "Finished.";
}

function renderClarify(snap, payload) {
  $("progress-card").classList.add("hidden");
  const questions = payload.questions || [];
  $("pause-card").classList.remove("hidden");
  $("pause-card").innerHTML = `
    <h2>One thing before I search</h2>
    <p class="hint">${questions.length} question${questions.length === 1 ? "" : "s"} — the search changes a lot depending on the answer.</p>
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
    <h2>Approve the search plan</h2>
    <p class="hint">Nothing is fetched until you approve. Edit anything that looks wrong.</p>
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
          <input type="text" name="target" value="${esc(plan.target_postings || 60)}">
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
      target_postings: parseInt(data.get("target"), 10) || 60,
      rationale: plan.rationale || "approved by the user",
    };
    resume({ approved: true, plan: edited });
  });
  $("reject").addEventListener("click", () => resume({ approved: false }));
}

function renderBrief(snap) {
  const brief = snap.brief;
  const volume = brief.volume || {};
  const comp = brief.compensation || {};
  const band = comp.median && comp.postings_disclosed >= 5
    ? `${money(comp.p25, comp.currency)} – ${money(comp.p75, comp.currency)}`
    : "not published";
  const skills = (brief.skills || []).slice(0, 10);
  const maxCount = Math.max(1, ...skills.map((s) => s.postings));
  const notes = brief.run_notes || {};

  $("brief").classList.remove("hidden");
  $("brief").innerHTML = `
    <div class="card">
      <div class="brief-head">
        <h2>${esc(brief.request.role)} in ${esc(brief.request.location)}</h2>
        <p>${volume.postings_analysed} postings analysed from ${volume.postings_discovered} fetched · source ${esc(notes.provider || "")}</p>
      </div>
      <p class="summary">${esc(brief.summary)}</p>
      <div class="kpis">
        <div class="kpi"><div class="v">${volume.postings_analysed}</div><div class="k">postings</div></div>
        <div class="kpi"><div class="v">${volume.distinct_employers}</div><div class="k">employers</div></div>
        <div class="kpi"><div class="v">${Math.round((comp.share_disclosed || 0) * 100)}%</div><div class="k">disclose pay</div></div>
        <div class="kpi"><div class="v">${esc(brief.hiring_outlook)}</div><div class="k">outlook</div></div>
      </div>
      <p class="hint">${esc(brief.outlook_reason)}</p>

      <h3>Pay</h3>
      <table>
        <tr><th>Band (p25 – p75)</th><td class="num">${band}</td></tr>
        <tr><th>Median</th><td class="num">${comp.median ? money(comp.median, comp.currency) : "n/a"}</td></tr>
        <tr><th>Disclosed</th><td class="num">${comp.postings_disclosed} of ${comp.postings_total}</td></tr>
      </table>
      ${comp.note ? `<p class="hint">${esc(comp.note)}</p>` : ""}

      <h3>Skills in demand</h3>
      <table>
        ${skills.map((s) => `<tr>
          <td>${esc(s.skill)}</td>
          <td style="width:38%"><div class="bar"><span style="width:${Math.round((s.postings / maxCount) * 100)}%"></span></div></td>
          <td class="num">${s.postings}</td>
          <td class="num">${Math.round(s.share * 100)}%</td>
        </tr>`).join("") || `<tr><td>No skill met the reporting floor.</td></tr>`}
      </table>

      <h3>Insights</h3>
      ${(brief.insights || []).map((insight) => `
        <div class="insight ${esc(insight.confidence)}">
          <div class="tagrow"><span class="conf ${esc(insight.confidence)}">${esc(insight.confidence)}</span>
          <span class="evidence">${insight.evidence_count} postings · ${esc(insight.basis)}</span></div>
          <div>${esc(insight.claim)}</div>
          <div class="evidence">${esc(insight.confidence_reason)}</div>
        </div>`).join("")}

      <h3>Recommendations</h3>
      <ul class="recs">
        <li><b>Job title to advertise</b>${esc(brief.recommendations.title)}</li>
        <li><b>Salary band</b>${esc(brief.recommendations.salary_band)}</li>
        <li><b>Lead the job description with</b>${esc((brief.recommendations.skills || []).join(", "))}</li>
      </ul>

      <h3>Top employers</h3>
      <table>${(volume.top_employers || []).map((row) =>
        `<tr><td>${esc(row.company)}</td><td class="num">${row.postings}</td></tr>`).join("")}</table>

      <details>
        <summary>Run notes (${(notes.warnings || []).length} warnings)</summary>
        <ul>
          <li>Discovered ${notes.postings_discovered}, analysed ${notes.postings_analysed}, broaden attempts ${notes.broaden_attempts}</li>
          ${(notes.questions_asked || []).map((q) => `<li>${esc(q.question)} → ${esc(q.answer)}</li>`).join("")}
          ${(notes.assumptions || []).map((a) => `<li>${esc(a)}</li>`).join("")}
          ${(notes.warnings || []).map((w) => `<li>${esc(w)}</li>`).join("")}
        </ul>
      </details>

      <div class="actions">
        <a class="chip" href="/api/runs/${runId}/brief.md" target="_blank" rel="noopener">Download Markdown</a>
        <a class="chip" href="/api/runs/${runId}/brief.json" target="_blank" rel="noopener">Download JSON</a>
        <button class="ghost" onclick="location.reload()">New search</button>
      </div>
    </div>`;
  $("samples-card").classList.remove("hidden");
}

async function loadSamples() {
  const data = await fetch("/api/samples").then((r) => r.json()).catch(() => ({ samples: [] }));
  if (!data.samples || !data.samples.length) return;
  $("samples-card").classList.remove("hidden");
  $("samples").innerHTML = data.samples.map((sample) => `
    <div class="sample">
      <div>
        <strong>${esc(sample.request.role)} in ${esc(sample.request.location)}</strong>
        <div class="hint">${sample.postings} postings · ${esc(sample.outlook || "")}</div>
      </div>
      <button data-sample="${esc(sample.name)}">Open</button>
    </div>`).join("");
  $("samples").addEventListener("click", (event) => {
    const button = event.target.closest("[data-sample]");
    if (button) openSample(button.dataset.sample);
  });
}

async function openSample(name) {
  const sample = await fetch(`/api/samples/${name}`).then((r) => r.json());
  runId = null;
  $("progress-card").classList.add("hidden");
  $("pause-card").classList.add("hidden");
  renderBrief({ brief: sample.brief, brief_markdown: sample.brief_markdown });
  $("brief").querySelector(".actions")?.remove();
}

$("start").addEventListener("click", startRun);
$("request").addEventListener("keydown", (event) => { if (event.key === "Enter") startRun(); });
boot();
