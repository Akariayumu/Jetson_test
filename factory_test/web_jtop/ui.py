from __future__ import annotations

INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Jetson Web Jtop</title>
<style>
  :root {
    --bg: #0a0a0a;
    --surface: #121212;
    --surface-alt: #171717;
    --surface-hover: #1f1f1f;
    --border: #262626;
    --border-strong: #3a3a3a;
    --text: #f3f3f3;
    --text-2: #a3a3a3;
    --text-3: #666666;
    --nv: #76b900;
    --nv-dim: rgba(118, 185, 0, 0.12);
    --nv-border: rgba(118, 185, 0, 0.55);
    --warn: #d97706;
    --warn-bg: rgba(217, 119, 6, 0.12);
    --crit: #ef4444;
    --crit-bg: rgba(239, 68, 68, 0.12);
    --radius: 4px;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); }
  body {
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Noto Sans CJK SC", sans-serif;
    font-size: 13px;
    line-height: 1.45;
    -webkit-font-smoothing: antialiased;
  }
  .mono {
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-variant-numeric: tabular-nums;
  }
  .hidden { display: none !important; }

  /* Top Navigation Bar (Flat Silicon Valley Header) */
  .topbar {
    position: sticky; top: 0; z-index: 50;
    background: var(--bg); border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 1480px; margin: 0 auto; padding: 10px 20px;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 16px;
  }
  .brand { display: flex; align-items: center; gap: 12px; min-width: 0; }
  .nv-bar { width: 3px; height: 28px; background: var(--nv); flex: 0 0 auto; }
  .brand-text { min-width: 0; }
  .brand-row { display: flex; align-items: center; gap: 10px; }
  .model {
    font-size: 14px; font-weight: 600; letter-spacing: -0.01em; color: var(--text);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .status-pill {
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 11px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase;
    color: var(--nv); padding: 1px 6px; border: 1px solid var(--nv-border);
    background: var(--nv-dim); border-radius: 3px; flex: 0 0 auto;
  }
  .status-pill.offline { color: var(--warn); border-color: rgba(217, 119, 6, 0.5); background: var(--warn-bg); }
  .status-dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
  .meta-line {
    font-size: 11.5px; color: var(--text-3); margin-top: 2px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .meta-tag {
    font-size: 11.5px; color: var(--text-2); padding: 4px 8px;
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  }
  .meta-tag.mode { color: var(--nv); border-color: var(--nv-border); font-weight: 600; }
  .vdiv { width: 1px; height: 18px; background: var(--border); margin: 0 2px; }
  .btn {
    background: var(--surface); color: var(--text-2); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 4px 10px; font-size: 12px; font-weight: 500;
    cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; gap: 5px;
    transition: background .12s, border-color .12s, color .12s;
  }
  .btn:hover { background: var(--surface-hover); border-color: var(--border-strong); color: var(--text); }
  .btn.active { background: var(--nv-dim); border-color: var(--nv-border); color: var(--nv); }
  .btn.primary { background: var(--nv); border-color: var(--nv); color: #0a0a0a; font-weight: 600; }
  .btn.primary:hover { background: #84cc00; border-color: #84cc00; color: #0a0a0a; }
  .btn:disabled { opacity: .4; cursor: not-allowed; }
  select.btn { padding-right: 6px; color: var(--text); }

  /* Control Sub-bar */
  .subbar {
    background: var(--surface); border-bottom: 1px solid var(--border);
  }
  .subbar-inner {
    max-width: 1480px; margin: 0 auto; padding: 8px 20px;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 18px;
  }
  .ctrl-groups { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px; }
  .ctrl-group { display: inline-flex; align-items: center; gap: 6px; }
  .ctrl-k {
    font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em;
    color: var(--text-3); margin-right: 2px;
  }
  .seg { display: inline-flex; }
  .seg .btn { border-radius: 0; margin-left: -1px; }
  .seg .btn:first-child { border-radius: var(--radius) 0 0 var(--radius); margin-left: 0; }
  .seg .btn:last-child { border-radius: 0 var(--radius) var(--radius) 0; }
  .seg .btn.active { position: relative; z-index: 1; }
  .ctrl-input {
    background: var(--bg); color: var(--text); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 4px 8px; font-size: 12px;
  }
  .ctrl-input:focus { outline: none; border-color: var(--nv); }
  .slider-wrap { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--text-2); }
  input[type="range"] { accent-color: var(--nv); width: 88px; height: 4px; cursor: pointer; }
  .toast { font-size: 11.5px; color: var(--nv); }
  .toast.err { color: var(--crit); }

  /* Main Container */
  .main { max-width: 1480px; margin: 0 auto; padding: 16px 20px 28px; display: flex; flex-direction: column; gap: 16px; }

  /* Dual-stress active strip */
  .stress-strip {
    background: var(--surface); border: 1px solid rgba(217, 119, 6, 0.55);
    border-left: 3px solid var(--warn); border-radius: var(--radius);
    padding: 10px 14px; display: flex; flex-direction: column; gap: 6px;
  }
  .stress-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }
  .stress-title { font-size: 12.5px; font-weight: 600; color: #f59e0b; letter-spacing: 0.01em; }
  .stress-meta { font-size: 11.5px; color: var(--text-2); }

  /* Architectural 1px Hairline Bento Grids */
  .bento-4 {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 1px; background: var(--border); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden;
  }
  .bento-3 {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 1px; background: var(--border); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden;
  }
  @media (max-width: 1180px) { .bento-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); } .bento-3 { grid-template-columns: 1fr; } }
  @media (max-width: 640px) { .bento-4 { grid-template-columns: 1fr; } }

  .cell {
    background: var(--surface); padding: 14px 16px;
    display: flex; flex-direction: column; gap: 11px;
  }
  .cell-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .eyebrow {
    font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.07em; color: var(--text-3);
  }
  .kpi { font-size: 26px; font-weight: 600; letter-spacing: -0.02em; line-height: 1; color: var(--text); }
  .kpi.nv { color: var(--nv); }
  .kpi-unit { font-size: 13px; font-weight: 500; color: var(--text-2); margin-left: 2px; }

  /* Crisp flat 3px progress track */
  .track { height: 3px; background: #222222; overflow: hidden; }
  .fill { height: 100%; background: var(--text); }
  .fill.nv { background: var(--nv); }
  .fill.warn { background: var(--warn); }
  .fill.crit { background: var(--crit); }

  /* CPU per-core matrix */
  .core-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px 14px; }
  .core-item { display: flex; flex-direction: column; gap: 3px; }
  .core-top { display: flex; justify-content: space-between; font-size: 11px; color: var(--text-3); }
  .core-top strong { color: var(--text-2); font-weight: 600; }
  .core-top .pct { color: var(--text); }

  /* Key-Value tables */
  .kv-list { display: flex; flex-direction: column; gap: 6px; }
  .kv { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-size: 12px; }
  .kv .k { color: var(--text-3); }
  .kv .v { color: var(--text); text-align: right; }
  .kv .v.muted { color: var(--text-2); }
  .rule { height: 1px; background: var(--border); margin: 1px 0; }

  /* Flat Thermal & OC Strips */
  .sensor-strip {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(96px, 1fr));
    gap: 1px; background: var(--border); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden;
  }
  .sensor-cell {
    background: var(--surface); padding: 7px 10px;
    display: flex; justify-content: space-between; align-items: baseline; gap: 6px; font-size: 11.5px;
  }
  .sensor-cell .sk { color: var(--text-3); text-transform: uppercase; font-size: 10.5px; font-weight: 600; }
  .sensor-cell .sv { color: var(--text); font-weight: 500; }
  .sensor-cell.warn { background: var(--warn-bg); }
  .sensor-cell.warn .sv { color: #f59e0b; font-weight: 600; }
  .sensor-cell.hot { background: var(--crit-bg); }
  .sensor-cell.hot .sv { color: var(--crit); font-weight: 600; }

  .oc-row { display: flex; gap: 6px; flex-wrap: wrap; }
  .oc-tag {
    font-size: 11px; color: var(--text-2); background: var(--surface-alt);
    border: 1px solid var(--border); border-radius: 3px; padding: 2px 7px;
  }
  .oc-tag.hot { color: var(--crit); border-color: rgba(239, 68, 68, 0.55); background: var(--crit-bg); }

  /* Charts */
  .chart-cell { background: var(--surface); padding: 12px 14px 10px; display: flex; flex-direction: column; gap: 8px; }
  .chart-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
  .chart-right { display: flex; align-items: center; gap: 12px; }
  .chart-val { font-size: 12px; font-weight: 600; color: var(--text); }
  .legend { display: flex; gap: 10px; font-size: 11px; color: var(--text-3); }
  .legend span { display: inline-flex; align-items: center; gap: 5px; }
  .sw { width: 10px; height: 2px; display: inline-block; }
  .sw.dash { background: repeating-linear-gradient(90deg, #737373 0 3px, transparent 3px 5px); }
  canvas { width: 100%; height: 148px; display: block; }

  /* Embedded ttyd Terminal */
  .term-box {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    overflow: hidden; display: flex; flex-direction: column;
  }
  .term-box.fullscreen { position: fixed; inset: 12px; z-index: 999; margin: 0; border-color: var(--border-strong); }
  .term-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    padding: 7px 12px; background: var(--surface-alt); border-bottom: 1px solid var(--border);
  }
  .term-title { font-size: 12px; font-weight: 600; color: var(--text); display: inline-flex; align-items: center; gap: 10px; }
  .term-hint { font-size: 11px; font-weight: 400; color: var(--text-3); }
  .term-frame { width: 100%; height: 360px; border: 0; background: var(--bg); display: block; }
  .term-box.tall .term-frame { height: 540px; }
  .term-box.fullscreen .term-frame { flex: 1; height: auto; }

  footer {
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
    padding-top: 4px; border-top: 1px solid var(--border); font-size: 11px; color: var(--text-3);
  }
</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="nv-bar"></div>
        <div class="brand-text">
          <div class="brand-row">
            <span id="modelName" class="model">Jetson Web Jtop</span>
            <span id="statusPill" class="status-pill offline mono"><i class="status-dot"></i><span id="statusLabel">SYNC</span></span>
          </div>
          <div id="stackMeta" class="meta-line mono">正在连接设备...</div>
        </div>
      </div>

      <div class="toolbar mono">
        <span id="powerMode" class="meta-tag mode">-</span>
        <span id="uptimeChip" class="meta-tag">UP -</span>
        <span id="loadChip" class="meta-tag">LOAD -</span>
        <span class="vdiv"></span>
        <button id="ctrlToggleBtn" class="btn hidden" type="button">控制</button>
        <button id="termToggleBtn" class="btn hidden" type="button">终端</button>
        <button id="pauseBtn" class="btn" type="button">暂停</button>
        <select id="windowSel" class="btn mono" aria-label="时间窗口">
          <option value="60">60s</option>
          <option value="180" selected>3m</option>
          <option value="300">5m</option>
        </select>
        <a class="btn" href="/api/export.csv">CSV</a>
      </div>
    </div>
  </header>

  <!-- Flat Hardware Control Sub-bar -->
  <section id="ctrlBar" class="subbar hidden">
    <div class="subbar-inner">
      <div class="ctrl-groups">
        <div class="ctrl-group">
          <span class="ctrl-k">Power</span>
          <select id="powerSel" class="ctrl-input mono" aria-label="nvpmodel 功耗模式"></select>
          <button id="powerApplyBtn" class="btn" type="button">应用</button>
        </div>

        <span class="vdiv"></span>

        <div class="ctrl-group">
          <span class="ctrl-k">Clocks</span>
          <div class="seg">
            <button id="clocksUnlockBtn" class="btn" type="button">动态</button>
            <button id="clocksLockBtn" class="btn" type="button">锁最高频</button>
          </div>
        </div>

        <span class="vdiv"></span>

        <div class="ctrl-group">
          <span class="ctrl-k">Fan</span>
          <div class="seg">
            <button id="fanSilentBtn" class="btn" type="button">静音</button>
            <button id="fanAutoBtn" class="btn" type="button">自动</button>
            <button id="fanMaxBtn" class="btn" type="button">满速</button>
          </div>
          <span class="slider-wrap mono">
            <input id="fanSlider" type="range" min="0" max="255" value="0" aria-label="风扇 PWM" />
            <span id="fanSliderVal">0%</span>
            <button id="fanPwmApplyBtn" class="btn" type="button">设PWM</button>
          </span>
        </div>

        <div id="tokenGroup" class="ctrl-group hidden">
          <span class="vdiv"></span>
          <span class="ctrl-k">Token</span>
          <input id="tokenInput" class="ctrl-input mono" type="password" placeholder="X-Jtop-Token" style="width:130px" />
        </div>
      </div>

      <div id="ctrlToast" class="toast mono"></div>
    </div>
  </section>

  <main class="main">
    <!-- Dual-stress live linkage banner -->
    <section id="stressBanner" class="stress-strip hidden">
      <div class="stress-top">
        <span id="stressTitle" class="stress-title">满载烤机进行中</span>
        <span id="stressMeta" class="stress-meta mono">0s / 0s</span>
      </div>
      <div class="track"><div id="stressBar" class="fill warn" style="width:0%"></div></div>
    </section>

    <!-- 4-Column Flat KPI Grid -->
    <section class="bento-4">
      <!-- GPU & EMC & NET -->
      <div class="cell">
        <div class="cell-head">
          <span class="eyebrow">GPU / Engine</span>
          <span id="gpuLoad" class="kpi nv mono">0.0<span class="kpi-unit">%</span></span>
        </div>
        <div class="track"><div id="gpuBar" class="fill nv" style="width:0%"></div></div>
        <div class="kv-list mono">
          <div class="kv"><span class="k">GPU Freq</span><span id="gpuFreq" class="v">-</span></div>
          <div class="kv"><span class="k">EMC Freq</span><span id="emcFreq" class="v">-</span></div>
        </div>
        <div class="rule"></div>
        <span class="eyebrow">Network I/O</span>
        <div id="netList" class="kv-list mono"><div class="kv"><span class="k">无活跃网卡</span></div></div>
      </div>

      <!-- CPU -->
      <div class="cell">
        <div class="cell-head">
          <span class="eyebrow">CPU Compute</span>
          <span id="cpuTotal" class="kpi mono">0.0<span class="kpi-unit">%</span></span>
        </div>
        <div class="track"><div id="cpuTotalBar" class="fill" style="width:0%"></div></div>
        <div id="cpuCores" class="core-grid mono"></div>
      </div>

      <!-- MEMORY & STORAGE -->
      <div class="cell">
        <div class="cell-head">
          <span class="eyebrow">Memory</span>
          <span id="ramPct" class="kpi mono">0<span class="kpi-unit">%</span></span>
        </div>
        <div class="track"><div id="ramBar" class="fill" style="width:0%"></div></div>
        <div class="kv-list mono">
          <div class="kv"><span class="k">RAM Used</span><span id="ramText" class="v">-</span></div>
          <div class="kv"><span class="k">Swap</span><span id="swapText" class="v muted">-</span></div>
        </div>
        <div class="rule"></div>
        <div class="cell-head">
          <span class="eyebrow">Root Storage</span>
          <span id="diskPct" class="mono" style="font-size:13px;font-weight:600">-</span>
        </div>
        <div class="track"><div id="diskBar" class="fill" style="width:0%"></div></div>
        <div class="kv mono"><span class="k">Used / Total</span><span id="diskText" class="v">-</span></div>
      </div>

      <!-- POWER / FAN / OC -->
      <div class="cell">
        <div class="cell-head">
          <span class="eyebrow">Power · VDD_IN</span>
          <span id="powerTotal" class="kpi mono">-</span>
        </div>
        <div id="powerRails" class="kv-list mono"></div>
        <div class="rule"></div>
        <div class="kv-list mono">
          <div class="kv"><span class="k">Fan PWM / RPM</span><span id="fanText" class="v">-</span></div>
          <div class="kv"><span class="k">Junction (TJ)</span><span id="tjHeadline" class="v">-</span></div>
        </div>
        <div id="ocPills" class="oc-row mono"></div>
      </div>
    </section>

    <!-- 3-Column Precision Telemetry Charts -->
    <section class="bento-3">
      <div class="chart-cell">
        <div class="chart-top">
          <span class="eyebrow">Utilization (%)</span>
          <div class="chart-right">
            <div class="legend">
              <span><i class="sw" style="background:var(--nv)"></i>GPU</span>
              <span><i class="sw" style="background:#d4d4d4"></i>CPU</span>
            </div>
            <span id="chartUtilVal" class="chart-val mono">-</span>
          </div>
        </div>
        <canvas id="chartUtil"></canvas>
      </div>

      <div class="chart-cell">
        <div class="chart-top">
          <span class="eyebrow">Temperature (°C)</span>
          <div class="chart-right">
            <div class="legend">
              <span><i class="sw" style="background:#f3f3f3"></i>TJ</span>
              <span><i class="sw" style="background:var(--nv)"></i>GPU</span>
              <span><i class="sw dash"></i>CPU</span>
            </div>
            <span id="chartTempVal" class="chart-val mono">-</span>
          </div>
        </div>
        <canvas id="chartTemp"></canvas>
      </div>

      <div class="chart-cell">
        <div class="chart-top">
          <span class="eyebrow">Input Power · VDD_IN (W)</span>
          <div class="chart-right">
            <div class="legend">
              <span><i class="sw" style="background:var(--nv)"></i>VDD_IN</span>
            </div>
            <span id="chartPowerVal" class="chart-val mono">-</span>
          </div>
        </div>
        <canvas id="chartPower"></canvas>
      </div>
    </section>

    <!-- Compact Flat Thermal Matrix -->
    <section id="tempStrip" class="sensor-strip mono"></section>

    <!-- Embedded ttyd Terminal Panel -->
    <section id="termPanel" class="term-box hidden">
      <div class="term-bar">
        <div class="term-title mono">
          <span style="color:var(--nv)">&gt;_</span>
          <span>ttyd Web Terminal</span>
          <span id="termAuthHint" class="term-hint"></span>
        </div>
        <div class="toolbar">
          <button id="termReloadBtn" class="btn" type="button">重连</button>
          <button id="termSizeBtn" class="btn" type="button">增高</button>
          <button id="termFullBtn" class="btn" type="button">全屏</button>
          <a id="termOpenLink" class="btn" href="/terminal/" target="_blank" rel="noopener">新窗口</a>
          <button id="termCloseBtn" class="btn" type="button">收起</button>
        </div>
      </div>
      <iframe id="termFrame" class="term-frame" title="Jetson ttyd Terminal"></iframe>
    </section>

    <footer class="mono">
      <span id="footerMode">Jetson_test · Read-Only Telemetry</span>
      <span id="lastUpdate">等待数据...</span>
    </footer>
  </main>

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
  return `${Math.floor(sec / 60)}m${String(sec % 60).padStart(2, "0")}s`;
}
function fmtFreq(cur, max) {
  if (cur == null) return "-";
  return max != null ? `${Math.round(cur)} / ${Math.round(max)} MHz` : `${Math.round(cur)} MHz`;
}
function fmtGb(mb) { return (mb / 1024).toFixed(2) + " GiB"; }
function tempClass(c) { return c >= 82 ? "hot" : c >= 70 ? "warn" : ""; }

function setOnline(ok) {
  $("statusPill").classList.toggle("offline", !ok);
  $("statusLabel").textContent = ok ? "LIVE" : "SYNC";
}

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
  if (!ctrl.ready) showToast("需要 root 权限以执行硬件控制", true);
}

