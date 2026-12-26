let lastState = null;
let tuningLoaded = false;
let selectedEdition = "standard";
let currentSandboxMode = "jsonl";
const histVram = [];
const histRam = [];
const MAX_PTS = 28;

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
Current Action: 正在食堂吃晚饭`,
};

function $(id) { return document.getElementById(id); }

function esc(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 2500);
}

async function apiGet(url) { return (await fetch(url, { cache: "no-store" })).json(); }
async function apiPost(url, body = {}) {
  return (await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })).json();
}

// 导航切换
function switchTab(tab) {
  document.querySelectorAll(".nav-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + tab));
  if (tab === "advanced") { refreshLogs(); refreshRepMemory(); }
}
document.querySelectorAll(".nav-btn").forEach(b => b.addEventListener("click", () => switchTab(b.dataset.tab)));
document.querySelectorAll("[data-jump]").forEach(b => b.addEventListener("click", () => switchTab(b.dataset.jump)));

// 高级页子标签切换
document.querySelectorAll(".sub-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".sub-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".sub-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    $("sub-" + btn.dataset.sub).classList.add("active");
    if (btn.dataset.sub === "logs") refreshLogs();
    if (btn.dataset.sub === "sparks") refreshRepMemory();
  });
});

// 深浅色主题
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("rimtalk-theme", theme);
  $("ic-theme").innerHTML = theme === "dark" ? '<use href="#i-sun"/>' : '<use href="#i-moon"/>';
}
applyTheme(localStorage.getItem("rimtalk-theme") || "dark");
$("btn-theme").addEventListener("click", () => {
  applyTheme((document.documentElement.getAttribute("data-theme") || "dark") === "dark" ? "light" : "dark");
});

// 一键复制
document.querySelectorAll("[data-copy]").forEach(btn => {
  btn.addEventListener("click", async () => {
    const txt = $(btn.dataset.copy).textContent.trim();
    try { await navigator.clipboard.writeText(txt); toast("已复制：" + txt); }
    catch { toast("复制失败，请手动复制"); }
  });
});

// 标准版 / 去审查版 切换
document.querySelectorAll(".ed-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    selectedEdition = btn.dataset.edition;
    document.querySelectorAll(".ed-btn").forEach(b => b.classList.toggle("active", b.dataset.edition === selectedEdition));
    if (lastState) renderRecommendedModel(lastState.catalog);
  });
});

function updateChart(vPct, rPct) {
  histVram.push(Math.max(0, Math.min(100, Number(vPct) || 0)));
  histRam.push(Math.max(0, Math.min(100, Number(rPct) || 0)));
  if (histVram.length > MAX_PTS) histVram.shift();
  if (histRam.length > MAX_PTS) histRam.shift();
  const pts = arr => arr.length < 2 ? "" : arr.map((v, i) => `${((i * 400) / (MAX_PTS - 1)).toFixed(1)},${(80 - v * 0.74).toFixed(1)}`).join(" ");
  $("line-vram").setAttribute("points", pts(histVram));
  $("line-ram").setAttribute("points", pts(histRam));
}

function renderRecommendedModel(cat) {
  const m = selectedEdition === "uncensored" ? cat.model_uncensored : cat.model_standard;
  if (!m) return;
  $("rec-ed-badge").textContent = selectedEdition === "uncensored" ? "可选去审查主推" : "标准官方主推";
  $("rec-ed-badge").className = "badge " + (selectedEdition === "uncensored" ? "badge-warn" : "badge-ok");
  $("rec-size-txt").textContent = `${m.size_gb} GB`;
  $("rec-model-name").textContent = m.name;
  $("rec-model-desc").textContent = m.summary;
  $("rec-model-tags").innerHTML = (m.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join("");
  $("btn-download-rec").dataset.modelId = m.id;
  $("btn-download-rec").disabled = !!m.installed;
  $("btn-download-rec").querySelector("span").textContent = m.installed ? "已下载到 models/" : `一键下载 (${m.size_gb} GB)`;
  $("rec-direct-link").href = m.download_url;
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

  // 顶部状态栏
  const engBuiltIn = cat.engine.embedded ? "已内置 CUDA 13 引擎" : cat.engine.status_text;
  $("hdr-summary").textContent = `${rec.label} · ${engBuiltIn}`;
  $("sig-proxy-dot").className = "dot " + (proxy.running ? "dot-ok" : "dot-err");
  $("sig-proxy-port").textContent = `:${proxy.port}`;

  const engMap = {
    stopped: ["引擎未启动", "badge-off", "dot-off"],
    starting: ["加载模型中...", "badge-warn", "dot-warn"],
    ready: ["引擎已就绪", "badge-ok", "dot-ok"],
    external: ["外部引擎就绪", "badge-ok", "dot-ok"],
    error: ["引擎异常", "badge-err", "dot-err"],
  };
  const [stText, bCls, dCls] = engMap[eng.state] || engMap.stopped;
  const isRunning = eng.state === "starting" || eng.state === "ready";
  const isReady = eng.state === "ready" || eng.state === "external";

  $("sig-eng-dot").className = "dot " + dCls;
  $("sig-eng-text").textContent = stText;
  $("sig-arrow").className = "sig-arrow" + (isReady && proxy.running ? " live" : "");
  $("hdr-power-text").textContent = isRunning ? "停止模型" : "启动本地模型";
  $("btn-hdr-power").className = "btn " + (isRunning ? "btn-danger" : "btn-primary");

  // 硬件告警
  const wb = $("hw-warning-box");
  if (rec.warnings && rec.warnings.length > 0) {
    wb.innerHTML = rec.warnings.map(w => `<div>${esc(w)}</div>`).join("");
    wb.classList.remove("hidden");
  } else {
    wb.classList.add("hidden");
  }

  // 总览：缺模型提示条
  const hasModel = (cat.local_models || []).length > 0;
  $("need-model-banner").classList.toggle("hidden", hasModel);

  // 总览左卡
  $("ov-engine-msg").textContent = eng.message || "";
  $("ov-engine-badge").textContent = stText;
  $("ov-engine-badge").className = "badge " + bCls;
  $("ov-engine-name").textContent = eng.engine_label || cat.engine.status_text || cat.engine.name;
  $("ov-model-name").textContent = eng.model_label || (cat.local_models[0]?.name || "尚未安装模型");
  $("btn-start-engine").disabled = isRunning;
  $("btn-stop-engine").disabled = !isRunning;
  $("copy-api-url").textContent = `http://${cfg.proxy_host}:${cfg.proxy_port}/v1`;
  $("copy-model-name").textContent = cfg.default_model_alias || "rimtalk-local";

  // 总览右卡：监控仪
  $("mon-gpu-name").textContent = gpu.available ? `${gpu.name} · 驱动 ${gpu.driver_version || "--"}` : gpu.name;
  $("mon-gpu-temp").textContent = gpu.available ? `(${gpu.temp_c}°C · 负载 ${gpu.util_pct}%)` : "";
  $("mon-vram-val").textContent = gpu.available ? `${gpu.used_mib} / ${gpu.total_mib} MiB` : "--";
  $("mon-vram-bar").style.width = `${gpu.available ? gpu.percent : 0}%`;
  $("mon-vram-free").textContent = gpu.available ? `空闲显存：${gpu.free_mib} MiB (${gpu.free_gib} GB)` : "无独立显卡显存";
  const vramOk = gpu.available && gpu.free_gib >= 3.0;
  $("mon-vram-quota").textContent = !gpu.available ? "无独显" : (vramOk ? "已达标（≥3G 供游戏）" : "偏低（建议留 ≥3G）");
  $("mon-vram-quota").className = "chip " + (!gpu.available ? "" : (vramOk ? "chip-ok" : "chip-warn"));
  $("mon-cuda-chip").textContent = gpu.cuda13_ready ? `CUDA ${gpu.cuda_version} 兼容` : `CUDA ${gpu.cuda_version || "无"}`;
  $("mon-cuda-chip").className = "chip " + (gpu.cuda13_ready ? "chip-ok" : "chip-warn");

  $("mon-ram-val").textContent = `${ram.used_gib} / ${ram.total_gib} GB`;
  $("mon-ram-bar").style.width = `${ram.percent}%`;
  $("mon-ram-avail").textContent = `可用内存：${ram.avail_gib} GB`;
  const ramOk = ram.avail_gib >= 8.0;
  $("mon-ram-quota").textContent = ramOk ? "已达标（≥8G 供游戏）" : "偏低（建议留 ≥8G）";
  $("mon-ram-quota").className = "chip " + (ramOk ? "chip-ok" : "chip-warn");
  let aTxt = "Arena：待机", aCls = "chip";
  if (eng.arena_active === true) { aTxt = "Expert Arena 零读盘"; aCls = "chip chip-ok"; }
  else if (eng.arena_active === false) { aTxt = "内存回退模式"; aCls = "chip chip-warn"; }
  $("mon-arena-chip").textContent = aTxt;
  $("mon-arena-chip").className = aCls;

  updateChart(gpu.available ? gpu.percent : 0, ram.percent);

  const ps = proxy.stats || {};
  $("st-total").textContent = ps.total || 0;
  $("st-avg-ms").textContent = ps.avg_ms ? `${(ps.avg_ms / 1000).toFixed(2)}s` : "--";
  $("st-ttft-ms").textContent = ps.avg_ttft_ms ? `${(ps.avg_ttft_ms / 1000).toFixed(2)}s` : "--";
  $("st-rep-hits").textContent = ps.anti_rep_hits || 0;

  // 安装向导：步骤 1 引擎状态（只要任一内置引擎已就绪，就不再误弹缺少引擎引导）
  const engInstalled = !!cat.engine.installed;
  $("setup-engine-badge").textContent = engInstalled ? (cat.engine.embedded ? "已内置免安装" : "本机已就绪") : "未检测到引擎";
  $("setup-engine-badge").className = "badge " + (engInstalled ? "badge-ok" : "badge-warn");
  $("setup-engine-desc").textContent = `${cat.engine.name} — ${cat.engine.status_text}`;
  const showFallback = !engInstalled;
  $("engine-fallback-guide").classList.toggle("hidden", !showFallback);
  if (showFallback) {
    $("engine-install-steps").innerHTML = [
      "点击下方「一键自动下载通用引擎（约 30MB）」，软件会自动下载并解压到 runtime/llama-vulkan/ 目录。",
      "或直接从 GitHub Releases 页面下载包含完整运行环境的绿色整合包（约 1.15 GB）。",
    ].map(s => `<li>${esc(s)}</li>`).join("");
    $("setup-engine-link").href = cat.engine.download_url;
  }

  // 安装向导：步骤 2 模型推荐与导入
  $("sel-mirror").value = cfg.download_mirror || "hf-mirror";
  renderRecommendedModel(cat);

  const dlBox = $("download-list");
  if (st.downloads && st.downloads.length > 0) {
    dlBox.classList.remove("hidden");
    dlBox.innerHTML = st.downloads.map(d => `
      <div class="dl-row">
        <div class="dl-head">
          <strong>${esc(d.name)}</strong>
          <span>${esc(d.message)} ${d.speed_mb_s ? `(${d.speed_mb_s} MB/s)` : ""}</span>
        </div>
        <div class="bar-track"><div class="bar-fill bar-vram" style="width:${d.percent}%"></div></div>
      </div>
    `).join("");
  } else {
    dlBox.classList.add("hidden");
  }

  $("local-models-list").innerHTML = !hasModel
    ? `<div class="muted">暂未检测到本地模型，请在左侧一键下载或放入 models/ 文件夹。</div>`
    : cat.local_models.map(m => {
      const sel = cfg.selected_model === m.id || cfg.selected_model === m.path || (!cfg.selected_model && m === cat.local_models[0]);
      return `
        <div class="loc-row ${sel ? "selected" : ""}">
          <div>
            <div class="loc-title">${esc(m.name)}</div>
            <div class="loc-sub">${esc(m.badge)}${m.size_gb ? ` · ${m.size_gb} GB` : ""}</div>
          </div>
          <button class="btn btn-sm ${sel ? "btn-primary" : "btn-ghost"}" type="button" onclick="selectLocalModel('${esc(m.id)}')">
            ${sel ? "当前使用" : "选用"}
          </button>
        </div>
      `;
    }).join("");

  $("all-models-list").innerHTML = (cat.all_models || []).map(m => `
    <div class="loc-row ${m.is_recommended ? "selected" : ""}">
      <div>
        <div class="loc-title">${esc(m.name)} <span class="badge ${m.edition === "uncensored" ? "badge-warn" : "badge-off"}">${esc(m.edition_label)}</span></div>
        <div class="loc-sub">${m.size_gb} GB · 需 ${m.vram_min_gb}G 显存 / ${m.ram_min_gb}G 内存</div>
      </div>
      <button class="btn btn-sm ${m.installed ? "btn-ghost" : "btn-primary"}" type="button" ${m.installed ? "disabled" : ""} onclick="startDownload('${esc(m.id)}')">
        ${m.installed ? "已下载" : "下载"}
      </button>
    </div>
  `).join("");

  // 高级设置：表单初始化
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

  renderTraces(proxy.recent_traces || []);
}

