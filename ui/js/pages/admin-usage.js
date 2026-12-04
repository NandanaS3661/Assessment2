import { $, api, chart, chartColors, esc, num, usd, when } from "../core.js";

export async function render(el) {
  const u = await api("/ai/usage");
  const c = chartColors();
  const a = u.averages_per_answered_question;
  el.innerHTML = `
    <div class="grid g4">
      <div class="card kpi"><div class="label">Questions logged</div><div class="value">${num(u.questions)}</div><div class="delta muted">${num(u.questions_reaching_llm)} reached the LLM</div></div>
      <div class="card kpi"><div class="label">Total tokens (chat)</div><div class="value">${num(u.totals.total_tokens)}</div><div class="delta muted">${num(u.totals.prompt_tokens)} prompt · ${num(u.totals.completion_tokens)} completion</div></div>
      <div class="card kpi"><div class="label">Cost per 1,000 questions</div><div class="value">${usd(u.cost_per_1000_questions_usd.answered_only, 2)}</div><div class="delta muted">≈ ₹${num(u.cost_per_1000_questions_inr.answered_only, 0)} · answered questions</div></div>
      <div class="card kpi"><div class="label">Blended (all traffic)</div><div class="value">${usd(u.cost_per_1000_questions_usd.all_traffic, 2)}</div><div class="delta muted">guardrail blocks & not-found cost ~0</div></div>
    </div>
    <div class="grid g2" style="margin-top:18px">
      <div class="card"><h3>Tokens per day</h3><div class="chart-box"><canvas id="days"></canvas></div></div>
      <div class="card"><h3>Outcomes</h3><div class="chart-box"><canvas id="outc"></canvas></div></div>
    </div>
    <div class="grid g-side" style="margin-top:18px">
      <div class="card"><h3>Recent AI calls (token usage read from the API response)</h3><div class="table-wrap" style="margin-top:10px"><table class="t"><thead><tr><th>Time</th><th>Use case</th><th>Outcome</th>
        <th class="num">Prompt</th><th class="num">Completion</th><th class="num">Embedding</th><th class="num">Cost</th><th class="num">Latency</th></tr></thead><tbody>
        ${u.recent.map((r) => `<tr><td class="small">${when(r.ts)}</td><td class="small">${esc(r.use_case)}</td><td class="small">${esc(r.guardrail_outcome)}</td><td class="num">${num(r.prompt_tokens)}</td>
        <td class="num">${num(r.completion_tokens)}</td><td class="num">${num(r.embedding_tokens)}</td><td class="num">${usd(r.est_cost_usd, 5)}</td><td class="num">${num(r.latency_ms)} ms</td></tr>`).join("")}</tbody></table></div></div>
      <div class="card"><h3>How the estimate is calculated</h3>
        <dl class="kv small" style="margin-top:10px"><dt>Chat deployment</dt><dd>${esc(u.pricing_usd_per_1m.chat_deployment)}</dd><dt>Input price</dt><dd>$${u.pricing_usd_per_1m.input} / 1M tokens</dd>
        <dt>Output price</dt><dd>$${u.pricing_usd_per_1m.output} / 1M tokens</dd><dt>Embedding</dt><dd>${esc(u.pricing_usd_per_1m.embedding_deployment)} · $${u.pricing_usd_per_1m.embedding} / 1M</dd>
        <dt>Avg prompt tokens</dt><dd>${num(a.prompt_tokens, 1)}</dd><dt>Avg completion</dt><dd>${num(a.completion_tokens, 1)}</dd><dt>Avg embedding</dt><dd>${num(a.embedding_tokens, 1)}</dd><dt>Avg latency</dt><dd>${num(a.latency_ms)} ms</dd></dl>
        <hr class="sep"><div class="small">cost/question = prompt × input price + completion × output price + embedding × embedding price.<br><b>Per 1,000 questions ≈ ${usd(u.cost_per_1000_questions_usd.answered_only, 3)}</b>.
        Update <code>PRICE_*_PER_1M</code> in <code>.env</code> to your deployment's current Azure price.</div></div>
    </div>`;
  chart($("#days"), { type: "bar", data: { labels: u.by_day.map((d) => d.day), datasets: [
    { label: "chat tokens", data: u.by_day.map((d) => d.tokens || 0), backgroundColor: c.palette[0] },
    { label: "embedding tokens", data: u.by_day.map((d) => d.emb || 0), backgroundColor: c.palette[1] }] },
    options: { maintainAspectRatio: false, scales: { x: { stacked: true }, y: { stacked: true } } } });
  chart($("#outc"), { type: "doughnut", data: { labels: u.by_outcome.map((o) => o.outcome), datasets: [{ data: u.by_outcome.map((o) => o.n), backgroundColor: c.palette }] },
    options: { maintainAspectRatio: false, plugins: { legend: { position: "right" } } } });
}
