import { $, api, esc, modal, num, toast, when, withBusy } from "../core.js";

const kb = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : (n / 1024).toFixed(1) + " KB");

export async function render(el) {
  el.innerHTML = `
    <div class="grid g4" id="kpis">${'<div class="card kpi"><div class="skeleton" style="height:48px"></div></div>'.repeat(4)}</div>
    <div class="grid g-side" style="margin-top:18px">
      <div class="grid" style="align-content:start">
        <div class="card">
          <div class="card-head"><h3>Azure Blob Storage</h3><span class="badge b-blue" id="cont">container</span><div class="spacer"></div>
            <button class="btn btn-ghost btn-sm" id="refresh">↻ Refresh</button></div>
          <div class="dropzone" id="drop"><div style="font-size:30px">⬆</div><b>Drop PDF, DOCX or TXT files here</b><div class="small">or click to choose · uploaded by document-service (ADMIN only)</div>
            <input type="file" id="file" multiple accept=".pdf,.docx,.txt" class="hidden"></div>
          <div id="uploads" style="margin-top:10px"></div>
          <div id="blobs" style="margin-top:14px"></div>
        </div>
        <div class="card"><div class="card-head"><h3>Ingestion</h3><div class="spacer"></div>
          <label class="small row" style="gap:6px"><input type="checkbox" id="force"> force re-embed</label>
          <button class="btn btn-accent" id="ingest" data-busy="Ingesting…">▶ Run ingestion</button></div>
          <div class="small muted">Reads every blob → extracts text per page → token chunks with overlap → Azure OpenAI embeddings → Qdrant. Unchanged blobs (same ETag) are skipped; changed blobs replace their chunks; deleted blobs are removed. Chunk IDs are deterministic, so nothing is duplicated.</div>
          <div id="ingestRes" style="margin-top:12px"></div></div>
      </div>
      <div class="card" style="align-self:start"><div class="card-head"><h3>Vector database</h3><div class="spacer"></div><a class="small" href="http://localhost:6333/dashboard" target="_blank">Qdrant dashboard ↗</a></div><div id="vstats"></div></div>
    </div>`;

  const loadVector = async () => {
    const v = await api("/ai/vector/stats", { quiet: true }).catch((e) => ({ error: e.message }));
    if (v.error) { $("#vstats").innerHTML = `<div class="empty small">${esc(v.error)}</div>`; return v; }
    $("#vstats").innerHTML = `<dl class="kv small"><dt>Collection</dt><dd class="mono">${esc(v.collection)}</dd><dt>Total chunks</dt><dd><b style="font-size:20px">${num(v.points)}</b></dd>
      <dt>Vector size</dt><dd>${v.vector_size ?? "–"} · ${esc(v.distance || "")}</dd><dt>Chunk / overlap</dt><dd>${v.settings.chunk_size} / ${v.settings.chunk_overlap} tokens</dd>
      <dt>top-k / threshold</dt><dd>${v.settings.top_k} / ${v.settings.similarity_threshold}</dd><dt>Embedding</dt><dd>${esc(v.settings.embedding_deployment)}</dd></dl>
      <hr class="sep">${v.documents.length ? `<table class="t"><thead><tr><th>Document</th><th class="num">Pages</th><th class="num">Chunks</th><th></th></tr></thead><tbody>
      ${v.documents.map((d) => `<tr><td class="small"><b>${esc(d.blob_name)}</b><div class="tiny muted">ingested ${when(d.ingested_at)}</div></td><td class="num">${d.pages}</td>
        <td class="num">${d.points_in_qdrant}</td><td><button class="btn btn-ghost btn-sm" data-doc="${esc(d.blob_name)}">View</button></td></tr>`).join("")}</tbody></table>`
      : `<div class="empty small">No chunks yet - run ingestion.</div>`}`;
    $("#vstats").querySelectorAll("[data-doc]").forEach((b) => b.onclick = async () => {
      const chunks = await api(`/ai/vector/chunks?doc=${encodeURIComponent(b.dataset.doc)}&limit=50`);
      modal(`Chunks of ${b.dataset.doc}`, chunks.map((c) => `<div class="card" style="margin-bottom:10px;padding:14px"><div class="row small">
        <span class="badge b-blue">#${c.chunk_index}</span><span class="badge">page ${c.page}${c.page_end !== c.page ? "–" + c.page_end : ""}</span><span class="badge">${c.token_count} tokens</span>
        <span class="tiny mono muted">${esc(c.chunk_id)}</span></div><div class="small" style="white-space:pre-wrap;margin-top:8px">${esc(c.text)}</div>
        <div class="tiny muted" style="margin-top:6px">blob: ${esc(c.blob_path)} · uploaded ${esc(c.upload_date)} · etag ${esc(c.etag)}</div></div>`).join(""), { wide: true });
    });
    return v;
  };

  const loadBlobs = async () => {
    const docs = await api("/documents", { quiet: true }).catch((e) => ({ error: e.message }));
    if (docs.error) { $("#blobs").innerHTML = `<div class="empty small">⚠ ${esc(docs.error)}<br>Check AZURE_STORAGE_CONNECTION_STRING in .env</div>`; return []; }
    $("#cont").textContent = docs[0]?.blob_path.split("/")[0] || "bank-policies";
    $("#blobs").innerHTML = docs.length ? `<div class="table-wrap"><table class="t"><thead><tr><th>Blob</th><th>Type</th><th class="num">Size</th><th>Uploaded</th><th>ETag</th><th></th></tr></thead><tbody>
      ${docs.map((d) => `<tr><td><b>${esc(d.name)}</b><div class="tiny muted">${esc(d.metadata.uploaded_by || "")}</div></td><td class="small">${esc((d.content_type || "").split("/").pop().replace("vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"))}</td>
        <td class="num small">${kb(d.size)}</td><td class="small">${when(d.last_modified)}</td><td class="tiny mono">${esc(d.etag.slice(0, 14))}</td>
        <td class="row" style="flex-wrap:nowrap"><button class="btn btn-ghost btn-sm" data-open="${esc(d.name)}">Open</button><button class="btn btn-danger btn-sm" data-del="${esc(d.name)}">Delete</button></td></tr>`).join("")}
      </tbody></table></div>` : `<div class="empty small">The container is empty. Upload the files from <code>sample-docs/</code>.</div>`;
    $("#blobs").querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
      if (!confirm(`Delete ${b.dataset.del} from Blob Storage? Run ingestion afterwards to remove its chunks.`)) return;
      await api(`/documents/${encodeURIComponent(b.dataset.del)}`, { method: "DELETE" }); toast("Deleted", b.dataset.del); refresh();
    });
    $("#blobs").querySelectorAll("[data-open]").forEach((b) => b.onclick = async () => {
      const res = await fetch(`/api/documents/${encodeURIComponent(b.dataset.open)}`, { headers: { Authorization: `Bearer ${localStorage.getItem("kb_token")}` } });
      window.open(URL.createObjectURL(await res.blob()), "_blank");
    });
    return docs;
  };

  const refresh = async () => {
    const [docs, v] = await Promise.all([loadBlobs(), loadVector()]);
    const usage = await api("/ai/ingest/status", { quiet: true }).catch(() => ({}));
    $("#kpis").innerHTML = [["Blobs in container", docs.length ?? 0, "Azure Blob Storage"], ["Chunks in Qdrant", num(v.points ?? 0), "vector database"],
      ["Documents indexed", (v.documents || []).length, "ingestion registry"], ["Last ingestion", usage.finished_at ? when(usage.finished_at) : "–", usage.usage ? `${num(usage.usage.embedding_tokens)} embedding tokens` : "not run yet"]]
      .map(([l, val, s]) => `<div class="card kpi"><div class="label">${l}</div><div class="value">${val}</div><div class="delta muted">${s}</div></div>`).join("");
  };

  const upload = async (files) => {
    for (const f of files) {
      const row = document.createElement("div");
      row.className = "row small"; row.innerHTML = `<span class="spin" style="width:12px;height:12px;border:2px solid var(--teal);border-right-color:transparent;border-radius:50%;animation:spin .7s linear infinite"></span> Uploading ${esc(f.name)}…`;
      $("#uploads").append(row);
      const fd = new FormData(); fd.append("file", f);
      try {
        const r = await api("/documents", { method: "POST", form: fd });
        row.innerHTML = `✅ <b>${esc(r.name)}</b> → <span class="mono tiny">${esc(r.blob_path)}</span> (${kb(r.size)})`;
      } catch (e) { row.innerHTML = `❌ ${esc(f.name)} - ${esc(e.message)}`; }
    }
    await refresh();
    toast("Upload finished", "Run ingestion to index new or changed documents");
  };
  const drop = $("#drop");
  drop.onclick = () => $("#file").click();
  $("#file").onchange = (e) => upload([...e.target.files]);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => upload([...e.dataTransfer.files]));
  $("#refresh").onclick = refresh;
  $("#ingest").onclick = (e) => withBusy(e.currentTarget, async () => {
    const r = await api("/ai/ingest", { method: "POST", body: { force: $("#force").checked } });
    const color = { ingested: "b-green", skipped_unchanged: "", removed: "b-amber", failed: "b-red" };
    $("#ingestRes").innerHTML = `<div class="row small" style="margin-bottom:8px"><span class="badge b-green">${r.ingested} ingested</span><span class="badge">${r.skipped} unchanged</span>
      <span class="badge b-amber">${r.removed} removed</span><span class="badge b-red">${r.failed} failed</span><span class="badge b-blue">${num(r.total_chunks)} chunks total</span>
      <span class="badge">${num(r.usage.embedding_tokens)} embedding tokens · $${r.usage.estimated_cost_usd}</span><span class="badge">${num(r.duration_ms)} ms</span></div>
      <table class="t"><thead><tr><th>Blob</th><th>Status</th><th class="num">Pages</th><th class="num">Chunks</th><th class="num">Tokens</th></tr></thead><tbody>
      ${r.documents.map((d) => `<tr><td class="small">${esc(d.blob)}</td><td><span class="badge ${color[d.status] || ""}">${d.status}</span>${d.error ? `<div class="tiny dr">${esc(d.error)}</div>` : ""}</td>
      <td class="num">${d.pages ?? "–"}</td><td class="num">${d.chunks ?? "–"}</td><td class="num">${d.tokens ? num(d.tokens) : "–"}</td></tr>`).join("")}</tbody></table>`;
    toast("Ingestion complete", `${r.total_chunks} chunks in ${r.collection}`);
    await refresh();
  }).catch(() => {});
  await refresh();
}
