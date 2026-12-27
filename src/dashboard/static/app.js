const state = {
  overview: null,
  selectedRunId: null,
  runData: null,
  drawerStage: null,
  drawerTab: "overview",
  drawerLogs: [],
  pollTimer: null,
};

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmtUsd(val) {
  return `$${Number(val || 0).toFixed(4)}`;
}

function fmtTime(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      hour12: false,
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

function runFileUrl(runId, absOrRelPath) {
  const raw = String(absOrRelPath || "");
  const marker = `/${runId}/`;
  const idx = raw.indexOf(marker);
  const rel = idx >= 0 ? raw.slice(idx + marker.length) : raw.split("/").pop();
  return `/api/runs/${encodeURIComponent(runId)}/files/${encodeURI(rel)}`;
}

function showBanner(msg, isError = false) {
  const el = document.getElementById("banner-alert");
  if (!msg) {
    el.classList.add("hidden");
    return;
  }
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
}

function updateClock() {
  const el = document.getElementById("ist-clock");
  el.textContent = new Date().toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour12: false,
  });
}

async function fetchJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let payload = {};
  try {
    payload = text ? JSON.parse(text) : {};
  } catch {
    payload = { detail: text };
  }
  if (!res.ok) {
    throw new Error(payload.detail || `HTTP ${res.status}`);
  }
  return payload;
}

