import { $, api, esc } from "../core.js";

const DESC = { "api-gateway": "Routing, JWT validation, rate limiting", auth: "Users, login, JWT (authdb)", customer: "Profiles & KYC (customerdb)",
  account: "Accounts & balances (accountdb)", transaction: "Money movement, statements, outbox (transactiondb)", notification: "Event consumer (SQLite + log)",
  document: "Policy documents (Azure Blob Storage)", ai: "RAG, tools, guardrails, audit (Qdrant + SQLite)" };

export async function render(el) {
  const draw = async () => {
    const h = await api("/health/all");
    el.innerHTML = `<div class="card" style="margin-bottom:18px"><div class="row"><span class="led ${h.status}" style="width:14px;height:14px;border-radius:50%"></span>
      <b style="font-size:17px">System ${h.status}</b><span class="muted small">auto-refreshing every 5 s · from api-gateway /health/all</span><div style="flex:1"></div>
      <a class="btn btn-ghost btn-sm" href="http://localhost:15672" target="_blank">RabbitMQ ↗</a><a class="btn btn-ghost btn-sm" href="http://localhost:6333/dashboard" target="_blank">Qdrant ↗</a>
      <a class="btn btn-ghost btn-sm" href="http://localhost:8000/docs" target="_blank">Gateway API ↗</a></div></div>
      <div class="grid g4">${Object.entries(h.services).map(([n, s]) => `<div class="card"><div class="svc"><span class="led ${s.status}"></span><b>${esc(n)}</b><div style="flex:1"></div>
        <span class="badge ${s.status === "UP" ? "b-green" : s.status === "DOWN" ? "b-red" : "b-amber"}">${s.status}</span></div>
        <div class="small muted" style="margin:8px 0">${DESC[n] || ""}</div><div class="tiny mono">${s.latency_ms !== undefined ? s.latency_ms + " ms" : esc(s.error || "")}</div>
        ${s.checks ? `<div class="row" style="margin-top:8px;gap:5px">${Object.entries(s.checks).filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => `<span class="badge ${v === true ? "b-green" : v === false ? "b-red" : ""}">${esc(k)}${typeof v === "boolean" ? "" : ": " + esc(String(v).slice(0, 24))}</span>`).join("")}</div>` : ""}
      </div>`).join("")}</div>`;
  };
  await draw();
  const t = setInterval(() => { if (!location.hash.startsWith("#/admin/health")) return clearInterval(t); draw().catch(() => {}); }, 5000);
}
