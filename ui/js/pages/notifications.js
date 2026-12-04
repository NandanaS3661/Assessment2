import { $, ago, api, esc, toast, when } from "../core.js";

const ICON = { "transfer.completed": "↔", "transaction.deposit": "＋", "transaction.withdrawal": "−", "user.login": "🔐" };

export async function render(el) {
  const draw = async () => {
    const n = await api("/notifications?limit=100");
    el.innerHTML = `<div class="card">
      <div class="card-head"><h3>Inbox</h3><span class="badge ${n.unread ? "b-red" : ""}">${n.unread} unread</span><div class="spacer"></div>
        <span class="small muted">Auto-refreshes · delivered asynchronously via RabbitMQ</span>
        <button class="btn btn-ghost btn-sm" id="all" ${n.unread ? "" : "disabled"}>Mark all read</button></div>
      ${n.items.length ? n.items.map((x) => `<div class="act" style="${x.read ? "opacity:.65" : ""}">
        <div class="ico" style="background:${x.read ? "var(--surface-2)" : "var(--blue-bg)"}">${ICON[x.event_type] || "🔔"}</div>
        <div class="meta"><b>${esc(x.title)} ${x.read ? "" : '<span class="badge b-blue">new</span>'}</b><span class="small">${esc(x.message)}</span>
          <div class="tiny muted mono">${esc(x.event_type)} · event ${esc(x.event_id.slice(0, 8))} · cid ${esc((x.correlation_id || "").slice(0, 18))}</div></div>
        <div class="small muted" title="${when(x.created_at)}">${ago(x.created_at)}</div>
        ${x.read ? "" : `<button class="btn btn-ghost btn-sm" data-id="${x.id}">✓</button>`}</div>`).join("")
        : `<div class="empty"><div class="big">🔔</div>No notifications yet. Make a transfer to see one arrive.</div>`}</div>`;
    $("#all")?.addEventListener("click", async () => { await api("/notifications/read-all", { method: "POST" }); toast("All caught up"); draw(); });
    el.querySelectorAll("[data-id]").forEach((b) => b.onclick = async () => { await api(`/notifications/${b.dataset.id}/read`, { method: "POST" }); draw(); });
  };
  await draw();
  const t = setInterval(() => { if (!document.body.contains(el) || !location.hash.startsWith("#/notifications")) return clearInterval(t); draw().catch(() => {}); }, 8000);
}
