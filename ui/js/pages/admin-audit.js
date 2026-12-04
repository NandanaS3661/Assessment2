import { $, api, download, esc, modal, num, usd, when } from "../core.js";

const OUT = ["", "answered", "not_found", "blocked_injection", "refused_scope", "refused_advice", "escalated", "rate_limited",
  "content_filtered", "tool_denied", "ungrounded_blocked", "llm_error", "n/a"];
const cls = (o) => ({ answered: "b-green", not_found: "b-amber", blocked_injection: "b-red", refused_scope: "b-red", refused_advice: "b-red",
  escalated: "b-violet", rate_limited: "b-amber", tool_denied: "b-red" }[o] || "");

export async function render(el) {
  el.innerHTML = `<div class="card">
    <div class="card-head"><h3>Audit trail</h3><span class="badge">ai-assistant-service · SQLite + JSONL</span><div class="spacer"></div>
      <select class="i" id="outcome" style="width:200px">${OUT.map((o) => `<option value="${o}">${o || "All outcomes"}</option>`).join("")}</select>
      <button class="btn btn-ghost btn-sm" id="ref">↻</button><button class="btn btn-ghost btn-sm" id="exp">⬇ JSON sample</button></div>
    <p class="small muted" style="margin-top:-6px">Each row: timestamp, user, correlation ID, prompt template version, model deployment, token counts, retrieved sources and guardrail outcome. Questions are stored <b>masked</b> - no raw PII.</p>
    <div id="tbl"></div></div>`;
  let rows = [];
  const load = async () => {
    rows = await api(`/ai/audit?limit=200${$("#outcome").value ? `&outcome=${$("#outcome").value}` : ""}`);
    $("#tbl").innerHTML = rows.length ? `<div class="table-wrap" style="max-height:640px"><table class="t"><thead><tr><th>Time</th><th>Use case</th><th>Outcome</th><th>Masked question</th>
      <th>Template</th><th class="num">Tokens</th><th class="num">Cost</th><th>Sources</th><th></th></tr></thead><tbody>
      ${rows.map((r, i) => `<tr><td class="small">${when(r.ts)}<div class="tiny muted mono">${esc((r.user_id || "").slice(0, 8))}</div></td><td class="small">${esc(r.use_case)}</td>
        <td><span class="badge ${cls(r.guardrail_outcome)}">${esc(r.guardrail_outcome)}</span>${r.escalated ? ' <span class="badge b-violet">escalated</span>' : ""}</td>
        <td class="small" style="max-width:320px">${esc(r.masked_question)}</td><td class="tiny mono">${esc(r.prompt_template || "–")}<br>v${esc(r.prompt_version || "–")}</td>
        <td class="num small">${num(r.total_tokens)}${r.embedding_tokens ? `<div class="tiny muted">+${num(r.embedding_tokens)} emb</div>` : ""}</td><td class="num small">${usd(r.est_cost_usd, 5)}</td>
        <td class="tiny">${(Array.isArray(r.retrieved_sources) ? r.retrieved_sources : []).slice(0, 3).map((s) => `${esc(s.doc || s.doc_name)} p.${s.page}`).join("<br>")}</td>
        <td><button class="btn btn-ghost btn-sm" data-i="${i}">{ }</button></td></tr>`).join("")}</tbody></table></div>`
      : `<div class="empty">No audit records yet. Ask the assistant something.</div>`;
    $("#tbl").querySelectorAll("[data-i]").forEach((b) => b.onclick = () => modal("Audit record", `<pre class="json">${esc(JSON.stringify(rows[+b.dataset.i], null, 2))}</pre>`, { wide: true }));
  };
  $("#outcome").onchange = load; $("#ref").onclick = load;
  $("#exp").onclick = () => download("audit-log-sample.json", JSON.stringify(rows.slice(0, 25), null, 2), "application/json");
  await load();
}
