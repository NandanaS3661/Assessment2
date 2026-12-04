import { $, api, chart, chartColors, copy, countUp, esc, inr, loadAccounts, loadProfile, mask, state, when } from "../core.js";

export async function render(el) {
  const accounts = await loadAccounts();
  if (!state.profile) await loadProfile();
  const first = state.user.full_name.split(" ")[0];
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";

  if (!state.profile) {
    el.innerHTML = `<div class="card" style="padding:32px;display:flex;gap:24px;align-items:center;flex-wrap:wrap">
      <div style="font-size:54px">👋</div><div style="flex:1;min-width:240px"><h2 style="margin:0 0 6px">${greet}, ${esc(first)}!</h2>
      <div class="muted">Before you can open an account, create your customer profile (customer-service). Adding a PAN verifies KYC instantly in this demo.</div></div>
      <a class="btn btn-accent" href="#/profile">Create profile →</a></div>`;
    return;
  }
  const total = accounts.reduce((s, a) => s + a.balance, 0);
  el.innerHTML = `
    <div class="grid g-side">
      <div class="grid" style="align-content:start">
        <div class="card" style="background:linear-gradient(120deg,var(--surface) 60%,color-mix(in srgb,var(--accent) 12%,var(--surface)));">
          <div class="row"><div><div class="muted small">${greet}, ${esc(first)}</div>
            <div class="small muted" style="margin-top:10px">Total balance across ${accounts.length} account${accounts.length === 1 ? "" : "s"}</div>
            <div id="total" style="font-size:36px;font-weight:800;letter-spacing:-.02em">${inr(0)}</div>
            <span class="badge ${state.profile.kyc_status === "VERIFIED" ? "b-green" : "b-amber"}">KYC ${state.profile.kyc_status}</span></div>
            <div class="spacer" style="flex:1"></div>
            <div class="row"><a class="btn btn-primary" href="#/move?tab=transfer">↗ Transfer</a><a class="btn btn-ghost" href="#/move?tab=deposit">＋ Deposit</a>
            <a class="btn btn-ghost" href="#/assistant">✨ Ask AI</a></div>
          </div>
        </div>
        <div class="acards" id="cards"></div>
        <div class="card"><div class="card-head"><h3>Balance trend</h3><div class="spacer"></div><span class="small muted" id="trendLbl"></span></div>
          <div class="chart-box"><canvas id="trend"></canvas></div></div>
      </div>
      <div class="grid" style="align-content:start">
        <div class="card"><div class="card-head"><h3>Recent activity</h3><div class="spacer"></div><a class="small" href="#/statement">Statement →</a></div><div id="activity"><div class="skeleton" style="height:120px"></div></div></div>
        <div class="card" style="background:var(--brand-2);color:#fff;border:0">
          <div style="font-size:26px">✨</div><h3 style="margin:6px 0">Not sure about a charge?</h3>
          <div style="color:#c7d3e6" class="small">The assistant can explain your last transactions using a secure tool call that only reads <b>your</b> accounts, or answer fee & policy questions with citations.</div>
          <a class="btn btn-accent btn-sm" style="margin-top:12px" href="#/assistant?explain=1">Explain my last 3 transactions</a>
        </div>
        <div class="card"><div class="card-head"><h3>Notifications</h3><div class="spacer"></div><a class="small" href="#/notifications">All →</a></div><div id="notes"></div></div>
      </div>
    </div>`;
  countUp($("#total"), total);
  const cards = $("#cards");
  cards.innerHTML = accounts.map((a) => `
    <div class="acard ${a.account_type}" data-id="${a.id}">
      <div class="row" style="justify-content:space-between"><span class="type">${a.account_type} ACCOUNT</span><span class="tiny" style="opacity:.8">${esc(a.nickname || "")}</span></div>
      <div class="chip"></div>
      <div class="bal">${inr(a.balance)}</div>
      <div class="num">${a.account_number.replace(/(\d{4})(?=\d)/g, "$1 ")}</div>
      <button class="copy" data-num="${a.account_number}">Copy no.</button>
    </div>`).join("") + `<div class="add-card" onclick="location.hash='#/accounts'">＋ Open a new account</div>`;
  cards.onclick = (e) => {
    const c = e.target.closest(".copy"); if (c) { e.stopPropagation(); copy(c.dataset.num, "Account number copied"); return; }
    const card = e.target.closest(".acard"); if (card) location.hash = `#/statement?account=${card.dataset.id}`;
  };

  api("/notifications?limit=4", { quiet: true }).then((n) => {
    $("#notes").innerHTML = n.items.length ? n.items.map((x) => `<div class="act"><div class="ico" style="background:var(--blue-bg)">🔔</div>
      <div class="meta"><b>${esc(x.title)}</b><span class="small muted">${esc(x.message)}</span></div></div>`).join("")
      : `<div class="empty small">No notifications yet.</div>`;
  }).catch(() => {});

  if (!accounts.length) {
    $("#activity").innerHTML = `<div class="empty"><div class="big">💳</div>Open your first account to get started.</div>`;
    return;
  }
  const stmts = await Promise.all(accounts.map((a) => api(`/accounts/${a.id}/statement?limit=50`, { quiet: true }).catch(() => null)));
  const all = stmts.filter(Boolean).flatMap((s) => s.entries.map((e) => ({ ...e, acct: s.account.account_number })))
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  $("#activity").innerHTML = all.length ? all.slice(0, 7).map((e) => `
    <div class="act"><div class="ico ${e.direction === "CREDIT" ? "cr" : "dr"}">${e.direction === "CREDIT" ? "↙" : "↗"}</div>
      <div class="meta"><b>${esc(e.description || e.type)}</b><span class="small muted">${when(e.created_at)} · ${mask(e.acct)}${e.counterparty_name ? " · " + esc(e.counterparty_name) : ""}</span></div>
      <div class="${e.direction === "CREDIT" ? "cr" : "dr"}">${e.direction === "CREDIT" ? "+" : "−"}${inr(e.amount)}</div></div>`).join("")
    : `<div class="empty small">No transactions yet. <a href="#/move?tab=deposit">Make a deposit</a>.</div>`;

  const s0 = stmts[0];
  if (s0 && s0.entries.length) {
    const pts = [...s0.entries].reverse();
    $("#trendLbl").textContent = `${s0.account.account_type} ${mask(s0.account.account_number)}`;
    const c = chartColors();
    chart($("#trend"), { type: "line", data: { labels: pts.map((p) => when(p.created_at)),
      datasets: [{ data: pts.map((p) => p.running_balance), borderColor: c.palette[0], backgroundColor: "rgba(29,78,137,.12)", fill: true, tension: .35, pointRadius: 3 }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { ticks: { callback: (v) => "₹" + v.toLocaleString("en-IN") } } } } });
  } else {
    $("#trend").parentElement.innerHTML = `<div class="empty small">The chart appears after your first transaction.</div>`;
  }
}
