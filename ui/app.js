let lastState = null;
let tuningLoaded = false;
let currentSandboxMode = "jsonl";
const historyVram = [];
const historyRam = [];
const MAX_POINTS = 28;

const SANDBOX_SAMPLES = {
  jsonl: `\`\`\`json
{
  "name": "阿强",
  "text": "刚才那波海盗差点把咱们的电池房炸了，还好小雨一枪爆头！"
}
{
  "name": "小雨",
  "text": "少贫嘴，赶紧把走廊的血迹拖干净，晚饭我还等着吃炖肉呢。"
}
\`\`\``,
  memory: `记忆列表
第12天 08:10
搬运钢铁 x75

第12天 09:20
搬运钢铁 x40

第12天 10:05
搬运钢铁 x60

第12天 11:30
清扫食堂

第12天 12:15
清扫食堂

第12天 14:00
对话参与者：阿强、小雨。两人在防线后方互相打趣谁的枪法更准。

第12天 16:40
袭击警报：3名掠夺者从南侧入侵，小雨击倒两人。

总结要求：请提炼重点事件。`,
  mood: `Colonist: 阿强
Memory: 印象极度深刻的餐厅 (+6)
Memory: 吃了精致食物 (+5)
Memory: 睡在舒适的卧室 (+4)
Current Action: 正在食堂吃晚饭`,
};

function $(id) { return document.getElementById(id); }

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 2500);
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

// 切换页签
function switchTab(tab) {
  document.querySelectorAll(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + tab));
  if (tab === "logs") refreshLogs();
  if (tab === "tuning") refreshRepMemory();
}

document.querySelectorAll(".nav-item").forEach(btn => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});
document.querySelectorAll("[data-jump]").forEach(btn => {
  btn.addEventListener("click", () => switchTab(btn.dataset.jump));
});

// 深浅色主题切换
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("rimtalk-theme", theme);
  $("ic-theme").innerHTML = theme === "dark" ? '<use href="#i-sun"/>' : '<use href="#i-moon"/>';
}
applyTheme(localStorage.getItem("rimtalk-theme") || "dark");
$("btn-theme-toggle").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme") || "dark";
  applyTheme(cur === "dark" ? "light" : "dark");
});

// 一键复制
document.querySelectorAll("[data-copy]").forEach(btn => {
  btn.addEventListener("click", async () => {
    const txt = $(btn.dataset.copy).textContent.trim();
    try {
      await navigator.clipboard.writeText(txt);
      showToast("已复制到剪贴板：" + txt);
    } catch {
      showToast("复制失败，请手动选中文本");
    }
  });
});

