import { $, api, esc, loadProfile, state, toast, when, withBusy } from "../core.js";

export async function render(el) {
  const p = await loadProfile();
  el.innerHTML = `<div class="grid g-side">
    <div class="card"><h3>${p ? "Update your profile" : "Create your customer profile"}</h3>
      <p class="small muted">Stored by customer-service in its own database. In this demo a valid PAN marks KYC as VERIFIED; admins can change KYC status.</p>
      <form id="pf">
        <div class="grid g2" style="gap:0 16px">
          <label class="f"><span>Full name</span><input class="i" name="full_name" required value="${esc(p?.full_name || state.user.full_name)}"></label>
          <label class="f"><span>Mobile number</span><input class="i" name="phone" required placeholder="9876543210" value="${esc(p?.phone || "")}"></label>
          <label class="f"><span>Date of birth</span><input class="i" type="date" name="date_of_birth" value="${esc(p?.date_of_birth || "")}"></label>
          <label class="f"><span>PAN ${p?.pan ? `(on file: ${esc(p.pan)})` : ""}</span><input class="i mono" name="pan" placeholder="ABCDE1234F" maxlength="10" style="text-transform:uppercase"></label>
        </div>
        <label class="f"><span>Address</span><textarea class="i" name="address" rows="2">${esc(p?.address || "")}</textarea></label>
        <button class="btn btn-accent" data-busy="Saving…">${p ? "Save changes" : "Create profile"}</button>
      </form></div>
    <div class="card"><h3>Status</h3>${p ? `<dl class="kv" style="margin-top:10px"><dt>KYC</dt><dd><span class="badge ${p.kyc_status === "VERIFIED" ? "b-green" : p.kyc_status === "REJECTED" ? "b-red" : "b-amber"}">${p.kyc_status}</span></dd>
      <dt>Customer ID</dt><dd class="mono tiny">${esc(p.id)}</dd><dt>Email</dt><dd>${esc(p.email)}</dd><dt>Role</dt><dd>${esc(state.user.role)}</dd><dt>Created</dt><dd>${when(p.created_at)}</dd></dl>`
      : `<div class="empty small">No profile yet.</div>`}</div></div>`;
  $("#pf").onsubmit = (e) => {
    e.preventDefault();
    const f = e.target;
    const body = { full_name: f.full_name.value, phone: f.phone.value, address: f.address.value, pan: f.pan.value.trim().toUpperCase() };
    if (f.date_of_birth.value) body.date_of_birth = f.date_of_birth.value;
    withBusy(f.querySelector("button"), async () => {
      await api("/customers" + (p ? "/me" : ""), { method: p ? "PUT" : "POST", body });
      await loadProfile();
      toast(p ? "Profile updated" : "Profile created", p ? "" : "You can now open an account");
      if (!p) location.hash = "#/accounts"; else render(el);
    }).catch(() => {});
  };
}
