from __future__ import annotations

INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Jetson Web Jtop</title>
<style>
  :root {
    --bg: #0b0f17;
    --card: #121826;
    --card-2: #161f31;
    --border: #233049;
    --text: #e5edf8;
    --muted: #8fa3bf;
    --green: #76b900;
    --emerald: #22c55e;
    --cyan: #38bdf8;
    --amber: #f59e0b;
    --rose: #f43f5e;
    --purple: #a78bfa;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif;
    font-size: 14px;
    line-height: 1.4;
  }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }
  .wrap { max-width: 1440px; margin: 0 auto; padding: 14px 16px 24px; }
  header {
    display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: center; justify-content: space-between;
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px 16px; margin-bottom: 12px;
  }
  .brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .dot {
    width: 10px; height: 10px; border-radius: 50%; background: var(--emerald);
    box-shadow: 0 0 10px var(--emerald); flex: 0 0 auto;
  }
  .dot.offline { background: var(--amber); box-shadow: 0 0 10px var(--amber); }
  .title-block { min-width: 0; }
  .title { font-weight: 700; font-size: 16px; letter-spacing: .2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .subtitle { color: var(--muted); font-size: 12px; display: flex; flex-wrap: wrap; gap: 6px 12px; margin-top: 2px; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .chip {
    background: var(--card-2); border: 1px solid var(--border); border-radius: 999px;
    padding: 4px 10px; font-size: 12px; color: var(--text);
  }
  .chip.mode { border-color: rgba(118,185,0,.6); color: #b7f04d; font-weight: 600; }
  .btn {
    background: var(--card-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 5px 11px; font-size: 12px; cursor: pointer; text-decoration: none;
    display: inline-flex; align-items: center; gap: 5px;
  }
  .btn:hover { border-color: var(--cyan); color: #fff; }
  .btn.active { border-color: var(--green); color: #b7f04d; background: rgba(118,185,0,.12); }
  .btn.warn { border-color: rgba(245,158,11,.7); color: #fcd34d; }
  .btn.danger { border-color: rgba(244,63,94,.7); color: #fda4af; }
  .btn:disabled { opacity: .45; cursor: not-allowed; }
  .hidden { display: none !important; }

  /* Dual stress linkage banner */
  .stress-banner {
    background: linear-gradient(90deg, rgba(245,158,11,.14), rgba(244,63,94,.12));
    border: 1px solid rgba(245,158,11,.6); border-radius: 12px; padding: 10px 14px; margin-bottom: 12px;
    display: flex; flex-direction: column; gap: 6px;
  }
  .stress-top { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; align-items: center; font-size: 13px; }
  .stress-badge { color: #fcd34d; font-weight: 700; display: inline-flex; align-items: center; gap: 8px; }
  .pulse { width: 8px; height: 8px; border-radius: 50%; background: var(--amber); box-shadow: 0 0 8px var(--amber); }

  /* Control bar */
  .ctrl-bar {
    background: var(--card); border: 1px solid var(--border); border-radius: 12px;
    padding: 10px 14px; margin-bottom: 12px;
    display: flex; flex-wrap: wrap; gap: 10px 18px; align-items: center; justify-content: space-between;
  }
  .ctrl-group { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .ctrl-label { font-size: 11px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: .5px; }
  .ctrl-input {
    background: var(--card-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 4px 9px; font-size: 12px;
  }
  .slider-wrap { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; }
  input[type="range"] { accent-color: var(--cyan); width: 92px; cursor: pointer; }
  .toast { font-size: 12px; color: var(--emerald); min-height: 16px; }
  .toast.err { color: var(--rose); }

  /* KPI Grid & Charts */
  .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px; }
  .charts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
  @media (max-width: 1180px) { .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .charts { grid-template-columns: 1fr; } }
  @media (max-width: 640px) { .grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px;
    display: flex; flex-direction: column; gap: 10px;
  }
  .card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .card-title { font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .7px; color: var(--muted); }
  .big { font-size: 24px; font-weight: 700; line-height: 1.1; }
  .sub { font-size: 12px; color: var(--muted); }
  .bar-bg { height: 7px; background: #1e293b; border-radius: 999px; overflow: hidden; }
  .bar-fill { height: 100%; border-radius: 999px; transition: width .25s ease; }
  .cores { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px 10px; }
  .core-row { display: flex; flex-direction: column; gap: 3px; }
  .core-meta { display: flex; justify-content: space-between; font-size: 11px; color: var(--muted); }
  .core-meta strong { color: var(--text); font-weight: 600; }
  .kv-list { display: flex; flex-direction: column; gap: 7px; }
  .kv { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 12px; }
  .kv .k { color: var(--muted); }
  .pill-grid { display: flex; flex-wrap: wrap; gap: 6px; }
  .pill {
    background: var(--card-2); border: 1px solid var(--border); border-radius: 8px;
    padding: 4px 8px; font-size: 11px; display: inline-flex; gap: 6px; align-items: center;
  }
  .pill .label { color: var(--muted); text-transform: uppercase; }
  .pill.warn { border-color: rgba(245,158,11,.7); color: #fcd34d; }
  .pill.hot { border-color: rgba(244,63,94,.8); color: #fda4af; background: rgba(244,63,94,.12); }
  .divider { height: 1px; background: var(--border); margin: 2px 0; }
  .chart-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px;
  }
  .chart-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; gap: 8px; flex-wrap: wrap; }
  .legend { display: flex; gap: 10px; font-size: 11px; color: var(--muted); }
  .legend span { display: inline-flex; align-items: center; gap: 5px; }
  .swatch { width: 9px; height: 3px; border-radius: 2px; display: inline-block; }
  canvas { width: 100%; height: 150px; display: block; }

  /* Embedded ttyd Web Terminal Panel */
  .term-panel {
    margin-top: 14px; background: var(--card); border: 1px solid var(--border); border-radius: 12px;
    overflow: hidden; display: flex; flex-direction: column;
  }
  .term-panel.fullscreen {
    position: fixed; inset: 10px; z-index: 999; margin: 0;
    box-shadow: 0 20px 60px rgba(0,0,0,.75);
  }
  .term-head {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    padding: 8px 12px; background: var(--card-2); border-bottom: 1px solid var(--border);
  }
  .term-title { font-size: 12px; font-weight: 700; color: var(--text); display: inline-flex; align-items: center; gap: 8px; }
  .term-frame { width: 100%; height: 380px; border: 0; background: #0b0f17; display: block; }
  .term-panel.tall .term-frame { height: 560px; }
  .term-panel.fullscreen .term-frame { flex: 1; height: auto; }

  footer { margin-top: 12px; text-align: right; font-size: 11px; color: var(--muted); }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <span id="statusDot" class="dot offline"></span>
      <div class="title-block">
        <div id="modelName" class="title">Jetson Web Jtop</div>
        <div id="stackMeta" class="subtitle mono">正在连接设备...</div>
      </div>
    </div>
    <div class="chips">
      <span id="powerMode" class="chip mode mono">MODE: -</span>
      <span id="uptimeChip" class="chip mono">UP: -</span>
      <span id="loadChip" class="chip mono">LOAD: -</span>
      <button id="ctrlToggleBtn" class="btn hidden" type="button">控制</button>
      <button id="termToggleBtn" class="btn hidden" type="button">Web 终端</button>
      <button id="pauseBtn" class="btn" type="button">暂停</button>
      <select id="windowSel" class="btn mono" aria-label="时间窗口">
        <option value="60">60s</option>
        <option value="180" selected>3m</option>
        <option value="300">5m</option>
      </select>
      <a class="btn" href="/api/export.csv">导出 CSV</a>
    </div>
  </header>

  <!-- Dual-stress live linkage banner -->
  <section id="stressBanner" class="stress-banner hidden">
    <div class="stress-top">
      <span class="stress-badge"><i class="pulse"></i><span id="stressTitle">双烤压测进行中</span></span>
      <span id="stressMeta" class="mono" style="font-size:12px">0s / 0s</span>
    </div>
    <div class="bar-bg"><div id="stressBar" class="bar-fill" style="width:0%;background:linear-gradient(90deg,var(--amber),var(--rose))"></div></div>
  </section>

  <!-- Compact Hardware Control Bar -->
  <section id="ctrlBar" class="ctrl-bar hidden">
    <div class="ctrl-group">
      <span class="ctrl-label">功耗模式</span>
      <select id="powerSel" class="ctrl-input mono" aria-label="nvpmodel 功耗模式"></select>
      <button id="powerApplyBtn" class="btn" type="button">应用</button>
    </div>

    <div class="ctrl-group">
      <span class="ctrl-label">锁频</span>
      <button id="clocksLockBtn" class="btn" type="button">锁定最高频</button>
      <button id="clocksUnlockBtn" class="btn" type="button">动态调频</button>
    </div>

    <div class="ctrl-group">
      <span class="ctrl-label">风扇</span>
      <button id="fanSilentBtn" class="btn" type="button">静音</button>
      <button id="fanAutoBtn" class="btn" type="button">自动</button>
      <button id="fanMaxBtn" class="btn" type="button">满速</button>
      <span class="slider-wrap mono">
        <input id="fanSlider" type="range" min="0" max="255" value="0" aria-label="风扇 PWM" />
        <span id="fanSliderVal">0%</span>
        <button id="fanPwmApplyBtn" class="btn" type="button">设PWM</button>
      </span>
    </div>

    <div id="tokenGroup" class="ctrl-group hidden">
      <span class="ctrl-label">令牌</span>
      <input id="tokenInput" class="ctrl-input mono" type="password" placeholder="输入 X-Jtop-Token" style="width:140px" />
    </div>

    <div id="ctrlToast" class="toast mono"></div>
  </section>

  <section class="grid">
    <!-- CPU -->
    <div class="card">
      <div class="card-head">
        <span class="card-title">CPU 负载与频率</span>
        <span id="cpuTotal" class="big mono" style="color:var(--emerald)">0.0%</span>
      </div>
      <div class="bar-bg"><div id="cpuTotalBar" class="bar-fill" style="width:0%;background:var(--emerald)"></div></div>
      <div id="cpuCores" class="cores mono"></div>
    </div>

    <!-- GPU / EMC / NET -->
    <div class="card">
      <div class="card-head">
        <span class="card-title">GPU &amp; EMC</span>
        <span id="gpuLoad" class="big mono" style="color:var(--cyan)">-</span>
      </div>
      <div class="bar-bg"><div id="gpuBar" class="bar-fill" style="width:0%;background:var(--cyan)"></div></div>
      <div class="kv-list mono">
        <div class="kv"><span class="k">GPU 频率</span><span id="gpuFreq">-</span></div>
        <div class="kv"><span class="k">EMC 频率</span><span id="emcFreq">-</span></div>
      </div>
      <div class="divider"></div>
      <div class="card-title">网络吞吐</div>
      <div id="netList" class="kv-list mono"><div class="sub">无活跃网卡</div></div>
    </div>

    <!-- MEM / DISK -->
    <div class="card">
      <div class="card-head">
        <span class="card-title">内存 &amp; 存储</span>
        <span id="ramPct" class="big mono" style="color:var(--purple)">0%</span>
      </div>
      <div class="bar-bg"><div id="ramBar" class="bar-fill" style="width:0%;background:var(--purple)"></div></div>
      <div class="kv-list mono">
        <div class="kv"><span class="k">RAM</span><span id="ramText">-</span></div>
        <div class="kv"><span class="k">Swap</span><span id="swapText">-</span></div>
      </div>
      <div class="divider"></div>
      <div class="card-head">
        <span class="card-title">根分区磁盘</span>
        <span id="diskPct" class="mono" style="font-weight:700">-</span>
      </div>
      <div class="bar-bg"><div id="diskBar" class="bar-fill" style="width:0%;background:var(--amber)"></div></div>
      <div class="kv mono"><span class="k">已用 / 总计</span><span id="diskText">-</span></div>
    </div>

    <!-- POWER / TEMP / FAN / OC -->
    <div class="card">
      <div class="card-head">
        <span class="card-title">功耗 &amp; 风扇 &amp; 温控</span>
        <span id="powerTotal" class="big mono" style="color:var(--amber)">-</span>
      </div>
      <div id="powerRails" class="kv-list mono"></div>
      <div class="divider"></div>
      <div class="kv mono">
        <span class="k">风扇</span>
        <span id="fanText">-</span>
      </div>
      <div id="ocPills" class="pill-grid mono"></div>
      <div class="divider"></div>
      <div id="tempPills" class="pill-grid mono"></div>
    </div>
  </section>

  <section class="charts">
    <div class="chart-card">
      <div class="chart-head">
        <span class="card-title">CPU / GPU 利用率 (%)</span>
        <div class="legend">
          <span><i class="swatch" style="background:var(--emerald)"></i>CPU</span>
          <span><i class="swatch" style="background:var(--cyan)"></i>GPU</span>
        </div>
      </div>
      <canvas id="chartUtil"></canvas>
    </div>
    <div class="chart-card">
      <div class="chart-head">
        <span class="card-title">核心温度 (°C)</span>
        <div class="legend">
          <span><i class="swatch" style="background:var(--rose)"></i>TJ</span>
          <span><i class="swatch" style="background:var(--amber)"></i>CPU</span>
          <span><i class="swatch" style="background:var(--cyan)"></i>GPU</span>
        </div>
      </div>
      <canvas id="chartTemp"></canvas>
    </div>
    <div class="chart-card">
      <div class="chart-head">
        <span class="card-title">整机功耗 VDD_IN (W)</span>
        <div class="legend">
          <span><i class="swatch" style="background:var(--amber)"></i>VDD_IN</span>
        </div>
      </div>
      <canvas id="chartPower"></canvas>
    </div>
  </section>

  <!-- Embedded ttyd Web Terminal Drawer -->
  <section id="termPanel" class="term-panel hidden">
    <div class="term-head">
      <div class="term-title mono">
        <span>&gt;_ ttyd Web 终端</span>
        <span id="termAuthHint" class="sub"></span>
      </div>
      <div class="chips">
        <button id="termReloadBtn" class="btn" type="button">重连</button>
        <button id="termSizeBtn" class="btn" type="button">增高</button>
        <button id="termFullBtn" class="btn" type="button">全屏</button>
        <a id="termOpenLink" class="btn" href="/terminal/" target="_blank" rel="noopener">新标签</a>
        <button id="termCloseBtn" class="btn" type="button">收起</button>
      </div>
    </div>
    <iframe id="termFrame" class="term-frame" title="Jetson ttyd Terminal"></iframe>
  </section>

  <footer class="mono">
    Jetson_test Web Jtop · <span id="footerMode">只读监控</span> · <span id="lastUpdate">等待数据</span>
  </footer>
</div>

<script>
const state = {
  history: [],
  paused: false,
  windowSec: 180,
  es: null,
  info: null,
  control: null,
  terminal: null,
  termLoaded: false,
  sliderDragging: false,
};
const $ = (id) => document.getElementById(id);

function fmtUptime(sec) {
  sec = Math.floor(sec || 0);
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return (d ? d + "d " : "") + String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0");
}
function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}m${String(s).padStart(2, "0")}s`;
}
function fmtFreq(cur, max) {
  if (cur == null) return "-";
  return max != null ? `${Math.round(cur)} / ${Math.round(max)} MHz` : `${Math.round(cur)} MHz`;
}
function fmtGb(mb) { return (mb / 1024).toFixed(2) + " GiB"; }
function tempClass(c) { return c >= 80 ? "hot" : c >= 65 ? "warn" : ""; }

function showToast(msg, isErr = false) {
  const el = $("ctrlToast");
  el.textContent = msg;
  el.classList.toggle("err", isErr);
}

function updateControlUi(ctrl) {
  if (!ctrl) return;
  state.control = ctrl;
  const enabled = Boolean(ctrl.enabled);
  $("ctrlToggleBtn").classList.toggle("hidden", !enabled);
  if (!enabled) {
    $("ctrlBar").classList.add("hidden");
    return;
  }
  const sel = $("powerSel");
  if (sel.options.length === 0 && Array.isArray(ctrl.power_modes)) {
    for (const m of ctrl.power_modes) {
      const opt = document.createElement("option");
      opt.value = String(m.id);
      opt.textContent = `${m.id}: ${m.name}`;
      sel.appendChild(opt);
    }
  }
  const locked = Boolean(ctrl.clocks_locked);
  $("clocksLockBtn").classList.toggle("active", locked);
  $("clocksUnlockBtn").classList.toggle("active", !locked);
  $("fanSilentBtn").classList.toggle("active", ctrl.fan_mode === "silent");
  $("fanAutoBtn").classList.toggle("active", ctrl.fan_mode === "auto");
  $("fanMaxBtn").classList.toggle("active", ctrl.fan_mode === "max");
  if (!ctrl.ready) {
    showToast("控制已启用但缺少 root 权限", true);
  }
}

async function postControl(path, payload) {
  const headers = { "Content-Type": "application/json" };
  const tok = $("tokenInput").value.trim();
  if (tok) {
    headers["X-Jtop-Token"] = tok;
    try { sessionStorage.setItem("jtop_token", tok); } catch (_) {}
  }
  showToast("执行中...");
  try {
    const res = await fetch(path, { method: "POST", headers, body: JSON.stringify(payload) });
    const data = await res.json();
    showToast((data.ok ? "✓ " : "✗ ") + (data.message || res.statusText), !data.ok);
    if (data.control) updateControlUi(data.control);
  } catch (err) {
    showToast("✗ 请求失败: " + err.message, true);
  }
}

function renderStress(stress) {
  const banner = $("stressBanner");
  if (!stress || !stress.active) {
    banner.classList.add("hidden");
    return;
  }
  banner.classList.remove("hidden");
  const workload = stress.workload || (stress.cpu_stress ? "CPU + GPU 双烤" : "GPU 压测");
  const peakTag = stress.unlock_peak_current ? " · 峰值电流已解锁" : "";
  if (stress.stage === "cooldown") {
    $("stressTitle").textContent = `${workload} · 停载降温观察中${peakTag}`;
    $("stressMeta").textContent = `保持满风观察 ${stress.cooldown_s || 15}s 温度回落`;
    $("stressBar").style.width = "100%";
    return;
  }
  $("stressTitle").textContent = `${workload} 烤机进行中${peakTag}`;
  const pct = Number(stress.progress_pct || 0);
  const limits = [];
  if (stress.max_gpu_temp_c) limits.push(`GPU阈值 ${stress.max_gpu_temp_c}°C`);
  if (stress.max_cpu_temp_c) limits.push(`CPU阈值 ${stress.max_cpu_temp_c}°C`);
  $("stressMeta").textContent =
    `${fmtDuration(stress.elapsed_s)} / ${fmtDuration(stress.duration_s)} (${pct.toFixed(0)}%，剩余 ${fmtDuration(stress.remaining_s)})` +
    (limits.length ? " · " + limits.join(" / ") : "");
  $("stressBar").style.width = Math.min(100, pct) + "%";
}

function renderSample(s) {
  if (!s) return;
  $("powerMode").textContent = "MODE: " + (s.power_mode || "N/A");
  $("uptimeChip").textContent = "UP: " + fmtUptime(s.uptime_s);
  $("loadChip").textContent = "LOAD: " + (s.loadavg && s.loadavg.length ? s.loadavg.join(" ") : "-");
  $("lastUpdate").textContent = "更新于 " + (s.iso_time || "-");

  // Sync current power mode selection when idle
  if (state.control && state.control.power_modes) {
    const matched = state.control.power_modes.find((m) => m.name === s.power_mode);
    if (matched && document.activeElement !== $("powerSel")) {
      $("powerSel").value = String(matched.id);
    }
  }

  renderStress(s.stress);

  // CPU
  const cpuPct = s.cpu?.total_pct ?? 0;
  $("cpuTotal").textContent = cpuPct.toFixed(1) + "%";
  $("cpuTotalBar").style.width = Math.min(100, cpuPct) + "%";
  $("cpuCores").innerHTML = (s.cpu?.cores || []).map((c) => {
    const pct = c.online ? (c.util_pct ?? 0) : 0;
    const freq = c.online && c.freq_mhz != null ? `${Math.round(c.freq_mhz)}M` : "off";
    const color = pct >= 85 ? "var(--rose)" : pct >= 60 ? "var(--amber)" : "var(--emerald)";
    return `<div class="core-row">
      <div class="core-meta"><span><strong>C${c.id}</strong> ${pct.toFixed(0)}%</span><span>${freq}</span></div>
      <div class="bar-bg"><div class="bar-fill" style="width:${Math.min(100, pct)}%;background:${color}"></div></div>
    </div>`;
  }).join("");

  // GPU & EMC
  const gpuPct = s.gpu?.load_pct;
  $("gpuLoad").textContent = gpuPct != null ? gpuPct.toFixed(1) + "%" : "N/A";
  $("gpuBar").style.width = gpuPct != null ? Math.min(100, gpuPct) + "%" : "0%";
  $("gpuFreq").textContent = fmtFreq(s.gpu?.freq_mhz, s.gpu?.max_freq_mhz);
  $("emcFreq").textContent = fmtFreq(s.emc?.freq_mhz, s.emc?.max_freq_mhz);

  // Network
  const nets = s.network || [];
  $("netList").innerHTML = nets.length ? nets.map((n) => {
    const spd = n.speed_mbps ? ` (${n.speed_mbps}M)` : "";
    return `<div class="kv"><span class="k">${n.name}${spd}</span><span>↓${n.rx_mbps.toFixed(2)} ↑${n.tx_mbps.toFixed(2)} Mbps</span></div>`;
  }).join("") : `<div class="sub">无活跃网卡</div>`;

  // Memory & Disk
  const m = s.memory || {};
  $("ramPct").textContent = (m.used_pct ?? 0).toFixed(0) + "%";
  $("ramBar").style.width = Math.min(100, m.used_pct ?? 0) + "%";
  $("ramText").textContent = `${fmtGb(m.used_mb || 0)} / ${fmtGb(m.total_mb || 0)}`;
  $("swapText").textContent = (m.swap_total_mb || 0) > 0 ? `${fmtGb(m.swap_used_mb || 0)} / ${fmtGb(m.swap_total_mb || 0)}` : "未启用";

  const d = s.disk || {};
  $("diskPct").textContent = (d.used_pct ?? 0).toFixed(0) + "%";
  $("diskBar").style.width = Math.min(100, d.used_pct ?? 0) + "%";
  $("diskText").textContent = `${(d.used_gb ?? 0).toFixed(1)} / ${(d.total_gb ?? 0).toFixed(1)} GiB`;

  // Power
  const pw = s.power || {};
  $("powerTotal").textContent = pw.total_w != null ? pw.total_w.toFixed(2) + " W" : "N/A";
  const rails = Object.entries(pw.rails || {});
  $("powerRails").innerHTML = rails.length ? rails.map(([name, r]) =>
    `<div class="kv"><span class="k">${name}</span><span>${r.power_w.toFixed(2)}W (${r.voltage_v.toFixed(1)}V · ${Math.round(r.current_ma)}mA)</span></div>`
  ).join("") : `<div class="sub">无 INA3221 功耗读数</div>`;

  // Fan
  const f = s.fan || {};
  const pwmTxt = f.pwm_pct != null ? `${f.pwm_pct.toFixed(0)}% (PWM ${f.pwm})` : "N/A";
  const rpmTxt = f.rpm != null ? ` · ${f.rpm} RPM` : "";
  $("fanText").textContent = pwmTxt + rpmTxt;
  if (f.pwm != null && !state.sliderDragging) {
    $("fanSlider").value = String(f.pwm);
    $("fanSliderVal").textContent = Math.round(f.pwm * 100 / 255) + "%";
  }

  // OC events
  const ocEntries = Object.entries(s.oc || {});
  $("ocPills").innerHTML = ocEntries.map(([k, v]) => {
    const cls = v.delta > 0 ? "hot" : "";
    return `<span class="pill ${cls}"><span class="label">${k}</span><span>+${v.delta} (${v.total})</span></span>`;
  }).join("");

  // Temperatures
  const priority = ["tj", "cpu", "gpu", "soc0", "soc1", "soc2", "cv0", "cv1", "cv2"];
  const temps = s.temperatures || {};
  const keys = [...priority.filter((k) => k in temps), ...Object.keys(temps).filter((k) => !priority.includes(k)).sort()];
  $("tempPills").innerHTML = keys.map((k) => {
    const val = temps[k];
    return `<span class="pill ${tempClass(val)}"><span class="label">${k}</span><span>${val.toFixed(1)}°C</span></span>`;
  }).join("");
}

function drawChart(canvasId, series, opts) {
  const canvas = $(canvasId);
  if (!canvas) return;
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(200, Math.floor(rect.width));
  const h = Math.max(120, Math.floor(rect.height));
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const pad = { l: 38, r: 10, t: 10, b: 20 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  const data = state.history.slice(-state.windowSec);
  let yMin = opts.min ?? 0;
  let yMax = opts.max;
  if (yMax == null) {
    let observed = 1;
    for (const s of series) {
      for (const item of data) {
        const v = s.get(item);
        if (v != null && v > observed) observed = v;
      }
    }
    yMax = Math.ceil(observed * 1.15 / 5) * 5;
    if (yMax < (opts.minMax ?? 10)) yMax = opts.minMax ?? 10;
  }

  ctx.strokeStyle = "#1e293b";
  ctx.lineWidth = 1;
  ctx.fillStyle = "#8fa3bf";
  ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
  const ticks = 4;
  for (let i = 0; i <= ticks; i++) {
    const y = pad.t + (ph * i) / ticks;
    const val = yMax - ((yMax - yMin) * i) / ticks;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
    ctx.fillText(val.toFixed(opts.decimals ?? 0), 4, y + 4);
  }

  if (data.length < 2) return;
  const xAt = (i) => pad.l + (pw * i) / Math.max(1, data.length - 1);
  const yAt = (v) => pad.t + ph - ((Math.max(yMin, Math.min(yMax, v)) - yMin) / (yMax - yMin)) * ph;

  ctx.fillStyle = "#64748b";
  ctx.fillText(data[0].iso_time || "", pad.l, h - 5);
  const lastLabel = data[data.length - 1].iso_time || "";
  ctx.fillText(lastLabel, w - pad.r - ctx.measureText(lastLabel).width, h - 5);

  for (const s of series) {
    ctx.beginPath();
    let started = false;
    let firstX = pad.l, lastX = pad.l;
    for (let i = 0; i < data.length; i++) {
      const v = s.get(data[i]);
      if (v == null) continue;
      const x = xAt(i), y = yAt(v);
      if (!started) { ctx.moveTo(x, y); firstX = x; started = true; }
      else ctx.lineTo(x, y);
      lastX = x;
    }
    if (!started) continue;
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 2;
    ctx.stroke();
    if (s.fill) {
      ctx.lineTo(lastX, pad.t + ph);
      ctx.lineTo(firstX, pad.t + ph);
      ctx.closePath();
      ctx.fillStyle = s.fill;
      ctx.fill();
    }
  }
}

function renderCharts() {
  drawChart("chartUtil", [
    { color: "#22c55e", get: (d) => d.cpu?.total_pct },
    { color: "#38bdf8", get: (d) => d.gpu?.load_pct },
  ], { min: 0, max: 100 });
  drawChart("chartTemp", [
    { color: "#f43f5e", get: (d) => d.temperatures?.tj },
    { color: "#f59e0b", get: (d) => d.temperatures?.cpu },
    { color: "#38bdf8", get: (d) => d.temperatures?.gpu },
  ], { min: 20, minMax: 85 });
  drawChart("chartPower", [
    { color: "#f59e0b", fill: "rgba(245,158,11,0.14)", get: (d) => d.power?.total_w },
  ], { min: 0, minMax: 25, decimals: 0 });
}

function pushSample(sample) {
  state.history.push(sample);
  if (state.history.length > 300) state.history.shift();
  if (!state.paused) {
    renderSample(sample);
    renderCharts();
  }
}

function openTerminalPanel(show) {
  const panel = $("termPanel");
  const btn = $("termToggleBtn");
  panel.classList.toggle("hidden", !show);
  btn.classList.toggle("active", show);
  if (show && !state.termLoaded && state.terminal?.running) {
    const base = (state.terminal.base_path || "/terminal") + "/";
    $("termFrame").src = base;
    $("termOpenLink").href = base;
    state.termLoaded = true;
  }
  if (show) panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function init() {
  try {
    const savedTok = sessionStorage.getItem("jtop_token");
    if (savedTok) $("tokenInput").value = savedTok;
  } catch (_) {}

  try {
    const [infoRes, histRes] = await Promise.all([fetch("/api/info"), fetch("/api/history")]);
    if (infoRes.ok) {
      const info = await infoRes.json();
      state.info = info;
      $("modelName").textContent = info.model || info.hostname || "Jetson";
      const stackParts = [
        `Host ${info.hostname}`,
        `JetPack ${info.jetpack}`,
        `L4T ${info.l4t}`,
        `CUDA ${info.cuda}`,
        `TRT ${info.tensorrt}`,
      ];
      if (info.dtb?.available) {
        const ovCnt = (info.dtb.overlays || []).length;
        const ovTag = ovCnt ? ` +${ovCnt} ov` : "";
        stackParts.push(`DTB ${info.dtb.fdt_name}${ovTag}`);
      }
      $("stackMeta").textContent = stackParts.join(" · ");

      const modeLabels = ["监控"];
      if (info.control?.enabled) {
        updateControlUi(info.control);
        $("ctrlBar").classList.remove("hidden");
        $("ctrlToggleBtn").classList.add("active");
        if (info.token_required) $("tokenGroup").classList.remove("hidden");
        modeLabels.push("硬件控制");
      }
      if (info.terminal?.enabled) {
        state.terminal = info.terminal;
        $("termToggleBtn").classList.remove("hidden");
        if (info.terminal.running) {
          const authMap = {
            "system-login": "系统账号密码登录",
            "basic": "Basic Auth 认证",
            "generated-basic": "临时口令认证",
          };
          $("termAuthHint").textContent = authMap[info.terminal.auth_mode] || "";
          modeLabels.push("ttyd Web终端");
          if (new URLSearchParams(window.location.search).get("terminal") === "1") {
            openTerminalPanel(true);
          }
        } else {
          $("termToggleBtn").disabled = true;
          $("termToggleBtn").title = info.terminal.error || "ttyd 未运行";
        }
      }
      $("footerMode").textContent = modeLabels.join(" + ");
    }
    if (histRes.ok) {
      const hist = await histRes.json();
      state.history = Array.isArray(hist.samples) ? hist.samples : [];
      if (state.history.length) {
        renderSample(state.history[state.history.length - 1]);
        renderCharts();
      }
    }
  } catch (err) {
    console.error(err);
  }
  connectStream();
}

function connectStream() {
  if (state.es) state.es.close();
  const es = new EventSource("/api/stream");
  state.es = es;
  es.onopen = () => $("statusDot").classList.remove("offline");
  es.onmessage = (ev) => {
    try { pushSample(JSON.parse(ev.data)); } catch (_) {}
  };
  es.onerror = () => $("statusDot").classList.add("offline");
}

// Toolbar bindings
$("pauseBtn").addEventListener("click", () => {
  state.paused = !state.paused;
  $("pauseBtn").textContent = state.paused ? "继续" : "暂停";
  $("pauseBtn").classList.toggle("active", state.paused);
  if (!state.paused && state.history.length) {
    renderSample(state.history[state.history.length - 1]);
    renderCharts();
  }
});
$("windowSel").addEventListener("change", (ev) => {
  state.windowSec = Number(ev.target.value) || 180;
  renderCharts();
});
$("ctrlToggleBtn").addEventListener("click", () => {
  const hidden = $("ctrlBar").classList.toggle("hidden");
  $("ctrlToggleBtn").classList.toggle("active", !hidden);
});
$("termToggleBtn").addEventListener("click", () => {
  const willShow = $("termPanel").classList.contains("hidden");
  openTerminalPanel(willShow);
});
$("termCloseBtn").addEventListener("click", () => {
  $("termPanel").classList.remove("fullscreen");
  openTerminalPanel(false);
});
$("termReloadBtn").addEventListener("click", () => {
  const base = (state.terminal?.base_path || "/terminal") + "/";
  $("termFrame").src = base + "?r=" + Date.now();
});
$("termSizeBtn").addEventListener("click", () => {
  const tall = $("termPanel").classList.toggle("tall");
  $("termSizeBtn").textContent = tall ? "标准" : "增高";
});
$("termFullBtn").addEventListener("click", () => {
  const full = $("termPanel").classList.toggle("fullscreen");
  $("termFullBtn").textContent = full ? "退出全屏" : "全屏";
});

// Control actions
$("powerApplyBtn").addEventListener("click", () => {
  const mode = Number($("powerSel").value);
  if (!Number.isNaN(mode)) postControl("/api/control/power-mode", { mode });
});
$("clocksLockBtn").addEventListener("click", () => postControl("/api/control/clocks", { locked: true }));
$("clocksUnlockBtn").addEventListener("click", () => postControl("/api/control/clocks", { locked: false }));
$("fanSilentBtn").addEventListener("click", () => postControl("/api/control/fan", { mode: "silent" }));
$("fanAutoBtn").addEventListener("click", () => postControl("/api/control/fan", { mode: "auto" }));
$("fanMaxBtn").addEventListener("click", () => postControl("/api/control/fan", { mode: "max" }));
$("fanSlider").addEventListener("mousedown", () => { state.sliderDragging = true; });
$("fanSlider").addEventListener("touchstart", () => { state.sliderDragging = true; }, { passive: true });
$("fanSlider").addEventListener("input", (ev) => {
  const v = Number(ev.target.value) || 0;
  $("fanSliderVal").textContent = Math.round(v * 100 / 255) + "%";
});
const endDrag = () => { state.sliderDragging = false; };
$("fanSlider").addEventListener("mouseup", endDrag);
$("fanSlider").addEventListener("touchend", endDrag);
$("fanPwmApplyBtn").addEventListener("click", () => {
  const pwm = Number($("fanSlider").value) || 0;
  postControl("/api/control/fan", { mode: "manual", pwm });
});

window.addEventListener("resize", renderCharts);
init();
</script>
</body>
</html>
"""