async function postControl(path, payload) {
  const headers = { "Content-Type": "application/json" };
  const tok = $("tokenInput").value.trim();
  if (tok) {
    headers["X-Jtop-Token"] = tok;
    try { sessionStorage.setItem("jtop_token", tok); } catch (_) {}
  }
  showToast("Applying...");
  try {
    const res = await fetch(path, { method: "POST", headers, body: JSON.stringify(payload) });
    const data = await res.json();
    showToast((data.ok ? "OK · " : "ERR · ") + (data.message || res.statusText), !data.ok);
    if (data.control) updateControlUi(data.control);
  } catch (err) {
    showToast("ERR · " + err.message, true);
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
    $("stressTitle").textContent = `${workload} · 停载降温观察${peakTag}`;
    $("stressMeta").textContent = `保持满风观察 ${stress.cooldown_s || 15}s 温度回落`;
    $("stressBar").style.width = "100%";
    return;
  }
  $("stressTitle").textContent = `${workload} 烤机进行中${peakTag}`;
  const pct = Number(stress.progress_pct || 0);
  const limits = [];
  if (stress.max_gpu_temp_c) limits.push(`GPU ≤ ${stress.max_gpu_temp_c}°C`);
  if (stress.max_cpu_temp_c) limits.push(`CPU ≤ ${stress.max_cpu_temp_c}°C`);
  $("stressMeta").textContent =
    `${fmtDuration(stress.elapsed_s)} / ${fmtDuration(stress.duration_s)} (${pct.toFixed(0)}%，剩余 ${fmtDuration(stress.remaining_s)})` +
    (limits.length ? " · " + limits.join(" / ") : "");
  $("stressBar").style.width = Math.min(100, pct) + "%";
}

