let lastState = null;
let tuningLoaded = false;

function $(id) { return document.getElementById(id); }

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 2600);
}

async function apiGet(url) {
  const r = await fetch(url, { cache: "no-store" });
  return r.json();
}

async function apiPost(url, body = {}) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return r.json();
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

// 页签切换
document.querySelectorAll(".nav-item").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-item").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.tab;
    $("tab-" + tab).classList.add("active");
    if (tab === "logs") refreshLogs();
    if (tab === "tuning") refreshRepMemory();
  });
});

// 一键复制
document.querySelectorAll("[data-copy]").forEach(btn => {
  btn.addEventListener("click", async () => {
    const txt = $(btn.dataset.copy).textContent.trim();
    try {
      await navigator.clipboard.writeText(txt);
      showToast("已复制：" + txt);
    } catch {
      showToast("复制失败，请手动选中复制");
    }
  });
});

function renderState(st) {
  lastState = st;
  const hw = st.hardware;
  const gpu = hw.gpu;
  const ram = hw.ram;
  const rec = hw.recommendation;
  const eng = st.engine;
  const proxy = st.proxy;
  const cat = st.catalog;
  const cfg = st.config;

  // 顶部硬件条
  $("top-gpu-name").textContent = gpu.available ? `${gpu.name} (${gpu.total_gib}G)` : gpu.name;
  $("top-vram").textContent = gpu.available ? `${gpu.free_mib} MiB / ${gpu.total_mib} MiB` : "无独显";
  $("top-ram").textContent = `${ram.avail_gib} GB / ${ram.total_gib} GB`;
  $("top-cuda").textContent = gpu.available ? (gpu.cuda_version ? `CUDA ${gpu.cuda_version}` : "未知") : "无 CUDA";
  $("top-cuda-pill").className = "pill " + (gpu.cuda13_ready ? "pill-ok" : "pill-warn");

  // 警告横幅
  const warnBox = $("hw-warning-box");
  if (rec.warnings && rec.warnings.length > 0) {
    warnBox.innerHTML = rec.warnings.map(w => `<div>⚠ ${escapeHtml(w)}</div>`).join("");
    warnBox.classList.remove("hidden");
  } else {
    warnBox.classList.add("hidden");
  }

  // 引擎状态
  const stateMap = {
    stopped: ["未启动", "badge-off", "dot-off"],
    starting: ["加载中...", "badge-warn", "dot-warn"],
    ready: ["已就绪", "badge-ok", "dot-ok"],
    external: ["已接管外部引擎", "badge-ok", "dot-ok"],
    error: ["异常", "badge-err", "dot-err"],
  };
  const [stText, badgeCls, dotCls] = stateMap[eng.state] || stateMap.stopped;
  $("engine-badge").textContent = stText;
  $("engine-badge").className = "badge " + badgeCls;
  $("side-engine-dot").className = "status-dot " + dotCls;
  $("side-engine-text").textContent = "引擎：" + stText;
  $("engine-subtitle").textContent = eng.message || "";

  $("ov-tier-label").textContent = rec.label;
  $("ov-tier-reason").textContent = "硬件体检建议：" + rec.reason;
  $("ov-engine-label").textContent = eng.engine_label || cat.engine.status_text || cat.engine.name;
  $("ov-model-label").textContent = eng.model_label || (cat.local_models[0]?.name || "尚未导入模型");

  let arenaText = "--";
  if (eng.arena_active === true) arenaText = "Expert Arena 零读盘" + (eng.hot_experts ? ` · 热专家 ${eng.hot_experts}` : "");
  else if (eng.arena_active === false) arenaText = "内存回退模式" + (eng.hot_experts ? ` · 热专家 ${eng.hot_experts}` : "");
  else if (eng.hot_experts) arenaText = `热专家 ${eng.hot_experts}`;
  $("ov-arena-label").textContent = arenaText;

  const isRunning = eng.state === "starting" || eng.state === "ready";
  $("btn-start-engine").disabled = isRunning;
  $("btn-stop-engine").disabled = !isRunning;

  // 代理状态与接入卡片
  $("proxy-badge").textContent = proxy.running ? `在线 :${proxy.port}` : "未启动";
  $("proxy-badge").className = "badge " + (proxy.running ? "badge-ok" : "badge-err");
  $("side-proxy-dot").className = "status-dot " + (proxy.running ? "dot-ok" : "dot-err");
  $("side-proxy-text").textContent = proxy.running ? `中转已就绪 :${proxy.port}` : "中转未运行";
  $("copy-api-url").textContent = `http://${cfg.proxy_host}:${cfg.proxy_port}/v1`;
  $("copy-model-name").textContent = cfg.default_model_alias || "rimtalk-local";

  // 统计数字
  const ps = proxy.stats || {};
  $("st-total").textContent = ps.total || 0;
  $("st-avg-ms").textContent = ps.avg_ms ? `${(ps.avg_ms / 1000).toFixed(2)}s` : "--";
  $("st-ttft-ms").textContent = ps.avg_ttft_ms ? `${(ps.avg_ttft_ms / 1000).toFixed(2)}s` : "--";
  $("st-rep-hits").textContent = ps.anti_rep_hits || 0;
  $("st-jsonl-fix").textContent = ps.jsonl_fixes || 0;
  $("st-saved-chars").textContent = ps.saved_chars || 0;

  // 推荐引擎与模型
  $("sel-mirror").value = cfg.download_mirror || "hf-mirror";
  $("rec-engine-name").textContent = cat.engine.name;
  $("rec-engine-desc").textContent = cat.engine.desc;
  $("rec-engine-status").textContent = cat.engine.installed ? `已就绪 · ${cat.engine.status_text}` : `未安装 · ${cat.engine.status_text}`;
  $("rec-engine-status").className = "badge " + (cat.engine.installed ? "badge-ok" : "badge-warn");
  $("rec-engine-link").href = cat.engine.download_url;

  $("rec-model-name").textContent = cat.model.name;
  $("rec-model-desc").textContent = cat.model.summary;
  $("rec-model-tags").innerHTML = (cat.model.tags || []).map(t => `<span class="tag">${escapeHtml(t)}</span>`).join("");
  $("btn-download-rec").dataset.modelId = cat.model.id;
  $("btn-download-rec").disabled = !!cat.model.installed;
  $("btn-download-rec").textContent = cat.model.installed ? "推荐模型已下载" : `一键下载 (${cat.model.size_gb} GB)`;
  $("rec-model-status").textContent = cat.model.installed ? "已存在于 models/" : "支持断点续传";

  // 下载任务进度
  const dlBox = $("download-list");
  if (st.downloads && st.downloads.length > 0) {
    dlBox.classList.remove("hidden");
    dlBox.innerHTML = st.downloads.map(d => `
      <div class="dl-row">
        <div class="dl-head">
          <strong>${escapeHtml(d.name)}</strong>
          <span>${escapeHtml(d.message)} ${d.speed_mb_s ? `(${d.speed_mb_s} MB/s)` : ""}</span>
        </div>
        <div class="progress-bar"><div class="progress-fill" style="width:${d.percent}%"></div></div>
      </div>
    `).join("");
  } else {
    dlBox.classList.add("hidden");
  }

  // 本地已就绪模型列表
  const locList = $("local-models-list");
  if (!cat.local_models || cat.local_models.length === 0) {
    locList.innerHTML = `<div class="muted">models/ 目录暂为空。可点击上方“一键下载推荐模型”，或把已有 .gguf 拖入 models/ 目录。</div>`;
  } else {
    locList.innerHTML = cat.local_models.map(m => {
      const selected = cfg.selected_model === m.id || cfg.selected_model === m.path || (!cfg.selected_model && m === cat.local_models[0]);
      return `
        <div class="list-row ${selected ? "selected" : ""}">
          <div>
            <div class="list-title">${escapeHtml(m.name)}</div>
            <div class="list-sub">${escapeHtml(m.badge)} · ${m.size_gb ? m.size_gb + " GB · " : ""}${escapeHtml(m.path)}</div>
          </div>
          <button class="btn btn-sm ${selected ? "btn-primary" : "btn-ghost"}" onclick="selectLocalModel('${escapeHtml(m.id)}')">
            ${selected ? "当前使用" : "选用"}
          </button>
        </div>
      `;
    }).join("");
  }

  // 全档位推荐模型目录
  $("all-models-list").innerHTML = (cat.all_models || []).map(m => `
    <div class="list-row ${m.is_recommended ? "selected" : ""}">
      <div>
        <div class="list-title">${escapeHtml(m.name)} ${m.is_recommended ? '<span class="badge badge-ok">最适合本机</span>' : ""}</div>
        <div class="list-sub">${m.size_gb} GB · 需 ${m.vram_min_gb}G 显存 / ${m.ram_min_gb}G 内存</div>
      </div>
      <button class="btn btn-sm ${m.installed ? "btn-ghost" : "btn-accent"}" ${m.installed ? "disabled" : ""} onclick="startDownload('${escapeHtml(m.id)}')">
        ${m.installed ? "已下载" : "下载"}
      </button>
    </div>
  `).join("");

  // 调优表单只初始化一次，避免覆盖用户正在编辑的输入
  if (!tuningLoaded) {
    tuningLoaded = true;
    const rm = cfg.rimtalk;
    $("sw-topic-spark").checked = !!rm.topic_spark;
    $("sw-anti-rep").checked = !!rm.anti_rep;
    $("sw-compact-jsonl").checked = !!rm.compact_jsonl;
    $("sw-compress-mem").checked = !!rm.compress_memory;
    $("sw-mood-fix").checked = !!rm.mood_fix;
    $("in-effort").value = rm.reasoning_effort || "none";
    $("in-temp").value = rm.temperature;
    $("in-penalty").value = rm.presence_penalty;
    $("in-model-alias").value = cfg.default_model_alias || "rimtalk-local";
    $("txt-sparks").value = (cfg.topic_sparks || []).join("\n");
  }

  // 实时对话流
  const traces = proxy.recent_traces || [];
  $("traces-list").innerHTML = traces.length === 0
    ? `<div class="muted">暂无 RimTalk 对话记录。启动模型后可在总览页点“发送模拟对话测试”或直接进游戏聊天。</div>`
    : traces.map(t => `
      <div class="trace-item">
        <div class="trace-top">
          <span><strong>#${t.id}</strong> [${escapeHtml(t.time)}] ${escapeHtml(t.sub_type)} · ${escapeHtml(t.npc || "-")}</span>
          <span>HTTP ${t.status} · 总 ${(t.duration_ms / 1000).toFixed(2)}s · 首字 ${(t.ttft_ms / 1000).toFixed(2)}s ${t.anti_rep_retried ? "· 反重复重写" : ""} ${t.jsonl_fixed ? "· JSONL修正" : ""}</span>
        </div>
        <div class="trace-preview">${escapeHtml(t.error || t.resp_preview || (t.patches || []).join(" / "))}</div>
      </div>
    `).join("");
}

