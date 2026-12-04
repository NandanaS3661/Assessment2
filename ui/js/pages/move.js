import { $, accountOptions, api, esc, inr, loadAccounts, mask, newId, state, toast, withBusy } from "../core.js";

export async function render(el, params) {
  const accounts = await loadAccounts();
  if (!accounts.length) {
    el.innerHTML = `<div class="card empty"><div class="big">💳</div>You need an account first. <a href="#/accounts">Open one →</a></div>`;
    return;
  }
  let tab = params.get("tab") || "transfer";
  const pre = params.get("account") || accounts[0].id;
  el.innerHTML = `
    <div class="grid g-side">
      <div class="card">
        <div class="seg" id="tabs" style="margin-bottom:20px">
          <button data-t="transfer">↗ Transfer</button><button data-t="deposit">＋ Deposit</button><button data-t="withdraw">− Withdraw</button></div>
        <form id="mm"></form>
      </div>
      <div class="grid" style="align-content:start">
        <div id="result"></div>
        <div class="card"><h3>How this works</h3>
          <ul class="small muted" style="padding-left:18px;margin:8px 0 0">
            <li>transaction-service checks you own the account (account-service answers <b>403</b> otherwise).</li>
            <li>Debit + credit happen in <b>one database transaction</b> inside account-service - atomic.</li>
            <li>The <b>requestId</b> makes a transfer idempotent: re-sending it returns the original result and never debits twice.</li>
            <li>A <code>transfer.completed</code> event is written to an outbox and published to RabbitMQ; notification-service records it <b>without the API waiting</b>.</li>
          </ul></div>
      </div>
    </div>`;
  const form = $("#mm");
  const draw = () => {
    $("#tabs").querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.t === tab));
    const others = (id) => accounts.filter((a) => a.id !== id);
    form.innerHTML = `
      <label class="f"><span>${tab === "transfer" ? "From account" : "Account"}</span><select class="i" name="account">${accountOptions(pre)}</select></label>
      ${tab === "transfer" ? `
        <div class="seg" id="destSeg" style="margin-bottom:12px"><button type="button" class="active" data-d="number">To another customer</button>
          <button type="button" data-d="own" ${accounts.length < 2 ? "disabled" : ""}>Between my accounts</button></div>
        <label class="f" id="destNum"><span>Destination account number</span><input class="i mono" name="to_number" inputmode="numeric" pattern="\\d{12}" placeholder="12-digit account number"></label>
        <label class="f hidden" id="destOwn"><span>To my account</span><select class="i" name="to_own">${accountOptions(others(pre)[0]?.id)}</select></label>` : ""}
      <label class="f"><span>Amount (₹)</span><input class="i" name="amount" type="number" min="0.01" step="0.01" required placeholder="0.00" style="font-size:20px;font-weight:700"></label>
      <div class="row" style="margin:-6px 0 14px">${[500, 1000, 2500, 5000, 10000].map((v) => `<button type="button" class="btn btn-ghost btn-sm" data-amt="${v}">₹${v.toLocaleString("en-IN")}</button>`).join("")}</div>
      <label class="f"><span>Description</span><input class="i" name="description" maxlength="140" placeholder="${tab === "transfer" ? "e.g. Rent share" : "Optional"}"></label>
      <label class="f"><span>requestId (idempotency key)</span><div class="input-group"><input class="i mono" name="requestId" value="${newId("txn")}" ${tab === "transfer" ? "required" : ""}>
        <button type="button" class="btn btn-ghost" id="regen" title="New key">↻</button></div></label>
      <button class="btn btn-accent" style="width:100%;padding:12px" data-busy="Processing…">${{ transfer: "Send money", deposit: "Deposit", withdraw: "Withdraw" }[tab]}</button>`;
    form.querySelectorAll("[data-amt]").forEach((b) => b.onclick = () => { form.amount.value = b.dataset.amt; });
    $("#regen").onclick = () => { form.requestId.value = newId("txn"); };
    const seg = $("#destSeg");
    if (seg) seg.onclick = (e) => { const b = e.target.closest("button"); if (!b || b.disabled) return;
      seg.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
      $("#destNum").classList.toggle("hidden", b.dataset.d !== "number"); $("#destOwn").classList.toggle("hidden", b.dataset.d !== "own"); };
  };
  $("#tabs").onclick = (e) => { const b = e.target.closest("button"); if (b) { tab = b.dataset.t; draw(); } };
  draw();

  const send = async (body, path) => api(path, { method: "POST", body });
  form.onsubmit = (e) => {
    e.preventDefault();
    const amount = Number(form.amount.value);
    let body, path;
    if (tab === "transfer") {
      const own = !$("#destOwn").classList.contains("hidden");
      body = { from_account_id: form.account.value, amount, description: form.description.value, requestId: form.requestId.value };
      if (own) body.to_account_id = form.to_own.value; else body.to_account_number = form.to_number.value.trim();
      path = "/transactions/transfer";
    } else {
      body = { account_id: form.account.value, amount, description: form.description.value, requestId: form.requestId.value };
      path = `/transactions/${tab}`;
    }
    withBusy(form.querySelector("button[data-busy]"), async () => {
      const r = await send(body, path);
      toast(r.idempotent_replay ? "Already processed" : "Success", r.idempotent_replay ? "Same requestId - original result returned" : `${inr(r.amount)} ${tab} completed`);
      showReceipt(r, body, path);
      await loadAccounts();
      form.querySelector("select[name=account]").innerHTML = accountOptions(form.account.value);
      if (form.to_own) form.to_own.innerHTML = accountOptions(form.to_own.value);
      form.requestId.value = newId("txn");
      form.amount.value = "";
    }).catch(() => {});
  };

  function showReceipt(r, body, path) {
    const isT = r.type === "TRANSFER";
    $("#result").innerHTML = `<div class="receipt">
      <div class="ok">${r.idempotent_replay ? "↺" : "✓"}</div>
      <div class="row"><b>${isT ? "Transfer completed" : r.type === "DEPOSIT" ? "Deposit completed" : "Withdrawal completed"}</b>
        ${r.idempotent_replay ? `<span class="badge b-violet">idempotent replay - no double debit</span>` : `<span class="badge b-green">${r.status}</span>`}</div>
      <div class="amt">${inr(r.amount)}</div>
      <dl class="kv small" style="margin-top:10px">
        ${isT ? `<dt>From</dt><dd>${esc(r.from.account_number)} → balance ${inr(r.from.balance_after)}</dd>
                 <dt>To</dt><dd>${esc(r.to.holder_name)} ${esc(r.to.account_number)}${r.to.balance_after !== undefined ? ` → balance ${inr(r.to.balance_after)}` : ""}</dd>`
              : `<dt>Balance after</dt><dd>${inr(r.balance_after)}</dd>`}
        <dt>requestId</dt><dd class="mono">${esc(r.request_id)}</dd><dt>Transaction id</dt><dd class="mono">${esc(r.transaction_id)}</dd>
      </dl>
      <div class="row" style="margin-top:12px">
        <button class="btn btn-ghost btn-sm" id="replay" data-busy="Re-sending…">↺ Re-send same request (idempotency test)</button>
        ${isT ? `<a class="btn btn-ghost btn-sm" href="#/notifications">View notification</a>` : ""}
      </div></div>`;
    $("#replay").onclick = (ev) => withBusy(ev.currentTarget, async () => {
      const again = await send(body, path);
      showReceipt(again, body, path);
      const a = await loadAccounts();
      const src = a.find((x) => x.id === (body.from_account_id || body.account_id));
      toast("Replay returned the original result", `Balance still ${inr(src?.balance)} - nothing debited twice`);
    }).catch(() => {});
  }
}