function renderSample(s) {
  if (!s) return;
  $("powerMode").textContent = s.power_mode || "N/A";
  $("uptimeChip").textContent = "UP " + fmtUptime(s.uptime_s);
  $("loadChip").textContent = "LOAD " + (s.loadavg && s.loadavg.length ? s.loadavg.join(" ") : "-");
  $("lastUpdate").textContent = "LAST TICK · " + (s.iso_time || "-");

  if (state.control && state.control.power_modes) {
    const matched = state.control.power_modes.find((m) => m.name === s.power_mode);
    if (matched && document.activeElement !== $("powerSel")) {
      $("powerSel").value = String(matched.id);
    }
  }

  renderStress(s.stress);

  // GPU & EMC
  const gpuPct = s.gpu?.load_pct;
  $("gpuLoad").innerHTML = gpuPct != null ? `${gpuPct.toFixed(1)}<span class="kpi-unit">%</span>` : "N/A";
  $("gpuBar").style.width = gpuPct != null ? Math.min(100, gpuPct) + "%" : "0%";
  $("gpuFreq").textContent = fmtFreq(s.gpu?.freq_mhz, s.gpu?.max_freq_mhz);
  $("emcFreq").textContent = fmtFreq(s.emc?.freq_mhz, s.emc?.max_freq_mhz);

  // Network
  const nets = s.network || [];
  $("netList").innerHTML = nets.length ? nets.map((n) => {
    const spd = n.speed_mbps ? ` ${n.speed_mbps}M` : "";
    return `<div class="kv"><span class="k">${n.name}${spd}</span><span class="v">↓${n.rx_mbps.toFixed(2)} ↑${n.tx_mbps.toFixed(2)} Mbps</span></div>`;
  }).join("") : `<div class="kv"><span class="k">无活跃网卡</span></div>`;

  // CPU
  const cpuPct = s.cpu?.total_pct ?? 0;
  $("cpuTotal").innerHTML = `${cpuPct.toFixed(1)}<span class="kpi-unit">%</span>`;
  $("cpuTotalBar").style.width = Math.min(100, cpuPct) + "%";
  $("cpuCores").innerHTML = (s.cpu?.cores || []).map((c) => {
    const pct = c.online ? (c.util_pct ?? 0) : 0;
    const freq = c.online && c.freq_mhz != null ? `${Math.round(c.freq_mhz)}M` : "off";
    const fillCls = pct >= 90 ? "warn" : (pct >= 50 ? "nv" : "");
    return `<div class="core-item">
      <div class="core-top"><span><strong>C${c.id}</strong> <span class="pct">${pct.toFixed(0)}%</span></span><span>${freq}</span></div>
      <div class="track"><div class="fill ${fillCls}" style="width:${Math.min(100, pct)}%"></div></div>
    </div>`;
  }).join("");

  // Memory & Disk
  const m = s.memory || {};
  $("ramPct").innerHTML = `${(m.used_pct ?? 0).toFixed(0)}<span class="kpi-unit">%</span>`;
  $("ramBar").style.width = Math.min(100, m.used_pct ?? 0) + "%";
  $("ramText").textContent = `${fmtGb(m.used_mb || 0)} / ${fmtGb(m.total_mb || 0)}`;
  $("swapText").textContent = (m.swap_total_mb || 0) > 0 ? `${fmtGb(m.swap_used_mb || 0)} / ${fmtGb(m.swap_total_mb || 0)}` : "Disabled";

  const d = s.disk || {};
  $("diskPct").textContent = (d.used_pct ?? 0).toFixed(0) + "%";
  $("diskBar").style.width = Math.min(100, d.used_pct ?? 0) + "%";
  $("diskText").textContent = `${(d.used_gb ?? 0).toFixed(1)} / ${(d.total_gb ?? 0).toFixed(1)} GiB`;

  // Power
  const pw = s.power || {};
  $("powerTotal").innerHTML = pw.total_w != null ? `${pw.total_w.toFixed(2)}<span class="kpi-unit">W</span>` : "N/A";
  const rails = Object.entries(pw.rails || {});
  $("powerRails").innerHTML = rails.length ? rails.map(([name, r]) =>
    `<div class="kv"><span class="k">${name}</span><span class="v">${r.power_w.toFixed(2)}W <span style="color:var(--text-3)">${r.voltage_v.toFixed(1)}V · ${Math.round(r.current_ma)}mA</span></span></div>`
  ).join("") : `<div class="kv"><span class="k">无 INA3221 读数</span></div>`;

  // Fan & TJ headline
  const f = s.fan || {};
  const pwmTxt = f.pwm_pct != null ? `${f.pwm_pct.toFixed(0)}% (PWM ${f.pwm})` : "N/A";
  const rpmTxt = f.rpm != null ? ` · ${f.rpm} RPM` : "";
  $("fanText").textContent = pwmTxt + rpmTxt;
  if (f.pwm != null && !state.sliderDragging) {
    $("fanSlider").value = String(f.pwm);
    $("fanSliderVal").textContent = Math.round(f.pwm * 100 / 255) + "%";
  }
  const temps = s.temperatures || {};
  $("tjHeadline").textContent = temps.tj != null ? `${temps.tj.toFixed(1)} °C` : "-";

  // OC events
  const ocEntries = Object.entries(s.oc || {});
  $("ocPills").innerHTML = ocEntries.map(([k, v]) =>
    `<span class="oc-tag ${v.delta > 0 ? "hot" : ""}">${k.toUpperCase()} +${v.delta} (${v.total})</span>`
  ).join("");

  // Flat thermal strip
  const priority = ["tj", "cpu", "gpu", "soc0", "soc1", "soc2", "cv0", "cv1", "cv2"];
  const keys = [...priority.filter((k) => k in temps), ...Object.keys(temps).filter((k) => !priority.includes(k)).sort()];
  $("tempStrip").innerHTML = keys.map((k) => {
    const val = temps[k];
    return `<div class="sensor-cell ${tempClass(val)}"><span class="sk">${k}</span><span class="sv">${val.toFixed(1)}°C</span></div>`;
  }).join("");

  // Live chart header readouts
  $("chartUtilVal").textContent = `G ${gpuPct != null ? gpuPct.toFixed(0) : "-"}% · C ${cpuPct.toFixed(0)}%`;
  $("chartTempVal").textContent = temps.tj != null ? `${temps.tj.toFixed(1)}°C` : "-";
  $("chartPowerVal").textContent = pw.total_w != null ? `${pw.total_w.toFixed(2)} W` : "-";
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

  const pad = { l: 34, r: 8, t: 8, b: 18 };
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

  ctx.strokeStyle = "#1e1e1e";
  ctx.lineWidth = 1;
  ctx.fillStyle = "#666666";
  ctx.font = "10.5px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
  const ticks = 4;
  for (let i = 0; i <= ticks; i++) {
    const y = Math.round(pad.t + (ph * i) / ticks) + 0.5;
    const val = yMax - ((yMax - yMin) * i) / ticks;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
    ctx.fillText(val.toFixed(opts.decimals ?? 0), 2, y + 3.5);
  }

  if (data.length < 2) return;
  const xAt = (i) => pad.l + (pw * i) / Math.max(1, data.length - 1);
  const yAt = (v) => pad.t + ph - ((Math.max(yMin, Math.min(yMax, v)) - yMin) / (yMax - yMin)) * ph;

  ctx.fillStyle = "#525252";
  ctx.fillText(data[0].iso_time || "", pad.l, h - 4);
  const lastLabel = data[data.length - 1].iso_time || "";
  ctx.fillText(lastLabel, w - pad.r - ctx.measureText(lastLabel).width, h - 4);

  for (const s of series) {
    ctx.save();
    if (s.dash) ctx.setLineDash(s.dash);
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
    if (started) {
      ctx.strokeStyle = s.color;
      ctx.lineWidth = s.width ?? 1.75;
      ctx.stroke();
      if (s.fill) {
        ctx.setLineDash([]);
        ctx.lineTo(lastX, pad.t + ph);
        ctx.lineTo(firstX, pad.t + ph);
        ctx.closePath();
        ctx.fillStyle = s.fill;
        ctx.fill();
      }
    }
    ctx.restore();
  }
}

