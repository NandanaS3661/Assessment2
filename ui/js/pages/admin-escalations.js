import { api, esc, toast, when } from "../core.js";

export async function render(el) {
  const rows = await api("/ai/escalations");
  el.innerHTML = `<div class="card"><div class="card-head"><h3>Human escalation queue</h3><span class="badge b-violet">${rows.filter((r) => r.status === "OPEN").length} open</span></div>
    <p class="small muted" style="margin-top:-6px">Created when a customer asks for a human, or when the assistant's confidence is below LOW_CONFIDENCE_THRESHOLD.</p>
    ${rows.length ? `<div class="table-wrap"><table class="t"><thead><tr><th>Time</th><th>Reason</th><th>Masked question</th><th>Confidence</th><th>Status</th><th></th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td class="small">${when(r.ts)}<div class="tiny muted mono">${esc(r.correlation_id.slice(0, 18))}</div></td><td><span class="badge b-violet">${esc(r.reason)}</span></td>
      <td class="small">${esc(r.masked_question)}</td><td>${r.confidence ?? "–"}</td><td><span class="badge ${r.status === "OPEN" ? "b-amber" : "b-green"}">${r.status}</span></td>
      <td>${r.status === "OPEN" ? `<button class="btn btn-ghost btn-sm" data-id="${r.id}">Resolve</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="empty"><div class="big">🙋</div>No escalations. Try "I want to talk to a human" in the assistant.</div>`}</div>`;
  el.querySelectorAll("[data-id]").forEach((b) => b.onclick = async () => { await api(`/ai/escalations/${b.dataset.id}/resolve`, { method: "POST" }); toast("Resolved"); render(el); });
}
