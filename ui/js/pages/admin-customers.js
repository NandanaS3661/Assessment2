import { api, esc, toast, when } from "../core.js";

export async function render(el) {
  const [customers, outbox] = await Promise.all([api("/customers"), api("/transactions/outbox", { quiet: true }).catch(() => [])]);
  el.innerHTML = `<div class="grid g-side">
    <div class="card"><div class="card-head"><h3>Customers</h3><span class="badge">${customers.length}</span></div>
    ${customers.length ? `<div class="table-wrap"><table class="t"><thead><tr><th>Name</th><th>Email</th><th>Phone</th><th>PAN</th><th>KYC</th><th>Created</th></tr></thead><tbody>
    ${customers.map((c) => `<tr><td><b>${esc(c.full_name)}</b></td><td class="small">${esc(c.email)}</td><td class="small">${esc(c.phone)}</td><td class="mono small">${esc(c.pan || "–")}</td>
      <td><select class="i" data-id="${c.id}" style="padding:5px 8px;width:auto">${["PENDING", "VERIFIED", "REJECTED"].map((s) => `<option ${s === c.kyc_status ? "selected" : ""}>${s}</option>`).join("")}</select></td>
      <td class="small">${when(c.created_at)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No customers yet.</div>`}</div>
    <div class="card"><div class="card-head"><h3>Event outbox</h3><span class="badge">transaction-service</span></div>
      <p class="small muted" style="margin-top:-6px">Events are saved with the ledger rows, then published to RabbitMQ. Stop RabbitMQ to watch them queue up here and drain when it returns.</p>
      ${outbox.length ? outbox.map((o) => `<div class="act"><div class="ico" style="background:${o.published ? "var(--green-bg)" : "var(--amber-bg)"}">${o.published ? "✓" : "…"}</div>
      <div class="meta"><b class="small mono">${esc(o.routing_key)}</b><span class="tiny muted">${esc(o.event_id.slice(0, 8))} · attempts ${o.attempts} · ${when(o.created_at)}</span></div>
      <span class="badge ${o.published ? "b-green" : "b-amber"}">${o.published ? "published" : "pending"}</span></div>`).join("") : `<div class="empty small">No events yet.</div>`}
      <a class="small" href="http://localhost:15672" target="_blank">RabbitMQ management ↗</a></div></div>`;
  el.querySelectorAll("select[data-id]").forEach((s) => s.onchange = async () => {
    await api(`/customers/${s.dataset.id}/kyc`, { method: "PUT", body: { kyc_status: s.value } }); toast("KYC updated", s.value);
  });
}
