import { $, $$, api, clearSession, esc, isAdmin, loadAccounts, loadProfile, setSession, state, toast, withBusy } from "./core.js";

const ROUTES = {
  "/dashboard": { title: "Dashboard", sub: "Your money at a glance", ic: "🏠", mod: "dashboard" },
  "/accounts": { title: "Accounts", sub: "Open and manage accounts", ic: "💳", mod: "accounts" },
  "/move": { title: "Move money", sub: "Deposit, withdraw and transfer", ic: "🔁", mod: "move" },
  "/statement": { title: "Statement", sub: "Filter by date, newest first, with running balance", ic: "📄", mod: "statement" },
  "/assistant": { title: "AI Assistant", sub: "Grounded answers from the bank's documents", ic: "✨", mod: "assistant" },
  "/notifications": { title: "Notifications", sub: "Events delivered by notification-service", ic: "🔔", mod: "notifications" },
  "/profile": { title: "Profile & KYC", sub: "Your customer profile", ic: "👤", mod: "profile" },
  "/admin/documents": { title: "Documents & RAG", sub: "Azure Blob Storage → ingestion → vector database", ic: "📚", mod: "admin-documents", admin: true },
  "/admin/audit": { title: "AI audit log", sub: "Every AI request, masked - governance evidence", ic: "🛡️", mod: "admin-audit", admin: true },
  "/admin/usage": { title: "Tokens & cost", sub: "Token usage from the API response and cost per 1,000 questions", ic: "📊", mod: "admin-usage", admin: true },
  "/admin/experiments": { title: "Experiments", sub: "E1-E6 + guardrail suite on the evaluation set", ic: "🧪", mod: "admin-experiments", admin: true },
  "/admin/escalations": { title: "Escalations", sub: "Human hand-off queue", ic: "🙋", mod: "admin-escalations", admin: true },
  "/admin/customers": { title: "Customers", sub: "Profiles, KYC and event outbox", ic: "🗂️", mod: "admin-customers", admin: true },
  "/admin/health": { title: "System health", sub: "All microservices via the gateway", ic: "🩺", mod: "admin-health", admin: true },
};
const CUSTOMER_NAV = ["/dashboard", "/accounts", "/move", "/statement", "/assistant", "/notifications", "/profile"];
const ADMIN_NAV = ["/admin/documents", "/admin/audit", "/admin/usage", "/admin/experiments", "/admin/escalations", "/admin/customers", "/admin/health"];

let pollTimer = null;
let lastUnread = null;

function applyTheme() { document.documentElement.dataset.theme = localStorage.getItem("kb_theme") || "light"; }