window.selectLocalModel = async (id) => {
  await apiPost("/api/config", { selected_model: id });
  showToast("已切换选中模型");
  pollStatus();
};

window.startDownload = async (modelId) => {
  const res = await apiPost("/api/download/model", { model_id: modelId });
  showToast(res.message || "已开始下载");
  pollStatus();
};

async function pollStatus(forceHw = false) {
  try {
    const st = await apiGet("/api/status" + (forceHw ? "?force_hw=1" : ""));
    renderState(st);
  } catch {}
}

async function refreshLogs() {
  try {
    const d = await apiGet("/api/logs");
    $("engine-log-view").textContent = (d.engine_logs || []).join("\n") || "（暂无引擎日志）";
    $("proxy-log-view").textContent = (d.proxy_logs || []).join("\n") || "（暂无代理日志）";
  } catch {}
}

async function refreshRepMemory() {
  try {
    const d = await apiGet("/api/rep_memory");
    const items = d.items || [];
    $("rep-mem-count").textContent = items.length;
    $("rep-mem-list").innerHTML = items.length === 0
      ? `<div class="muted">当前反重复记忆库为空</div>`
      : items.slice().reverse().map(x => `
        <div class="rep-item"><span class="rep-name">${escapeHtml(x.name || "殖民者")}</span>${escapeHtml(x.text)}</div>
      `).join("");
  } catch {}
}