function renderCharts() {
  drawChart("chartUtil", [
    { color: "#d4d4d4", width: 1.5, get: (d) => d.cpu?.total_pct },
    { color: "#76b900", width: 2.0, fill: "rgba(118,185,0,0.08)", get: (d) => d.gpu?.load_pct },
  ], { min: 0, max: 100 });
  drawChart("chartTemp", [
    { color: "#737373", width: 1.25, dash: [4, 3], get: (d) => d.temperatures?.cpu },
    { color: "#76b900", width: 1.5, get: (d) => d.temperatures?.gpu },
    { color: "#f3f3f3", width: 2.0, get: (d) => d.temperatures?.tj },
  ], { min: 20, minMax: 85 });
  drawChart("chartPower", [
    { color: "#76b900", width: 2.0, fill: "rgba(118,185,0,0.09)", get: (d) => d.power?.total_w },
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
        info.hostname,
        `JP ${info.jetpack}`,
        `L4T ${info.l4t}`,
        `CUDA ${info.cuda}`,
        `TRT ${info.tensorrt}`,
      ];
      if (info.dtb?.available) {
        const ovCnt = (info.dtb.overlays || []).length;
        stackParts.push(`DTB ${info.dtb.fdt_name}${ovCnt ? ` +${ovCnt} ov` : ""}`);
      }
      $("stackMeta").textContent = stackParts.join("  /  ");

      const modeLabels = ["Telemetry"];
      if (info.control?.enabled) {
        updateControlUi(info.control);
        $("ctrlBar").classList.remove("hidden");
        $("ctrlToggleBtn").classList.add("active");
        if (info.token_required) $("tokenGroup").classList.remove("hidden");
        modeLabels.push("Control");
      }
      if (info.terminal?.enabled) {
        state.terminal = info.terminal;
        $("termToggleBtn").classList.remove("hidden");
        if (info.terminal.running) {
          const authMap = {
            "system-login": "PAM system login · 127.0.0.1 proxy",
            "basic": "Basic Auth · 127.0.0.1 proxy",
            "generated-basic": "Session token · 127.0.0.1 proxy",
          };
          $("termAuthHint").textContent = authMap[info.terminal.auth_mode] || "";
          modeLabels.push("ttyd Terminal");
          if (new URLSearchParams(window.location.search).get("terminal") === "1") {
            openTerminalPanel(true);
          }
        } else {
          $("termToggleBtn").disabled = true;
          $("termToggleBtn").title = info.terminal.error || "ttyd 未运行";
        }
      }
      $("footerMode").textContent = "Jetson_test Web Jtop · " + modeLabels.join(" / ");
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
  es.onopen = () => setOnline(true);
  es.onmessage = (ev) => {
    setOnline(true);
    try { pushSample(JSON.parse(ev.data)); } catch (_) {}
  };
  es.onerror = () => setOnline(false);
}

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