function renderLogin() {
  clearInterval(pollTimer);
  document.getElementById("app").innerHTML = `
  <div class="auth">
    <section class="auth-hero">
      <div class="orb" style="width:260px;height:260px;background:#e8a33d;right:-60px;top:80px"></div>
      <div class="orb" style="width:180px;height:180px;background:#4fd1c5;left:40%;bottom:-40px;animation-delay:-4s"></div>
      <div class="logo" style="padding:0"><div class="mark">🦅</div> Kestrel Bank</div>
      <div>
        <h1>Banking, rebuilt as<br>microservices with a<br><span style="color:var(--accent)">safe AI assistant</span>.</h1>
        <p>Eight independently deployed services, an event-driven notification pipeline and a retrieval-augmented assistant grounded in the bank's own policy documents.</p>
        <div class="feats">
          <div class="feat"><span class="ic">🔐</span><div><b>JWT + gateway</b><span>Every request authenticated, rate-limited and traced with a correlation ID.</span></div></div>
          <div class="feat"><span class="ic">📚</span><div><b>RAG on Azure Blob + Azure OpenAI</b><span>Answers cite the document and page - or say "not found".</span></div></div>
          <div class="feat"><span class="ic">🛡️</span><div><b>Guardrails & audit</b><span>PII masking, injection blocking, scope checks and a full audit trail.</span></div></div>
        </div>
      </div>
      <div class="small" style="color:#8ea3c4">EY AI Training · Assessment 2 capstone · fictional bank for training</div>
    </section>
    <section class="auth-panel">
      <div class="auth-card">
        <h2 id="authTitle">Welcome back</h2>
        <div class="muted">Sign in to your accounts or create a new login.</div>
        <div class="tabs"><button class="active" data-tab="login">Sign in</button><button data-tab="register">Create account</button></div>
        <form id="authForm" autocomplete="on">
          <label class="f reg hidden"><span>Full name</span><input class="i" name="full_name" placeholder="Asha Rao" minlength="2"></label>
          <label class="f"><span>Email</span><input class="i" name="email" type="email" required placeholder="you@example.com" autocomplete="username"></label>
          <label class="f"><span>Password</span><input class="i" name="password" type="password" required minlength="8" placeholder="At least 8 characters" autocomplete="current-password"></label>
          <button class="btn btn-primary" style="width:100%;padding:12px" data-busy="Signing in…">Sign in</button>
        </form>
        <div class="demo-hint">Admin (seeded from <code>.env</code>): <b>admin@bank.local</b> / <b>Admin@12345</b> -
          <a href="#" id="fillAdmin">fill in</a>. Customers register themselves.</div>
      </div>
    </section>
  </div>`;
  let mode = "login";
  const form = $("#authForm");
  $$(".tabs button").forEach((b) => b.onclick = () => {
    mode = b.dataset.tab;
    $$(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
    $$(".reg").forEach((x) => x.classList.toggle("hidden", mode !== "register"));
    $("#authTitle").textContent = mode === "login" ? "Welcome back" : "Create your login";
    form.querySelector("button").textContent = mode === "login" ? "Sign in" : "Create account";
    form.full_name.required = mode === "register";
  });
  $("#fillAdmin").onclick = (e) => { e.preventDefault(); form.email.value = "admin@bank.local"; form.password.value = "Admin@12345"; };
  form.onsubmit = (e) => {
    e.preventDefault();
    const btn = form.querySelector("button");
    withBusy(btn, async () => {
      const body = { email: form.email.value.trim(), password: form.password.value };
      if (mode === "register") body.full_name = form.full_name.value.trim();
      const data = await api(mode === "login" ? "/auth/login" : "/auth/register", { method: "POST", body });
      setSession(data);
      toast(mode === "login" ? `Welcome, ${data.user.full_name.split(" ")[0]}` : "Account created", "JWT issued by auth-service");
      location.hash = data.user.role === "ADMIN" ? "#/admin/documents" : "#/dashboard";
      boot();
    }).catch(() => {});
  };
}

function shell() {
  const u = state.user;
  const navItem = (p) => `<a href="#${p}" data-path="${p}"><span class="ic">${ROUTES[p].ic}</span>${ROUTES[p].title}${p === "/notifications" ? '<span class="pill hidden" id="navUnread"></span>' : ""}</a>`;
  document.getElementById("app").innerHTML = `
  <div class="shell">
    <aside class="side" id="side">
      <div class="logo"><div class="mark">🦅</div> Kestrel Bank</div>
      <nav class="nav">
        <div class="nav-sec">Banking</div>${CUSTOMER_NAV.map(navItem).join("")}
        ${isAdmin() ? `<div class="nav-sec">Administration</div>${ADMIN_NAV.map(navItem).join("")}` : ""}
      </nav>
      <div class="side-foot">
        <div class="who">${esc(u.full_name)}</div><div class="small" style="color:#8ea3c4">${esc(u.email)}</div>
        <div class="row" style="margin-top:8px;justify-content:space-between"><span class="role">${u.role}</span>
        <a href="#" id="logout" style="color:#c8d3e6" class="small">Sign out →</a></div>
      </div>
    </aside>
    <main class="main">
      <header class="topbar">
        <button class="iconbtn" id="menuBtn" style="display:none">☰</button>
        <div><h1 id="pageTitle"></h1><div class="sub" id="pageSub"></div></div>
        <div class="spacer"></div>
        <button class="iconbtn" id="themeBtn" title="Toggle theme">🌓</button>
        <a class="iconbtn" href="#/assistant" title="AI Assistant">✨</a>
        <a class="iconbtn" href="#/notifications" title="Notifications">🔔<span class="dot hidden" id="bellDot"></span></a>
      </header>
      <div class="content" id="view"></div>
    </main>
  </div>`;
  $("#logout").onclick = (e) => { e.preventDefault(); clearSession(); location.hash = "#/login"; renderLogin(); };
  $("#themeBtn").onclick = () => { localStorage.setItem("kb_theme", document.documentElement.dataset.theme === "dark" ? "light" : "dark"); applyTheme(); route(); };
  $("#menuBtn").onclick = () => $("#side").classList.toggle("open");
}

async function pollNotifications() {
  try {
    const n = await api("/notifications?limit=5", { quiet: true });
    state.unread = n.unread;
    const dot = $("#bellDot"), pill = $("#navUnread");
    [dot, pill].forEach((el) => { if (el) { el.textContent = n.unread; el.classList.toggle("hidden", !n.unread); } });
    if (lastUnread !== null && n.unread > lastUnread && n.items[0]) toast(`🔔 ${n.items[0].title}`, n.items[0].message);
    lastUnread = n.unread;
  } catch { /* ignore */ }
}

const modules = {};
async function route() {
  if (!state.token) { renderLogin(); return; }
  if (!$(".shell")) shell();
  let path = location.hash.replace(/^#/, "").split("?")[0] || "/dashboard";
  if (!ROUTES[path] || (ROUTES[path].admin && !isAdmin())) path = isAdmin() ? "/admin/documents" : "/dashboard";
  const r = ROUTES[path];
  $("#pageTitle").textContent = r.title;
  $("#pageSub").textContent = r.sub;
  $$(".nav a").forEach((a) => a.classList.toggle("active", a.dataset.path === path));
  $("#side")?.classList.remove("open");
  const view = $("#view");
  view.style.animation = "none"; void view.offsetWidth; view.style.animation = "";
  view.innerHTML = `<div class="grid g3">${'<div class="card"><div class="skeleton" style="height:90px"></div></div>'.repeat(3)}</div>`;
  try {
    modules[r.mod] ||= await import(`./pages/${r.mod}.js`);
    await modules[r.mod].render(view, new URLSearchParams(location.hash.split("?")[1] || ""));
  } catch (e) {
    console.error(e);
    if (!(e && e.status)) view.innerHTML = `<div class="card empty"><div class="big">⚠️</div><b>Something went wrong</b><div class="small">${esc(e.message || e)}</div></div>`;
  }
}

async function boot() {
  applyTheme();
  if (!state.token) { renderLogin(); return; }
  await Promise.all([loadAccounts(), loadProfile()]);
  shell();
  await route();
  clearInterval(pollTimer);
  lastUnread = null;
  pollNotifications();
  pollTimer = setInterval(pollNotifications, 8000);
}

window.addEventListener("hashchange", () => (location.hash === "#/login" ? renderLogin() : route()));
boot();
