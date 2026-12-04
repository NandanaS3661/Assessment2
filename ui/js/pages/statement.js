import { $, accountOptions, api, chart, chartColors, download, esc, inr, loadAccounts, when } from "../core.js";

const iso = (d) => d.toISOString().slice(0, 10);

export async function render(el, params) {
  const accounts = await loadAccounts();
  if (!accounts.length) { el.innerHTML = `<div class="card empty"><div class="big">📄</div>No accounts yet. <a href="#/accounts">Open one →</a></div>`; return; }
  const sel = params.get("account") || accounts[0].id;
  const today = new Date();
  el.innerHTML = `
    <div class="card" style="margin-bottom:18px">
      <div class="row">
        <select class="i" id="acct" style="max-width:340px">${accountOptions(sel)}</select>
        <input class="i" type="date" id="from" style="max-width:170px"> <span class="muted">to</span>
        <input class="i" type="date" id="to" style="max-width:170px" value="${iso(today)}">
        <div class="seg" id="quick"><button data-d="7">7 days</button><button data-d="30">30 days</button><button data-d="90">90 days</button><button data-d="0" class="active">All</button></div>
        <div style="flex:1"></div>
        <button class="btn btn-ghost" id="csv">⬇ CSV</button>
      </div>
    </div>
    <div class="grid g4" id="kpis"></div>
    <div class="grid g-side" style="margin-top:18px">
      <div class="card"><div class="card-head"><h3>Transactions</h3><span class="badge">newest first · running balance</span></div><div id="tbl"></div></div>
      <div class="card"><h3>Running balance</h3><div class="chart-box" style="height:300px"><canvas id="bal"></canvas></div></div>
    </div>`;
  let data = null;
  const load = async () => {
    const q = new URLSearchParams();
    if ($("#from").value) q.set("from", $("#from").value);
    if ($("#to").value) q.set("to", $("#to").value);
    data = await api(`/accounts/${$("#acct").value}/statement?${q}`);
    $("#kpis").innerHTML = [
      ["Current balance", inr(data.account.current_balance)], ["Credits in period", `<span class="cr">${inr(data.totals.credits)}</span>`],
      ["Debits in period", `<span class="dr">${inr(data.totals.debits)}</span>`], ["Transactions", data.count]]
      .map(([l, v]) => `<div class="card kpi"><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");
    $("#tbl").innerHTML = data.entries.length ? `<div class="table-wrap"><table class="t"><thead><tr><th>Date</th><th>Description</th><th>Type</th><th class="num">Amount</th><th class="num">Running balance</th></tr></thead><tbody>
      ${data.entries.map((e) => `<tr><td class="small">${when(e.created_at)}</td>
        <td><b>${esc(e.description)}</b>${e.counterparty_name ? `<div class="small muted">${e.direction === "CREDIT" ? "from" : "to"} ${esc(e.counterparty_name)} ${esc(e.counterparty_account)}</div>` : ""}
        <div class="tiny muted mono">${esc(e.request_id)}</div></td>
        <td><span class="badge ${e.direction === "CREDIT" ? "b-green" : "b-red"}">${e.type.replace("_", " ")}</span></td>
        <td class="num ${e.direction === "CREDIT" ? "cr" : "dr"}">${e.direction === "CREDIT" ? "+" : "−"}${inr(e.amount)}</td>
        <td class="num"><b>${inr(e.running_balance)}</b></td></tr>`).join("")}</tbody></table></div>`
      : `<div class="empty">No transactions in this period.</div>`;
    const pts = [...data.entries].reverse();
    const c = chartColors();
    chart($("#bal"), { type: "line", data: { labels: pts.map((p) => when(p.created_at)), datasets: [{ data: pts.map((p) => p.running_balance),
      borderColor: c.palette[1], backgroundColor: "rgba(15,155,142,.12)", fill: true, stepped: true, pointRadius: 3 }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false } } } });
  };
  $("#acct").onchange = load; $("#from").onchange = load; $("#to").onchange = load;
  $("#quick").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    $("#quick").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
    const d = Number(b.dataset.d);
    $("#from").value = d ? iso(new Date(Date.now() - d * 864e5)) : "";
    $("#to").value = iso(new Date());
    load();
  };
  $("#csv").onclick = () => {
    if (!data) return;
    const rows = [["date", "type", "direction", "description", "counterparty", "amount", "running_balance", "request_id"],
      ...data.entries.map((e) => [e.created_at, e.type, e.direction, e.description, e.counterparty_name, e.amount, e.running_balance, e.request_id])];
    download(`statement-${data.account.account_number}.csv`, rows.map((r) => r.map((x) => `"${String(x ?? "").replace(/"/g, '""')}"`).join(",")).join("\n"), "text/csv");
  };
  await load();
}