function renderTraces(traces) {
  const kw = ($("trace-search")?.value || "").trim().toLowerCase();
  const list = traces.filter(t => !kw || `${t.npc} ${t.sub_type} ${t.resp_preview} ${t.error}`.toLowerCase().includes(kw));
  $("traces-list").innerHTML = list.length === 0
    ? `<div class="muted">暂无对话记录</div>`
    : list.map(t => `
      <div class="trace-item">
        <div class="trace-top">
          <span><strong>#${t.id}</strong> [${esc(t.time)}] ${esc(t.sub_type)} · ${esc(t.npc || "殖民者")}</span>
          <span>HTTP ${t.status} · ${(t.duration_ms / 1000).toFixed(2)}s (首字 ${(t.ttft_ms / 1000).toFixed(2)}s) ${t.anti_rep_retried ? "· 反重复重写" : ""}</span>
        </div>
        <div class="trace-preview">${esc(t.error || t.resp_preview || (t.patches || []).join(" / "))}</div>
      </div>
    `).join("");
}

async function toggleEngine() {
  const st = lastState?.engine?.state;
  const run = st === "starting" || st === "ready";
  const res = await apiPost(run ? "/api/engine/stop" : "/api/engine/start");
  toast(res.message || (run ? "引擎已停止" : "正在启动引擎"));
  pollStatus();
}