async function loadOverview() {
  const data = await fetchJson("/api/overview");
  state.overview = data;

  document.getElementById("channel-subtitle").textContent =
    `${data.channel.name} • Daily ${data.channel.daily_run_time} ${data.channel.timezone} • ${data.channel.language.toUpperCase()}`;

  const b = data.budget;
  document.getElementById("budget-text").textContent = `$${b.spent_usd.toFixed(2)} / $${b.daily_budget_usd.toFixed(2)}`;
  document.getElementById("budget-bar").style.width = `${Math.min(b.utilization_pct, 100)}%`;

  const q = data.quota;
  document.getElementById("quota-insert-text").textContent =
    `${q.videos_insert_used} / ${q.videos_insert_limit}${q.quota_exceeded_until_pt_midnight ? " (HALTED)" : ""}`;
  document.getElementById("quota-pool-text").textContent =
    `${q.default_pool_used.toLocaleString()} / ${q.default_pool_limit.toLocaleString()}`;

  const s = data.active_series;
  document.getElementById("series-pill").textContent =
    `Series: ${s.series_name} (${s.completed_parts}/${s.total_parts} done)`;

  const select = document.getElementById("run-select");
  const prev = state.selectedRunId;
  select.innerHTML = data.runs.length
    ? data.runs.map((r) => `<option value="${esc(r.run_id)}">${esc(r.run_id)} (${esc(r.mode)} • ${esc(r.status)})</option>`).join("")
    : `<option value="">No runs yet</option>`;

  if (prev && data.runs.some((r) => r.run_id === prev)) {
    select.value = prev;
  } else if (data.active_run_id && data.runs.some((r) => r.run_id === data.active_run_id)) {
    state.selectedRunId = data.active_run_id;
    select.value = data.active_run_id;
  } else if (data.runs.length) {
    state.selectedRunId = data.runs[0].run_id;
    select.value = state.selectedRunId;
  } else {
    state.selectedRunId = null;
  }

  document.getElementById("runs-count").textContent = `${data.runs.length} runs`;
  const tbody = document.getElementById("runs-table-body");
  tbody.innerHTML = data.runs.length
    ? data.runs
        .map(
          (r) => `
      <tr data-run-id="${esc(r.run_id)}">
        <td class="mono">${esc(r.run_id)}</td>
        <td>${esc(r.mode)}</td>
        <td>${esc(r.publish_mode)}</td>
        <td><span class="status-badge ${esc(r.status)}">${esc(r.status)}</span></td>
        <td class="mono">${fmtUsd(r.total_estimated_cost_usd)}</td>
        <td class="muted">${esc(fmtTime(r.updated_at))}</td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="6" class="muted">No runs recorded yet. Click "Run Dry Run (Zero Cost)" to start.</td></tr>`;

  tbody.querySelectorAll("tr[data-run-id]").forEach((row) => {
    row.addEventListener("click", () => {
      state.selectedRunId = row.dataset.runId;
      select.value = state.selectedRunId;
      loadSelectedRun();
    });
  });

  const archiveEl = document.getElementById("topic-archive");
  archiveEl.innerHTML = data.topic_archive.length
    ? data.topic_archive
        .map(
          (t) => `<div class="archive-item"><strong>${esc(t.title)}</strong><div class="muted mono">${esc(t.series_name)} • Pt ${esc(t.part)}/${esc(t.total_parts)} • ${esc(t.run_id)}</div></div>`
        )
        .join("")
    : `<div class="muted">No live topics published yet. Dry runs do not pollute the live archive.</div>`;

  const envEl = document.getElementById("env-grid");
  envEl.innerHTML = Object.entries(data.env_status)
    .map(
      ([name, isSet]) =>
        `<div class="env-pill" title="${esc(name)}"><span>${esc(name.replace("_", "_\u200b"))}</span><span class="env-dot ${isSet ? "set" : ""}"></span></div>`
    )
    .join("");
}

async function loadSelectedRun() {
  const flowEl = document.getElementById("pipeline-flow");
  const badgeEl = document.getElementById("run-status-badge");

  if (!state.selectedRunId) {
    state.runData = null;
    badgeEl.className = "status-badge idle";
    badgeEl.textContent = "IDLE";
    const stages = state.overview?.pipeline_stages || [];
    flowEl.innerHTML = stages
      .map(
        (stage, i) => `
      <div class="stage-card">
        <div class="stage-card-top"><span class="stage-num">STAGE ${i}</span><span class="status-badge idle">idle</span></div>
        <h3 class="stage-name">${esc(stage)}</h3>
        <div class="stage-stats"><span>0.00s</span><span>$0.0000</span></div>
      </div>`
      )
      .join("");
    return;
  }

  const data = await fetchJson(`/api/runs/${encodeURIComponent(state.selectedRunId)}`);
  state.runData = data;
  const runState = data.state;

  badgeEl.className = `status-badge ${runState.status}`;
  badgeEl.textContent = runState.status.replaceAll("_", " ");

  if (runState.status === "waiting_approval") {
    showBanner(`Run ${runState.run_id} is paused before Stage 5 (video_publisher) awaiting Boss approval.`);
  } else if (runState.error_reason) {
    showBanner(runState.error_reason, true);
  } else {
    showBanner("");
  }

  const stages = state.overview?.pipeline_stages || Object.keys(runState.workers);
  flowEl.innerHTML = stages
    .map((stage, i) => {
      const w = runState.workers[stage];
      if (!w) return "";
      const hb = w.heartbeat_at ? `Heartbeat: ${fmtTime(w.heartbeat_at)}` : "Waiting to start";
      return `
      <button class="stage-card" type="button" data-stage="${esc(stage)}">
        <div class="stage-card-top">
          <span class="stage-num">STAGE ${i}</span>
          <span class="status-badge ${esc(w.status)}">${esc(w.status.replaceAll("_", " "))}</span>
        </div>
        <h3 class="stage-name">${esc(w.display_name)}</h3>
        <div class="stage-stats">
          <span>${Number(w.elapsed_sec || 0).toFixed(2)}s</span>
          <span>${fmtUsd(w.estimated_cost_usd)}</span>
        </div>
        <div class="stage-heartbeat">${esc(hb)}</div>
      </button>`;
    })
    .join("");

  flowEl.querySelectorAll("button[data-stage]").forEach((btn) => {
    btn.addEventListener("click", () => openDrawer(btn.dataset.stage));
  });

  if (state.drawerStage) {
    await refreshDrawerContent();
  }
}

async function openDrawer(stage) {
  state.drawerStage = stage;
  state.drawerTab = "overview";
  document.getElementById("drawer-backdrop").classList.remove("hidden");
  document.getElementById("inspector-drawer").classList.remove("hidden");
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === "overview"));
  await refreshDrawerContent();
}

function closeDrawer() {
  state.drawerStage = null;
  document.getElementById("drawer-backdrop").classList.add("hidden");
  document.getElementById("inspector-drawer").classList.add("hidden");
}

