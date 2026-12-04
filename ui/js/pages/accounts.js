import { $, api, copy, esc, inr, loadAccounts, loadProfile, state, toast, when, withBusy } from "../core.js";

export async function render(el) {
  const accounts = await loadAccounts();
  if (!state.profile) await loadProfile();
  el.innerHTML = `
    <div class="grid g-side">
      <div class="card">
        <div class="card-head"><h3>Your accounts</h3><div class="spacer"></div><span class="badge">account-service · own DB</span></div>
        ${accounts.length ? `<div class="table-wrap"><table class="t"><thead><tr><th>Type</th><th>Account number</th><th>Nickname</th><th>Status</th><th>Opened</th><th class="num">Balance</th><th></th></tr></thead><tbody>
        ${accounts.map((a) => `<tr><td><span class="badge ${a.account_type === "SAVINGS" ? "b-blue" : "b-green"}">${a.account_type}</span></td>
          <td class="mono">${a.account_number} <a href="#" data-copy="${a.account_number}" class="small">copy</a></td><td>${esc(a.nickname || "–")}</td>
          <td><span class="badge ${a.status === "ACTIVE" ? "b-green" : "b-red"}">${a.status}</span></td><td class="small">${when(a.created_at)}</td>
          <td class="num"><b>${inr(a.balance)}</b></td><td><a class="btn btn-ghost btn-sm" href="#/statement?account=${a.id}">Statement</a></td></tr>`).join("")}
        </tbody></table></div>` : `<div class="empty"><div class="big">💳</div>No accounts yet - open one on the right.</div>`}
      </div>
      <div class="card">
        <h3>Open a new account</h3><p class="muted small">account-service calls customer-service (REST, with timeout) to confirm your profile, generates a 12-digit account number and starts the balance at ₹0.</p>
        ${state.profile ? `
        <form id="openForm">
          <div class="seg" id="typeSeg" style="margin-bottom:14px"><button type="button" class="active" data-v="SAVINGS">Savings</button><button type="button" data-v="CURRENT">Current</button></div>
          <label class="f"><span>Nickname (optional)</span><input class="i" name="nickname" maxlength="60" placeholder="e.g. Salary, Rainy-day fund"></label>
          <button type="submit" class="btn btn-accent" style="width:100%" data-busy="Opening…">Open account</button>
        </form><div id="opened"></div>` : `<div class="empty small">Create your <a href="#/profile">customer profile</a> first.</div>`}
      </div>
    </div>`;
  el.querySelectorAll("[data-copy]").forEach((a) => a.onclick = (e) => { e.preventDefault(); copy(a.dataset.copy, "Account number copied"); });
  const form = $("#openForm");
  if (!form) return;
  let type = "SAVINGS";
  $("#typeSeg").onclick = (e) => { const b = e.target.closest("button"); if (!b) return; type = b.dataset.v;
    $("#typeSeg").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b)); };
  form.onsubmit = (e) => {
    e.preventDefault();
    withBusy(form.querySelector("button[type=submit]"), async () => {
      const a = await api("/accounts", { method: "POST", body: { account_type: type, nickname: form.nickname.value } });
      toast("Account opened", `${a.account_type} ${a.account_number}`);
      await render(el);
      $("#opened").innerHTML = `<div class="receipt" style="margin-top:14px"><div class="ok">✓</div><b>${a.account_type} account opened</b>
        <div class="mono" style="font-size:18px;margin:6px 0">${a.account_number}</div><div class="small muted">Initial balance ${inr(a.balance)}</div>
        <a class="btn btn-primary btn-sm" style="margin-top:10px" href="#/move?tab=deposit&account=${a.id}">Make first deposit</a></div>`;
    }).catch(() => {});
  };
}