window.selectLocalModel = async (id) => { await apiPost("/api/config", { selected_model: id }); toast("已切换选中模型"); pollStatus(); };
window.startDownload = async (id) => { const r = await apiPost("/api/download/model", { model_id: id }); toast(r.message || "已开始下载"); pollStatus(); };

async function pollStatus(forceHw = false) {
  try { renderState(await apiGet("/api/status" + (forceHw ? "?force_hw=1" : ""))); } catch {}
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
      : items.slice().reverse().map(x => `<div class="rep-item"><span class="rep-name">${esc(x.name || "殖民者")}</span>${esc(x.text)}</div>`).join("");
  } catch {}
}

async function saveTuning() {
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
  toast("设置已保存并立即生效");
  pollStatus();
}

// 事件绑定
$("btn-hdr-power").addEventListener("click", toggleEngine);
$("btn-start-engine").addEventListener("click", async () => { const r = await apiPost("/api/engine/start"); toast(r.message); pollStatus(); });
$("btn-stop-engine").addEventListener("click", async () => { const r = await apiPost("/api/engine/stop"); toast(r.message); pollStatus(); });
$("btn-refresh-hw").addEventListener("click", () => { pollStatus(true); toast("已刷新硬件状态"); });
$("btn-export-diag").addEventListener("click", () => { window.location.href = "/api/diagnostics"; });
$("btn-open-models").addEventListener("click", () => apiPost("/api/open_dir", { kind: "models" }));
$("btn-open-runtime").addEventListener("click", () => apiPost("/api/open_dir", { kind: "runtime" }));
$("btn-download-rec").addEventListener("click", () => { const id = $("btn-download-rec").dataset.modelId; if (id) window.startDownload(id); });
$("btn-download-engine").addEventListener("click", async () => {
  const r = await apiPost("/api/download/engine");
  toast(r.message || "正在下载通用引擎...");
  pollStatus();
});
$("sel-mirror").addEventListener("change", async () => { await apiPost("/api/config", { download_mirror: $("sel-mirror").value }); toast("已切换下载镜像"); pollStatus(); });
$("btn-save-tuning").addEventListener("click", saveTuning);
$("btn-save-sparks").addEventListener("click", saveTuning);
$("btn-clear-rep").addEventListener("click", async () => { const r = await apiPost("/api/rep_memory/clear"); toast(`已清空 ${r.cleared || 0} 条记忆`); refreshRepMemory(); });
$("trace-search").addEventListener("input", () => { if (lastState) renderTraces(lastState.proxy?.recent_traces || []); });