async function refreshDrawerContent() {
  if (!state.drawerStage || !state.runData) return;
  const runState = state.runData.state;
  const w = runState.workers[state.drawerStage];
  if (!w) return;

  document.getElementById("drawer-stage-id").textContent = `STAGE ${w.order} • ${w.stage}`;
  document.getElementById("drawer-title").textContent = w.display_name;
  const badge = document.getElementById("drawer-status-badge");
  badge.className = `status-badge ${w.status}`;
  badge.textContent = w.status.replaceAll("_", " ");

  document.getElementById("drawer-meta").innerHTML = `
    <span>Attempts: ${w.attempts}</span>
    <span>Repairs: ${w.repair_attempts}</span>
    <span>Elapsed: ${Number(w.elapsed_sec || 0).toFixed(2)}s</span>
    <span>Cost: ${fmtUsd(w.estimated_cost_usd)}</span>
  `;

  const approveBtn = document.getElementById("btn-approve-publish");
  approveBtn.classList.toggle(
    "hidden",
    !(w.stage === "video_publisher" && (w.status === "waiting_approval" || runState.status === "waiting_approval"))
  );

  const body = document.getElementById("drawer-body");
  if (state.drawerTab === "prompt") {
    body.innerHTML = `<pre class="code-block">${esc(w.prompt_input || "No prompt recorded yet.")}</pre>`;
    return;
  }

  if (state.drawerTab === "json") {
    if (w.stage === "script_writer" && w.output_json) {
      body.innerHTML = `
        <p class="muted">Edit script JSON directly and save to approve before generating media:</p>
        <textarea id="script-editor-area" class="json-editor">${esc(JSON.stringify(w.output_json, null, 2))}</textarea>
        <div><button id="btn-save-script" class="btn btn-amber" type="button">Edit &amp; Approve Script</button></div>
      `;
      document.getElementById("btn-save-script").addEventListener("click", async () => {
        try {
          const parsed = JSON.parse(document.getElementById("script-editor-area").value);
          await fetchJson(`/api/runs/${encodeURIComponent(runState.run_id)}/script`, {
            method: "PUT",
            body: JSON.stringify({ script: parsed }),
          });
          showBanner("Script saved and approved by Boss.");
          await loadSelectedRun();
        } catch (err) {
          showBanner(`Script save failed: ${err.message}`, true);
        }
      });
    } else {
      body.innerHTML = `<pre class="code-block">${esc(w.output_json ? JSON.stringify(w.output_json, null, 2) : "No JSON output yet.")}</pre>`;
    }
    return;
  }

  if (state.drawerTab === "logs") {
    const logs = await fetchJson(
      `/api/runs/${encodeURIComponent(runState.run_id)}/logs?stage=${encodeURIComponent(w.stage)}&limit=150`
    );
    body.innerHTML = logs.length
      ? logs
          .map(
            (l) =>
              `<div class="log-row ${esc(l.level)}"><strong>[${esc(l.level)}]</strong> ${esc(l.event)} — ${esc(l.message)}<div class="muted">${esc(fmtTime(l.ts))}</div></div>`
          )
          .join("")
      : `<div class="muted">No JSONL logs recorded for this stage yet.</div>`;
    return;
  }

  // Assets & QA tab
  let html = "";
  if (w.error_message) {
    html += `<div class="banner-alert error"><strong>Error:</strong> ${esc(w.error_message)}</div>`;
  }
  if (w.error_traceback) {
    html += `<pre class="code-block">${esc(w.error_traceback)}</pre>`;
  }

  if (w.stage === "script_writer" && w.output_json) {
    const s = w.output_json;
    html += `<div class="archive-item"><strong>${esc(s.title)}</strong><div class="muted">Hook: ${esc(s.hook)}</div></div>`;
    html += (s.scenes || [])
      .map(
        (sc) => `<div class="archive-item"><strong>Scene ${sc.scene_id} (${sc.duration_sec}s)</strong><div class="muted">${esc(sc.voiceover_text)}</div><div class="muted mono">Style: ${esc(sc.voice_style)} | Caption: ${esc(sc.caption_text)}</div></div>`
      )
      .join("");
  }

  const mediaFiles = (w.artifacts || []).filter((p) => /\.(mp4|png|jpg|jpeg|wav|mp3)$/i.test(p));
  if (mediaFiles.length) {
    html += `<div class="media-preview-grid">`;
    for (const filePath of mediaFiles) {
      const url = runFileUrl(runState.run_id, filePath);
      const fname = filePath.split("/").pop();
      if (/\.mp4$/i.test(filePath)) {
        html += `<div class="media-card"><video controls preload="metadata" src="${esc(url)}"></video><div class="media-caption">${esc(fname)}</div></div>`;
      } else if (/\.(png|jpg|jpeg)$/i.test(filePath)) {
        html += `<div class="media-card"><img src="${esc(url)}" alt="${esc(fname)}" /><div class="media-caption">${esc(fname)}</div></div>`;
      } else {
        html += `<div class="media-card"><audio controls preload="metadata" src="${esc(url)}"></audio><div class="media-caption">${esc(fname)}</div></div>`;
      }
    }
    html += `</div>`;
  }

  if (w.qa_report) {
    html += `<h3 class="subhead">QA Critic Gate (${w.qa_report.passed ? "PASSED" : "FAILED"})</h3>`;
    html += w.qa_report.checks
      .map(
        (c) => `<div class="qa-item"><span><strong>${esc(c.name)}</strong><div class="muted">${esc(c.detail)}</div></span><span class="status-badge ${c.passed ? "passed" : c.severity === "warning" ? "waiting_approval" : "failed"}">${c.passed ? "pass" : c.severity}</span></div>`
      )
      .join("");
  }

  body.innerHTML = html || `<div class="muted">No assets or QA checks yet for this worker.</div>`;
}