// 按钮事件绑定
$("btn-refresh-hw").addEventListener("click", () => {
  pollStatus(true);
  showToast("已重新完成硬件体检");
});

$("btn-start-engine").addEventListener("click", async () => {
  $("btn-start-engine").disabled = true;
  const res = await apiPost("/api/engine/start");
  showToast(res.message || "正在启动引擎");
  pollStatus();
});

$("btn-stop-engine").addEventListener("click", async () => {
  const res = await apiPost("/api/engine/stop");
  showToast(res.message || "引擎已停止");
  pollStatus();
});

$("btn-self-test").addEventListener("click", async () => {
  $("test-status").textContent = "正在通过中转请求本地模型...";
  $("test-output").classList.add("hidden");
  const res = await apiPost("/api/proxy/test");
  if (res.ok) {
    $("test-status").textContent = `测试通过！耗时 ${(res.elapsed_ms / 1000).toFixed(2)} 秒`;
    $("test-output").textContent = res.reply || "(空响应)";
    $("test-output").classList.remove("hidden");
  } else {
    $("test-status").textContent = "测试失败：" + (res.error || "请先启动本地模型");
  }
  pollStatus();
});

$("btn-download-rec").addEventListener("click", () => {
  const id = $("btn-download-rec").dataset.modelId;
  if (id) window.startDownload(id);
});