// 绘制原生 SVG 实时折线图
function updateLiveChart(vramPct, ramPct) {
  historyVram.push(Math.max(0, Math.min(100, Number(vramPct) || 0)));
  historyRam.push(Math.max(0, Math.min(100, Number(ramPct) || 0)));
  if (historyVram.length > MAX_POINTS) historyVram.shift();
  if (historyRam.length > MAX_POINTS) historyRam.shift();

  const toPoints = (arr) => {
    if (arr.length < 2) return "";
    return arr.map((v, i) => {
      const x = (i * 420) / (MAX_POINTS - 1);
      const y = 96 - (v * 90) / 100;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
  };
  $("line-vram").setAttribute("points", toPoints(historyVram));
  $("line-ram").setAttribute("points", toPoints(historyRam));
}

function renderTraces(traces, containerId, limit) {
  const box = $(containerId);
  const kw = ($("trace-search")?.value || "").trim().toLowerCase();
  const filtered = (traces || []).filter(t => {
    if (!kw || containerId !== "traces-list") return true;
    const hay = `${t.npc} ${t.sub_type} ${t.resp_preview} ${t.error}`.toLowerCase();
    return hay.includes(kw);
  }).slice(0, limit);

  if (filtered.length === 0) {
    box.innerHTML = `<div class="muted">暂无对话记录。启动本地引擎后，可前往“测试诊断”页发送模拟对话或直接进入环世界。</div>`;
    return;
  }
  box.innerHTML = filtered.map(t => `
    <div class="trace-item">
      <div class="trace-top">
        <span><strong>#${t.id}</strong> [${escapeHtml(t.time)}] ${escapeHtml(t.sub_type)} · ${escapeHtml(t.npc || "殖民者")}</span>
        <span>HTTP ${t.status} · 总 ${(t.duration_ms / 1000).toFixed(2)}s · 首字 ${(t.ttft_ms / 1000).toFixed(2)}s ${t.anti_rep_retried ? "· 反重复重写" : ""} ${t.jsonl_fixed ? "· JSONL兜底" : ""}</span>
      </div>
      <div class="trace-preview">${escapeHtml(t.error || t.resp_preview || (t.patches || []).join(" / "))}</div>
    </div>
  `).join("");
}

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

  // 顶部信号总线与档位副标题
  $("hdr-tier-sub").textContent = rec.label;
  $("bus-proxy-dot").className = "dot " + (proxy.running ? "dot-ok" : "dot-err");
  $("bus-proxy-meta").textContent = proxy.running ? `${proxy.host}:${proxy.port}` : "未监听";
  $("wire-game-proxy").className = "bus-wire" + (proxy.running ? " live" : "");

  const engMap = {
    stopped: ["未启动", "badge-off", "dot-off"],
    starting: ["加载中...", "badge-warn", "dot-warn"],
    ready: ["已就绪", "badge-ok", "dot-ok"],
    external: ["外部已就绪", "badge-ok", "dot-ok"],
    error: ["异常", "badge-err", "dot-err"],
  };
  const [stText, badgeCls, dotCls] = engMap[eng.state] || engMap.stopped;
  const isEngRunning = eng.state === "starting" || eng.state === "ready";
  const isEngReady = eng.state === "ready" || eng.state === "external";

  $("bus-engine-dot").className = "dot " + dotCls;
  $("bus-engine-meta").textContent = `${stText} :${eng.port}`;
  $("wire-proxy-engine").className = "bus-wire" + (isEngReady ? " live" : "");

  // 顶部一键电源按钮
  $("hdr-power-text").textContent = isEngRunning ? "停止模型" : "启动模型";
  $("btn-hdr-power").className = "btn " + (isEngRunning ? "btn-danger" : "btn-primary");

  // 左侧底栏摘要
  $("side-vram-free").textContent = gpu.available ? `${gpu.free_mib} MiB` : "无独显";
  $("side-ram-avail").textContent = `${ram.avail_gib} GB`;
  $("side-cuda-ver").textContent = gpu.available ? (gpu.cuda_version ? `CUDA ${gpu.cuda_version}` : "未知") : "无";

  // 硬件告警横幅
  const warnBox = $("hw-warning-box");
  if (rec.warnings && rec.warnings.length > 0) {
    warnBox.innerHTML = rec.warnings.map(w => `<div>${escapeHtml(w)}</div>`).join("");
    warnBox.classList.remove("hidden");
  } else {
    warnBox.classList.add("hidden");
  }

  // 新手 3 步引导状态
  const hasModel = (cat.local_models || []).length > 0 && cat.engine.installed;
  $("step-1").className = "step-item " + (hasModel ? "done" : "current");
  $("step-1-sub").textContent = hasModel ? `已就绪：${cat.local_models[0].name}` : "请先下载或导入推荐模型";
  $("step-2").className = "step-item " + (isEngReady ? "done" : (hasModel ? "current" : ""));
  $("step-2-sub").textContent = isEngReady ? "引擎在线，可随时对话" : (eng.state === "starting" ? "正在加载模型权重..." : "点击启动本地模型");
  $("btn-step-start").textContent = isEngRunning ? "停止" : "立即启动";
  $("btn-step-start").className = "btn btn-sm " + (isEngRunning ? "btn-danger" : "btn-primary");
  $("step-3").className = "step-item " + ((proxy.stats?.ok || 0) > 0 ? "done" : (isEngReady ? "current" : ""));
  $("step-3-sub").textContent = (proxy.stats?.ok || 0) > 0 ? `已成功处理 ${proxy.stats.ok} 次对话` : "复制 API 地址填入游戏并测速";

  // 硬件监控仪表盘
  $("mon-gpu-name").textContent = gpu.available ? `${gpu.name} · 驱动 ${gpu.driver_version || "--"}` : gpu.name;
  $("mon-gpu-temp").textContent = gpu.available ? `${gpu.temp_c}°C · 负载 ${gpu.util_pct}%` : "无独显";
  $("mon-vram-text").textContent = gpu.available ? `${gpu.used_mib} / ${gpu.total_mib} MiB (${gpu.percent}%)` : "--";
  $("mon-vram-bar").style.width = `${gpu.available ? gpu.percent : 0}%`;
  const vramFreeHint = gpu.available ? `留给环世界空闲显存：${gpu.free_mib} MiB (${gpu.free_gib} GB)` : "当前无独立显卡显存";
  $("mon-vram-free-hint").textContent = vramFreeHint;
  $("mon-cuda-badge").textContent = gpu.cuda13_ready ? `CUDA ${gpu.cuda_version} 兼容内置引擎` : `CUDA ${gpu.cuda_version || "无"}`;
  $("mon-cuda-badge").className = "chip " + (gpu.cuda13_ready ? "chip-ok" : "chip-warn");

  $("mon-ram-text").textContent = `${ram.used_gib} / ${ram.total_gib} GB (${ram.percent}%)`;
  $("mon-ram-bar").style.width = `${ram.percent}%`;
  $("mon-ram-avail-hint").textContent = `当前可用内存：${ram.avail_gib} GB（建议 ≥ 19.2 GB 启用零读盘 Arena）`;
  let arenaLabel = "Arena：待机";
  let arenaCls = "chip";
  if (eng.arena_active === true) { arenaLabel = "Expert Arena 零读盘已激活"; arenaCls = "chip chip-ok"; }
  else if (eng.arena_active === false) { arenaLabel = "内存回退模式（建议清理内存）"; arenaCls = "chip chip-warn"; }
  $("mon-arena-hint").textContent = arenaLabel;
  $("mon-arena-hint").className = arenaCls;

  updateLiveChart(gpu.available ? gpu.percent : 0, ram.percent);

  // 引擎主控卡
  $("ov-engine-msg").textContent = eng.message || "";
  $("ov-engine-badge").textContent = stText;
  $("ov-engine-badge").className = "badge " + badgeCls;
  $("ov-tier-label").textContent = rec.label;
  $("ov-engine-label").textContent = eng.engine_label || cat.engine.status_text || cat.engine.name;
  $("ov-model-label").textContent = eng.model_label || (cat.local_models[0]?.name || "未导入模型");
  const upTxt = eng.uptime_s ? `${Math.floor(eng.uptime_s / 60)}分${eng.uptime_s % 60}秒` : "未运行";
  $("ov-hot-uptime").textContent = `${eng.hot_experts || "--"} / ${upTxt}`;
  $("btn-start-engine").disabled = isEngRunning;
  $("btn-stop-engine").disabled = !isEngRunning;

  // RimTalk 接入卡 & KPI
  $("ov-proxy-badge").textContent = proxy.running ? `在线 :${proxy.port}` : "离线";
  $("ov-proxy-badge").className = "badge " + (proxy.running ? "badge-ok" : "badge-err");
  $("copy-api-url").textContent = `http://${cfg.proxy_host}:${cfg.proxy_port}/v1`;
  $("copy-model-name").textContent = cfg.default_model_alias || "rimtalk-local";

  const ps = proxy.stats || {};
  $("st-total").textContent = ps.total || 0;
  $("st-avg-ms").textContent = ps.avg_ms ? `${(ps.avg_ms / 1000).toFixed(2)}s` : "--";
  $("st-ttft-ms").textContent = ps.avg_ttft_ms ? `${(ps.avg_ttft_ms / 1000).toFixed(2)}s` : "--";
  $("st-rep-hits").textContent = ps.anti_rep_hits || 0;
  $("st-jsonl-fix").textContent = ps.jsonl_fixes || 0;
  $("st-saved-chars").textContent = ps.saved_chars || 0;

  // 最近对话速览 + 对话流全表
  renderTraces(proxy.recent_traces, "ov-recent-traces", 5);
  renderTraces(proxy.recent_traces, "traces-list", 30);

  // 引擎与模型页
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
  $("btn-download-rec").textContent = cat.model.installed ? "推荐模型已就绪" : `一键下载 (${cat.model.size_gb} GB)`;
  $("rec-model-status").textContent = cat.model.installed ? "已保存在 models/" : "支持断点续传";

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

  const locList = $("local-models-list");
  locList.innerHTML = (!cat.local_models || cat.local_models.length === 0)
    ? `<div class="muted">models/ 目录暂为空。可点击上方按钮下载推荐模型，或直接把 .gguf 拖入 models/ 目录。</div>`
    : cat.local_models.map(m => {
      const selected = cfg.selected_model === m.id || cfg.selected_model === m.path || (!cfg.selected_model && m === cat.local_models[0]);
      return `
        <div class="list-row ${selected ? "selected" : ""}">
          <div>
            <div class="list-title">${escapeHtml(m.name)}</div>
            <div class="list-sub">${escapeHtml(m.badge)} · ${m.size_gb ? m.size_gb + " GB · " : ""}${escapeHtml(m.path)}</div>
          </div>
          <button class="btn btn-sm ${selected ? "btn-primary" : "btn-ghost"}" type="button" onclick="selectLocalModel('${escapeHtml(m.id)}')">
            ${selected ? "当前使用" : "选用"}
          </button>
        </div>
      `;
    }).join("");

  $("all-models-list").innerHTML = (cat.all_models || []).map(m => `
    <div class="list-row ${m.is_recommended ? "selected" : ""}">
      <div>
        <div class="list-title">${escapeHtml(m.name)} ${m.is_recommended ? '<span class="badge badge-ok">最适合本机</span>' : ""}</div>
        <div class="list-sub">${m.size_gb} GB · 需 ${m.vram_min_gb}G 显存 / ${m.ram_min_gb}G 内存</div>
      </div>
      <button class="btn btn-sm ${m.installed ? "btn-ghost" : "btn-primary"}" type="button" ${m.installed ? "disabled" : ""} onclick="startDownload('${escapeHtml(m.id)}')">
        ${m.installed ? "已下载" : "下载"}
      </button>
    </div>
  `).join("");

  // 调优表单初始化一次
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
}

async function toggleEngine() {
  const st = lastState?.engine?.state;
  const isRunning = st === "starting" || st === "ready";
  const res = await apiPost(isRunning ? "/api/engine/stop" : "/api/engine/start");
  showToast(res.message || (isRunning ? "引擎已停止" : "正在启动引擎"));
  pollStatus();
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

// 绑定事件
$("btn-hdr-power").addEventListener("click", toggleEngine);
$("btn-step-start").addEventListener("click", toggleEngine);
$("btn-start-engine").addEventListener("click", async () => {
  const res = await apiPost("/api/engine/start");
  showToast(res.message || "正在启动引擎");
  pollStatus();
});
$("btn-stop-engine").addEventListener("click", async () => {
  const res = await apiPost("/api/engine/stop");
  showToast(res.message || "引擎已停止");
  pollStatus();
});
$("btn-refresh-hw").addEventListener("click", () => { pollStatus(true); showToast("已刷新硬件状态"); });
$("btn-export-diag").addEventListener("click", () => { window.location.href = "/api/diagnostics"; });
$("btn-export-diag-2").addEventListener("click", () => { window.location.href = "/api/diagnostics"; });

// 测试诊断：一键 4 项全面体检
$("btn-run-check").addEventListener("click", async () => {
  $("diag-summary").textContent = "正在执行 4 项全链路体检...";
  const res = await apiPost("/api/diagnostics/check");
  $("diag-summary").textContent = `体检完成（耗时 ${res.elapsed_ms} ms）：${res.passed} / ${res.total} 项通过`;
  const badgeTxt = { ok: "通过", warn: "注意", error: "异常" };
  const badgeCls = { ok: "badge-ok", warn: "badge-warn", error: "badge-err" };
  $("diag-checklist").innerHTML = (res.checks || []).map(c => `
    <div class="chk-item ${c.status}">
      <div class="chk-head">
        <span>${escapeHtml(c.title)}</span>
        <span class="badge ${badgeCls[c.status] || "badge-off"}">${badgeTxt[c.status] || c.status}</span>
      </div>
      <div class="chk-detail">${escapeHtml(c.detail)}</div>
      ${c.fix_hint ? `<div class="chk-fix">建议：${escapeHtml(c.fix_hint)}</div>` : ""}
    </div>
  `).join("");
  pollStatus();
});

// 测试诊断：真实 RimTalk 模拟对话压测
$("btn-self-test").addEventListener("click", async () => {
  $("test-meta").textContent = "正在通过中转请求本地模型，请稍候...";
  $("test-bubbles").classList.add("hidden");
  $("test-raw").classList.add("hidden");
  const res = await apiPost("/api/proxy/test");
  if (!res.ok) {
    $("test-meta").textContent = `测试失败（${(res.elapsed_ms / 1000).toFixed(2)}s）：${res.error}`;
    return;
  }
  const reply = res.reply || "";
  const lines = reply.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  const parsed = [];
  for (const ln of lines) {
    try {
      const o = JSON.parse(ln);
      if (o && o.name && o.text) parsed.push(o);
    } catch {}
  }
  $("test-meta").textContent = `压测通过 · 总耗时 ${(res.elapsed_ms / 1000).toFixed(2)} 秒 · 解析出 ${parsed.length} 条标准 RimTalk JSONL 对话`;
  if (parsed.length > 0) {
    $("test-bubbles").innerHTML = parsed.map(p => `
      <div class="bubble-row"><span class="bubble-name">${escapeHtml(p.name)}</span>${escapeHtml(p.text)}</div>
    `).join("");
    $("test-bubbles").classList.remove("hidden");
  }
  $("test-raw").textContent = reply;
  $("test-raw").classList.remove("hidden");
  pollStatus();
});

// 测试诊断：中转规则离线沙盒
function loadSandboxPreset(mode) {
  currentSandboxMode = mode;
  document.querySelectorAll(".sb-preset").forEach(b => b.classList.toggle("active", b.dataset.sb === mode));
  $("sb-input").value = SANDBOX_SAMPLES[mode] || "";
  $("sb-output").value = "";
  $("sb-summary").textContent = "待运行";
  $("sb-summary").className = "chip";
}
document.querySelectorAll(".sb-preset").forEach(btn => {
  btn.addEventListener("click", () => loadSandboxPreset(btn.dataset.sb));
});
loadSandboxPreset("jsonl");

$("btn-run-sandbox").addEventListener("click", async () => {
  const res = await apiPost("/api/diagnostics/sandbox", {
    mode: currentSandboxMode,
    text: $("sb-input").value,
  });
  if (res.ok) {
    $("sb-output").value = res.after || "";
    $("sb-summary").textContent = res.summary || "完成";
    $("sb-summary").className = "chip " + (res.changed ? "chip-ok" : "");
  } else {
    showToast(res.error || "沙盒运行失败");
  }
});

// 引擎模型与调优事件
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
  showToast("RimTalk 调优参数已保存并生效");
  pollStatus();
});

$("btn-clear-rep").addEventListener("click", async () => {
  const res = await apiPost("/api/rep_memory/clear");
  showToast(`已清空 ${res.cleared || 0} 条反重复记忆`);
  refreshRepMemory();
});

$("trace-search").addEventListener("input", () => {
  if (lastState) renderTraces(lastState.proxy?.recent_traces, "traces-list", 30);
});

// 启动轮询
pollStatus(true);
setInterval(() => {
  pollStatus(false);
  if ($("tab-logs").classList.contains("active")) refreshLogs();
}, 2200);