async function triggerAction(path, body = null, okMsg = "") {
  try {
    const res = await fetchJson(path, {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.run_id) state.selectedRunId = res.run_id;
    if (okMsg) showBanner(okMsg.replace("{run_id}", res.run_id || state.selectedRunId));
    await loadOverview();
    await loadSelectedRun();
  } catch (err) {
    showBanner(`Action failed: ${err.message}`, true);
  }
}

document.getElementById("run-select").addEventListener("change", (e) => {
  state.selectedRunId = e.target.value || null;
  loadSelectedRun();
});

document.getElementById("btn-run-mock").addEventListener("click", () =>
  triggerAction("/api/runs/start", { mock: true, publish_mode: "DRY_RUN", auto_approve: true }, "Started zero-cost dry run {run_id}")
);
document.getElementById("btn-run-live").addEventListener("click", () =>
  triggerAction("/api/runs/start", { mock: false, publish_mode: "PRIVATE_REVIEW", auto_approve: false }, "Started live run {run_id} (pauses before Stage 5)")
);
document.getElementById("btn-pause").addEventListener("click", () => {
  if (state.selectedRunId) triggerAction(`/api/runs/${encodeURIComponent(state.selectedRunId)}/pause`, null, "Pause requested for {run_id}");
});
document.getElementById("btn-resume").addEventListener("click", () => {
  if (state.selectedRunId) triggerAction(`/api/runs/${encodeURIComponent(state.selectedRunId)}/resume`, null, "Resumed {run_id}");
});
document.getElementById("btn-abort").addEventListener("click", () => {
  if (state.selectedRunId) triggerAction(`/api/runs/${encodeURIComponent(state.selectedRunId)}/abort`, null, "Abort requested for {run_id}");
});

document.getElementById("btn-close-drawer").addEventListener("click", closeDrawer);
document.getElementById("drawer-backdrop").addEventListener("click", closeDrawer);

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.drawerTab = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
    refreshDrawerContent();
  });
});

document.getElementById("btn-retry-stage").addEventListener("click", () => {
  if (state.selectedRunId && state.drawerStage) {
    triggerAction(
      `/api/runs/${encodeURIComponent(state.selectedRunId)}/retry`,
      { from_stage: state.drawerStage },
      `Retrying ${state.drawerStage} on {run_id}`
    );
  }
});

document.getElementById("btn-approve-publish").addEventListener("click", () => {
  if (state.selectedRunId) {
    triggerAction(
      `/api/runs/${encodeURIComponent(state.selectedRunId)}/approve-publish`,
      { publish_mode: "PRIVATE_REVIEW", trigger_now: true },
      "Approved Stage 5 publish for {run_id}"
    );
  }
});

async function tick() {
  try {
    await loadOverview();
    await loadSelectedRun();
  } catch (err) {
    showBanner(`Dashboard poll error: ${err.message}`, true);
  }
}

updateClock();
setInterval(updateClock, 1000);
tick();
state.pollTimer = setInterval(tick, 3000);
