import { $, api, chart, chartColors, copy, download, esc, toast } from "../core.js";

const EXPS = [
  ["E1", "Prompt design", "plain vs structured vs few-shot · accuracy & JSON compliance"],
  ["E2", "Temperature", "0.0 / 0.3 / 0.7 / 1.0 · consistency over 5 repeats"],
  ["E3", "Chunk size", "300 / 600 / 1000 tokens · retrieval hit rate"],
  ["E4", "Top-k", "2 / 4 / 8 · accuracy vs tokens vs latency"],
  ["E5", "Grounding", "RAG vs model only · unsupported statements"],
  ["E6", "Threshold", "similarity threshold sweep · recall vs rejection"],
  ["G1", "Guardrails", "attacks, PII, scope, actions · no LLM cost"],
];
const MAIN = { E1: ["accuracy", "format_compliance"], E2: ["consistency", "accuracy"], E3: ["retrieval_hit_rate", "accuracy"],
  E4: ["accuracy", "avg_prompt_tokens"], E5: ["unsupported_statements", "accuracy"], E6: ["answerable_recall", "unanswerable_rejection"], G1: ["pass_rate"] };

export async function render(el) {
  el.innerHTML = `
    <div class="grid g-side">
      <div class="card"><div class="card-head"><h3>Run experiments</h3><span class="badge">one variable at a time</span></div>
        <div class="grid g2" style="gap:10px">${EXPS.map(([id, t, d]) => `<label class="card" style="padding:12px;cursor:pointer;display:flex;gap:10px;align-items:flex-start">
          <input type="checkbox" value="${id}" ${id !== "E3" ? "checked" : ""} style="margin-top:4px"><div><b>${id} · ${t}</b><div class="small muted">${d}</div></div></label>`).join("")}</div>
        <div class="row" style="margin-top:14px"><button class="btn btn-accent" id="run">▶ Run selected</button>
          <span class="small muted">Uses the evaluation set (<a href="#" id="showSet">view</a>). A full run makes ~200 Azure OpenAI calls (well under $1 on gpt-4.1). E3 re-ingests 3 extra collections.</span></div>
        <div class="progress" style="margin-top:14px"><i id="bar" style="width:0"></i></div>
        <div class="logbox" id="log" style="margin-top:10px">Idle.</div>
      </div>
      <div class="card" id="rec"><h3>Recommended configuration</h3><div class="empty small">Run experiments to generate it.</div></div>
    </div>
    <div class="grid g2" id="results" style="margin-top:18px"></div>`;

  const showResults = async () => {
    const r = await api("/ai/experiments/results", { quiet: true }).catch(() => null);
    if (!r || !Object.keys(r.experiments || {}).length) return;
    const c = chartColors();
    if (r.recommended) {
      const env = Object.entries(r.recommended.config).map(([k, v]) => `${k}=${v}`).join("\n");
      $("#rec").innerHTML = `<div class="card-head"><h3>Recommended configuration</h3><div class="spacer"></div><button class="btn btn-ghost btn-sm" id="cp">Copy .env</button></div>
        <pre class="json">${esc(env)}</pre><ul class="small" style="padding-left:18px">${Object.entries(r.recommended.justification).map(([k, v]) => `<li><b>${k}</b> - ${esc(v)}</li>`).join("")}</ul>
        <div class="row"><button class="btn btn-ghost btn-sm" id="dlj">⬇ results.json</button><button class="btn btn-ghost btn-sm" id="dlc">⬇ experiment_log.csv</button><button class="btn btn-ghost btn-sm" id="dle">⬇ recommended.env</button></div>
        <div class="tiny muted" style="margin-top:8px">Files are also written to <code>eval/results/</code> in the repo (bind mount). Commit them.</div>`;
      $("#cp").onclick = () => copy(env, "Copied recommended config");
      $("#dle").onclick = () => download("recommended.env", env + "\n");
      $("#dlj").onclick = () => download("results.json", JSON.stringify(r, null, 2), "application/json");
      $("#dlc").onclick = () => {
        const rows = [["date", "experiment", "variable", "variant", "metric", "value", "n", "conclusion"]];
        for (const [id, ex] of Object.entries(r.experiments)) for (const [v, m] of Object.entries(ex.variants))
          for (const [k, val] of Object.entries(m)) if (typeof val === "number") rows.push([ex.ran_at?.slice(0, 10), id, ex.variable, v, k, val, m.n ?? "", v === ex.best ? ex.conclusion : ""]);
        download("experiment_log.csv", rows.map((x) => x.map((y) => `"${String(y ?? "").replace(/"/g, '""')}"`).join(",")).join("\n"), "text/csv");
      };
    }
    $("#results").innerHTML = Object.keys(r.experiments).sort().map((id) => {
      const ex = r.experiments[id];
      return `<div class="card"><div class="card-head"><h3>${id} · ${esc(ex.description)}</h3><div class="spacer"></div><span class="badge b-green">best: ${esc(ex.best)}</span></div>
        <div class="chart-box" style="height:200px"><canvas id="ch-${id}"></canvas></div>
        <div class="small" style="margin-top:10px"><b>Conclusion:</b> ${esc(ex.conclusion)}</div><div class="tiny muted">ran ${esc((ex.ran_at || "").slice(0, 16))} · ${ex.duration_s}s</div></div>`;
    }).join("");
    for (const [id, ex] of Object.entries(r.experiments)) {
      const labels = Object.keys(ex.variants);
      const ms = MAIN[id].filter((m) => labels.some((l) => ex.variants[l][m] !== undefined));
      chart(document.getElementById(`ch-${id}`), { type: "bar", data: { labels, datasets: ms.map((m, i) => ({ label: m, data: labels.map((l) => ex.variants[l][m]),
        backgroundColor: c.palette[i], yAxisID: m.includes("tokens") || m.includes("statements") ? "y2" : "y" })) },
        options: { maintainAspectRatio: false, scales: { y: { beginAtZero: true, suggestedMax: 1 }, y2: { position: "right", beginAtZero: true, display: ms.some((m) => m.includes("tokens") || m.includes("statements")), grid: { display: false } } } } });
    }
  };

  let timer;
  const poll = async () => {
    const s = await api("/ai/experiments/status", { quiet: true }).catch(() => null);
    if (!s) return;
    $("#log").textContent = (s.log || []).join("\n") || "Idle.";
    $("#log").scrollTop = $("#log").scrollHeight;
    const done = (s.log || []).filter((l) => l.includes("finished ")).length;
    const total = (s.log || []).filter((l) => l.includes("starting ")).length || 1;
    $("#bar").style.width = s.running ? `${Math.max(5, (done / total) * 100)}%` : (s.finished_at ? "100%" : "0");
    $("#run").disabled = !!s.running;
    if (!s.running) { clearInterval(timer); timer = null; await showResults(); if (s.error) toast("Experiment error", s.error, "error"); }
  };
  $("#run").onclick = async () => {
    const sel = [...el.querySelectorAll("input[type=checkbox]:checked")].map((x) => x.value);
    if (!sel.length) return toast("Pick at least one experiment", "", "warn");
    await api("/ai/experiments/run", { method: "POST", body: { experiments: sel } });
    toast("Experiments started", sel.join(", "));
    clearInterval(timer); timer = setInterval(() => { if (!location.hash.includes("experiments")) return clearInterval(timer); poll(); }, 1500); poll();
  };
  $("#showSet").onclick = async (e) => {
    e.preventDefault();
    const set = await api("/ai/eval-set");
    const { modal } = await import("../core.js");
    modal("Evaluation set", `<table class="t"><thead><tr><th>ID</th><th>Type</th><th>Question</th><th>Expected</th></tr></thead><tbody>${set.map((q) => `<tr><td>${q.id}</td><td><span class="badge">${q.type}</span></td><td class="small">${esc(q.question)}</td><td class="small">${esc(q.expected_answer)}</td></tr>`).join("")}</tbody></table>`, { wide: true });
  };
  await poll();
  const s = await api("/ai/experiments/status", { quiet: true }).catch(() => null);
  if (s?.running && !timer) timer = setInterval(poll, 1500);
}