$("sel-mirror").addEventListener("change", async () => {
  await apiPost("/api/config", { download_mirror: $("sel-mirror").value });
  showToast("已切换下载镜像源");
  pollStatus();
});

$("btn-open-models-dir").addEventListener("click", () => apiPost("/api/open_dir", { kind: "models" }));
$("btn-open-runtime-dir").addEventListener("click", () => apiPost("/api/open_dir", { kind: "runtime" }));

$("btn-save-tuning").addEventListener("click", async () => {
  const sparks = $("txt-sparks").value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  await apiPost("/api/config", {
    default_model_alias: $("in-model-alias").value.trim() || "rimtalk-local",
    rimtalk: {
      topic_spark: $("sw-topic-spark").checked,
      anti_rep: $("sw-anti-rep").checked,
      compact_jsonl: $("sw-compact-jsonl").checked,
      compress_memory: $("sw-compress-mem").checked,
      mood_fix: $("sw-mood-fix").checked,
      reasoning_effort: $("in-effort").value,
      temperature: parseFloat($("in-temp").value) || 0.85,
      presence_penalty: parseFloat($("in-penalty").value) || 0.42,
    },
    topic_sparks: sparks,
  });
  showToast("RimTalk 调优参数已热生效");
  pollStatus();
});

$("btn-clear-rep").addEventListener("click", async () => {
  const res = await apiPost("/api/rep_memory/clear");
  showToast(`已清空 ${res.cleared || 0} 条反重复记忆`);
  refreshRepMemory();
});

$("btn-export-diag").addEventListener("click", () => {
  window.location.href = "/api/diagnostics";
});

// 定时轮询
pollStatus(true);
setInterval(() => {
  pollStatus(false);
  if ($("tab-logs").classList.contains("active")) refreshLogs();
}, 2500);