// 测试诊断
$("btn-run-check").addEventListener("click", async () => {
  $("diag-summary").textContent = "正在执行 4 项链路体检...";
  const res = await apiPost("/api/diagnostics/check");
  $("diag-summary").textContent = `体检完成（${res.elapsed_ms} ms）：${res.passed} / ${res.total} 项通过`;
  const txt = { ok: "通过", warn: "注意", error: "异常" };
  const cls = { ok: "badge-ok", warn: "badge-warn", error: "badge-err" };
  $("diag-checklist").innerHTML = (res.checks || []).map(c => `
    <div class="chk-item ${c.status}">
      <div class="chk-head"><span>${esc(c.title)}</span><span class="badge ${cls[c.status] || "badge-off"}">${txt[c.status] || c.status}</span></div>
      <div class="chk-detail">${esc(c.detail)}</div>
      ${c.fix_hint ? `<div class="chk-fix">建议：${esc(c.fix_hint)}</div>` : ""}
    </div>
  `).join("");
});

$("btn-self-test").addEventListener("click", async () => {
  $("test-meta").textContent = "正在通过中转请求本地模型...";
  $("test-bubbles").classList.add("hidden");
  $("test-raw").classList.add("hidden");
  const res = await apiPost("/api/proxy/test");
  if (!res.ok) { $("test-meta").textContent = `测试失败：${res.error}`; return; }
  const reply = res.reply || "";
  const parsed = [];
  for (const ln of reply.split(/\r?\n/).map(s => s.trim()).filter(Boolean)) {
    try { const o = JSON.parse(ln); if (o && o.name && o.text) parsed.push(o); } catch {}
  }
  $("test-meta").textContent = `测试通过 · 耗时 ${(res.elapsed_ms / 1000).toFixed(2)}s · 解析出 ${parsed.length} 条标准 RimTalk 对话`;
  if (parsed.length > 0) {
    $("test-bubbles").innerHTML = parsed.map(p => `<div class="bubble-row"><span class="bubble-name">${esc(p.name)}</span>${esc(p.text)}</div>`).join("");
    $("test-bubbles").classList.remove("hidden");
  }
  $("test-raw").textContent = reply;
  $("test-raw").classList.remove("hidden");
  pollStatus();
});

function loadSandbox(mode) {
  currentSandboxMode = mode;
  document.querySelectorAll(".sb-preset").forEach(b => b.classList.toggle("active", b.dataset.sb === mode));
  $("sb-input").value = SANDBOX_SAMPLES[mode] || "";
  $("sb-output").value = "";
  $("sb-summary").textContent = "待运行";
  $("sb-summary").className = "chip";
}
document.querySelectorAll(".sb-preset").forEach(b => b.addEventListener("click", () => loadSandbox(b.dataset.sb)));
loadSandbox("jsonl");
$("btn-run-sandbox").addEventListener("click", async () => {
  const res = await apiPost("/api/diagnostics/sandbox", { mode: currentSandboxMode, text: $("sb-input").value });
  if (res.ok) {
    $("sb-output").value = res.after || "";
    $("sb-summary").textContent = res.summary || "完成";
    $("sb-summary").className = "chip " + (res.changed ? "chip-ok" : "");
  }
});

pollStatus(true);
setInterval(() => {
  pollStatus(false);
  if ($("tab-advanced").classList.contains("active")) refreshLogs();
}, 2200);
