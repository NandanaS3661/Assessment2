// Core helpers: API client (via the gateway), auth state, formatting, toasts, modals.
export const API = "/api"; // nginx proxies /api/* -> api-gateway

export const state = {
  token: localStorage.getItem("kb_token"),
  user: JSON.parse(localStorage.getItem("kb_user") || "null"),
  accounts: [],
  profile: null,
  unread: 0,
};

export function setSession(data) {
  state.token = data.access_token;
  state.user = data.user;
  localStorage.setItem("kb_token", state.token);
  localStorage.setItem("kb_user", JSON.stringify(state.user));
}
export function clearSession() {
  state.token = null; state.user = null; state.accounts = []; state.profile = null;
  localStorage.removeItem("kb_token"); localStorage.removeItem("kb_user");
}
export const isAdmin = () => state.user?.role === "ADMIN";

export class ApiError extends Error {
  constructor(status, body, cid) {
    super(body?.error?.message || `Request failed (${status})`);
    this.status = status; this.body = body; this.code = body?.error?.code; this.cid = cid;
  }
}

export function newId(prefix = "req") {
  const r = (crypto.randomUUID && crypto.randomUUID()) || Math.random().toString(16).slice(2) + Date.now().toString(16);
  return `${prefix}-${r}`;
}

export async function api(path, { method = "GET", body, form, quiet = false } = {}) {
  const headers = { "X-Correlation-ID": newId("ui") };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(API + path, { method, headers, body: payload });
  } catch (e) {
    if (!quiet) toast("Network error", "The gateway could not be reached. Is docker compose running?", "error");
    throw e;
  }
  const cid = res.headers.get("X-Correlation-ID");
  const ct = res.headers.get("Content-Type") || "";
  const data = ct.includes("json") ? await res.json().catch(() => null) : await res.text();
  if (res.status === 401 && state.token && !path.startsWith("/auth/")) {
    clearSession(); location.hash = "#/login";
    toast("Session expired", "Please sign in again.", "warn");
    throw new ApiError(401, data, cid);
  }
  if (!res.ok) {
    const err = new ApiError(res.status, data, cid);
    if (!quiet) toast(errorTitle(res.status), err.message, "error", cid);
    throw err;
  }
  return data;
}
const errorTitle = (s) => ({ 400: "Bad request", 403: "Not allowed", 404: "Not found", 409: "Conflict", 422: "Please check",
  429: "Slow down", 502: "Upstream error", 503: "Service unavailable", 504: "Timed out" }[s] || `Error ${s}`);

// ---------- formatting ----------
const inrFmt = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2 });
export const inr = (n) => (n === null || n === undefined || isNaN(n) ? "–" : inrFmt.format(n));
export const num = (n, d = 0) => (n === null || n === undefined ? "–" : Number(n).toLocaleString("en-IN", { maximumFractionDigits: d }));
export const usd = (n, d = 4) => (n === null || n === undefined ? "–" : "$" + Number(n).toFixed(d));
export const mask = (n) => (n ? "•••• " + String(n).slice(-4) : "");
export function when(iso) {
  if (!iso) return "–";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}
export function ago(iso) {
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z"); const s = (Date.now() - d) / 1000;
  if (s < 60) return "just now"; if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`; return `${Math.floor(s / 86400)}d ago`;
}
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

// ---------- toasts / modals ----------
export function toast(title, msg = "", kind = "ok", cid = null) {
  let box = $(".toasts");
  if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.append(box); }
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.innerHTML = `<b>${esc(title)}</b><div class="small">${esc(msg)}</div>${cid ? `<div class="cid">correlation-id: ${esc(cid)}</div>` : ""}`;
  box.append(t);
  setTimeout(() => { t.style.transition = "opacity .3s"; t.style.opacity = "0"; setTimeout(() => t.remove(), 300); }, kind === "error" ? 6500 : 3800);
}

export function modal(title, html, { wide = false } = {}) {
  const o = document.createElement("div");
  o.className = "overlay";
  o.innerHTML = `<div class="modal" style="${wide ? "max-width:900px" : ""}"><div class="mh"><h3>${esc(title)}</h3>
    <button class="iconbtn" data-close>✕</button></div><div class="mb">${html}</div></div>`;
  const close = () => o.remove();
  o.addEventListener("click", (e) => { if (e.target === o || e.target.closest("[data-close]")) close(); });
  document.addEventListener("keydown", function k(e) { if (e.key === "Escape") { close(); document.removeEventListener("keydown", k); } });
  document.body.append(o);
  return { el: o, close };
}

export async function withBusy(btn, fn) {
  const html = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${btn.dataset.busy || "Working…"}`;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = html; }
}

export function countUp(el, to, fmt = inr, ms = 700) {
  const from = 0; const t0 = performance.now();
  const step = (t) => { const p = Math.min(1, (t - t0) / ms); const e = 1 - Math.pow(1 - p, 3);
    el.textContent = fmt(from + (to - from) * e); if (p < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}

export function copy(text, label = "Copied") { navigator.clipboard?.writeText(text); toast(label, text); }

export function download(name, text, type = "text/plain") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function chartColors() {
  const dark = document.documentElement.dataset.theme === "dark";
  return { grid: dark ? "#22304a" : "#e9edf4", ink: dark ? "#b2bdd0" : "#44526a",
    palette: ["#1d4e89", "#0f9b8e", "#e8a33d", "#6d4fd8", "#c0392b", "#2563eb", "#12805c", "#9a5b00"] };
}
const charts = new Map();
export function chart(canvas, config) {
  if (!window.Chart || !canvas) return null;
  charts.get(canvas)?.destroy();
  const c = chartColors();
  Chart.defaults.color = c.ink; Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.borderColor = c.grid;
  const ch = new Chart(canvas, config); charts.set(canvas, ch); return ch;
}

export async function loadAccounts() {
  state.accounts = await api("/accounts", { quiet: true }).catch(() => []);
  return state.accounts;
}
export async function loadProfile() {
  state.profile = await api("/customers/me", { quiet: true }).catch(() => null);
  return state.profile;
}
export function accountOptions(selected) {
  return state.accounts.map((a) => `<option value="${a.id}" ${a.id === selected ? "selected" : ""}>${a.account_type === "SAVINGS" ? "Savings" : "Current"} ${mask(a.account_number)} · ${inr(a.balance)}</option>`).join("");
}
