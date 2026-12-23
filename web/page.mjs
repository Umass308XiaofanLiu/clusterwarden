// Page module: a responsive dashboard with six tabs, 概览 (Overview), 窗口 (Windows), 集群 (the cluster), 本地机器 (Local
// machines), 核心映射 (Cores), 原始文本 (Raw text). Light/dark mode, mobile first (no overflow at 390px), US Eastern time,
// 5-minute auto-refresh, strict sign-in visibility on refusal only.

export const BLANK_STATE =
  'Board unavailable. It will appear here when the next refresh lands.';

export const PAGE_HTML = [
  '<!DOCTYPE html>',
  '<html lang="zh-CN">',
  '<head>',
  '<meta charset="utf-8">',
  '<meta name="viewport" content="width=device-width,initial-scale=1">',
  '<meta name="robots" content="noindex,nofollow">',
  '<title>Resource Board · 资源看板</title>',
  '<link rel="stylesheet" href="/style.css">',
  '</head>',
  '<body>',
  '<div class="container">',
  '  <div id="stale" class="stale" hidden></div>',
  '  <div id="fail" class="fail" hidden></div>',
  '  <a id="signin" class="signin" href="/cdn-cgi/access/login/" hidden>',
  '    Sign in to view the board (请登录以查看看板)</a>',
  '  <div class="nav-wrap">',
  '  <nav class="nav-tabs" role="tablist">',
  '    <button class="tab-btn active" data-tab="tab-overview" role="tab" aria-selected="true">概览 (Overview)</button>',
  '    <button class="tab-btn" data-tab="tab-windows" role="tab" aria-selected="false">窗口 (Windows)</button>',
  '    <button class="tab-btn" data-tab="tab-cluster" role="tab" aria-selected="false">集群 (@CLUSTER_TITLE@)</button>',
  '    <button class="tab-btn" data-tab="tab-local" role="tab" aria-selected="false">本地机器 (Local)</button>',
  '    <button class="tab-btn" data-tab="tab-cores" role="tab" aria-selected="false">核心映射 (Cores)</button>',
  '    <button class="tab-btn" data-tab="tab-raw" role="tab" aria-selected="false">原始文本 (Raw)</button>',
  '  </nav>',
  '  <button id="lang-toggle" class="lang-toggle" type="button" title="切换为英文 (Switch to English)" aria-label="切换为英文 (Switch to English)" lang="en">EN</button>',
  '  </div>',
  '  <main class="main-content">',
  '    <section id="tab-overview" class="tab-panel active" role="tabpanel">',
  '      <div id="overview-warnings" class="warnings-box" hidden></div>',
  '      <div class="ov-topline"><section><h2 id="usage-title" class="section-title ov-fold-head">每周额度</h2>',
  '        <div id="usage-cards" class="usage-grid"></div></section>',
  '        <section id="overview-keyblock" hidden><h2 class="section-title">运行概况</h2><div id="overview-keycounts"></div></section></div>',
  '      <div id="overview-detail"></div>',
  '      <div id="summary-tiles" class="tiles-grid"></div>',
  '    </section>',
  '    <section id="tab-windows" class="tab-panel" role="tabpanel" hidden>',
  '      <div class="toolbar">',
  '        <div class="filter-group">',
  '          <label>类型 (Type):',
  '            <select id="win-filter-type">',
  '              <option value="all">全部 (All)</option>',
  '              <option value="Claude">Claude</option>',
  '              <option value="Codex">Codex</option>',
  '              <option value="Local">本地 (Local)</option>',
  '              <option value="Other">其他 (Other)</option>',
  '            </select>',
  '          </label>',
  '          <label>状态 (State):',
  '            <select id="win-filter-state">',
  '              <option value="all">全部 (All)</option>',
  '              <option value="WORKING">运行中 (WORKING)</option>',
  '              <option value="IDLE">空闲 (IDLE)</option>',
  '              <option value="SERVICE">自动服务 (SERVICE)</option>',
  '              <option value="EXITED">已退出 (EXITED)</option>',
  '              <option value="UNKNOWN">未判定 (UNKNOWN)</option>',
  '            </select>',
  '          </label>',
  '          <label>排序 (Sort):',
  '            <select id="win-sort">',
  '              <option value="default">默认 (Default)</option>',
  '              <option value="idle_desc">空闲时间降序 (Idle desc)</option>',
  '              <option value="idle_asc">空闲时间升序 (Idle asc)</option>',
  '              <option value="ctx_desc">上下文降序 (Context desc)</option>',
  '              <option value="name_asc">窗口名 (Name A-Z)</option>',
  '            </select>',
  '          </label>',
  '        </div>',
  '      </div>',
  '      <div class="table-responsive">',
  '        <table class="data-table" id="windows-table">',
  '          <thead>',
  '            <tr>',
  '              <th>窗口 (Window)</th>',
  '              <th>工具/模型 (Tool / Model)</th>',
  '              <th>上下文 (Context)</th>',
  '              <th>状态 (State)</th>',
  '              <th>当前任务 (Current Task)</th>',
  '              <th>空闲 (Idle)</th>',
  '              <th>旧任务 / 最近登记</th>',
  '              <th>机器</th>',
  '              <th>当前任务依据</th>',
  '              <th>旧任务时间</th>',
  '            </tr>',
  '          </thead>',
  '          <tbody id="windows-tbody"></tbody>',
  '        </table>',
  '      </div>',
  '      <p id="windows-footer" class="section-footer"></p>',
  '    </section>',
  '    <section id="tab-cluster" class="tab-panel" role="tabpanel" hidden>',
  '      <div id="cluster-jobs-card" class="card cluster-jobs"></div>',
  '      <div class="section-title">分区状态 (Partitions)</div>',
  '      <div class="table-responsive">',
  '        <table class="data-table" id="cluster-table">',
  '          <thead>',
  '            <tr>',
  '              <th>分区 (Partition)</th>',
  '              <th>CPU 分配/空闲 (Alloc / Idle / Other / Total)</th>',
  '              <th>内存 (Memory Used / Free)</th>',
  '              <th>GPU 显存类 (VRAM Classes)</th>',
  '            </tr>',
  '          </thead>',
  '          <tbody id="cluster-tbody"></tbody>',
  '        </table>',
  '      </div>',
  '      <div id="cluster-detail"></div>',
  '      <div id="cluster-work-card" class="card" style="margin-top:12px;"></div>',
  '    </section>',
  '    <section id="tab-local" class="tab-panel" role="tabpanel" hidden>',
  '      <div id="local-machines-grid" class="machines-grid"></div>',
  '    </section>',
  '    <section id="tab-cores" class="tab-panel" role="tabpanel" hidden>',
  '      <div class="section-title">核心分配映射 (Core Allocations)</div>',
  '      <div class="table-responsive">',
  '        <table class="data-table">',
  '          <thead>',
  '            <tr>',
  '              <th>机器 (Machine)</th>',
  '              <th>核心 (Cores)</th>',
  '              <th>任务说明 (Task)</th>',
  '            </tr>',
  '          </thead>',
  '          <tbody id="cores-tbody"></tbody>',
  '        </table>',
  '      </div>',
  '      <p id="cores-footer" class="section-footer"></p>',
  '      <div class="section-title" style="margin-top:20px;">Top Python 进程</div>',
  '      <div class="table-responsive">',
  '        <table class="data-table">',
  '          <thead>',
  '            <tr>',
  '              <th>机器 (Machine)</th>',
  '              <th>进程详情 (Details)</th>',
  '            </tr>',
  '          </thead>',
  '          <tbody id="python-tbody"></tbody>',
  '        </table>',
  '      </div>',
  '      <p id="python-footer" class="section-footer"></p>',
  '    </section>',
  '    <section id="tab-raw" class="tab-panel" role="tabpanel" hidden>',
  '      <nav id="raw-links" class="raw-links" aria-label="原始文本分区" hidden>',
  '        <a href="#raw-usage">用量</a><a href="#raw-resources">资源</a><a href="#raw-jobs">作业</a><a href="#raw-windows">窗口</a>',
  '      </nav>',
  '      <pre id="board" class="board" tabindex="0" aria-label="资源看板完整原始文本"></pre>',
  '    </section>',
  '  </main>',
  '  <footer class="app-footer">',
  '    <span id="gen" class="gen"></span>',
  '    <span id="gen_eastern" class="gen-eastern"></span>',
  '    <span id="sample-times"></span>',
  '  </footer>',
  '</div>',
  '<script src="/app.js"></script>',
  '</body>',
  '</html>',
].join('\n');

export const PAGE_CSS = [
  ':root {',
  '  --bg: #f8fafc;',
  '  --card-bg: #ffffff;',
  '  --text: #0f172a;',
  '  --text-muted: #64748b;',
  '  --border: #e2e8f0;',
  '  --primary: #2563eb;',
  '  --primary-light: #eff6ff;',
  '  --success: #16a34a;',
  '  --warning: #d97706;',
  '  --danger: #dc2626;',
  '  --bar-bg: #e2e8f0;',
  '  --ov-cmd: #0891b2;',
  '  --ov-sleep: #7c3aed;',
  '}',
  '@media (prefers-color-scheme: dark) {',
  '  :root {',
  '    --bg: #0b0f19;',
  '    --card-bg: #1e293b;',
  '    --text: #f1f5f9;',
  '    --text-muted: #94a3b8;',
  '    --border: #334155;',
  '    --primary: #3b82f6;',
  '    --primary-light: #1e3a8a;',
  '    --success: #22c55e;',
  '    --warning: #f59e0b;',
  '    --danger: #ef4444;',
  '    --bar-bg: #334155;',
  '    --ov-cmd: #22d3ee;',
  '    --ov-sleep: #a78bfa;',
  '  }',
  '}',
  '* { box-sizing: border-box; margin: 0; padding: 0; }',
  'html, body { width: 100%; overflow-x: hidden; }',
  'body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; font-size: 14px; }',
  '.container { width: 100%; max-width: 1280px; margin: 0 auto; padding: 12px 16px; overflow-x: hidden; }',
  '.app-header { border-bottom: 2px solid var(--border); padding-bottom: 10px; margin-bottom: 12px; }',
  '.header-main { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 8px; }',
  'h1 { font-size: 20px; font-weight: 700; color: var(--text); display: flex; align-items: baseline; gap: 8px; }',
  '.sub-title { font-size: 13px; font-weight: 400; color: var(--text-muted); }',
  '.header-meta { font-size: 12px; color: var(--text-muted); display: flex; flex-direction: column; align-items: flex-end; }',
  '.app-footer { border-top: 1px solid var(--border); margin-top: 18px; padding: 8px 0 14px; font-size: 12px; color: var(--text-muted); display: flex; flex-wrap: wrap; gap: 4px 14px; }',
  '@media (max-width: 600px) { .header-meta { align-items: flex-start; } }',
  '.stale { background: #fef2f2; border: 1px solid #f87171; color: #991b1b; padding: 8px 12px; border-radius: 6px; font-weight: 600; margin: 8px 0; }',
  '.fail { background: #fffbeb; border: 1px solid #fcd34d; color: #92400e; padding: 8px 12px; border-radius: 6px; font-size: 13px; margin: 8px 0; }',
  '.signin { display: inline-block; font-size: 14px; font-weight: 600; color: var(--primary); margin: 12px 0; text-decoration: underline; }',
  '.nav-tabs { display: flex; flex-wrap: wrap; gap: 6px; border-bottom: 1px solid var(--border); padding-bottom: 8px; margin-bottom: 16px; }',
  '.tab-btn { background: var(--card-bg); border: 1px solid var(--border); color: var(--text-muted); padding: 7px 12px; font-size: 13px; font-weight: 500; border-radius: 6px; cursor: pointer; transition: all 0.15s ease; }',
  '.tab-btn:hover { border-color: var(--primary); color: var(--primary); }',
  '.tab-btn.active { background: var(--primary); color: #ffffff; border-color: var(--primary); }',
  '.nav-wrap { position: relative; }',
  '.nav-wrap .nav-tabs { padding-right: 56px; }',
  '.lang-toggle { position: absolute; top: 0; right: 0; min-width: 40px; padding: 7px 10px; font: inherit; font-size: 13px; font-weight: 700; line-height: 1.2; letter-spacing: .02em; text-align: center; background: var(--card-bg); border: 1px solid var(--border); color: var(--primary); border-radius: 6px; cursor: pointer; }',
  '.lang-toggle:hover { border-color: var(--primary); background: var(--primary); color: #ffffff; }',
  '.lang-toggle:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }',
  '[hidden] { display: none !important; }',
  '.section-title { font-size: 15px; font-weight: 600; margin: 16px 0 8px 0; color: var(--text); }',
  '.card { background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; margin-bottom: 10px; }',
  '.usage-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; margin-bottom: 16px; }',
  '.usage-card { background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; }',
  '.usage-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-weight: 600; }',
  '.usage-pct { font-size: 18px; font-weight: 700; }',
  '.bar-container { background: var(--bar-bg); border-radius: 4px; height: 10px; overflow: hidden; margin: 6px 0; width: 100%; display: flex; }',
  '.bar-fill { height: 100%; border-radius: 4px; transition: width 0.3s; }',
  '.bar-fill.safe { background: var(--success); }',
  '.bar-fill.warn { background: var(--warning); }',
  '.bar-fill.danger { background: var(--danger); }',
  '.bar-fill.alloc { background: var(--primary); }',
  '.bar-fill.idle { background: var(--success); }',
  '.bar-fill.other { background: var(--text-muted); }',
  '.usage-meta { font-size: 12px; color: var(--text-muted); display: flex; flex-wrap: wrap; gap: 8px; justify-content: space-between; margin-top: 4px; }',
  '.tiles-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; }',
  '.tile { background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }',
  '.tile-title { font-size: 12px; color: var(--text-muted); margin-bottom: 4px; }',
  '.tile-value { font-size: 16px; font-weight: 700; color: var(--text); }',
  '.tile-sub { font-size: 11px; color: var(--text-muted); margin-top: 2px; }',
  '.warnings-box { background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; padding: 8px 12px; border-radius: 6px; margin-bottom: 12px; font-size: 13px; font-weight: 500; }',
  '.toolbar { display: flex; flex-wrap: wrap; gap: 10px; background: var(--card-bg); border: 1px solid var(--border); padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; }',
  '.filter-group { display: flex; flex-wrap: wrap; gap: 12px; font-size: 12px; color: var(--text-muted); }',
  '.filter-group label { display: flex; align-items: center; gap: 6px; }',
  '.filter-group select { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 4px; padding: 3px 6px; font-size: 12px; }',
  '.table-responsive { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid var(--border); border-radius: 8px; background: var(--card-bg); }',
  '.data-table { width: 100%; border-collapse: collapse; font-size: 13px; text-align: left; }',
  '.data-table th, .data-table td { padding: 8px 10px; border-bottom: 1px solid var(--border); white-space: nowrap; }',
  '.data-table th { background: var(--bg); font-weight: 600; color: var(--text-muted); font-size: 12px; }',
  '.data-table tr:last-child td { border-bottom: none; }',
  '.badge { display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; text-transform: uppercase; }',
  '.badge.working { background: #dcfce7; color: #15803d; }',
  '.badge.idle { background: #f1f5f9; color: #475569; }',
  '.badge.stale { background: #fee2e2; color: #b91c1c; }',
  '.badge.old-task { background: #fef3c7; color: #b45309; margin-left: 4px; }',
  '.badge.danger { background: #fee2e2; color: #b91c1c; }',
  '.machines-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; }',
  '.machine-card { background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px; }',
  '.machine-head { font-size: 15px; font-weight: 700; border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-bottom: 10px; display: flex; justify-content: space-between; }',
  '.metric-row { margin-bottom: 8px; font-size: 12px; }',
  '.metric-label { display: flex; justify-content: space-between; color: var(--text-muted); margin-bottom: 2px; }',
  '.section-footer { font-size: 12px; color: var(--text-muted); margin-top: 6px; font-style: italic; }',
  '.container:has(#tab-raw:not([hidden])), .container:has(#tab-windows:not([hidden])) { max-width: none; }',
  '.raw-links { display:flex; flex-wrap:wrap; gap:8px 16px; margin:4px 0 12px; }',
  '.raw-links a { color:var(--primary); }',
  '.board { white-space:pre; overflow-x:auto; padding:16px; min-height:120px; background:#101925; color:#d6e3ef; border:1px solid #304254; border-radius:6px; max-width:100%; font:13px/1.65 ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }',
  '.raw-heading { color:#84dce8; font-weight:600; scroll-margin-top:12px; }',
  '#windows-table td.task-value { white-space:normal; overflow-wrap:anywhere; min-width:10rem; max-width:37rem; }',
  `
  #tab-overview, #tab-cluster {--chart-blue:#2675a4;--chart-green:#07826b;--chart-amber:#aa6212;--chart-violet:#7a68ba;--chart-gray:#748394}
  @media (prefers-color-scheme:dark){#tab-overview,#tab-cluster{--chart-blue:#61b6e6;--chart-green:#50c6a3;--chart-amber:#e8b46c;--chart-violet:#ae99dd;--chart-gray:#9aaabb}}
  #tab-overview .section-title,.ov-title{font-size:18px;letter-spacing:.02em;margin:18px 0 8px}
  #usage-cards{grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px}
  .quota-card,.ov-card{background:var(--card-bg);border:1px solid var(--border);border-radius:13px;padding:16px 18px;min-width:0}
  .quota-card{display:flex;gap:18px;align-items:center}.quota-info{min-width:0;flex:1}
  .quota-card h3,.ov-card h3{font-size:15px;font-weight:650;margin:0 0 8px}.ov-muted,.quota-info p{color:var(--text-muted);font-size:12px;line-height:1.6;overflow-wrap:anywhere}
  .ov-dial{width:64px;height:64px;box-sizing:border-box;padding:5px;flex:0 0 auto;border-radius:50%;background:var(--bar-bg);font-variant-numeric:tabular-nums}
  .ov-dial-center{width:100%;height:100%;border-radius:50%;background:var(--card-bg);display:grid;place-items:center;color:var(--text);font-size:14px;font-weight:650;letter-spacing:-.05em;white-space:nowrap}
  .quota-ring{width:88px;height:88px;padding:6px}.quota-ring .ov-dial-center{font-size:20px}
  .ov-dial-center.long{font-size:11px}.quota-ring .ov-dial-center.long{font-size:15px}
  .quota-info .quota-times{color:var(--text);font-weight:550;font-size:13px;line-height:1.55;margin:2px 0}
  .ov-highlights{background:var(--card-bg);border:1px solid var(--border);border-radius:10px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px 12px;padding:10px 14px}.ov-highlights>div+div{border-left:1px solid var(--border);padding-left:12px}.ov-highlights strong{display:block;font-size:clamp(15px,1.7vw,22px);font-variant-numeric:tabular-nums}.ov-highlights .ov-muted{font-size:12px}
  @media(max-width:460px){.ov-highlights{padding:8px;gap:4px}.ov-highlights>div+div{padding-left:6px}.ov-highlights .ov-muted{font-size:11px}}
  .ov-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,325px),1fr));gap:12px}
  .ov-figure{display:flex;align-items:center;gap:11px;margin:8px 0;min-width:0}
  .ov-figure figcaption{display:grid;gap:2px;min-width:0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
  .ov-meter-pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr));gap:4px 8px}
  .ov-legend-unit{display:inline-flex;align-items:baseline;gap:6px;color:var(--text-muted)}.ov-legend-unit strong{font-size:16px;color:var(--text)}
  .ov-item{border-top:1px solid var(--border);padding:8px 0;overflow-wrap:anywhere}.ov-card details{margin-top:8px}.ov-card summary{cursor:pointer;color:var(--primary);font-size:13px}
  .ov-list{display:grid;gap:0}.ov-count{color:var(--text-muted);font-size:12px}.ov-legend{display:flex;flex-wrap:wrap;gap:4px 15px;margin:6px 0 10px;font-size:12px}
  @media(max-width:460px){.quota-card,.ov-card{padding:12px}.quota-card{gap:11px}.quota-ring{width:78px;height:78px}.quota-info p{font-size:12px}.ov-dial:not(.quota-ring){width:55px;height:55px}.ov-figure{gap:7px}.ov-dial-center{font-size:13px}}
  .container:has(#tab-overview:not([hidden])){max-width:1560px}
  .ov-topline{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(280px,.75fr);align-items:start;gap:14px}
  #usage-cards{grid-template-columns:repeat(auto-fit,minmax(min(100%,225px),1fr));gap:8px;margin:0}
  .quota-card{padding:10px;gap:10px}.quota-ring{width:66px;height:66px;padding:4px}.quota-ring .ov-dial-center{font-size:16px}.quota-card h3{margin-bottom:2px}.quota-info p,.quota-info .quota-times{line-height:1.4}
  .ov-resource-set{display:grid;gap:10px;min-width:0}.ov-resource-set>.ov-card{padding:12px 14px;border-radius:10px}
  .ov-scroll{overflow-x:auto;max-width:100%;scrollbar-width:thin}.ov-scroll:focus-visible{outline:2px solid var(--primary);outline-offset:-2px}
  .ov-matrix{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;text-align:center;table-layout:fixed}
  .ov-matrix th,.ov-matrix td{border-bottom:1px solid var(--border);padding:3px 2px;vertical-align:middle}
  .ov-matrix th{font-weight:550;font-size:11px;overflow-wrap:anywhere;line-height:1.2;background:var(--card-bg)}.ov-matrix th:first-child{width:77px;text-align:left;position:sticky;left:0;z-index:1}
  .ov-matrix tr:last-child td,.ov-matrix tbody tr:last-child th{border-bottom:0}
  .ov-cell{display:flex;align-items:center;justify-content:center;gap:5px;min-width:0}
  .ov-cell-amount{font-size:11px;line-height:1.15;overflow-wrap:anywhere}
  .ov-matrix .ov-dial{width:36px;height:36px;padding:3px}.ov-matrix .ov-dial-center{font-size:9px;letter-spacing:-.065em}.ov-matrix .ov-dial-center.long{font-size:8px}
  .ov-resource-set>.ov-card:first-child .ov-cell{flex-direction:column;gap:2px}.ov-resource-set>.ov-card:first-child .ov-scroll table{min-width:760px}
  #cluster-detail .ov-scroll table{min-width:830px}
  .ov-hosts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,270px),1fr));gap:15px}.ov-host{min-width:0}.ov-host h4{padding:3px 0;border-bottom:1px solid var(--border)}
  .ov-local-grid,.ov-storage{display:flex;flex-wrap:nowrap;gap:3px 6px}.ov-storage .ov-figure{flex:1 1 0;min-width:0;gap:4px}.ov-resource-set .ov-storage .ov-figure .ov-dial{width:36px;height:36px;padding:4px}.ov-resource-set .ov-storage .ov-figure .ov-dial-center{font-size:9px;letter-spacing:-.03em}.ov-resource-set .ov-storage .ov-figure figcaption{font-size:10px;min-width:0}.ov-storage figcaption>*{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ov-resource-set .ov-storage .ov-figure .ov-count{font-size:10px}.ov-mdsync{font-size:9.5px;color:var(--warning)}.ov-jtrackd>div{overflow-wrap:anywhere}.ov-jtrackd>.ov-jtgap{height:6px}.ov-jdbtn.ov-jdbad{color:var(--danger,#c0392b);border-color:currentColor}.ov-cpusub{display:block;font-size:11px;color:var(--text-muted);white-space:nowrap}.ov-folded .ov-cpusub{display:inline;margin-left:4px}.ov-resource-set .ov-folded .ov-storage .ov-figure .ov-dial-center,.ov-resource-set .ov-folded .ov-storage .ov-figure figcaption,.ov-resource-set .ov-folded .ov-storage .ov-figure .ov-count{font-size:11px;letter-spacing:normal}@media(max-width:760px){.ov-storage{flex-wrap:wrap}.ov-storage .ov-figure{flex:1 1 130px}}
  .ov-resource-set .ov-figure{margin:3px 0;gap:6px}.ov-resource-set .ov-figure .ov-dial{width:45px;height:45px;padding:3px}.ov-resource-set .ov-figure .ov-dial-center{font-size:11px}
  .ov-resource-set .ov-figure figcaption{font-size:11px;line-height:1.25}.ov-resource-set .ov-figure .ov-count{font-size:11px}.ov-resource-set .ov-hosts{display:flex;flex-wrap:wrap;gap:10px 26px}.ov-resource-set .ov-host{flex:1 1 460px;min-width:0}.ov-resource-set .ov-host-wide{flex-basis:100%}.ov-host-body{display:flex;flex-wrap:nowrap;gap:6px 18px;align-items:center}.ov-host-dials{display:flex;gap:4px 14px;flex:0 0 auto}.ov-host-dials .ov-figure{margin:0}.ov-gpu-bars{flex:1 1 auto;min-width:0;display:grid;gap:2px}.ov-gpu-head{font-size:11px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ov-gpu-cols{display:flex;flex-wrap:nowrap;gap:6px 8px;align-items:flex-end}.ov-gpu-col{display:flex;flex-direction:column;align-items:center;gap:2px;line-height:1.1;flex:1 1 0;min-width:58px;font-size:10.5px;font-variant-numeric:tabular-nums}.ov-gpu-pct{font-weight:600;font-size:11px}.ov-gpu-id{color:var(--text-muted)}.ov-gpu-amt{white-space:nowrap}.ov-gpu-track{width:30px;height:24px;border-radius:5px;background:var(--bar-bg);overflow:hidden;display:flex;align-items:flex-end}.ov-gpu-fill{width:100%;background:var(--success)}.ov-fold-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}.ov-sched{display:flex;flex-wrap:wrap;align-items:center;gap:4px 14px;margin-left:auto;font-size:12px;font-weight:500}.ov-sched-item{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}.ov-sched-item.ov-ok{color:var(--success)}.ov-sched-item.ov-bad{color:var(--danger,#c0392b)}.ov-sched .ov-dial{width:30px!important;height:30px!important;padding:3px}.ov-sched .ov-dial-center{font-size:8px;letter-spacing:-.06em}.ov-sched .ov-dial-center{font-size:10px}.ov-qrow .ov-dial-center{color:var(--ov-c,var(--text))}.ov-folded .ov-dial-center.long{font-size:inherit}.ov-jw{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:start}@media(min-width:901px){.ov-jw:has(> .ov-card:last-child.ov-folded),.ov-jw:has(> .ov-card:last-child.ov-closed){grid-template-columns:minmax(0,1fr) 230px}.ov-jw:has(> .ov-card:last-child.ov-folded) .ov-jrow,.ov-jw:has(> .ov-card:last-child.ov-closed) .ov-jrow{grid-template-columns:minmax(0,190px) minmax(0,1fr) 70px auto}.ov-jw:has(> .ov-card:last-child.ov-folded) .ov-folded .ov-jrow,.ov-jw:has(> .ov-card:last-child.ov-closed) .ov-folded .ov-jrow{grid-template-columns:minmax(0,190px) minmax(0,1fr) auto}}@media(max-width:900px){.ov-jw{grid-template-columns:1fr}}.ov-chips{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;margin:0 0 4px}.ov-chip.ov-ok,.ov-ok{color:var(--success)}.ov-chip.ov-bad,.ov-bad{color:var(--danger)}.ov-sub{font-size:11.5px;font-weight:650;color:var(--text-muted);margin:7px 0 2px;padding-bottom:1px;border-bottom:1px solid var(--border)}.ov-jbody,.ov-wbody{overflow-x:auto;overflow-y:hidden}.ov-jhead>:last-child>.ov-wgrip,.ov-whead>:last-child>.ov-wgrip{right:0}.ov-wkind{display:block;cursor:pointer;user-select:none;line-height:1.45}.ov-wkind:hover .ov-wkind-name{color:var(--primary)}.ov-wkind-name{color:var(--text);white-space:nowrap}.ov-wkind-counts{font-weight:400}.ov-wkind-shut{margin-bottom:3px}.ov-wkind-bad .ov-wkind-counts{color:var(--bad,#c0392b)}.ov-empty{margin:2px 0}.ov-jrow{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) 70px auto;gap:8px;align-items:center;font-size:12px;line-height:1.5}.ov-jname,.ov-jmeta,.ov-wname,.ov-wmodel,.ov-wtask{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ov-jname{font-weight:600}.ov-jtrack{height:7px;border-radius:4px;background:var(--bar-bg);overflow:hidden;display:block}.ov-jtrack.ov-jnone{background:none}.ov-jfill{display:block;height:100%}.ov-jleft{font-size:11.5px;white-space:nowrap;text-align:right}.ov-wrow{display:grid;grid-template-columns:var(--wcols,9px 64px 44px minmax(0,1fr) 46px 62px 76px 40px);justify-content:space-between;gap:6px;align-items:center;font-size:12px;line-height:1.55}.ov-wname{font-weight:600}.ov-wmodel{font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ov-weff{font-size:11px}.ov-folded .ov-wpct{color:var(--pctc,inherit);font-weight:600}.ov-jr{display:grid;grid-template-columns:var(--jcols,8px minmax(0,1fr) 28px 44px 44px 50px 50px 36px 48px 40px 40px);justify-content:space-between;gap:6px;align-items:center;font-size:12px;line-height:1.55}.ov-jhead{font-size:10.5px;color:var(--text-muted);border-bottom:1px solid var(--border,#e5e7eb);margin-bottom:2px}.ov-jhead .ov-jdot{background:none}.ov-jr .ov-jres,.ov-jr .ov-jmem,.ov-jr .ov-jrun,.ov-jr .ov-jlim,.ov-jr .ov-jprog,.ov-jr .ov-jeta{text-align:right;white-space:nowrap}.ov-pbar{position:relative;display:block;height:16px;border-radius:4px;background:var(--bar-bg);overflow:hidden}.ov-pfill{position:absolute;left:0;top:0;bottom:0;width:var(--pp,0%);background:var(--success);opacity:.45}.ov-plabel{position:relative;display:block;text-align:center;font-size:11px;line-height:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:0 3px}.ov-pb-wait{background:repeating-linear-gradient(135deg,var(--bar-bg) 0 5px,var(--border) 5px 10px)}.ov-pb-wait .ov-plabel{font-weight:600}.ov-pb-queue .ov-plabel,.ov-pb-unknown .ov-plabel{color:var(--text-muted)}.ov-pb-bad .ov-plabel{color:var(--danger)}.ov-pnone{color:var(--text-muted)}.ov-jr .ov-jprog{text-align:center}.ov-jhead .ov-jprog{background:none}.ov-card[data-jg=kind]:not(.ov-folded) .ov-jr .ov-jtype,.ov-card[data-jg=plat]:not(.ov-folded) .ov-jr .ov-jplat{visibility:hidden;overflow:hidden}.ov-jnm{display:flex;align-items:center;gap:4px;min-width:0}.ov-jnm>span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.ov-jtag{flex:none;font-size:10px;line-height:1.3;padding:0 4px;border-radius:4px;border:1px solid currentColor}.ov-jwarn{color:var(--warning)}.ov-jtype,.ov-jplat,.ov-jres{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ov-jdesc{display:flex;align-items:center;justify-content:flex-end;gap:6px;min-width:0;cursor:pointer}.ov-jhead .ov-jdesc{cursor:default}.ov-jdtext{display:none;flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}@media(min-width:901px){.ov-jw:has(> .ov-card:last-child.ov-folded) .ov-jdtext,.ov-jw:has(> .ov-card:last-child.ov-closed) .ov-jdtext{display:block}.ov-jw:has(> .ov-card:last-child.ov-folded) .ov-jhead .ov-jdesc,.ov-jw:has(> .ov-card:last-child.ov-closed) .ov-jhead .ov-jdesc{justify-content:flex-start}}.ov-jdbtn{flex:none;font:inherit;font-size:11px;line-height:1.4;padding:0 5px;border:1px solid var(--border);border-radius:5px;background:transparent;color:var(--primary);cursor:pointer}.ov-jpanel{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:3px 12px;margin:2px 0 8px 14px;padding:7px 10px;border-left:3px solid var(--primary);border-radius:4px;background:var(--bar-bg);font-size:12px;line-height:1.5}.ov-jpanel dt{color:var(--text-muted);white-space:nowrap}.ov-jpanel dd{margin:0;overflow-wrap:anywhere}.ov-jctl{display:flex;justify-content:flex-end;gap:6px;margin:0 0 4px}.ov-jctl .ov-wsort{margin-left:0}.ov-jfails>summary{cursor:pointer;font-size:11.5px;font-weight:650;margin:8px 0 2px}.ov-folded .ov-jr{grid-template-columns:8px minmax(0,1fr) 50px 50px 56px 40px}.ov-folded .ov-jdtext{display:none!important}.ov-folded .ov-jr .ov-jtype,.ov-folded .ov-jr .ov-jres,.ov-folded .ov-jr .ov-jmem,.ov-folded .ov-jr .ov-jprog,.ov-folded .ov-jr .ov-jeta{display:none}@media(max-width:460px){.ov-jr{grid-template-columns:8px minmax(0,1fr) 40px 46px 46px 50px 38px}.ov-jr .ov-jtype,.ov-jr .ov-jplat,.ov-jr .ov-jprog,.ov-jr .ov-jeta{display:none}}.ov-wsort{margin-left:auto;font:inherit;font-size:12px;padding:1px 4px;border:1px solid var(--border,#cbd5e1);border-radius:6px;background:transparent;color:inherit;cursor:pointer}.ov-wwork{color:var(--success);font-weight:600}.ov-wcmd{color:var(--ov-cmd);font-weight:600}.ov-wdot.ov-w-cmd{background:var(--ov-cmd);animation:none}.ov-chip.ov-cmdchip{color:var(--ov-cmd)}.ov-gpu-sleep .ov-gpu-pct{color:var(--ov-sleep)}.ov-gpu-who{font-size:10px;color:var(--text-muted);white-space:nowrap}.ov-gpu-other{font-size:10px;font-weight:600;color:var(--warning);white-space:nowrap}.ov-gpu-taken .ov-gpu-track{outline:2px dashed var(--warning);outline-offset:1px}.ov-wtaken{color:var(--warning);text-decoration:underline dotted}.ov-takenchip{color:var(--warning);font-weight:600}.ov-gpu-sleep .ov-gpu-fill{background:var(--ov-sleep)!important;opacity:.35}.ov-wresizable{position:relative}.ov-wgrip{position:absolute;top:-2px;bottom:-2px;right:-4px;width:7px;cursor:col-resize;touch-action:none;z-index:2}.ov-wgrip:hover,.ov-wgrip:active{background:var(--border,#cbd5e1);border-radius:2px}.ov-wplat{font-size:11px;cursor:help;text-decoration:underline dotted;text-underline-offset:2px}.ov-wnum{font-size:11px;white-space:nowrap;text-align:right;font-variant-numeric:tabular-nums}.ov-wlim{font-style:italic;color:var(--text-muted)}.ov-whead{font-size:10.5px;color:var(--text-muted);border-bottom:1px solid var(--border,#e5e7eb);margin-bottom:2px}.ov-whead .ov-wnum,.ov-whead .ov-widle{text-align:right}.ov-whead .ov-wctx{display:block}.ov-wdot{width:8px;height:8px;border-radius:50%;background:var(--chart-gray)}.ov-w-working{background:var(--success);animation:ovPulse 1.8s ease-in-out infinite}@keyframes ovPulse{0%,100%{opacity:1;box-shadow:0 0 0 0 color-mix(in srgb,var(--success) 55%,transparent)}50%{opacity:.45;box-shadow:0 0 0 4px color-mix(in srgb,var(--success) 0%,transparent)}}@media (prefers-reduced-motion:reduce){.ov-w-working{animation:none}}.ov-w-exited{background:var(--danger)}.ov-w-attn{background:var(--warning)}.ov-wreason{font-size:11px;color:var(--text-muted);margin:-1px 0 2px 15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ov-folded .ov-wreason{display:none}.ov-wattn{color:var(--warning);font-weight:600}.ov-w-service{background:var(--primary)}.ov-wctx{display:flex;align-items:center;gap:4px}.ov-wtrack{flex:1 1 auto;height:6px;border-radius:3px;background:var(--bar-bg);overflow:hidden;display:block}.ov-wfill{display:block;height:100%}.ov-wpct{font-size:10.5px;color:var(--text-muted);width:26px;text-align:right}.ov-widle{font-size:11px;white-space:nowrap;text-align:right}.ov-folded .ov-jtrack,.ov-folded .ov-wmodel{display:none}.ov-folded .ov-wrow{grid-template-columns:9px minmax(0,1fr) 40px 50px}.ov-folded .ov-weff,.ov-folded .ov-wnum,.ov-folded .ov-wplat{display:none}.ov-folded .ov-wctx{display:flex}.ov-folded .ov-wtrack{display:none}.ov-folded .ov-jrow{grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) auto}@media(max-width:460px){.ov-wrow{grid-template-columns:9px 62px 44px minmax(0,1fr) 46px 30px 76px}.ov-wrow .ov-wtrack,.ov-wrow .ov-widle{display:none}}.ov-simple-amt{display:none}.ov-folded .ov-simple-amt{display:inline;font-size:11px;color:var(--text-muted);white-space:nowrap}.ov-resource-set>.ov-card.ov-folded:first-child .ov-cell{flex-direction:row;gap:4px}.ov-folded .ov-sched .ov-dial-center{font-size:12px}.ov-fold-group{display:inline-flex;border:1px solid var(--border);border-radius:7px;overflow:hidden;flex:0 0 auto}.ov-fold-btn{font:inherit;font-size:12px;font-weight:500;padding:2px 10px;border:0;border-left:1px solid var(--border);background:var(--card-bg);color:var(--text-muted);cursor:pointer}.ov-fold-btn:first-child{border-left:0}.ov-fold-btn:hover{color:var(--primary)}.ov-fold-btn.on{background:var(--primary);color:#fff}.ov-closed>:not(h3){display:none!important}.ov-closed>h3{margin-bottom:0}.ov-folded .ov-dial{width:auto!important;height:auto!important;padding:0!important;background:none!important;border-radius:0}.ov-folded .ov-dial-center{background:none;width:auto;height:auto;font-weight:700}.ov-folded .ov-gpu-track,.ov-folded .ov-scroll-hint,.ov-folded .ov-cell-amount,.ov-folded figcaption>strong,.ov-folded .ov-gpu-num,.ov-folded .ov-gpu-head,.ov-folded .ov-host>.ov-muted{display:none}.ov-folded .ov-dial-center,.ov-folded .ov-gpu-pct{color:var(--ov-c,var(--text-muted))}.ov-folded .ov-gpu-col{flex-direction:row-reverse;flex:0 0 auto;min-width:0;gap:5px;font-size:11px}.ov-folded .ov-gpu-cols{align-items:center;flex-wrap:wrap;gap:3px 14px}.ov-folded .ov-hosts{gap:6px 30px}.ov-folded .ov-host{display:flex;flex-wrap:wrap;align-items:center;gap:3px 14px;flex:0 1 auto}.ov-folded .ov-host h4{border:0;padding:0;margin:0;flex:0 0 auto}.ov-folded .ov-host-body{flex-wrap:wrap;gap:3px 14px}.ov-folded .ov-host-dials{gap:3px 14px}.ov-folded .ov-gpu-bars{padding:0;flex:0 1 auto}.ov-folded .ov-matrix td,.ov-folded .ov-matrix th{padding-top:2px;padding-bottom:2px}.ov-folded .ov-figure{margin:0;flex-direction:row-reverse;justify-content:flex-end;gap:5px}.ov-folded .ov-host-body{gap:4px 14px}@media(max-width:760px){.ov-host-body,.ov-gpu-cols{flex-wrap:wrap}.ov-gpu-col{flex:0 0 auto}}
  @media(max-width:860px){.ov-topline{grid-template-columns:minmax(0,1fr);gap:0}}
  @media(max-width:460px){.ov-resource-set>.ov-card{padding:10px}.ov-topline .quota-card{padding:9px}.ov-topline .quota-ring{width:62px;height:62px}.ov-matrix th:first-child{width:62px}}
  .nav-tabs:has([data-tab="tab-overview"].active){margin-bottom:2px}
  #tab-overview .ov-topline .section-title{margin:4px 0}.ov-topline #usage-cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}
  .ov-topline .quota-card{padding:8px 10px;gap:9px;align-items:flex-start}
  .ov-topline .quota-ring{width:48px;height:48px;padding:5px;margin-top:2px}.quota-ring .ov-dial-center{font-size:12px}.quota-ring .ov-dial-center.long{font-size:10px}
  .quota-chart{flex:1 1 0;min-width:0}.quota-svg{width:100%;height:auto;display:block;overflow:visible}
  .qc-grid{stroke:var(--border);stroke-width:1}.qc-ax{font-size:11.5px;fill:var(--text-muted)}.qc-full{stroke:var(--danger);stroke-width:1.2;stroke-dasharray:2 3;opacity:.55}.qc-fulltext{fill:var(--danger)}
  #usage-cards{--qc-claude:#d4701c;--qc-codex:#2f6bd8;--qc-gemini:#1e9a52}
  @media (prefers-color-scheme:dark){#usage-cards{--qc-claude:#f0a050;--qc-codex:#6ea6ff;--qc-gemini:#4fcb83}}
  .qc-act{fill:none;stroke:var(--qc,var(--primary));stroke-width:2;stroke-linejoin:round}.qc-fc{fill:none;stroke:var(--qc,var(--primary));stroke-width:1.6;stroke-dasharray:5 4}
  .qc-band{fill:var(--qc,var(--primary));opacity:.13;stroke:none}.qc-key{font-weight:650;fill:var(--qc,var(--primary));paint-order:stroke;stroke:var(--card-bg);stroke-width:2.5px}.qc-now{stroke:var(--text-muted);stroke-width:1;stroke-dasharray:2 3}
  .qc-dot{fill:var(--card-bg);stroke:var(--qc,var(--primary));stroke-width:1.5;cursor:help}.qc-rate{font-size:13px;font-weight:700;fill:var(--qc,var(--primary));paint-order:stroke;stroke:var(--card-bg);stroke-width:3px}
  .ov-topline:has(> #overview-keyblock[hidden]){grid-template-columns:minmax(0,1fr)}
  .quota-card.has-chart .quota-info{flex:0 1 190px}@media(min-width:461px){.quota-card.has-chart .quota-info h3{font-size:15px}.quota-card.has-chart .quota-info .quota-times{font-size:13.5px}}
  @media(max-width:620px){.quota-card.has-chart{flex-wrap:wrap}.quota-card.has-chart .quota-info{flex:1 1 0}.quota-card.has-chart .quota-chart{flex:1 1 100%}}
  .quota-extra{margin-top:3px}.quota-extra summary{font-size:11px;color:var(--primary);cursor:pointer}.quota-extra p{margin:2px 0}
  .ov-topline #usage-cards.has-google{grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,1.75fr);gap:7px}
  #usage-cards.has-google .quota-card{padding:7px 9px;gap:2px 8px}#usage-cards.has-google .quota-card.has-chart{flex-wrap:wrap;align-content:flex-start}
  #usage-cards.has-google .quota-card.has-chart .quota-info{flex:1 1 0}#usage-cards.has-google .quota-card.has-chart .quota-chart{flex:1 1 100%}
  #usage-cards.has-google .quota-card .quota-info h3{font-size:13px;margin:0 0 1px}#usage-cards.has-google .quota-card .quota-info .quota-times{font-size:11.5px;line-height:1.35;margin:0}
  #usage-cards.has-google .quota-extra{margin-top:1px}#usage-cards.has-google .quota-extra summary{font-size:10.5px}#usage-cards.has-google .quota-extra p{font-size:11px}
  .quota-google{display:block}.qg-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-bottom:1px}.qg-head h3{margin:0 auto 0 0}
  .qg-row{display:grid;grid-template-columns:auto 162px;gap:2px 7px;align-items:center;padding:2px 0}.qg-row+.qg-row{border-top:1px solid var(--border)}
  .qg-ring{width:56px;height:56px;box-sizing:border-box;padding:4px;border-radius:50%;background:var(--bar-bg);flex:0 0 auto}.qg-gap{width:100%;height:100%;box-sizing:border-box;padding:2px;border-radius:50%;background:var(--card-bg)}
  .qg-inner{width:100%;height:100%;box-sizing:border-box;padding:3px;border-radius:50%;background:var(--bar-bg)}.qg-center{width:100%;height:100%;border-radius:50%;background:var(--card-bg);display:flex;flex-direction:column;align-items:center;justify-content:center;line-height:1;font-variant-numeric:tabular-nums}
  .qg-num{display:flex;align-items:baseline;gap:1px;white-space:nowrap}.qg-num small{font-size:7px;color:var(--text-muted)}.qg-num b{font-size:10px;font-weight:700;letter-spacing:-.04em;color:var(--text)}
  .qg-info{min-width:0}.qg-info h4{font-size:12px;font-weight:650;margin:0}.qg-line{margin:0;font-size:10.5px;line-height:1.4;color:var(--text);display:flex;gap:3px;letter-spacing:-.01em;white-space:nowrap}.qg-line b{font-weight:600;color:var(--text-muted);min-width:21px}.qg-line span{overflow:hidden;text-overflow:ellipsis}
  #usage-cards.usage-simple .quota-card{align-items:center}#usage-cards.usage-simple .qg-body{grid-template-columns:minmax(0,1fr)}#usage-cards.usage-simple .qg-groups{display:flex;gap:4px 6px;flex-wrap:wrap}#usage-cards.usage-simple .qg-row{grid-template-columns:auto 158px;gap:2px 5px;flex:1 1 0}#usage-cards.usage-simple .qg-ring{width:50px;height:50px}#usage-cards.usage-simple .qg-row+.qg-row{border-top:0}
  #usage-title .ov-fold-group{margin-left:auto}
  .qg-body{display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 10px;align-items:center}.qg-groups{min-width:0}
  .qg-charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 6px;min-width:0;align-items:center}.qg-charts>div{min-width:0}.qg-charts.qg-wk{grid-template-columns:minmax(0,1fr)}
  .qg-toggle{font:inherit;font-size:10px;color:var(--primary);background:none;border:1px solid var(--border);border-radius:9px;padding:0 7px;cursor:pointer;white-space:nowrap}.qg-toggle:hover{background:var(--bar-bg)}
  .ov-topline #usage-cards.has-google.google-slim{grid-template-columns:repeat(3,minmax(0,1fr))}
  .quota-gslim .qg-head{flex-wrap:wrap}.quota-gslim .qg-body{grid-template-columns:minmax(0,1fr);gap:3px 0}
  .quota-gslim .qg-charts{gap:4px}
  .quota-card.quota-gone{display:flex}.quota-gone .qg-ring{width:48px;height:48px;padding:3px;margin-top:2px}.quota-gone .qg-gap{padding:1px}.quota-gone .qg-inner{padding:2px}.quota-gone .qg-num small{font-size:7px}.quota-gone .qg-num b{font-size:10px}
  .quota-gone .qg-charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 6px;align-items:center}
  #usage-title .qg-togs{margin-left:auto;display:inline-flex;gap:4px;align-items:center;font-weight:400;flex-wrap:wrap}#usage-title .qg-togs+.ov-fold-group{margin-left:8px}
  .quota-gslim .qg-row{grid-template-columns:auto minmax(0,1fr);border-top:0}.quota-gslim .qg-ring{width:64px;height:64px}
  .qg-swatch{display:inline-block;width:9px;height:3px;border-radius:2px;background:var(--qc);margin-right:5px;vertical-align:middle}.qg-nochart{font-size:10px;color:var(--text-muted);margin:0;text-align:center}
  .qc-small .qc-ax{font-size:8.5px}.qc-small .qc-rate{font-size:9.5px;stroke-width:2.5px}.qc-small .qc-act{stroke-width:1.6}.qc-small .qc-fc{stroke-width:1.3}.qc-panel{font-weight:600}
  @media(max-width:860px){.ov-topline #usage-cards.has-google,.ov-topline #usage-cards.has-google.google-slim{grid-template-columns:repeat(2,minmax(0,1fr))}#usage-cards.has-google .quota-google{grid-column:1/-1}}
  @media(max-width:560px){.qg-body{grid-template-columns:minmax(0,1fr)}.qg-row{grid-template-columns:auto minmax(0,1fr)}}
   #cluster-detail .ov-cell{flex-direction:column;gap:1px}
  #cluster-detail .ov-matrix th:first-child{width:105px}
  .ov-matrix .ov-dial{width:39px;height:39px}.ov-matrix .ov-dial-center{font-size:11px}.ov-matrix .ov-dial-center.long{font-size:9px}
  .ov-scroll-hint{display:none;font-size:11px;color:var(--text-muted);margin:0 0 4px}
  @media(max-width:880px){.ov-scroll-hint{display:block}}
  @media(max-width:460px){.ov-topline .quota-card{padding:7px 6px;gap:5px}.ov-topline .quota-ring{width:37px;height:37px}
    .ov-topline .quota-info h3{font-size:12px}.quota-info .quota-times{font-size:12px}.ov-topline .quota-ring .ov-dial-center{font-size:10px}}
  .cluster-summary{display:flex;gap:8px 28px;flex-wrap:wrap;align-items:center;border-top:1px solid var(--border);margin-top:7px;padding-top:4px}
  .cluster-summary h4{font-size:13px;line-height:1.4}.cluster-summary .ov-figure{margin:0;gap:7px}
  #cluster-detail{margin-top:12px}#cluster-detail .ov-card{margin-top:10px}#cluster-detail .coverage-note{color:var(--text-muted);font-size:13px;line-height:1.6;margin-bottom:6px}
  @media(max-width:530px){.cluster-summary{gap:3px 16px}.cluster-summary h4{flex-basis:100%}}
  `,
  '@media (max-width: 600px) {',
  '  .container { padding: 8px 10px; }',
  '  .table-responsive { border: none; background: transparent; overflow-x: hidden; width: 100%; max-width: 100%; box-sizing: border-box; }',
  '  .data-table { display: block; width: 100%; max-width: 100%; box-sizing: border-box; }',
  '  .data-table thead { display: none; }',
  '  .data-table tbody { display: block; width: 100%; max-width: 100%; box-sizing: border-box; }',
  '  .data-table tr { display: block; width: 100%; max-width: 100%; box-sizing: border-box; background: var(--card-bg); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; }',
  '  .data-table td { display: flex; flex-direction: column; padding: 5px 0; border-bottom: 1px dashed var(--border); white-space: normal !important; word-break: break-word; overflow-wrap: break-word; max-width: 100%; box-sizing: border-box; }',
  '  .data-table tr td:last-child { border-bottom: none; }',
  '  .data-table td::before { content: attr(data-label); font-weight: 600; color: var(--text-muted); font-size: 11px; margin-bottom: 2px; display: block; }',
  '  .tiles-grid { grid-template-columns: 1fr; }',
  '}',
  '/* Jobs card text size is adjustable; --jsc is set from the 字号 box, default 75%. */ .ov-card .ov-jr{font-size:calc(12px * var(--jsc,.75))}.ov-card .ov-jrow{font-size:calc(12px * var(--jsc,.75))}.ov-card .ov-jpanel{font-size:calc(12px * var(--jsc,.75))}.ov-card .ov-jhead{font-size:calc(10.5px * var(--jsc,.75))}.ov-card .ov-jleft{font-size:calc(11.5px * var(--jsc,.75))}.ov-card .ov-jfails>summary{font-size:calc(11.5px * var(--jsc,.75))}.ov-card .ov-jdbtn{font-size:calc(11px * var(--jsc,.75))}.ov-card .ov-jtag{font-size:calc(10px * var(--jsc,.75))}.ov-jfs{display:inline-flex;align-items:center;gap:2px;margin-right:4px;font-size:12px;color:var(--muted,#64748b)}.ov-jfs input{width:52px;font:inherit;font-size:12px;padding:1px 2px;border:1px solid var(--border,#cbd5e1);border-radius:6px;background:transparent;color:var(--text,inherit)}',
].join('\n');

// Client code kept as text so Worker bundling cannot rewrite its browser bindings.
const OVERVIEW_DIAL = String.raw`function availColor(percent){
  const p=Math.max(0,Math.min(100,percent));
  return "hsl("+(p*1.2).toFixed(1)+" 72% 42%)";
}
function overviewDial(percent,label,color,large) {
  const valid=Number.isFinite(percent)&&percent>=0&&percent<=100;
  let value="—";
  if(valid){
    const decimalPlaces=large?2:1;
    const rounded=percent>0&&percent<0.1?Number(percent.toPrecision(2)):Number(percent.toFixed(decimalPlaces));
    const digits=rounded===100&&percent<100?Number(percent.toFixed(2)):rounded;
    value=digits+"%";
  }
  const dial=el("div","ov-dial"+(large?" quota-ring":""));
  dial.setAttribute("role","img");
  dial.setAttribute("aria-label",label+" "+value);
  const tone=color==="gray"?"var(--chart-gray)":availColor(percent);
  if(valid){if(dial.style.setProperty)dial.style.setProperty("--ov-c",tone);dial.style.backgroundImage="conic-gradient("+tone+" "+percent+"%, var(--bar-bg) 0)";}
  dial.appendChild(el("span","ov-dial-center"+(value.length>6?" long":""),value));
  return dial;
}`;

const OVERVIEW_USAGE = String.raw`function renderUsage(usage) {
  const root=getEl("usage-cards");
  if (!root) return;
  const opened=new Set(Array.from(root.querySelectorAll?.("details[open]")||[],d=>d.getAttribute("data-account")));
  root.textContent="";
  globalThis.__qcUsage=usage;
  // Chart widths are measured while the row is built; if layout moves afterwards (scrollbar, slim grid) re-render once.
  clearTimeout(globalThis.__qcFix);
  if(globalThis.__qcRetry)globalThis.__qcRetry=0;else globalThis.__qcFix=setTimeout(()=>{const bad=Array.from(root.querySelectorAll(".quota-chart svg,.qg-charts svg")).some(v=>{const vb=v.viewBox&&v.viewBox.baseVal;const w=v.getBoundingClientRect().width;return vb&&vb.width>0&&w>0&&Math.abs(vb.width-w)>1.5;});if(bad){globalThis.__qcRetry=1;renderUsage(globalThis.__qcUsage);}},120);
  if(!globalThis.__qcResize&&typeof globalThis.addEventListener==="function"){globalThis.__qcResize=1;let timer;globalThis.addEventListener("resize",()=>{clearTimeout(timer);timer=setTimeout(()=>renderUsage(globalThis.__qcUsage),150);});}
  // Display modes, as in the cluster section: full, simple (numbers and times, no curves) and folded.
  const modes=[["full","展开"],["simple","简化"],["fold","折叠"]];
  let mode="full";try{const v=localStorage.getItem("ov-fold-usage");if(modes.some(m=>m[0]===v))mode=v;}catch(e){}
  const title=getEl("usage-title");
  if(title&&!title.querySelector(".ov-fold-group")){
    const group=el("span","ov-fold-group");group.setAttribute("role","group");group.setAttribute("aria-label","显示方式");title.appendChild(group);
    for(const [m,label] of modes){const b=el("button","ov-fold-btn",label);b.type="button";b.setAttribute("data-mode",m);group.appendChild(b);
      b.addEventListener("click",()=>{try{localStorage.setItem("ov-fold-usage",m);}catch(e){}renderUsage(globalThis.__qcUsage);});}
  }
  for(const x of Array.from(title?.querySelectorAll?.(".qg-togs")||[]))x.remove();
  for(const b of Array.from(title?.querySelectorAll?.(".ov-fold-btn")||[])){const on=b.getAttribute("data-mode")===mode;b.classList.toggle("on",on);b.setAttribute("aria-pressed",String(on));}
  root.hidden=mode==="fold";
  root.classList?.toggle?.("usage-simple",mode==="simple");
  const simple=mode==="simple";
  if(mode==="fold") return;
  if (!usage?.length) { root.appendChild(el("p","ov-muted","暂无订阅用量数据")); return; }
  const countdown=s=>{
    if(s<60) return "不到1分";
    if(s>=365*86400)return "至少1年";
    const m=Math.ceil(s/60),d=Math.floor(m/1440),h=Math.floor(m%1440/60);
    return [d&&d+"天",h&&h+"时",m%60&&m%60+"分"].filter(Boolean).join("");
  };
  // Line colour of an account: Claude orange, Codex blue, Gemini green.
  const lineColor=name=>/gemini/i.test(name)?"var(--qc-gemini)":/codex/i.test(name)?"var(--qc-codex)":/claude/i.test(name)?"var(--qc-claude)":"var(--primary)";
  // One chart of used % over time for one or more accounts: list = [{c, pct, name, color}].
  // A week has hourly points, a 5-hour window 10-minute points; the x range covers every window shown.
  const usageChart=(list,width,opt)=>{
    opt=opt||{};
    const NS="http://www.w3.org/2000/svg",W=Math.max(opt.minW||150,Math.round(width||300));
    const H=opt.h||Math.round(Math.min(150,Math.max(104,W*.24))),L=opt.yAxis===false?4:(opt.small?27:36),R=opt.small?4:6,T=opt.small?13:17,B=opt.small?13:17;
    // The page policy blocks style attributes; the line colour goes in through the style object.
    const mk=(tag,attrs,text)=>{const n=document.createElementNS(NS,tag);for(const k in attrs){if(k==="style"){const i=attrs[k].indexOf(":");n.style?.setProperty?.(attrs[k].slice(0,i),attrs[k].slice(i+1));}else n.setAttribute(k,attrs[k]);}if(text!=null)n.textContent=text;return n;};
    const start=Math.min(...list.map(s=>s.c.start)),end=Math.max(...list.map(s=>s.c.reset)),now=list[0].c.now,span=end-start,short=span<=12*3600;
    const x=t=>L+(W-L-R)*Math.min(1,Math.max(0,(t-start)/span)),y=v=>T+(H-T-B)*(1-Math.min(105,Math.max(0,opt.cap?Math.min(v,opt.cap):v))/105);
    const svg=mk("svg",{viewBox:"0 0 "+W+" "+H,class:"quota-svg"+(opt.small?" qc-small":""),role:"img","aria-label":(opt.label||"本周")+"用量曲线"});
    const day={format:ms=>new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",day:"numeric"}).format(ms)};
    const hourET=t=>+new Intl.DateTimeFormat("en-GB",{timeZone:"America/New_York",hour:"2-digit",hourCycle:"h23"}).format(t*1000);
    for(const v of [0,50]){svg.appendChild(mk("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),class:"qc-grid"}));if(opt.yAxis!==false)svg.appendChild(mk("text",{x:L-4,y:y(v)+3,class:"qc-ax","text-anchor":"end"},v+"%"));}
    for(let t=start-start%3600;t<=end;t+=3600){
      if(t<=start||(!short&&hourET(t)!==0))continue;
      svg.appendChild(mk("line",{x1:x(t),x2:x(t),y1:T,y2:H-B,class:"qc-grid"}));
      if(x(t)<W-R-6&&(W-L-R)/(span/(short?3600:86400))>=15)svg.appendChild(mk("text",{x:x(t),y:H-3,class:"qc-ax","text-anchor":"middle"},short?hourET(t)+"时":day.format(t*1000)));
    }
    svg.appendChild(mk("line",{x1:L,x2:W-R,y1:y(100),y2:y(100),class:"qc-full"}));
    if(opt.yAxis!==false)svg.appendChild(mk("text",{x:L-4,y:y(100)+3,class:"qc-ax qc-fulltext","text-anchor":"end"},"100%"));
    if(opt.label)svg.appendChild(mk("text",{x:L+3,y:T-3,class:"qc-ax qc-panel"},opt.label));
    svg.appendChild(mk("line",{x1:x(now),x2:x(now),y1:T,y2:H-B,class:"qc-now"}));
    const pts=a=>a.map(([t,v])=>x(t).toFixed(1)+","+y(v).toFixed(1)).join(" ");
    const rateText=r=>(r===0?"0":r<0.01?"<0.01":r.toFixed(r>=10?0:r>=1?1:2))+"%/时";
    const bands=[];
    const layers=list.map(({c,pct,name,color})=>{
      const style="--qc:"+(color||lineColor(name||"")),g=mk("g",{style});
      const step=c.reset-c.start<=6*3600?600:3600,g0=c.start-c.start%step+step,f0=c.now-c.now%step+step,ft=i=>Math.min(c.reset,f0+i*step);
      const act=[[c.start,0]];c.actual.forEach((v,i)=>{if(v!=null)act.push([g0+i*step,v]);});act.push([c.now,pct]);
      const fc=[[c.now,pct],...c.fc.map((v,i)=>[ft(i),v])].filter(p=>p[1]!=null);
      if(c.lo.length===c.fc.length&&c.hi.length===c.fc.length&&c.fc.length){
        const up=[[c.now,pct],...c.hi.map((v,i)=>[ft(i),v])],dn=[[c.now,pct],...c.lo.map((v,i)=>[ft(i),v])].reverse();
        bands.push(mk("polygon",{points:pts([...up,...dn]),class:"qc-band",style}));
      }
      if(fc.length>1)g.appendChild(mk("polyline",{points:pts(fc),class:"qc-fc"}));
      g.appendChild(mk("polyline",{points:pts(act),class:"qc-act"}));
      if(step===3600)for(const h of [1,6,12,24]){
        const p=c.fc[h-1],t=c.now+h*3600;if(p==null||t>c.reset)continue;
        const cap=v=>Math.round(Math.min(v,opt.cap||1e9));
        const dot=mk("circle",{cx:x(t),cy:y(p),r:opt.small?2:2.6,class:"qc-dot"});
        dot.appendChild(mk("title",{},(name?name+"：":"")+h+" 小时后 → 约 "+cap(p)+"%"+(c.lo[h-1]!=null?"（"+cap(c.lo[h-1])+"–"+cap(c.hi[h-1])+"%）":"")));
        g.appendChild(dot);
      }
      return {g,c,pct,name};
    });
    // Bands first, so no band hides another account's lines.
    for(const band of bands)svg.appendChild(band);
    for(const {g} of layers)svg.appendChild(g);
    if(list.length===1){
      const {c,pct}=list[0];
      if(Number.isFinite(c.rate)){
        const tx=Math.min(W-R-2,Math.max(L+2,x(c.now))),anchor=x(c.now)>W-(opt.small?60:90)?"end":x(c.now)<L+40?"start":"middle";
        const t=mk("text",{x:tx,y:Math.max(T-(opt.small?3:5),y(Math.min(pct,100))-(opt.small?6:13)),class:"qc-rate","text-anchor":anchor,style:"--qc:"+(list[0].color||lineColor(list[0].name||""))},rateText(c.rate));
        svg.appendChild(t);
      }
    } else {
      // Several accounts: their speeds stand as a colour key in the top right corner.
      let tx=W-R;
      for(const {c,name,color} of [...list].reverse()){
        if(!Number.isFinite(c.rate))continue;
        const t=mk("text",{x:tx,y:T-3,class:"qc-ax qc-key","text-anchor":"end",style:"--qc:"+(color||lineColor(name||""))},(opt.keyName?opt.keyName(name):name)+" "+rateText(c.rate));
        svg.appendChild(t);tx-=(t.getComputedTextLength?.()||((t.textContent.length)*5.2))+8;
      }
    }
    return svg;
  };
  // Shared reading of one usage row: freshness, remaining share, exhaustion estimate and its reason.
  const assess=u=>{
    const now=Date.now(), age=(now-Date.parse(u.sampled_at))/1000, left=(Date.parse(u.resets_at)-now)/1000;
    const remaining=Number.isFinite(u.pct)&&u.pct>=0&&u.pct<=100?100-u.pct:null;
    const expired=Number.isFinite(left)&&left<=0;
    const fresh=Number.isFinite(age)&&age>=0&&age<=600&&!expired;
    const chart=u.chart&&Array.isArray(u.chart.fc)?u.chart:null;
    const rate=chart&&Number.isFinite(chart.rate)?chart.rate:u.rate_per_hour;
    const reliable=fresh&&remaining!=null&&Number.isFinite(left)&&Number.isFinite(rate)&&rate>=0;
    let eta="样本不足", reason="", seconds=null;
    if(expired){eta="本期已结束";reason="等待新周期读数";}
    else if(!fresh){reason=Number.isFinite(age)&&age>600?"读数过期":"无可核实的采样时间";eta=reason==="读数过期"?"读数过期":"样本不足";}
    else if(remaining===0){eta="额度已尽";}
    else if(!reliable){reason="有效样本或重置信息不足";}
    else if(rate===0){eta="尚无法估计";reason="采样区间未测得用量增长";}
    else if(chart&&chart.fc.length){
      seconds=Number.isFinite(chart.eta)?chart.eta-now/1000:remaining/rate*3600-age;
      eta=seconds<=0?"预计已达限":countdown(seconds);
      reason="当前速度 "+(rate<0.01?"小于 0.01":Number(rate.toFixed(2)))+" 个百分点/小时；预测："+chart.method+"。";
    }
    else {
      seconds=remaining/rate*3600-age;
      eta=seconds<=0?"预计已达限":countdown(seconds);
      reason="消耗速度 "+(rate<0.01?"小于 0.01":Number(rate.toFixed(2)))+" 个百分点/小时（最近 24 小时的平均；本周不满 24 小时则从重置算起）";
      if(seconds>=left){eta+="（先重置）";reason+="；按此速度，重置会先发生。";}
    }
    return {now,age,left,remaining,expired,fresh,chart,rate,eta,reason,seconds};
  };
  const detailsBox=(key,lines)=>{
    const extra=el("details","quota-extra"),summary=el("summary",null,"采样详情");
    extra.setAttribute("data-account",key);
    extra.open=opened.has(key);
    extra.appendChild(summary);
    for(const line of lines) if(line) extra.appendChild(el("p",null,line));
    return extra;
  };
  const google=usage.filter(u=>/^Google \S+ (5小时|本周)$/.test(u.name||""));
  root.classList?.toggle?.("has-google",google.length>0);
  {let hc=false;try{hc=localStorage.getItem("ovGoogleHideClaude")==="1";}catch(e){}const ag=google.map(u=>u.name.split(" ")[1]);root.classList?.toggle?.("google-slim",hc&&ag.includes("Claude")&&ag.some(g=>g!=="Claude"));}
  for (const u of usage) {
    if(google.includes(u)) continue;
    const a=assess(u),{remaining,fresh,expired,left,chart}=a;
    const card=el("article","quota-card");
    const label=fresh?"剩余额度":"样本时剩余额度";
    card.appendChild(overviewDial(remaining,label,!fresh?"gray":remaining<10?"amber":"green",true));
    const info=el("div","quota-info");
    info.appendChild(el("h3",null,(u.name||"订阅")+" · "+label));
    info.appendChild(el("p","quota-times","预计耗尽 · "+a.eta));
    info.appendChild(el("p","quota-times","距重置 · "+(expired?"已到期":Number.isFinite(left)?countdown(left):"未知")));
    if(!simple&&chart&&fresh&&chart.fc.length&&Number.isFinite(chart.fc.at(-1))){
      const mid=chart.fc.at(-1),lo=chart.lo.at(-1),hi=chart.hi.at(-1),err=Number.isFinite(lo)&&Number.isFinite(hi)?(hi-lo)/2:null;
      info.appendChild(el("p","quota-times","重置时约用到 · "+Math.round(mid)+"%"+(err!=null?" ± "+Math.round(err)+"%":"")));
    }
    if(!simple)info.appendChild(detailsBox(u.name||"",[u.sample_et?"采样 "+u.sample_et+" 美东":u.hud_age?"快照生成时样本龄 "+u.hud_age:"未取得采样时间",
      u.reset_et?"重置 "+u.reset_et+" 美东":u.reset_in?"快照记录的重置间隔 "+u.reset_in:"",a.reason]));
    card.appendChild(info);
    root.appendChild(card);
    if(!simple&&chart&&remaining!=null){card.classList.add("has-chart");const wrap=el("div","quota-chart");card.appendChild(wrap);wrap.appendChild(usageChart([{c:chart,pct:u.pct,name:u.name}],wrap.clientWidth,google.length?{small:true,h:74,minW:120}:undefined));}
  }
  if(!google.length) return;
  // Google: each model group has a 5-hour and a weekly limit. A double ring per group
  // (outer = 5 hours, inner = week) and two short status lines; one 5-hour and one weekly chart
  // carry both groups, one line colour per group.
  const card=el("article","quota-card quota-google");
  root.appendChild(card);
  // "隐藏 Claude 组" (kept per viewer): only the Gemini group is left and the card becomes one cell of the row,
  // like Claude and Codex: ring and text on top, charts below.
  const buildGoogle=()=>{
  card.replaceChildren();
  const gRank=g=>g==="Gemini"?0:g==="Claude"?1:2;
  const allGroups=[...new Set(google.map(u=>u.name.split(" ")[1]))].sort((x,y)=>gRank(x)-gRank(y));
  let hideClaude=false;try{hideClaude=localStorage.getItem("ovGoogleHideClaude")==="1";}catch(e){}
  let hide5=false;try{hide5=localStorage.getItem("ovGoogleHide5h")==="1";}catch(e){}
  const groups=hideClaude&&allGroups.some(g=>g!=="Claude")?allGroups.filter(g=>g!=="Claude"):allGroups;
  const slim=groups.length<allGroups.length;
  const lone=slim&&groups.length===1;
  const togs=[];
  card.className="quota-card quota-google"+(slim?(lone?" quota-gone"+(simple?"":" has-chart"):" quota-gslim"):"");
  root.classList?.toggle?.("google-slim",slim);
  const head=el("div","qg-head");
  head.appendChild(el("h3",null,"Google · 剩余额度"));
  if(allGroups.includes("Claude")&&allGroups.length>1){
    const tg=el("button","qg-toggle",slim?"显示 Claude 组":"隐藏 Claude 组");tg.type="button";
    tg.title=slim?"把 Claude 组也显示出来（Google 卡片恢复为大卡片）":"只显示 Gemini 组，Google 卡片变成和 Claude、Codex 一样的小卡片，三张并排";
    tg.addEventListener("click",()=>{try{localStorage.setItem("ovGoogleHideClaude",slim?"0":"1");}catch(e){}root.classList?.toggle?.("google-slim",!slim);renderUsage(globalThis.__qcUsage);});
    head.appendChild(tg);togs.push(tg);
  }
  // "隐藏 5 小时" (kept per viewer): the 5-hour curves are hidden; the ring and the 5h status text stay.
  {
    const t5=el("button","qg-toggle",hide5?"显示 5 小时":"隐藏 5 小时");t5.type="button";
    t5.title=hide5?"把 5 小时曲线也显示出来":"隐藏 5 小时曲线，只留本周曲线并占满宽度";
    t5.addEventListener("click",()=>{try{localStorage.setItem("ovGoogleHide5h",hide5?"0":"1");}catch(e){}renderUsage(globalThis.__qcUsage);});
    head.appendChild(t5);togs.push(t5);
  }
  if(lone){
    // Slim card = same structure as the Claude and Codex cards (ring, info, chart); the two toggles go to the section head.
    const box=el("span","qg-togs");for(const b of togs)box.appendChild(b);
    if(title)title.insertBefore(box,title.querySelector(".ov-fold-group"));
  }else card.appendChild(head);
  const body=el("div","qg-body"),groupsBox=el("div","qg-groups"),chartsBox=el("div","qg-charts"+(hide5?" qg-wk":""));
  if(lone){chartsBox.className="quota-chart"+(hide5?"":" qg-charts");}
  else{body.appendChild(groupsBox);if(!simple)body.appendChild(chartsBox);card.appendChild(body);}
  let loneInfo=null;
  const series={};
  const models={Gemini:"Gemini 4 Neon、Carbon、Argon、Hydrogen 等",Claude:"Claude Opus 5.5、Claude Sonnet 5.5、GPT-OSS 120B"};
  const notes=[];
  for(const group of groups){
    const five=google.find(u=>u.name==="Google "+group+" 5小时"),week=google.find(u=>u.name==="Google "+group+" 本周");
    const f=five?assess(five):null,w=week?assess(week):null;
    const row=lone?card:el("div","qg-row");if(!lone)groupsBox.appendChild(row);
    const ring=el("div","qg-ring"),gap=el("div","qg-gap"),inner=el("div","qg-inner"),center=el("div","qg-center");
    const tone=(a)=>!a||a.remaining==null?null:!a.fresh?"var(--chart-gray)":availColor(a.remaining);
    const paint=(node,a)=>{const c=tone(a);if(c){node.style.backgroundImage="conic-gradient("+c+" "+a.remaining+"%, var(--bar-bg) 0)";}};
    paint(ring,f);paint(inner,w);
    const pctText=a=>a&&a.remaining!=null?Math.round(a.remaining)+"%":"—";
    for(const [lab,a] of [["5h",f],["周",w]]){const line=el("span","qg-num");line.appendChild(el("small",null,lab));line.appendChild(el("b",null,pctText(a)));center.appendChild(line);}
    inner.appendChild(center);gap.appendChild(inner);ring.appendChild(gap);
    const desc=group+" 组：5 小时剩余 "+pctText(f)+"，本周剩余 "+pctText(w);
    ring.setAttribute("role","img");ring.setAttribute("aria-label",desc);ring.title=desc+"（外圈 5 小时，内圈本周）";
    row.appendChild(ring);
    const info=el("div",lone?"quota-info":"qg-info");row.appendChild(info);if(lone)loneInfo=info;
    if(!lone){const title=el("h4",null,group+" 组");title.title=models[group]||"";
    const swatch=el("i","qg-swatch");if(swatch.style?.setProperty)swatch.style.setProperty("--qc",lineColor(group));title.prepend?.(swatch);info.appendChild(title);}
    // Short countdowns: days and hours past one day, hours and minutes below.
    const brief=s=>s<60?"<1分":s>=86400?Math.floor(s/86400)+"天"+Math.floor(s%86400/3600)+"时":s>=3600?Math.floor(s/3600)+"时"+Math.floor(s%3600/60)+"分":Math.ceil(s/60)+"分";
    const status=(u,a)=>{
      if(!u||!a)return "读不到";
      if(a.expired)return "本期已结束，等新读数";
      if(!Number.isFinite(a.left))return u.pct===0?"未开始计时":"重置时间未知";
      const reset="重置"+brief(a.left);
      if(!a.fresh||a.remaining===0||a.seconds==null)return a.eta+" · "+reset;
      return (a.seconds>=a.left?"用不完":"耗尽"+(a.seconds<=0?"已达限":brief(a.seconds)))+" · "+reset;
    };
    if(lone){
      const h3=el("h3",null,"Google "+group+" · 剩余额度");h3.title=models[group]||"";info.appendChild(h3);
      for(const [lab,u,a] of [["5h",five,f],["本周",week,w]])info.appendChild(el("p","quota-times",lab+" · "+status(u,a)));
      const ch=w&&w.chart;
      if(!simple&&ch&&w.fresh&&ch.fc.length&&Number.isFinite(ch.fc.at(-1))){
        const mid=ch.fc.at(-1),lo=ch.lo.at(-1),hi=ch.hi.at(-1),err=Number.isFinite(lo)&&Number.isFinite(hi)?(hi-lo)/2:null;
        info.appendChild(el("p","quota-times","重置时约用到 · "+Math.round(mid)+"%"+(err!=null?" ± "+Math.round(err)+"%":"")));
      }
    }else for(const [lab,u,a] of [["5h",five,f],["本周",week,w]]){
      const p=el("p","qg-line");p.appendChild(el("b",null,lab));const st=el("span",null,status(u,a));st.title=lab+"："+(a?a.eta:"")+(a&&Number.isFinite(a.left)&&a.left>0?"；距重置 "+countdown(a.left):"");p.appendChild(st);info.appendChild(p);
    }
    for(const [lab,u,a] of [["5h",five,f],["本周",week,w]]){
      if(u&&a&&a.chart&&a.remaining!=null)series[group+" "+lab]=[{c:a.chart,pct:u.pct,name:group}];
      if(u)notes.push(group+" 组 "+lab+"："+(u.sample_et?"采样 "+u.sample_et+" 美东":"未取得采样时间")+(u.reset_et?"，重置 "+u.reset_et+" 美东":"")+(a&&a.reason?"；"+a.reason:""));
    }
  }
  // 2 x 2 charts: one row per group (Gemini on top), 5 hours on the left, the week on the right.
  // With "隐藏 5 小时" only the weekly charts remain, full width. When the card is also slim (one group),
  // that single weekly chart uses exactly the options of the Claude and Codex cards (no panel label, h 74, minW 120).
  if(lone&&!simple)card.appendChild(chartsBox);
  const single=hide5&&groups.length===1;
  for(const group of groups)for(const lab of hide5?["本周"]:["5h","本周"]){
    const key=group+" "+lab,slot=el("div","qg-chart");chartsBox.appendChild(slot);
    if(series[key])slot.appendChild(usageChart(series[key],slot.clientWidth,single?{small:true,h:74,minW:120,cap:100}:{small:true,h:58,minW:110,label:key,cap:100}));
    else slot.appendChild(el("p","qg-nochart",key+"：暂无曲线（"+(lab==="5h"?"未开始计时":"没有读数")+"）"));
  }
  if(!simple)(lone&&loneInfo?loneInfo:card).appendChild(detailsBox("Google",[...notes,"读数来自 agy 命令行的 /usage（整数百分比）；同一组里的模型共用本周和 5 小时两个额度。"]));
  };
  buildGoogle();
}`;

const CLUSTER_DETAILS = String.raw`function renderClusterDetails(data) {
  const target=getEl("cluster-detail");
  if(!target)return;
  target.textContent="";
  const detail=new Map((data.sections||[]).map(s=>[s.title,s.rows]));
  if(!detail.has("@CLUSTER_TITLE@ GPU")&&!detail.has("平台容量"))return;
  const add=(node,tag,cls,text)=>node.appendChild(el(tag,cls,text));
  const cpus=(detail.get("平台容量")||[]).filter(p=>String(p[0]).startsWith("@CLUSTER_TITLE@ "));
  const coverage=cpus.filter(p=>p[5]&&p[5]!=="—");
  if(coverage.length){
    const p=add(target,"p","coverage-note");
    add(p,"strong",null,"内存报告覆盖 · ");
    add(p,"span",null,coverage.map(row=>row[0].slice("@CLUSTER_TITLE@ ".length)+" "+row[5]).join("；"));
  }
  const pool=detail.get("@CLUSTER_TITLE@ GPU 汇总")?.[0];
  if(pool&&Number.isInteger(pool[5])&&Number.isInteger(pool[2])&&pool[5]>=0&&pool[5]<pool[2]){
    add(target,"p","coverage-note","GPU 显存覆盖 · "+pool[5]+" / "+pool[2]+" 张整卡的标称容量已核实。空闲卡数包含所有整卡。显存占比仅使用已核实卡的容量。");
  }
  const rows=detail.get("@CLUSTER_TITLE@ GPU")||[];
  const gpuCard=add(target,"section","ov-card");
  add(gpuCard,"h3",null,"@CLUSTER_TITLE@ GPU · 各显存门槛的空闲卡 / 总卡数");
  if(!rows.length){add(gpuCard,"p","ov-muted","本次未取得 GPU 门槛数据");return;}
  add(gpuCard,"p","ov-scroll-hint","左右滑动查看全部列");
  const scroll=add(gpuCard,"div","ov-scroll");
  scroll.tabIndex=0;scroll.setAttribute("role","region");scroll.setAttribute("aria-label","@CLUSTER_TITLE@ GPU 分区显存门槛表");
  const table=add(scroll,"table","ov-matrix");table.setAttribute("aria-label","@CLUSTER_TITLE@ GPU 分区显存门槛表");
  const head=add(add(table,"thead"),"tr");
  const parts=[...new Set(rows.map(r=>r[0]))],limits=[...new Set(rows.map(r=>r[1]))].sort((a,b)=>a-b);
  for(const h of ["分区",...limits.map(t=>"≥ "+t+" GB")]){
    const th=add(head,"th",null,h);th.setAttribute("scope","col");
  }
  const byLimit=new Map(rows.map(r=>[r[0]+"|"+r[1],r])),body=add(table,"tbody");
  for(const part of parts){
    const row=add(body,"tr"),label=part==="gpu-combined"?"分区汇总":part;
    const th=add(row,"th",null,label);th.setAttribute("scope","row");
    for(const limit of limits){
      const td=add(row,"td"),record=byLimit.get(part+"|"+limit);
      if(!record){td.textContent="—";continue;}
      const [, ,free,total]=record,cell=add(td,"div","ov-cell");
      const valid=Number.isFinite(free)&&Number.isFinite(total)&&total>0&&free>=0&&free<=total;
      cell.appendChild(overviewDial(valid?free/total*100:null,label+" ≥ "+limit+" GB 空闲卡","blue",false));
      add(cell,"span","ov-cell-amount",(free??"—")+" / "+(total??"—"));
    }
  }
  add(gpuCard,"p","ov-muted","同一卡可以被多个门槛或分区计入。— 表示该组合没有读数。");
}`;

const OVERVIEW_DETAIL = String.raw`function renderOverviewDetail(data) {
  const root=getEl("overview-detail");
  if(!root) return;
  root.textContent="";
  const fallback=getEl("summary-tiles");
  if(fallback) fallback.hidden=Boolean(data.sections?.length);
  if(!data.sections?.length){
    const block=getEl("overview-keyblock");
    if(block)block.hidden=true;
    return;
  }
  const records=new Map(data.sections.map(s=>[s.title,s.rows]));
  const rows=title=>records.get(title)||[];
  const fmt=n=>Number.isFinite(n)?n.toLocaleString("zh-CN",{maximumFractionDigits:1}):"—";
  const states={WORKING:"工作中",IDLE:"空闲",SERVICE:"自动服务",EXITED:"已退出",UNKNOWN:"未判定",RUNNING:"运行",PENDING:"排队"};
  const add=(node,tag,cls,text)=>node.appendChild(el(tag,cls,text));
  function grid(title){add(root,"h2","ov-title",title);return add(root,"div","ov-grid");}
  function card(node,title){const c=add(node,"article","ov-card");add(c,"h3",null,title);return c;}
  function foldable(c,key){
    const store=window.__ovFold||(window.__ovFold={});
    const modes=[["full","展开"],["simple","简化"],["fold","折叠"]];
    if(!modes.some(m=>m[0]===store[key])){let v=null;try{v=localStorage.getItem("ov-fold-"+key);}catch(e){}store[key]=v==="1"?"simple":modes.some(m=>m[0]===v)?v:"full";}
    const h=c.querySelector("h3");h.classList.add("ov-fold-head");
    const group=add(h,"span","ov-fold-group");group.setAttribute("role","group");group.setAttribute("aria-label","显示方式");
    const buttons=modes.map(([mode,label])=>{
      const b=add(group,"button","ov-fold-btn",label);b.type="button";
      b.addEventListener("click",()=>{store[key]=mode;try{localStorage.setItem("ov-fold-"+key,mode);}catch(e){}apply();requestAnimationFrame(()=>{for(const k of ["__ovWinApply","__ovJobApply"])if(window[k])window[k]();});});
      return [mode,b];
    });
    function apply(){
      c.classList.toggle("ov-folded",store[key]==="simple");c.classList.toggle("ov-closed",store[key]==="fold");
      for(const [mode,b] of buttons){b.classList.toggle("on",mode===store[key]);b.setAttribute("aria-pressed",String(mode===store[key]));}
    }
    apply();
  }
  function detail(node,title){const d=add(node,"details");add(d,"summary",null,title);return d;}
  function item(node,label,note){
    const p=add(node,"div","ov-item");add(p,"strong",null,label);if(note)add(p,"p","ov-muted",note);return p;
  }
  function meter(node,label,n,d,unit,color="blue",note=""){
    const f=add(node,"figure","ov-figure");f.title=label+"：可用 "+fmt(n)+" / 总量 "+fmt(d)+" "+unit+(note?"；"+note:"");
    const valid=Number.isFinite(n)&&Number.isFinite(d)&&d>0&&n>=0&&n<=d;
    f.appendChild(overviewDial(valid?n/d*100:null,label,color,false));
    const caption=add(f,"figcaption");
    add(caption,"span","ov-count",label);add(caption,"strong",null,fmt(n)+" / "+fmt(d)+" "+unit);
    if(note)add(caption,"span","ov-mdsync",note);
  }
  function breakdown(node,values){
    if(!values.length){add(node,"p","ov-muted","本次采样无记录");return;}
    const counts=new Map();for(const status of values)counts.set(status,(counts.get(status)||0)+1);
    const legend=add(node,"div","ov-legend");
    for(const [status,count] of counts){
      const chip=add(legend,"span","ov-legend-unit");
      add(chip,"span",null,states[status]||status);add(chip,"strong",null,count);
    }
  }
  const all=data.board?.windows||[],HG=Array.isArray(data.board?.herdr)?data.board.herdr:[],queued=rows("@CLUSTER_TITLE@ 调度器");
  const top=getEl("overview-keycounts"),block=getEl("overview-keyblock");
  if(top)top.textContent="";
  if(block)block.hidden=true;
  const resources=grid("资源");
  resources.className="ov-resource-set";
  const platforms=rows("平台容量"),hosts=platforms.filter(r=>!String(r[0]).startsWith("@CLUSTER_TITLE@ "));
  const cluster=platforms.filter(r=>String(r[0]).startsWith("@CLUSTER_TITLE@ "));
  function matrix(parent,caption,heads){
    add(parent,"p","ov-scroll-hint","左右滑动查看全部列");
    const scroll=add(parent,"div","ov-scroll");scroll.tabIndex=0;scroll.setAttribute("role","region");scroll.setAttribute("aria-label",caption);
    const table=add(scroll,"table","ov-matrix");table.setAttribute("aria-label",caption);
    const head=add(add(table,"thead"),"tr");
    for(const h of heads){const th=add(head,"th",null,h);th.setAttribute("scope","col");}
    return add(table,"tbody");
  }
  function matrixRow(body,title){const r=add(body,"tr"),th=add(r,"th",null,title);th.setAttribute("scope","row");return r;}
  function ratioCell(row,label,free,total,unit,color){
    const td=add(row,"td"),box=add(td,"div","ov-cell");
    const valid=Number.isFinite(free)&&Number.isFinite(total)&&total>0&&free>=0&&free<=total;
    box.appendChild(overviewDial(valid?free/total*100:null,label,color,false));
    add(box,"span","ov-cell-amount",fmt(free)+" / "+fmt(total)+(unit?" "+unit:""));
    if(valid)add(box,"span","ov-simple-amt","("+(free>=100?Math.round(free).toLocaleString("zh-CN"):fmt(free))+(unit?" "+unit:"")+")");
  }
  const cpuCard=card(resources,"@CLUSTER_TITLE@ 资源 · 空闲 / 总量");foldable(cpuCard,"@CLUSTER@");
  const clusterBody=matrix(cpuCard,"@CLUSTER_TITLE@ 分区 CPU、内存与 GPU",["资源",...cluster.map(r=>String(r[0]).slice("@CLUSTER_TITLE@ ".length))]);
  for(const [label,i,color,u] of [["CPU（核）",1,"blue","核"],["内存（GB）",3,"green","GB"]]){
    const row=matrixRow(clusterBody,label);
    for(const p of cluster){ratioCell(row,p[0]+" "+label,p[i],p[i+1],"",color);const a=row.lastChild.querySelector?.(".ov-simple-amt");if(a)a.textContent=a.textContent.replace(")"," "+u+")");}
  }
  const gpuRows=new Map(rows("@CLUSTER_TITLE@ GPU 分区").map(r=>[String(r[0]),r]));
  for(const [label,fi,ti,unit,color] of [["空闲 GPU 卡",1,2,"张","blue"],["空闲显存（GB）",3,4,"GB","green"]]){
    const row=matrixRow(clusterBody,label);
    for(const p of cluster){
      const g=gpuRows.get(String(p[0]).slice("@CLUSTER_TITLE@ ".length));
      if(g&&Number.isFinite(g[ti])&&g[ti]>0){
        ratioCell(row,p[0]+" "+label,g[fi],g[ti],unit,color);
        // The "已核实 x / y 张" line under the VRAM ring was removed; it stays as a tooltip.
        if(fi===3&&Number.isInteger(g[5])&&g[5]<g[2])row.lastChild.title=(row.lastChild.title?row.lastChild.title+"\n":"")+"显存已核实 "+fmt(g[5])+" / "+fmt(g[2])+" 张整卡（只按这些卡的标称容量计算）";
        continue;
      }
      const box=add(add(row,"td"),"div","ov-cell");
      const dial=overviewDial(null,p[0]+" "+label,color,false);
      dial.lastChild.textContent="N/A";dial.setAttribute("aria-label",p[0]+" "+label+" N/A");
      box.appendChild(dial);
      add(box,"span","ov-cell-amount",!g?"无 GPU":fi===3&&g[2]>0?"显存未核实":"无读数");
    }
  }
  const sched=rows("@CLUSTER_TITLE@ 调度状态")[0],outlook=new Map(rows("@CLUSTER_TITLE@ 排队前景").map(r=>[String(r[0]),r]));
  const mins=m=>m<1?"<1分":m<60?Math.round(m)+"分":m<1440?(m/60).toFixed(m<600?1:0)+"时":(m/1440).toFixed(1)+"天";
  function textDial(parent,pct,label,text){
    const dial=overviewDial(Number.isFinite(pct)?Math.max(0,Math.min(100,pct)):null,label,"blue",false);
    dial.lastChild.textContent=text;dial.lastChild.className="ov-dial-center"+(text.length>4?" long":"");
    dial.setAttribute("aria-label",label+" "+text);parent.appendChild(dial);return dial;
  }
  if(sched){
    const [running,pending,oldestAll,shortUsed,share,level]=sched;
    // Longest wait among the jobs that really wait; the scheduler section also counts the ones we hold.
    const waits=rows("作业清单").filter(r=>/^@CLUSTER_TITLE@/.test(r[2]||"")&&r[11]==="排队"&&Number.isFinite(r[7])).map(r=>r[7]/60),oldest=rows("作业清单").length?(waits.length?Math.max(...waits):null):oldestAll;
    const line=el("span","ov-sched");
    const h=cpuCard.querySelector("h3");h.insertBefore(line,h.querySelector(".ov-fold-group"));
    const chip=(cls,text)=>add(line,"span","ov-sched-item"+(cls?" "+cls:""),text);
    {
      // Jobs we hold ourselves are not waiting for the machine: shown apart. Counts come from the job list.
      const uj=rows("作业清单").filter(r=>/^@CLUSTER_TITLE@/.test(r[2]||"")),sum=st=>uj.filter(r=>st.includes(r[11])).reduce((a,r)=>a+(Number.isFinite(r[17])&&r[17]>0?r[17]:1),0),held=sum(["暂停"]);
      const c=chip(null,"运行 "+fmt(running)+" · 真正排队 "+fmt(uj.length?sum(["排队","等待"]):pending)+(held?" · 我们主动暂停 "+fmt(held):""));
      c.title="真正排队 = 在等资源或等前置作业；我们主动暂停 = 我们自己按住、放行后才参加排队";
    }
    const wait=add(line,"span","ov-sched-item ov-sched-wait");
    if(Number.isFinite(oldest)){
      add(wait,"span","ov-muted","最久排队");
      textDial(wait,100-oldest/30*100,"最久排队",String(Math.round(oldest)));add(wait,"span","ov-sched-of","/ 30 分");
    }else add(wait,"span","ov-muted","最久排队 —");
    chip(shortUsed===0?"ov-ok":shortUsed>0?"ov-bad":null,"short "+(shortUsed===0?"可用":shortUsed>0?"已占用":"—"));
    chip("ov-muted","份额 "+(Number.isFinite(share)?share.toFixed(2):"—")+"（组 "+(Number.isFinite(level)?level.toFixed(2):"—")+"）");
  }
  if(outlook.size){
    const waitRow=matrixRow(clusterBody,"预计等待"),posRow=matrixRow(clusterBody,"排队位置");waitRow.className="ov-qrow";
    for(const p of cluster){
      const name=String(p[0]).slice("@CLUSTER_TITLE@ ".length),o=outlook.get(name);
      const wbox=add(add(waitRow,"td"),"div","ov-cell"),pbox=add(add(posRow,"td"),"div","ov-cell");
      if(!o){textDial(wbox,null,name+" 预计等待","N/A");textDial(pbox,null,name+" 排队位置","N/A");continue;}
      const [,queued,ahead,n,p90,now,enough]=o;
      let text="无样本",pct=null;
      if(now==="是"){text="立即";pct=100;}
      else if(name==="@ARM_GPU_PARTITION@"){text=now==="否"?"不可":"—";pct=now==="否"?0:null;}
      else if(Number.isFinite(p90)&&n>0){text=mins(p90)+(enough==="是"?"":"?");pct=100*(1-p90/60);}
      textDial(wbox,pct,name+" 预计等待",text);
      add(wbox,"span","ov-cell-amount",Number.isFinite(ahead)?"前面 "+fmt(ahead)+" 个":"无读数");
      const ppct=Number.isFinite(queued)&&Number.isFinite(ahead)?(queued>0?(queued-ahead)/queued*100:100):null;
      textDial(pbox,ppct,name+" 排队位置",Number.isFinite(ahead)?"前"+fmt(ahead):"—");
      add(pbox,"span","ov-cell-amount",Number.isFinite(queued)?"共 "+fmt(queued)+" 排队":"无读数");
    }
  }
  const local=card(resources,"本地机器 · CPU、内存与逐卡显存");foldable(local,"local");
  const devices=rows("本地 GPU");
  const hostNames=new Set([...hosts.map(r=>r[0]),...devices.map(r=>r[0])]);
  const hostContainer=add(local,"div","ov-hosts");
  for(const host of hostNames){
    const group=add(hostContainer,"section","ov-host");
    add(group,"h4",null,host);
    const record=hosts.find(r=>r[0]===host);
    const body=add(group,"div","ov-host-body");
    const dials=add(body,"div","ov-host-dials"),bars=add(body,"div","ov-gpu-bars");
    if(record){
      const sub=/^可提交 (\d+) 核/.exec(String(record[5]||""));
      meter(dials,"空闲 CPU",record[1],record[2],"核","blue",sub?"可提交 "+sub[1]+" 核":"");
      if(sub){const cap=dials.lastChild.querySelector("figcaption");if(cap&&cap.lastChild)cap.lastChild.className="ov-cpusub";}
      if(sub)dials.lastChild.title="空闲 CPU = 此刻没在计算的核（实测）："+fmt(record[1])+" / "+fmt(record[2])+" 核\n可提交 = 排队系统还能分给新作业的核："+record[5]+"\n正在跑的作业占着核却不一定在用，所以两个数可能差很多；能不能再提交作业看“可提交”。";
      meter(dials,"可用内存",record[3],record[4],"GB","green");
      if(!sub&&record[5]&&record[5]!=="—")add(group,"p","ov-muted",record[5]);
    }
    const perHost=devices.filter(r=>r[0]===host);
    const declared=new Set();
    for(const w of all){
      const m=/^([^ ]+) (?:GPU\s*|@SERVER_GPU@-)(\d+)$/i.exec(w.host||"");
      if(m&&m[1].toLowerCase()===host.toLowerCase())declared.add(m[2]);
    }
    const parts=perHost.map(r=>String(r[1]).trim().split(/\s*·\s*/));
    const measured=new Set(parts.map(x=>x[0]));
    const models=new Set(parts.map(x=>x.slice(1).join(" · ")).filter(Boolean));
    add(bars,"div","ov-gpu-head","GPU 可用显存 GB"+(models.size===1?" · "+[...models][0]:""));
    const cols=add(bars,"div","ov-gpu-cols");
    function gpuBar(id,free,total,status){
      const col=add(cols,"div","ov-gpu-col");
      const asleep=/模型休眠中/.test(status||"");if(asleep)col.classList.add("ov-gpu-sleep");
      const valid=Number.isFinite(free)&&Number.isFinite(total)&&total>0&&free>=0&&free<=total;
      col.setAttribute("aria-label",host+" GPU "+id+" 可用显存 "+(valid?fmt(free)+" / "+fmt(total)+" GB":"未取得"));
      add(col,"span","ov-gpu-pct",asleep?"休眠":valid?Math.round(free/total*100)+"%":"N/A");
      col.title=asleep?"模型休眠中：本地模型服务闲置 15 分钟后自动把模型卸出显存，下次有请求时自动重新加载（第一次回应会慢几十秒）。显存空着是因为休眠，不是服务坏了。"+(status?"\n"+status:""):status||"";
      const track=add(col,"div","ov-gpu-track");
      const fill=add(track,"div","ov-gpu-fill");fill.style.height=(valid?free/total*100:0)+"%";
      if(valid&&!asleep){if(col.style.setProperty)col.style.setProperty("--ov-c",availColor(free/total*100));fill.style.background=availColor(free/total*100);}
      const foot=add(col,"span","ov-gpu-amt");add(foot,"span","ov-gpu-id","GPU "+id);add(foot,"span","ov-gpu-num"," "+(valid?fmt(free)+"/"+fmt(total):"未取得"));
      const who=/^(\S+) 的模型（(@SERVER_GPU@-\d+)）/.exec(status||"");if(who)add(col,"span","ov-gpu-who",who[1]).title=who[1]+" 的模型跑在这张卡上（窗口里写的 "+who[2]+" 是模型服务自己的设备编号，和这里 rocm-smi 的卡号不是一套编号）";
      const other=/其他用户 (\S+) 在用/.exec(status||"");if(other)col.title=(col.title?col.title+"\n":"")+"其他用户 "+other[1]+" 也在用这张卡：派活时先用没有他人占用的卡，不够时照常使用这张卡。";
    }
    perHost.forEach((r,i)=>gpuBar(parts[i][0],r[2],r[3],r[4]));
    for(const id of declared)if(!measured.has(id))gpuBar(id,null,null);
    if(!perHost.length&&!declared.size)add(bars,"p","ov-muted","GPU 清单及显存未取得");
    if(cols.children.length>4)group.classList.add("ov-host-wide");
  }
  const disk=card(resources,"磁盘空间 · 可用 / 总量");foldable(disk,"disk");
  const diskGrid=add(disk,"div","ov-storage");
  for(const [host,path,used,free,status] of [...rows("本地磁盘"),...rows("共享存储")]){
    const sync=String(status||"").match(/阵列同步中 ([\d.]+)%(?:，约 (\d+) 时 (\d+) 分后完成)?/);
    const r0=v=>Number.isFinite(v)&&v>=1000?Math.round(v):v,tot=Number.isFinite(used)&&Number.isFinite(free)?used+free:null;
    meter(diskGrid,host+" "+path,r0(free),r0(tot),"GB",Number.isFinite(free)&&free<50?"amber":"green",
      sync?"同步中 "+Math.floor(+sync[1])+"%":"");
    if(sync)diskGrid.lastChild.title=host+" "+path+"：RAID 阵列初始同步中 "+sync[1]+"%"+(sync[2]!=null?"，约 "+sync[2]+" 时 "+sync[3]+" 分后完成":"")+"；同步期间可以正常读写，速度略慢";
  }
  const res=rows("本地核登记"),fails=rows("@CLUSTER_TITLE@ 近期失败").filter(r=>r[2]!=="CANCELLED"&&r[2]!=="COMPLETED"),cancels=rows("@CLUSTER_TITLE@ 近期失败").filter(r=>r[2]==="CANCELLED"),dones=rows("@CLUSTER_TITLE@ 近期失败").filter(r=>r[2]==="COMPLETED"),cnt=r=>Number.isFinite(r[4])&&r[4]>0?r[4]:1,total=l=>l.reduce((a,r)=>a+cnt(r),0);
  add(root,"h2","ov-title","作业与窗口");
  const jw=add(root,"div","ov-jw");
  const dur=t=>{if(!t)return null;const m=String(t).match(/^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)$/);return m?((+m[1]||0)*86400+(+m[2]||0)*3600+(+m[3])*60+(+m[4])):null;};
  const span=sec=>{if(sec==null)return "—";if(sec<60)return "<1分";const m=Math.round(sec/60);if(m<60)return m+"分";if(m<1440)return Math.floor(m/60)+"时"+(m%60?m%60+"分":"");const h=Math.round(sec/3600);return Math.floor(h/24)+"天"+h%24+"时";};
  function chips(node,list){const line=add(node,"div","ov-chips");for(const [text,cls] of list)add(line,"span","ov-chip"+(cls?" "+cls:""),text);return line;}
  function sub(node,title){return add(node,"div","ov-sub",title);}
  // jobs
  const jc=card(jw,"作业");foldable(jc,"jobs");
  const JL=rows("作业清单"),haveJL=records.has("作业清单");
  // Ended rows of the job list (state FAILED / CANCELLED / ...: the collector appends scheduler accounting rows for
  // jobs that ended badly) are not live jobs: they leave the running list and go into the failure / cancel folds
  // below, next to "cluster 近期失败". Rows whose scheduler job already appears in that section are skipped (the section
  // is capped, the list is not).
  const ENDS=new Set(["FAILED","CANCELLED","TIMEOUT","OUT_OF_MEMORY","PREEMPTED","NODE_FAIL"]),isEnd=r=>ENDS.has(r[11])&&r[12]!=="其他用户";
  {
    const jk=(host,tok)=>host+":"+String(tok).split("_")[0],
      have=new Set(rows("@CLUSTER_TITLE@ 近期失败").flatMap(r=>{const m=/^(?:(\w+):)?(.*)$/.exec(String(r[0]||""));return (m[2].match(/\d+/g)||[]).slice(0,1).map(n=>jk(m[1]||"cluster",n));})),
      pad=n=>String(n).padStart(2,"0");
    for(const r of JL.filter(isEnd)){
      const host=/^@CLUSTER_TITLE@/.test(r[2]||"")?"cluster":(r[2]||""),toks=String(r[15]||"").match(/\d+(?:_\d+)?/g)||[];
      if(toks.some(k=>have.has(jk(host,k))))continue;
      const e=Number.isFinite(r[7])?Math.max(0,Math.round(r[7])):null,
        id=(host==="cluster"?"":host+":")+(toks[0]||"?")+(toks.length>1?" 等 "+toks.length+" 个":"");
      (r[11]==="CANCELLED"?cancels:fails).push([id,r[0],r[11],e==null?null:pad(Math.floor(e/3600))+":"+pad(Math.floor(e%3600/60))+":"+pad(e%60),Number.isFinite(r[17])&&r[17]>0?r[17]:1,String(r[19]||"").replace(/^状态说明：/,"")||null,r[13]||null]);
    }
  }
  const nOf=(st)=>JL.filter(r=>r[11]===st&&r[12]!=="其他用户").reduce((a,r)=>a+(Number.isFinite(r[17])&&r[17]>0?r[17]:1),0),chk=(c)=>JL.filter(r=>r[12]===c).reduce((a,r)=>a+(Number.isFinite(r[17])&&r[17]>0?r[17]:1),0);
  const nLeft=chk("登记残留")+JL.filter(r=>r[12]==="仅登记"&&r[11]==="已结束").reduce((a,r)=>a+(Number.isFinite(r[17])&&r[17]>0?r[17]:1),0);
  const jline=chips(jc,[["运行 "+nOf("运行"),"ov-ok"],["真正排队 "+nOf("排队")],["等前置作业 "+nOf("等待")],["我们主动暂停 "+nOf("暂停")],["登记残留 "+nLeft,nLeft?"ov-bad":null],["未登记 "+chk("未登记"),chk("未登记")?"ov-jwarn":null],["近 24 小时失败 "+total(fails),fails.length?"ov-bad":"ov-ok"]]);
  const pref=(k,d,ok)=>{try{const v=localStorage.getItem(k);return ok.includes(v)?v:d;}catch(e){return d;}};
  let jGroup=pref("ovJobGroup","plat",["plat","kind"]),jSort=pref("ovJobSort","recent",["recent","name","limit"]);
  const jctl=add(jc,"div","ov-jctl");const mkSel=(opts,val,title,key,set)=>{const el=add(jctl,"select","ov-wsort");el.title=title;el.setAttribute("aria-label",title);for(const [v,t] of opts){const o=add(el,"option",null,t);o.value=v;}el.value=val;el.addEventListener("change",()=>{set(el.value);try{localStorage.setItem(key,el.value);}catch(e){}jrender();});return el;};
  // Text size box left of the selectors: 1% steps with the arrows, or type a value; kept per viewer.
  {const fs=add(jctl,"label","ov-jfs");add(fs,"span",null,"字号");const inp=add(fs,"input");inp.type="number";inp.min="40";inp.max="150";inp.step="1";inp.title="作业卡文字大小（%）：点上下箭头每次调 1%，也可以直接输入";inp.setAttribute("aria-label","作业卡文字大小百分比");add(fs,"span",null,"%");
   let v0=75;try{const t=parseInt(localStorage.getItem("ovJobFont"),10);if(t>=40&&t<=150)v0=t;}catch(e){}
   const setFs=v=>{jc.style.setProperty("--jsc",String(v/100));if(window.__ovJobApplyReset)window.__ovJobApplyReset();};
   inp.value=String(v0);setFs(v0);
   inp.addEventListener("input",()=>{const v=parseInt(inp.value,10);if(!(v>=40&&v<=150))return;setFs(v);try{localStorage.setItem("ovJobFont",String(v));}catch(e){}});
   inp.addEventListener("change",()=>{let v=parseInt(inp.value,10);if(!Number.isFinite(v))v=75;v=Math.min(150,Math.max(40,v));inp.value=String(v);setFs(v);try{localStorage.setItem("ovJobFont",String(v));}catch(e){}});}
  const gsel=mkSel([["plat","分组：按平台"],["kind","分组：按类型"]],jGroup,"作业分组方式","ovJobGroup",v=>jGroup=v);
  mkSel([["recent","排序：最近启动"],["name","排序：按名称"],["limit","排序：距时限"]],jSort,"作业排序方式（每组内排序）","ovJobSort",v=>jSort=v);
  // Cluster array elements with the same name, state and partition collapse into one row.
  const items=[];
  for(const r of JL.filter(r=>!isEnd(r))){
    const cluster=/^@CLUSTER_TITLE@/.test(r[2]||""),k=cluster&&r[11]!=="运行"?[r[0],r[11],r[2]].join("|"):null,prev=k&&items.find(i=>i.k===k);
    if(prev){prev.list.push(r);continue;}
    items.push({k,list:[r]});
  }
  for(const it of items){
    const L=it.list,r=L[0],num=v=>v.filter(Number.isFinite);
    const live=x=>x[11]!=="排队"&&x[11]!=="等待"&&x[11]!=="暂停";
    const lefts=num(L.map(x=>live(x)&&Number.isFinite(x[8])&&Number.isFinite(x[7])?x[8]-x[7]:NaN));
    const fr=num(L.map(x=>live(x)&&Number.isFinite(x[8])&&x[8]>0&&Number.isFinite(x[7])?x[7]/x[8]:NaN));
    Object.assign(it,{r,n:L.reduce((a,x)=>a+(Number.isFinite(x[17])&&x[17]>0?x[17]:1),0),name:r[0]||"",kind:r[1]||(r[12]==="登记残留"?"仅登记":"其他"),plat:(r[2]||"").replace(/^@CLUSTER_TITLE@.*/,"@CLUSTER_TITLE@"),part:r[2]||"",
      run:num(L.map(x=>x[7])).length?Math.max(...num(L.map(x=>x[7]))):null,left:lefts.length?Math.min(...lefts):null,frac:fr.length?Math.max(...fr):null,
      mem:num(L.map(x=>x[5])).length?Math.max(...num(L.map(x=>x[5]))):null});
  }
  const jb=add(jc,"div","ov-jbody");
  const jrender=()=>{
    jb.replaceChildren();
    if(!haveJL){add(jb,"p","ov-muted ov-empty","作业清单还没有采到（下一次刷新后出现）");return;}
    const isOther=it=>it.r[12]==="其他用户"||it.kind==="其他用户",isLeft=it=>!isOther(it)&&(it.r[12]==="登记残留"||(it.r[12]==="仅登记"&&it.r[11]==="已结束")),isHeld=it=>it.r[11]==="暂停"&&!isOther(it),helds=items.filter(isHeld),mine=items.filter(it=>!isOther(it)&&!isLeft(it)&&!isHeld(it)),others=items.filter(isOther),lefts=items.filter(isLeft);
    if(!mine.length)add(jb,"p","ov-muted ov-empty","没有运行或排队的作业");
    const gOrder=jGroup==="plat"?["@CLUSTER_TITLE@","@SERVER@","@WSLHOST@","@CONTROL@"]:["仿真","测试","脚本","仅登记","其他"];
    const gOf=it=>jGroup==="plat"?it.plat:it.kind;
    const keys=[...gOrder,...[...new Set(mine.map(gOf))].filter(g=>!gOrder.includes(g))];
    const byName=(x,y)=>x.name.localeCompare(y.name,undefined,{numeric:true});
    const stOrd={"运行":0,"排队":1,"等待":2,"暂停":3,"已结束":4};
    const cmp=(x,y)=>(stOrd[x.r[11]]??3)-(stOrd[y.r[11]]??3)||(jSort==="name"?byName(x,y):jSort==="limit"?((x.left??Infinity)-(y.left??Infinity)):((x.run??Infinity)-(y.run??Infinity)))||byName(x,y);
    let headed=false;
    const jhead=node=>{const h=add(node,"div","ov-jr ov-jhead");for(const [c,t] of [["ov-jdot",""],["ov-jnm","作业"],["ov-jtype","类型"],["ov-jplat","平台"],["ov-jres","CPU"],["ov-jmem","内存"],["ov-jrun","已运行"],["ov-jprog","进度"],["ov-jeta","剩余"],["ov-jlim","距时限"],["ov-jdesc","详情"]])add(h,"span",c,t);};
    const jrow=(it,host)=>{
        const r=it.r,st=r[11],chkv=r[12],row=add(host,"div","ov-jr"),pend=st==="排队"||st==="等待"||st==="暂停",why=r[19]||"";
        const waitTxt=pend?(st==="暂停"?"我们主动暂停，放行后才排队":st==="等待"?"等待前置作业结束":"排队等资源")+(it.run!=null?"，已等 "+span(it.run):"")+(why?"：\n"+why:""):"";
        const ended=st==="已结束",dotc=ended?"ov-w-exited":pend?"ov-w-idle":it.kind==="服务"?"ov-w-service":"ov-w-working";
        add(row,"span","ov-wdot ov-jdot "+dotc).title=ended?"已结束（只剩登记）":pend?waitTxt:it.kind==="服务"?"常驻服务，运行中":"运行中";
        const nm=add(row,"span","ov-jnm");add(nm,"span",null,(it.kind==="服务"?it.name.replace(/-(@SERVER@|@WSLHOST@|@CONTROL@)(?=-\d+$)/,""):it.name)+(it.n>1?" ×"+it.n:""));
        if(chkv==="未登记")add(nm,"span","ov-jtag ov-jwarn","未登记");
        nm.title=[it.name,r[13],chkv==="登记残留"?"登记的核上已经没有进程：任务已结束，登记没删":chkv==="未登记"?"没走排队系统、直接绑核启动，CORES.tsv 里也没有登记":chkv==="排队系统"?"由本机排队系统（Slurm）分配核，不需要登记":chkv==="常驻服务"?"常驻服务，不需要登记":chkv==="其他用户"?"本机其他用户的进程，不是本项目的作业，不计入运行数":null].filter(Boolean).join("\n");
        add(row,"span","ov-jtype"+(it.kind==="仅登记"?" ov-muted":""),it.kind==="仅登记"?"—":it.kind);
        add(row,"span","ov-jplat",it.plat).title=it.part;
        const cores=r[3],cluster=/^@CLUSTER_TITLE@/.test(r[2]||"");
        const cpu=add(row,"span","ov-jres"+(Number.isFinite(cores)?"":" ov-muted"),Number.isFinite(cores)?(!cluster&&Number.isFinite(r[18])&&!ended?r[18]+"/"+cores+" 核":cores+" 核"+(it.n>1?"/个":"")):!cluster&&!ended?"未绑核":"—");
        const coreSet=t=>{const o=new Set();for(const q of String(t||"").split(",")){const m=/^\s*(\d+)(?:-(\d+))?\s*$/.exec(q);if(m)for(let c=+m[1];c<=+(m[2]||m[1]);c++)o.add(c);}return o;};
        const lab=String(r[4]||""),usedM=/实测核 ([\d,\-]+)/.exec(lab),usedC=usedM?usedM[1]:"",allocC=lab.replace(/（?实测核 [\d,\-]+）?/,"").trim();
        const aSet=coreSet(allocC),uSet=coreSet(usedC);
        cpu.title=cluster?"每个作业分到 "+(cores??"?")+" 核；节点 "+[...new Set(it.list.map(x=>x[4]).filter(Boolean))].join(", "):
          ended?"登记的核号："+(allocC||lab)+"（已经没有进程）":
          [usedC?"正在用的核号："+usedC+"（每分钟采样一次；进程不绑核，会在核之间移动）":"正在用的核号：未采到",
           Number.isFinite(r[18])?"此刻在忙 "+r[18]+" 核"+(Number.isFinite(cores)?"，Slurm 记账 "+cores+" 核":""):null,
           allocC?"Slurm 记账的核号："+allocC+"（各作业可以共享核，这只是记账，不限制进程跑在哪里）":null].filter(Boolean).join("\n");
        const mem=add(row,"span","ov-jmem"+(Number.isFinite(it.mem)?"":" ov-muted"),Number.isFinite(it.mem)?it.mem+" GB":"—");
        mem.title=Number.isFinite(it.mem)?(r[6]==="实测峰值"?"作业实测峰值内存（sstat）":r[6]==="申请"?"作业申请的内存（实测还没取到）":"进程当前占用的内存（RSS，含子进程）")+(it.n>1?"，取各元素最大":""):"";
        add(row,"span","ov-jrun"+(it.run==null?" ov-muted":""),pend?st+" "+(it.run!=null?span(it.run):"—"):it.run!=null?span(it.run):"—").title=pend?waitTxt:it.run!=null?"已运行 "+span(it.run)+(it.n>1?"（取最久的一个）":""):"";
        const eta=r[10],approx=typeof eta==="string"&&/^~[0-9]+$/.test(eta);
        const remaining=approx?"~"+span(Number(eta.slice(1))):Number.isFinite(eta)?(eta===0?"0分":span(eta)):null;
        const pm=String(r[9]||"").match(/(\d+)\/(\d+)/),pct=pm&&+pm[2]>0?Math.min(100,Math.floor(+pm[1]/+pm[2]*100)):null;
        const progress=ended?(r[12]==="登记残留"?"登记残留":"仅登记，没有进程"):pend?waitTxt:r[9]==="?"?"N/A":r[9]?r[9]+(pct!=null?"（"+pct+"%）":""):"未知（这个作业没有可读的运行记录）";
        const waitIds=st==="等待"?[...why.matchAll(/作业 (\d+)/g)].map(m=>m[1]).join("、"):"";
        const plabel=ended?(r[12]==="登记残留"?"登记残留":"仅登记"):pct!=null?pct+"%":st==="等待"?"等待 "+(waitIds||"前置"):st==="排队"?"排队":st==="暂停"?"已暂停":"?";
        const pcls=ended?" ov-pb-bad":pct!=null?"":st==="等待"?" ov-pb-wait":st==="排队"||st==="暂停"?" ov-pb-queue":" ov-pb-unknown";
        const pc=add(row,"span","ov-jprog");pc.dataset.minw="58";
        // No bar when there is nothing to draw: a queued job that has not started shows 排队, a job without a progress
        // record shows N/A.
        if(!ended&&(st==="排队"||st==="暂停"?!pct:pct==null&&st!=="等待"))add(pc,"span","ov-pnone",st==="排队"?"排队":st==="暂停"?"已暂停":"N/A");
        else{const bar=add(pc,"span","ov-pbar"+pcls);bar.style.setProperty("--pp",(pct!=null&&!ended?pct:0)+"%");
        add(bar,"span","ov-pfill");add(bar,"span","ov-plabel",plabel);}
        pc.title=progress+(pct==null&&!pend&&!ended?"\n（这个作业没有写进度：不是标准仿真运行、不是数组，也没有写进度文件）":"");
        const ec=add(row,"span","ov-jeta"+(remaining?"":" ov-muted"),ended||pend?"—":remaining||"—");
        ec.title=remaining&&!ended&&!pend?(approx?"粗估：按已用时间和已完成的比例推算，离算完还剩 "+remaining+"；分阶段的作业，后面每个阶段按已经走过的阶段平均耗时估计":"按最近几个时隙的速度估算，离算完还剩 "+remaining):"";
        const lim=add(row,"span","ov-jlim"+(it.frac!=null&&it.frac>=0.85?" ov-bad":it.left==null?" ov-muted":""),it.left!=null?span(it.left):pend||/^@CLUSTER_TITLE@/.test(r[2]||"")?"—":"∞");
        lim.title=it.left!=null?"离 Slurm 时限还剩 "+span(it.left)+"（时限到了作业会被强制结束；这不是离算完还剩多久）":/^@CLUSTER_TITLE@/.test(r[2]||"")?"":"本地进程没有时限";
        const zhd=r[13],dc=add(row,"span","ov-jdesc"),dt=add(dc,"span","ov-jdtext"+(zhd?"":" ov-muted"),zhd||"未填写中文说明");
        const track=[...new Set(it.list.map(x=>x[20]).filter(Boolean))].join("\n\n"),trackBad=/，发现 \d+ 个问题/.test(track);
        const btn=add(dc,"button","ov-jdbtn"+(trackBad?" ov-jdbad":""),"详情");btn.type="button";btn.setAttribute("aria-expanded","false");dt.title=zhd||"";
        if(trackBad)btn.title="跟踪窗口发现问题，点开看“最近一次跟踪”";
        let panel=null;
        const toggle=()=>{
          if(panel){panel.remove();panel=null;btn.setAttribute("aria-expanded","false");btn.textContent="详情";return;}
          panel=document.createElement("dl");panel.className="ov-jpanel";row.after(panel);btn.setAttribute("aria-expanded","true");btn.textContent="收起";
          const ids=it.list.map(x=>x[15]).filter(Boolean),nodes=[...new Set(it.list.map(x=>x[4]).filter(Boolean))];
          const lines=[
            ["中文说明",zhd||"未填写。启动任务的人可以在 @BOARD_DIR_SHOWN@/JOB_DESC_zh.tsv 里补一行。"],
            ["状态",(ended?"已结束（登记的核上已经没有进程，登记没删）":pend?waitTxt:"运行中")+(chkv&&chkv!=="调度器"&&!ended?" · "+chkv:"")],
            ["类型 · 平台",[it.kind==="仅登记"?null:it.kind,it.part].filter(Boolean).join(" · ")],
            [/^@CLUSTER_TITLE@/.test(r[2]||"")?"作业号":"进程",ids.length>6?ids.slice(0,6).join(", ")+" 等 "+ids.length+" 个":ids.join(", ")||null],
            [/^@CLUSTER_TITLE@/.test(r[2]||"")?"节点":"核号",nodes.join(", ")||null],
            ["CPU",Number.isFinite(r[3])?r[3]+" 核"+(it.n>1?"（每个）":""):null],
            ["内存",Number.isFinite(it.mem)?it.mem+" GB（"+(r[6]==="实测峰值"?"实测峰值":r[6]==="申请"?"申请值":"当前占用")+"）":null],
            ["已运行",it.run!=null?span(it.run):null],
            ["时限",Number.isFinite(r[8])?span(r[8])+(it.left!=null?"，还剩 "+span(it.left):""):/^@CLUSTER_TITLE@/.test(r[2]||"")?null:"无（本地进程不受时限约束）"],
            ["进度",progress],
            ["预计剩余",remaining&&!ended&&!pend?remaining+(approx?"（粗估；分阶段作业的后续阶段按已过阶段平均耗时估计）":""):null],
            ["登记",r[14]],
            [/^@CLUSTER_TITLE@/.test(r[2]||"")?"脚本 · 目录":"命令",r[16]]];
          for(const [k,v] of lines){if(v==null||v==="")continue;add(panel,"dt",null,k);add(panel,"dd",null,String(v));}
          if(track){add(panel,"dt",null,"最近一次跟踪");const dd=add(panel,"dd","ov-jtrackd");
            for(const ln of track.split("\n"))add(dd,"div",/^问题：|，发现 \d+ 个问题/.test(ln)?"ov-bad":ln?null:"ov-jtgap",ln||" ");}
          else if(/^(@CLUSTER_TITLE@|@SERVER@|@WSLHOST@|@CONTROL@)/.test(r[2]||"")&&!ended&&!pend){add(panel,"dt",null,"最近一次跟踪");add(panel,"dd","ov-muted","没有跟踪窗口在跟这个作业（跟踪名单：@TRACK_LIST@）");}
        };
        dc.addEventListener("click",toggle);
    };
    for(const g of keys){
      const list=mine.filter(it=>gOf(it)===g).sort(cmp);
      if(!list.length)continue;
      if(!headed){headed=true;jhead(jb);}
      const cnt=list.reduce((a,it)=>a+it.n,0),running=list.filter(it=>it.r[11]==="运行").reduce((a,it)=>a+it.n,0);
      sub(jb,g+" · "+cnt+(running&&running!==cnt?"（运行 "+running+"）":""));
      for(const it of list)jrow(it,jb);
    }
    if(lefts.length){
      // Registrations without a live job (ended, or only registered with no process): folded, so they do not push the running jobs down.
      const ld=add(jb,"details","ov-jfails ov-jothers");if(window.__ovLeftOpen)ld.open=true;ld.addEventListener("toggle",()=>{window.__ovLeftOpen=ld.open;});
      add(ld,"summary","ov-bad","登记残留 "+lefts.reduce((a,it)=>a+it.n,0)+"（作业已结束或只剩登记，CORES.tsv 里的登记还没删）");
      if(!headed)jhead(ld);
      for(const it of [...lefts].sort(cmp))jrow(it,ld);
    }
    if(others.length){
      // Folded; the summary line says in short what they use on every machine.
      const od=add(jb,"details","ov-jfails ov-jothers");if(window.__ovOthersOpen)od.open=true;od.addEventListener("toggle",()=>{window.__ovOthersOpen=od.open;});
      const real=others.filter(it=>it.r[0]!=="无"),parts=[];
      for(const h of [...new Set(others.map(it=>it.plat))]){const l=real.filter(it=>it.plat===h),cores=l.reduce((a,it)=>a+(Number.isFinite(it.r[3])?it.r[3]:0),0);
        if(/^@CLUSTER_TITLE@$/i.test(h)){const pct=l.map(it=>/已用 (\d+)%/.exec(it.r[13]||"")).find(Boolean);if(pct)parts.push("@CLUSTER_TITLE@ 全集群已用 "+pct[1]+"%");}
        else parts.push(l.length?h+" 约 "+fmt(Math.round(cores))+" 核（"+l.length+" 人）":h+" 无");}
      add(od,"summary","ov-muted","其他用户的进程"+(parts.length?"："+parts.join(" · "):""));
      if(!headed)jhead(od);
      for(const it of [...real].sort(cmp))jrow(it,od);
    }
    if(helds.length){
      // Jobs we hold ourselves: folded, one line per package with what it waits for.
      const hd=add(jb,"details","ov-jfails");if(window.__ovHeldOpen)hd.open=true;hd.addEventListener("toggle",()=>{window.__ovHeldOpen=hd.open;});
      add(hd,"summary","ov-muted","我们主动暂停 "+helds.reduce((a,it)=>a+it.n,0)+"（"+helds.reduce((a,it)=>a+(+(/^其余 (\d+) 个包/.exec(it.name)||[0,1])[1]),0)+" 个包）");
      for(const it of helds){const r=it.r,row=add(hd,"div","ov-jrow ov-jfail"),nm=add(row,"span","ov-jname",it.name+(it.n>1?" × "+it.n:""));
        nm.title=[r[13],r[15]].filter(Boolean).join("\n");
        add(row,"span","ov-muted ov-jmeta",it.plat+(r[13]?" · "+r[13]:"")).title=[r[13],r[15]].filter(Boolean).join("\n");
        add(row,"span","ov-jtrack ov-jnone");
        add(row,"span","ov-jleft"+(/^在等/.test(r[19]||"")?"":" ov-muted"),(r[19]||"没有写明在等什么")+(it.run!=null?" · 已停 "+span(it.run):""));}
    }
    // Detail panel of an ended row (失败 / 主动取消): 状态说明 and 中文说明 from the two extra columns of the row, and the element ids
    // of a merged row. A payload from before those columns (rows of five cells) gets no button and renders as it always did.
    const FR=rows("@CLUSTER_TITLE@ 近期失败"),
      descOf=r=>{let v=r[6];if(typeof v==="string"&&/^=\d+$/.test(v)){const t=FR[+v.slice(1)-1];v=t?t[6]:null;}return v;},
      idsOf=r=>{const id=String(r[0]||""),m=/^(.*?)_\[(.*)\]$/.exec(id);if(!m)return [id];const out=[];for(const q of m[2].split(",")){const g=/^(\d+)-(\d+)$/.exec(q);if(g){for(let k=+g[1];k<=+g[2]&&out.length<500;k++)out.push(m[1]+"_"+k);}else if(q)out.push(m[1]+"_"+q);}return out;},
      endedDetail=(row,host,r)=>{
        if(r.length<7)return;
        const btn=add(host,"button","ov-jdbtn","详情");btn.type="button";btn.setAttribute("aria-expanded","false");btn.style.marginLeft="6px";
        let panel=null;
        btn.addEventListener("click",()=>{
          if(panel){panel.remove();panel=null;btn.setAttribute("aria-expanded","false");btn.textContent="详情";return;}
          panel=document.createElement("dl");panel.className="ov-jpanel";row.after(panel);btn.setAttribute("aria-expanded","true");btn.textContent="收起";
          const ids=idsOf(r),n=cnt(r),zhd=descOf(r);
          const lines=[["状态说明",r[5]||"未取得（这一行没有状态说明）"],["中文说明",zhd||"未填写中文说明"],
            [n>1?"元素（"+n+" 个）":"作业号",(ids.length>60?ids.slice(0,60).join(", ")+" 等 "+ids.length+" 个":ids.join(", "))]];
          for(const [k,v] of lines){add(panel,"dt",null,k);add(panel,"dd",null,String(v));}
        });
      };
    const det=add(jb,"details","ov-jfails"),sum=add(det,"summary",fails.length?"ov-bad":"ov-muted","近 24 小时失败 "+total(fails));
    if(!fails.length)add(det,"p","ov-muted ov-empty","无");
    for(const r of fails){const [id,name,state,elapsed]=r;const row=add(det,"div","ov-jrow ov-jfail");add(row,"span","ov-jname",(name||id)+(cnt(r)>1?" × "+cnt(r):""));add(row,"span","ov-muted ov-jmeta",id);add(row,"span","ov-jtrack ov-jnone");const lf=add(row,"span","ov-jleft ov-bad",state+(elapsed?" · "+elapsed:""));endedDetail(row,lf,r);}
    if(cancels.length){const cd=add(jb,"details","ov-jfails");add(cd,"summary","ov-muted","近 24 小时主动取消 "+total(cancels)+"（不算失败）");
      for(const r of cancels){const [id,name,state,elapsed]=r;const row=add(cd,"div","ov-jrow ov-jfail");add(row,"span","ov-jname",(name||id)+(cnt(r)>1?" × "+cnt(r):""));add(row,"span","ov-muted ov-jmeta",id);add(row,"span","ov-jtrack ov-jnone");const lf=add(row,"span","ov-jleft ov-muted","已取消"+(elapsed?" · "+elapsed:""));endedDetail(row,lf,r);}}
    {const dd=add(jb,"details","ov-jfails");add(dd,"summary",dones.length?"ov-ok":"ov-muted","近 24 小时成功完成 "+total(dones));
      if(!dones.length)add(dd,"p","ov-muted ov-empty","无");
      const byName=new Map();for(const r of dones){const k=r[1]||r[0];if(!byName.has(k))byName.set(k,[]);byName.get(k).push(r);}
      for(const [name,list] of byName){const row=add(dd,"div","ov-jrow ov-jfail");add(row,"span","ov-jname",name+(total(list)>1?" × "+total(list):""));
        const ids=list.map(r=>r[0]);const m=add(row,"span","ov-muted ov-jmeta",ids.length>3?ids.slice(0,3).join("、")+" 等":ids.join("、"));m.title=ids.join("、");
        add(row,"span","ov-jtrack ov-jnone");const long=Math.max(...list.map(r=>dur(r[3])??0));add(row,"span","ov-jleft ov-ok","完成"+(long?" · 最长 "+span(long):""));}}
    {const IR=rows("问题登记");if(IR.length){
      // Issue register: counts and the oldest unsolved entries, folded.
      const xd=add(jb,"details","ov-jfails");if(window.__ovIssuesOpen)xd.open=true;xd.addEventListener("toggle",()=>{window.__ovIssuesOpen=xd.open;});
      add(xd,"summary","ov-muted","问题登记："+(IR[0][4]||""));
      for(const r of IR.slice(1)){const row=add(xd,"div","ov-jrow ov-jfail");
        add(row,"span","ov-jname",r[4]).title=r[4];
        add(row,"span","ov-muted ov-jmeta",r[0]+" · "+r[3]+" 发现");
        add(row,"span","ov-jtrack ov-jnone");
        add(row,"span","ov-jleft"+(/数字|中断/.test(r[2]||"")?" ov-bad":" ov-muted"),r[1]+" · "+r[2]);}}}
    jc.dataset.jg=jGroup;
    fitCols(jc,{key:"ovJobCols2",n:11,fixed:{0:8,10:40},hide:()=>jGroup==="plat"?3:2,shrink:[[1,90],[3,36],[8,36],[7,52]],grow:1,wideGrow:10,wide:()=>matchMedia("(min-width:901px)").matches&&!!jc.parentElement?.lastElementChild?.matches(".ov-folded,.ov-closed")&&!jc.matches(".ov-folded,.ov-closed"),row:".ov-jr",head:".ov-jhead",cssVar:"--jcols",hook:"__ovJobApply",fresh:true});
  };
  jrender();
  // windows
  const wc=card(jw,"窗口");foldable(wc,"wins");
  const count=st=>all.filter(w=>w.state===st).length;
  const nCmd=all.filter(w=>w.state==="WORKING"&&w.work_kind==="等命令中").length;
  const cardOf=new Map(rows("本地 GPU").map(r=>[/^(\S+) 的模型（@SERVER_GPU@-\d+）/.exec(String(r[4]||""))?.[1],String(r[1]).split(" ")[0]]).filter(x=>x[0]));
  const asleep=new Set(rows("本地 GPU").map(r=>/^(\S+) 的模型（@SERVER_GPU@-\d+）休眠中/.exec(String(r[4]||""))).filter(Boolean).map(m=>m[1]));
  const taken=new Map(rows("本地 GPU").map(r=>{const s=String(r[4]||""),w=/^(\S+) 的模型（@SERVER_GPU@-\d+）/.exec(s),o=/其他用户 (\S+) 在用/.exec(s);return w&&o?[w[1],{user:o[1],gpu:String(r[1]).split(" ")[0]}]:null;}).filter(Boolean));
  const wline=chips(wc,[["工作中 "+count("WORKING"),"ov-ok"],...(nCmd?[["其中等命令 "+nCmd,"ov-cmdchip"]]:[]),["空闲 "+count("IDLE")],["需处理 "+all.filter(w=>w.attention).length,all.some(w=>w.attention)?"ov-bad":null],["已退出 "+count("EXITED"),count("EXITED")?"ov-bad":null],["共 "+all.length],...(HG.length?[["集合子窗口 "+HG.reduce((a,g)=>a+g.rows.length,0)+"（活跃 "+HG.reduce((a,g)=>a+g.rows.filter(r=>r[5]==="WORKING").length,0)+"）"]]:[])]);
  let sortKey="recent";try{if(localStorage.getItem("ovWinSort")==="name")sortKey="name";}catch(e){}
  const sel=add(wline,"select","ov-wsort");sel.title="窗口排序方式（每组内排序）";sel.setAttribute("aria-label","窗口排序");
  for(const [v,t] of [["recent","排序：最近激活"],["name","排序：按名称"]]){const o=add(sel,"option",null,t);o.value=v;}
  sel.value=sortKey;
  sel.addEventListener("change",()=>{sortKey=sel.value;try{localStorage.setItem("ovWinSort",sortKey);}catch(e){}render();});
  const kinds=[["Claude",/^claude/i],["Codex",/^codex/i],["Gemini",/^gemini/i],["本地模型",/^(27b|mm[_-]?\d|ds[_-]?\d|local|qwen|opencode|api)/i],["Cursor",/^cursor/i]];
  const kindOf=w=>(kinds.find(([,re])=>re.test(w.window))||["服务与其他"])[0];
  const order={WORKING:0,SERVICE:1,IDLE:2,UNKNOWN:3,EXITED:4};
  const byName=(x,y)=>String(x.window).localeCompare(String(y.window),undefined,{numeric:true});
  // Most recently active first: working windows by how recently they started, then idle ones by how recently they stopped.
  const ago=w=>(w.state==="WORKING"||w.state==="IDLE")&&Number.isFinite(w.idle_seconds)?w.idle_seconds:Infinity;
  const byRecent=(x,y)=>(order[x.state]??5)-(order[y.state]??5)||ago(x)-ago(y)||byName(x,y);
  const wb=add(wc,"div","ov-wbody");
  const render=()=>{
  wb.replaceChildren();
  // Each kind folds on its own; a folded kind keeps one line of state counts. Kept per browser.
  const shutKey=k=>"ovWinKindShut:"+k,isShut=k=>{try{return localStorage.getItem(shutKey(k))==="1";}catch(e){return false;}};
  const kindList=[...kinds.map(k=>k[0]),"服务与其他"].map(kind=>[kind,all.filter(w=>kindOf(w)===kind).sort(sortKey==="name"?byName:byRecent)]).filter(([,l])=>l.length);
  const ensureHead=()=>{if(wb.querySelector(".ov-whead"))return;const h=add(wb,"div","ov-wrow ov-whead");for(const [c,t] of [["",""],["","窗口"],["ov-wplat","平台"],["ov-wmodel","模型"],["ov-weff","Effort"],["ov-wctx","上下文"],["ov-wnum","已用 / 压缩线"],["ov-widle","时长"]])add(h,"span",c,t);h.firstChild.style.background="none";h.title="斜体灰色的数字：分母是上下文上限（该模型的自动压缩线未知）";};
  const wrow=w=>{
      const row=add(wb,"div","ov-wrow");
      const mfull=w.tool_model&&w.tool_model!=="n/a"?w.tool_model:"",em=mfull.match(/^(.*?)\s+(minimal|low|medium|high|xhigh|max|ultra)$/i);
      const mname=em?em[1]:mfull,effort=em?em[2].toLowerCase():(mfull?"N/A":"");
      const wcmd=w.state==="WORKING"&&w.work_kind==="等命令中";
      const dot=add(row,"span","ov-wdot ov-w-"+(wcmd?"cmd":String(w.state||"UNKNOWN").toLowerCase()));dot.title=w.state==="WORKING"&&w.work_kind?w.work_kind:states[w.state]||w.state||"";
      const wn=add(row,"span","ov-wname",w.window);
      if(asleep.has(w.window))dot.title+="（模型已从 GPU 显存卸出：闲置 15 分钟自动卸出，下次请求时自动加载）";
      if(taken.has(w.window)){const t=taken.get(w.window);wn.title=w.window+" · 它的卡（GPU "+t.gpu+"）其他用户 "+t.user+" 也在用：派活时先用没有他人占用的卡，不够时照常使用";}
      if(w.attention){dot.className="ov-wdot ov-w-attn";dot.title="需处理："+w.attention;wn.title=w.window+" · 需处理："+w.attention;}
      const hs=String(w.host||""),hl=hs.toLowerCase(),gpu=(hs.match(/(?:GPU|@SERVER_GPU@)[\s-]*(\d+)/i)||[])[1];
      const plat=/@SERVER@/.test(hl)?"@SERVER@":/@WSLHOST@/.test(hl)?"@WSLHOST@":"@CONTROL@";
      const cloud=w._cloud||(/^claude/i.test(w.window)?"Anthropic 云端":/^codex/i.test(w.window)?"OpenAI 云端":/^gemini/i.test(w.window)?"Google 云端":/^cursor/i.test(w.window)?"Cursor 云端":"");
      const pl=add(row,"span","ov-wplat"+(hs&&!cloud?"":" ov-muted"),plat);
      pl.title=cloud?"模型推理："+cloud:hs?"模型推理："+plat+" · "+(/@SERVER_GPU@/i.test(hs)?"@SERVER_GPU_TITLE@":/@WSLHOST@/.test(hl)?"@WSLHOST_GPU_TITLE@":"@CONTROL_GPU_TITLE@")+(cardOf.has(w.window)?" GPU "+cardOf.get(w.window)+"（看板“本地机器”里的卡号）":gpu!=null?" GPU "+gpu:"")
        :cloud?"模型推理："+cloud:"在 @CONTROL@ 上运行";
      const model=add(row,"span","ov-muted ov-wmodel",mname);model.title=[w.tool_model,w.host].filter(Boolean).join(" · ");
      add(row,"span","ov-weff"+(effort==="N/A"?" ov-muted":""),effort).title=effort==="N/A"?"该模型没有 effort 设置":"推理强度（effort）";
      const ctx=add(row,"span","ov-wctx");
      if(Number.isFinite(w.context_pct)){const t=add(ctx,"span","ov-wtrack"),f=add(t,"span","ov-wfill");f.style.width=Math.min(100,w.context_pct)+"%";f.style.background=availColor(100-w.context_pct);add(ctx,"span","ov-wpct",Math.round(w.context_pct)+"%").style.setProperty("--pctc",availColor(100-w.context_pct));ctx.title="上下文已用 "+w.context_raw;}
      const cm=String(w.context_raw||"").match(/\(([\d.]+)([kM])\/([\d.]+)([kM]) (压缩|上限)\)/),tok=(v,u)=>{const n=+v*(u==="M"?1e6:1e3);return n>=1e6?(+(n/1e6).toFixed(2))+"M":n>=1e5?Math.round(n/1e3)+"k":(+(n/1e3).toFixed(1))+"k";};
      const nums=add(row,"span","ov-wnum"+(cm&&cm[5]==="上限"?" ov-wlim":""),cm?tok(cm[1],cm[2])+" / "+tok(cm[3],cm[4]):w._used||"—");
      nums.title=cm?(cm[5]==="压缩"?"已用 / 自动压缩线":"已用 / 上下文上限（自动压缩线未知）"):w._used?"已用（这个模型的上限在状态栏里读不到）":"读不到具体用量";
      const tracked=(w.state==="WORKING"||w.state==="IDLE")&&Number.isFinite(w.idle_seconds),dur=tracked?(w.idle_seconds<60?"≤1分":span(w.idle_seconds)):null,work=w.state==="WORKING";const tcell=add(row,"span",work&&tracked?"ov-widle "+(wcmd?"ov-wcmd":"ov-wwork"):"ov-muted ov-widle",dur!=null?dur:work?(w.work_kind||"工作中"):states[w.state]||"");if(w.attention){tcell.textContent="需处理";tcell.className="ov-widle ov-wattn";}
      tcell.title=w.attention?"需处理："+w.attention+"。窗口停在对话框或额度提示上，屏幕没有变化"+(tracked&&!work?"，已停 "+(w.idle_seconds<60?"不到 1 分钟":span(w.idle_seconds)):""):tracked?(work?(wcmd?"等命令中：模型没有在生成，窗口在等它启动的命令或脚本跑完（例如跟踪脚本）。依据：这张卡的 GPU 使用率低于 10%。\n已连续工作 ":w.work_kind==="模型在生成"?"模型在生成（这张卡的 GPU 使用率不低于 10%）。\n已连续工作 ":"已连续工作 "):"已空闲 ")+(w.idle_seconds<60?"不到 1 分钟":span(w.idle_seconds))+(w.state_source&&w.state_source!=="屏幕比较"?"；依据"+w.state_source+"，精确到秒，每分钟读一次":"；依据屏幕比较：每分钟采样一次，屏幕内容有变化即算工作"):states[w.state]||"";
      if(w.idle_reason&&w.state!=="WORKING")dot.title+="\n停着的原因："+w.idle_reason+"\n（来自 @IDLE_SOURCE@，每 5 分钟判断一次）";
  };
  // herdr agent groups: one header row per workspace (Claude / Codex / AGY / 千问), folded by default; opening one
  // lists its agents with the same columns as the windows below. Kept open/closed per browser.
  for(const g of HG){
    const openKey="ovHerdrOpen:"+g.group,isOpen=(()=>{try{return localStorage.getItem(openKey)==="1";}catch(e){return false;}})();
    const cloud={Claude:"Anthropic 云端",Codex:"OpenAI 云端",AGY:"Google 云端"}[g.group]||"";
    const list=g.rows.map(([name,model,pct,used,limit,state,seconds,attention])=>({window:name,tool_model:model||g.model||"",host:cloud?"":"@CONTROL@",
      context_raw:pct==null?null:pct+"%"+(used&&limit?" ("+used+"/"+limit+" "+(g.group==="Claude"?"压缩":"上限")+")":used?" ("+used+")":""),
      context_pct:pct,state,idle_seconds:seconds,attention,state_source:"herdr 报告的状态（从看板第一次看到这个状态时开始计时）",_cloud:cloud,_used:used&&!limit?used:null}))
      .sort(sortKey==="name"?byName:byRecent);
    const busy=list.filter(w=>w.state==="WORKING").length,idle=list.filter(w=>w.state==="IDLE").length,attn=list.filter(w=>w.attention).length,unk=list.filter(w=>w.state==="UNKNOWN").length;
    const pcts=list.map(w=>w.context_pct).filter(Number.isFinite),top=pcts.length?Math.max(...pcts):null;
    const parts=["活跃 "+busy,"空闲 "+idle,attn?"需处理 "+attn:"",unk?"未判定 "+unk:"",top!=null?"上下文最高 "+top+"%":""].filter(Boolean);
    const kh=add(wb,"div","ov-sub ov-wkind ov-herdr"+(isOpen?"":" ov-wkind-shut")+(attn?" ov-wkind-bad":""));
    kh.setAttribute("role","button");kh.setAttribute("tabindex","0");kh.setAttribute("aria-expanded",String(isOpen));
    add(kh,"span","ov-wkind-name",(isOpen?"▾ ":"▸ ")+g.group+" 集合 · "+list.length+" 个");kh.appendChild(document.createTextNode("\u3000"));add(kh,"span","ov-wkind-counts",parts.join("，"));
    kh.title=(isOpen?"点击收起 ":"点击展开 ")+g.group+" 集合的子窗口（herdr 会话 @HERDR_SESSION@ 的工作区 "+g.ws+"）";
    const toggle=()=>{try{localStorage.setItem(openKey,isOpen?"0":"1");}catch(e){}render();};
    kh.addEventListener("click",toggle);kh.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();toggle();}});
    if(!isOpen)continue;
    ensureHead();
    for(const w of list)wrow(w);
  }
  for(const [kind,list] of kindList){
    const shut=isShut(kind);
    if(!shut)ensureHead();
    const busy=list.filter(w=>w.state==="WORKING").length;
    const gen=list.filter(w=>w.state==="WORKING"&&w.work_kind==="模型在生成").length,cmd=list.filter(w=>w.state==="WORKING"&&w.work_kind==="等命令中").length,rest=busy-gen-cmd;
    const nOf=st=>list.filter(w=>w.state===st).length,attn=list.filter(w=>w.attention).length;
    const parts=["活跃 "+busy+(busy&&(gen||cmd)?"（"+[gen?"模型在生成 "+gen:"",cmd?"等命令中 "+cmd:"",rest?"工作中 "+rest:""].filter(Boolean).join("，")+"）":""),
      "空闲 "+nOf("IDLE"),attn?"需处理 "+attn:"",nOf("SERVICE")?"自动服务 "+nOf("SERVICE"):"",nOf("UNKNOWN")?"未判定 "+nOf("UNKNOWN"):"",nOf("EXITED")?"已退出 "+nOf("EXITED"):""].filter(Boolean);
    // Plain block text (no native button, no flex, no ellipsis): it wraps when narrow instead of overlapping.
    const kh=add(wb,"div","ov-sub ov-wkind"+(shut?" ov-wkind-shut":"")+(attn||nOf("EXITED")?" ov-wkind-bad":""));
    kh.setAttribute("role","button");kh.setAttribute("tabindex","0");
    add(kh,"span","ov-wkind-name",(shut?"▸ ":"▾ ")+kind+" · "+list.length+" 个");kh.appendChild(document.createTextNode("\u3000"));add(kh,"span","ov-wkind-counts",parts.join("，"));
    kh.setAttribute("aria-expanded",String(!shut));kh.title=shut?"点击展开 "+kind+" 的窗口":"点击折叠 "+kind+"，只留这一行";
    const toggle=()=>{try{localStorage.setItem(shutKey(kind),shut?"0":"1");}catch(e){}render();};
    kh.addEventListener("click",toggle);kh.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();toggle();}});
    if(shut)continue;
    for(const w of list)wrow(w);
  }
  // The column header goes above every group, also when the first groups are folded.
  const head=wb.querySelector(".ov-whead");if(head&&head!==wb.firstChild)wb.insertBefore(head,wb.firstChild);
  winCols(wc);
  };
  render();
}
function winCols(wc){fitCols(wc,{key:"ovWinCols",n:8,fixed:{0:8,5:64},shrink:[[3,40]],row:".ov-wrow",head:".ov-whead",cssVar:"--wcols",hook:"__ovWinApply"});}
function fitCols(wc,o){
  const KEY=o.key,N=o.n,FIXED=o.fixed;
  const load=()=>{try{return JSON.parse(localStorage.getItem(KEY)||"{}")||{};}catch(e){return {};}};
  const save=v=>{try{localStorage.setItem(KEY,JSON.stringify(v));}catch(e){}};
  let natural=null;
  const measure=()=>{
    const w=new Array(N).fill(0),probe=document.createElement("span");
    probe.style.cssText="position:absolute;visibility:hidden;white-space:nowrap;left:-9999px;top:0";document.body.appendChild(probe);
    for(const r of wc.querySelectorAll(o.row))[...r.children].forEach((c,i)=>{if(i>=N||i in FIXED)return;const cs=getComputedStyle(c);probe.style.font=cs.font;probe.style.letterSpacing=cs.letterSpacing;probe.textContent=c.textContent;w[i]=Math.max(w[i],Math.ceil(probe.getBoundingClientRect().width)+2,+c.dataset.minw||0);});
    probe.remove();for(const i in FIXED)w[i]=FIXED[i];return w;
  };
  const apply=()=>{
    if(!wc.isConnected)return;
    if(!natural)natural=measure();
    const saved=load(),w=natural.map((x,i)=>saved[i]>0?saved[i]:x),hid=o.hide?o.hide():null;if(hid!=null)w[hid]=0;
    const cs=getComputedStyle(wc),avail=wc.clientWidth-parseFloat(cs.paddingLeft)-parseFloat(cs.paddingRight),sum=w.reduce((a,b)=>a+b,0)+6*(N-1);
    let over=sum-avail;for(const [i,min] of o.shrink){if(over<=0)break;if(saved[i]>0)continue;const cut=Math.min(over,Math.max(0,w[i]-min));w[i]-=cut;over-=cut;}const gi=o.wide&&o.wide()?o.wideGrow:o.grow;if(gi!=null&&over<0&&!(saved[gi]>0))w[gi]+=Math.floor(-over)-1;
    wc.style.setProperty(o.cssVar,w.map(x=>x+"px").join(" "));
  };
  const head=wc.querySelector(o.head);
  if(head)[...head.children].forEach((c,i)=>{
    if(i===0||i>=N)return;
    c.classList.add("ov-wresizable");const g=document.createElement("span");g.className="ov-wgrip";g.title="拖动调节列宽；双击恢复自动宽度";c.appendChild(g);
    g.addEventListener("dblclick",e=>{e.stopPropagation();const v=load();delete v[i];save(v);apply();});
    g.addEventListener("pointerdown",e=>{
      e.preventDefault();e.stopPropagation();g.setPointerCapture(e.pointerId);
      const x0=e.clientX,w0=c.getBoundingClientRect().width;
      const move=ev=>{const v=load();v[i]=Math.max(20,Math.round(w0+ev.clientX-x0));save(v);apply();};
      const up=()=>{g.removeEventListener("pointermove",move);g.removeEventListener("pointerup",up);g.removeEventListener("pointercancel",up);};
      g.addEventListener("pointermove",move);g.addEventListener("pointerup",up);g.addEventListener("pointercancel",up);
    });
  });
  requestAnimationFrame(apply);
  window[o.hook]=apply;
  window[o.hook+"Reset"]=()=>{natural=null;apply();};
  if(!window.__ovWinResize){window.__ovWinResize=true;addEventListener("resize",()=>{for(const k of ["__ovWinApply","__ovJobApply"])if(window[k])window[k]();});}
}`;

const I18N_JS = String.raw`/* Language switch (zh default, en). One dictionary + one translate function t(). Chinese output is never touched:
   English is produced by a DOM pass over text nodes and a few attributes, keeping the Chinese original of every node so the
   switch back restores it exactly. Payload free text (job descriptions) is left as it is. */
(() => {
  const KEY = "boardLang";
  const CJK = /[、-〿㐀-鿿＀-￯]/;
  const CJKG = /[\u3001-\u303f\u3400-\u9fff\uff00-\uffef]/g;
  const ATTRS = ["title", "aria-label", "data-label", "placeholder"];
  const esc = s => s.replace(/[.*+?^$\{}()|[\]\\]/g, "\\$&");

  // ---- phrases: Chinese -> English, longest match first (substring level, so payload strings compose) ----
  const PH = [
    // page chrome and section heads
    ["旧任务 / 最近登记", "Previous task / last registration"], ["当前任务依据", "Task source"], ["旧任务时间", "Previous task since"],
    ["Top Python 进程", "Top Python processes"], ["原始文本分区", "Raw text sections"], ["资源看板完整原始文本", "Full raw text of the resource board"],
    ["资源看板", "Resource Board"], ["每周额度", "Weekly quota"], ["运行概况", "Run overview"], ["作业与窗口", "Jobs and windows"],
    ["核心分配映射", "Core allocations"], ["分区状态", "Partitions"],
    ["显示方式", "Display mode"], ["展开", "Expand"], ["简化", "Simple"], ["折叠", "Collapse"],
    ["左右滑动查看全部列", "Swipe sideways to see all columns"],
    ["暂无订阅用量数据", "No subscription usage data yet"], ["暂无摘要数据", "No summary data"], ["暂无本地机器数据", "No local machine data"],
    ["无窗口记录", "No window records"],
    // quota cards
    ["样本时剩余额度", "Remaining at sample time"], ["剩余额度", "Remaining quota"], ["订阅", "Subscription"],
    ["预计耗尽", "Est. exhaustion"], ["距重置", "Until reset"], ["已到期", "Expired"], ["未知", "Unknown"],
    ["重置时约用到", "Est. at reset"], ["快照生成时样本龄 ", "Sample age at snapshot "], ["未取得采样时间", "Sample time unavailable"],
    ["快照记录的重置间隔 ", "Reset interval in snapshot "], ["采样详情", "Sample details"], ["采样 ", "Sampled "], ["美东", "ET"],
    ["样本不足", "Not enough samples"], ["本期已结束，等新读数", "Period ended, waiting for a new reading"], ["本期已结束", "Period ended"],
    ["等待新周期读数", "waiting for a reading in the new period"], ["读数过期", "Stale reading"], ["无可核实的采样时间", "No verifiable sample time"],
    ["额度已尽", "Quota used up"], ["有效样本或重置信息不足", "Not enough valid samples or reset info"], ["尚无法估计", "Cannot estimate yet"],
    ["采样区间未测得用量增长", "No usage growth measured in the sample window"], ["预计已达限", "Limit already reached (est.)"],
    ["当前速度 ", "Current rate "], ["个百分点/小时", " pp/h"], ["小于 0.01", "<0.01"], ["预测：", "forecast: "],
    ["消耗速度 ", "Burn rate "], ["（最近 24 小时的平均；本周不满 24 小时则从重置算起）", " (average of the last 24 h; if the week is under 24 h old, counted from the reset)"],
    ["；按此速度，重置会先发生。", "; at this rate the reset comes first."], ["（先重置）", " (resets first)"],
    ["按最近 24 小时平均速度（记录不足两天）", "from the average rate of the last 24 h (under two days of records)"],
    ["按最近 1 小时的速度", "from the rate of the last hour"], ["按本窗口开始以来的平均速度", "from the average rate since this window began"],
    ["按一天各钟点的用量节奏", "from the usage pattern by hour of day"], ["天记录，越近权重越大", "d of records, newer weighted more"],
    ["最近 24 小时用量是节奏的 ", "the last 24 h of usage is "], [" 倍", "x the pattern"],
    ["用量曲线", " usage curve"], ["暂无曲线", "no curve yet"], ["未开始计时", "not started"], ["没有读数", "no reading"],
    ["本周", "week"], ["5小时", "5h"], ["周", "wk"],
    ["Google · 剩余额度", "Google · Remaining quota"], ["显示 Claude 组", "Show Claude group"], ["隐藏 Claude 组", "Hide Claude group"],
    ["把 Claude 组也显示出来（Google 卡片恢复为大卡片）", "Show the Claude group too (the Google card goes back to the large card)"],
    ["只显示 Gemini 组，Google 卡片变成和 Claude、Codex 一样的小卡片，三张并排", "Show only the Gemini group; the Google card becomes a small card like Claude and Codex, three side by side"],
    ["显示 5 小时", "Show 5 h"], ["隐藏 5 小时曲线，只留本周曲线并占满宽度", "Hide the 5 h curves; keep only the weekly curve at full width"], ["隐藏 5 小时", "Hide 5 h"],
    ["把 5 小时曲线也显示出来", "Show the 5 h curves too"],
    [" 组：5 小时剩余 ", " group: 5 h left "], ["，本周剩余 ", ", week left "], ["（外圈 5 小时，内圈本周）", " (outer ring 5 h, inner ring week)"],
    [" 组", " group"], ["读不到", "No reading"], ["本期已结束，等新读数", "Period ended, waiting for a new reading"], ["重置时间未知", "Reset time unknown"],
    ["用不完", "Won't run out"], ["已达限", "limit reached"],
    ["读数来自 agy 命令行的 /usage（整数百分比）；同一组里的模型共用本周和 5 小时两个额度。", "Readings come from the agy command-line /usage (integer percent); models in one group share the weekly and the 5 h quota."],
        // generic words
    ["运行中作业", "Running jobs"], ["最长排队", "Longest pending"], ["近6小时失败", "Failures in the last 6 h"],
    ["已运行 / 时限", "Elapsed / limit"], ["已运行", "Elapsed"], ["时限", "Time limit"], ["距时限", "To limit"],
    ["已用 / 自动压缩线", "Used / auto-compact line"], ["已用 / 上下文上限（自动压缩线未知）", "Used / context limit (auto-compact line unknown)"],
    ["已用 / 压缩线", "Used / compact line"], ["斜体灰色的数字：分母是上下文上限（该模型的自动压缩线未知）", "Gray italic numbers: the denominator is the context limit (this model's auto-compact line is unknown)"],
    ["上下文已用 ", "Context used "], ["上限", "limit"], ["压缩", "compact"], ["读不到具体用量", "Usage unavailable"],
    ["上下文降序", "Context desc"], ["上下文", "Context"], ["时长", "Duration"], ["模型", "Model"], ["窗口", "Window"], ["平台", "Platform"],
    ["机器", "Machine"], ["核心", "Cores"], ["核号", "Cores"], ["节点", "Node"], ["进程详情", "Details"], ["进程", "Process"], ["作业号", "Job ID"],
    ["作业", "Job"], ["类型", "Type"], ["状态说明：", "Status note: "], ["状态说明", "Status note"], ["状态", "State"], ["进度", "Progress"],
    ["预计剩余", "Est. remaining"], ["剩余", "Left"], ["详情", "Details"], ["收起", "Hide"], ["命令", "Command"], ["登记", "Registration"],
    ["脚本 · 目录", "Script · directory"], ["脚本", "Script"], ["仿真", "Simulation"], ["测试", "Test"], ["仅登记，没有进程", "Registered only, no process"], ["仅登记", "Registered only"],
    ["登记残留", "Stale registration"], ["未登记", "Unregistered"], ["其他用户的进程", "Other users' processes"], ["别人在用多少", "In use by others"], ["没有写明在等什么", "Reason not written down"], ["我们课题组", "Our group"], ["整个集群", "Whole cluster"], ["没有其他用户在跑程序", "No other user is running anything"], ["未取得", "Not read"], ["其他用户", "Other users"], ["其他", "Other"],
    ["服务与其他", "Services and other"], ["本地模型", "Local models"], ["服务", "Service"], ["常驻服务", "Resident service"],
    ["中文说明", "Description (zh)"], ["未填写中文说明", "Description not filled in"],
    ["未填写。启动任务的人可以在 @BOARD_DIR_SHOWN@/JOB_DESC_zh.tsv 里补一行。", "Not filled in. Whoever starts the task can add a line in @BOARD_DIR_SHOWN@/JOB_DESC_zh.tsv."],
    ["最近一次跟踪", "Latest tracking"], ["元素（", "Elements ("],
    ["没有跟踪窗口在跟这个作业（跟踪名单：", "No tracking window follows this job (tracking list: "],
    ["跟踪窗口发现问题，点开看“最近一次跟踪”", "The tracking window found problems; open to see \"Latest tracking\""],
    ["待核实", "To be verified"], ["无窗口", "No window"],
    // windows card
    ["其中等命令 ", "of which waiting for command "], ["需处理 ", "Needs attention "], ["需处理：", "Needs attention: "], ["需处理", "Needs attention"],
    ["工作中", "Working"], ["空闲 ", "Idle "], ["已退出 ", "Exited "], ["自动服务 ", "Service "], ["未判定 ", "Undetermined "], ["共 ", "Total "],
    ["活跃 ", "Active "], ["模型在生成 ", "generating "], ["等命令中 ", "waiting for command "],
    ["模型在生成", "Model generating"], ["等命令中", "Waiting for command"],
    ["工作中", "Working"], ["空闲", "Idle"], ["自动服务", "Service"], ["已退出", "Exited"], ["未判定", "Undetermined"], ["运行中", "Running"],
    ["默认", "Default"], ["全部", "All"], ["空闲时间降序", "Idle desc"], ["空闲时间升序", "Idle asc"], ["窗口名", "Name A-Z"],
    ["排序：最近激活", "Sort: most recently active"], ["排序：按名称", "Sort: by name"], ["排序：最近启动", "Sort: most recently started"], ["排序：距时限", "Sort: time to limit"],
    ["分组：按平台", "Group: by platform"], ["分组：按类型", "Group: by type"], ["窗口排序方式（每组内排序）", "Window sort order (within each group)"],
    ["窗口排序", "Window sort"], ["作业排序方式（每组内排序）", "Job sort order (within each group)"], ["作业分组方式", "Job grouping"],
    ["点击展开 ", "Click to expand "], [" 的窗口", " windows"], ["点击折叠 ", "Click to collapse "], ["，只留这一行", ", keep only this line"],
    ["拖动调节列宽；双击恢复自动宽度", "Drag to resize the column; double-click to restore automatic width"],
    ["该模型没有 effort 设置", "This model has no effort setting"], ["推理强度（effort）", "Reasoning effort"],
    ["模型推理：", "Model inference: "], ["Anthropic 云端", "Anthropic cloud"], ["OpenAI 云端", "OpenAI cloud"], ["Google 云端", "Google cloud"], ["Cursor 云端", "Cursor cloud"],
    ["在 @CONTROL@ 上运行", "Runs on @CONTROL@"], ["（看板“本地机器”里的卡号）", " (card number as in the board's Local machines section)"],
    ["（模型已从 GPU 显存卸出：闲置 15 分钟自动卸出，下次请求时自动加载）", " (model unloaded from GPU memory: unloaded automatically after 15 min idle, reloaded at the next request)"],
    ["停着的原因：", "Reason it is stopped: "], ["（来自 @IDLE_SOURCE@，每 5 分钟判断一次）", "(from @IDLE_SOURCE@, judged every 5 min)"],
    ["。窗口停在对话框或额度提示上，屏幕没有变化", ". The window is stuck on a dialog or a quota notice and the screen has not changed"], ["，已停 ", ", stopped for "],
    ["等命令中：模型没有在生成，窗口在等它启动的命令或脚本跑完（例如跟踪脚本）。依据：这张卡的 GPU 使用率低于 10%。", "Waiting for a command: the model is not generating; the window waits for a command or script it started (for example a tracking script) to finish. Basis: this card's GPU utilization is below 10%."],
    ["模型在生成（这张卡的 GPU 使用率不低于 10%）。", "Model generating (this card's GPU utilization is at least 10%)."],
    ["已连续工作 ", "Working continuously for "], ["已空闲 ", "Idle for "], ["不到 1 分钟", "<1 min"],
    ["；依据屏幕比较：每分钟采样一次，屏幕内容有变化即算工作", "; basis: screen comparison, sampled once a minute, any screen change counts as work"],
    ["，精确到秒，每分钟读一次", ", exact to the second, read once a minute"], ["；依据", "; basis: "],
    ["工具钩子 + agy 后台命令", "tool hook + agy background command"], ["工具钩子 + Codex 会话日志", "tool hook + Codex session log"], ["工具钩子 + Claude 状态文件", "tool hook + Claude status file"],
    ["工具钩子即时记录", "tool hook (instant record)"], ["Claude 会话状态文件", "Claude session status file"], ["Codex 会话日志", "Codex session log"],
    ["opencode 会话记录", "opencode session record"], ["OpenCode 会话记录", "OpenCode session record"], ["屏幕比较", "screen comparison"],
    ["额度用完", "quota used up"], ["等待选择模型", "waiting for a model choice"], ["等待确认", "waiting for confirmation"], ["未识别的画面（看不到空输入框）", "unrecognized screen (no empty input box visible)"],
    ["在等作业或别的窗口", "waiting for a job or another window"], ["已交付，等下一步", "delivered, waiting for the next step"], ["卡住或等人决定", "stuck or waiting for a human decision"],
    ["还有没做完的事或未读消息", "unfinished work or unread messages"], ["看不出原因", "reason unclear"], ["4B 判断", "4B judgment"], ["任务登记为 WAIT", "task registered as WAIT"],
    ["有未读消息", "unread messages"], ["在等 @COORDINATOR@ 回复", "waiting for a @COORDINATOR@ reply"], ["已自动催一次", "nudged once automatically"], ["已叫醒 @COORDINATOR@", "@COORDINATOR@ woken"],
    ["已叫醒过 @COORDINATOR@", "@COORDINATOR@ already woken"], ["催过一次，等间隔", "nudged once, waiting out the gap"], ["影子模式：本会催一次", "shadow mode: would nudge once"], ["规则判断", "rule judgment"],
    ["，把握 ", ", confidence "], ["本次观察到 ", "Observed "], [" 个窗口", " windows this time"],
    ["资源采集 ", "Resources sampled "], ["窗口观察 ", "Windows observed "],
    ["上下文已用 ", "Context used "],
    // cluster / resources
    ["@CLUSTER_TITLE@ 资源 · 空闲 / 总量", "@CLUSTER_TITLE@ resources · free / total"], ["@CLUSTER_TITLE@ 分区 CPU、内存与 GPU", "@CLUSTER_TITLE@ partitions: CPU, memory and GPU"],
    ["CPU 分配/空闲", "CPU alloc / idle"], ["@CLUSTER_TITLE@ GPU 分区显存门槛表", "@CLUSTER_TITLE@ GPU partition VRAM threshold table"],
    ["@CLUSTER_TITLE@ GPU · 各显存门槛的空闲卡 / 总卡数", "@CLUSTER_TITLE@ GPU · free / total cards per VRAM threshold"],
    ["内存报告覆盖 · ", "Memory report coverage · "], ["本次未取得 GPU 门槛数据", "No GPU threshold data in this sample"],
    ["GPU 显存覆盖 · ", "GPU VRAM coverage · "], [" 张整卡的标称容量已核实。", " whole cards have verified nominal capacity. "],
    ["空闲卡数包含所有整卡。", "Free-card counts include all whole cards. "], ["显存占比仅使用已核实卡的容量。", "VRAM shares use only the capacity of verified cards."],
    ["同一卡可以被多个门槛或分区计入。— 表示该组合没有读数。", "One card can count under several thresholds or partitions. — means that combination has no reading."],
    ["分区汇总", "Partition total"], ["分区", "Partition"], ["资源", "Resource"], ["空闲 GPU 卡", "Free GPU cards"], ["空闲显存（GB）", "Free VRAM (GB)"],
    ["CPU（核）", "CPU (cores)"], ["内存（GB）", "Memory (GB)"], ["空闲 CPU", "Idle CPU"], ["可用内存", "Available memory"], ["内存", "Memory"],
    ["无 GPU", "No GPU"], ["显存未核实", "VRAM unverified"], ["无读数", "No reading"], ["已核实 ", "verified "], ["无样本", "no samples"],
    ["立即", "now"], ["不可", "No"], ["预计等待", "Est. wait"], ["排队位置", "Queue position"], ["最久排队", "Longest queued"], ["最久排队 —", "Longest queued —"],
    ["short 可用", "short available"], ["已占用", "in use"], ["份额 ", "Share "], ["（组 ", " (group "],
    ["运行 ", "Running "], ["真正排队 ", "Really queued "], ["等前置作业 ", "Waiting for a job "], ["我们主动暂停 ", "Held by us "], ["排队 ", "Queued "], ["等待 ", "Waiting "], ["暂停 ", "Held "], ["登记残留 ", "Stale registrations "],
    ["空闲", "Idle"], ["排队", "Queued"], ["等待", "Waiting"], ["运行", "Running"],
    ["本地机器 · CPU、内存与逐卡显存", "Local machines · CPU, memory and per-card VRAM"], ["GPU 可用显存 GB", "GPU free VRAM GB"], ["GPU 清单及显存未取得", "GPU list and VRAM unavailable"],
    ["磁盘空间 · 可用 / 总量", "Disk space · free / total"], ["低于 50 GB 警戒线", "Below the 50 GB floor"], ["低于 50 GB", "Below 50 GB"], [" 磁盘 ", " disk "],
    ["：可用 ", ": free "], [" / 总量 ", " / total "], ["可用显存", "free VRAM"], ["未取得", "unavailable"], ["显存类", "VRAM classes"], ["显存", "VRAM"],
    ["休眠", "asleep"], ["模型休眠中：本地模型服务闲置 15 分钟后自动把模型卸出显存，下次有请求时自动重新加载（第一次回应会慢几十秒）。显存空着是因为休眠，不是服务坏了。", "Model asleep: the local model service unloads the model from VRAM after 15 min idle and reloads it at the next request (the first reply is tens of seconds slower). The VRAM is empty because the model is asleep, not because the service is broken."],
    ["模型休眠中", "model asleep"], ["模型已加载", "model loaded"], ["使用率 ", "Utilization "], ["其他用户 ", "other user "], [" 在用", " is using it"],
    ["也在用这张卡：派活时先用没有他人占用的卡，不够时照常使用这张卡。", "is also using this card: when dispatching, use cards no one else is using first, and use this card as usual when they run out."],
    ["也在用这张卡：派活时先用没有他人占用的卡，不够时照常使用", "is also using this card: when dispatching, use cards no one else is using first, and use it as usual when they run out"],
    ["它的卡（GPU ", "its card (GPU "], ["）其他用户 ", ") other user "],
    ["本机其他用户的进程，不属于本项目，也不计入运行数；用 GPU ", "A process of another user on this machine; not part of this project and not counted as running; uses GPU "],
    ["本机其他用户的进程，不是本项目的作业，不计入运行数", "A process of another user on this machine; not a job of this project and not counted as running"],
    ["可提交 ", "Submittable "], ["（排队系统已分出 ", " (queue system has allocated "],
    ["空闲 CPU = 此刻没在计算的核（实测）：", "Idle CPU = cores not computing right now (measured): "],
    ["可提交 = 排队系统还能分给新作业的核：", "Submittable = cores the queue system can still give new jobs: "],
    ["正在跑的作业占着核却不一定在用，所以两个数可能差很多；能不能再提交作业看“可提交”。", "Running jobs hold cores they may not be using, so the two numbers can differ a lot; whether more jobs can be submitted is shown by \"Submittable\"."],
    ["这一分钟没采到（多为机器过载超时），显示的是 ", "Not sampled this minute (usually machine overload timeout); showing data from "], [" 分钟前的数据；", " min ago; "],
    ["采集失败", "collection failed"], ["主机采集失败", "host collection failed"], ["未取得完整数据", "incomplete data"], ["（进程扫描不完整）", " (process scan incomplete)"],
    ["；阵列同步中 ", "; array syncing "], ["，约 ", ", about "], ["后完成", " left"], ["阵列同步中 ", "array syncing "], ["同步中 ", "Syncing "],
    ["RAID 阵列初始同步中 ", "RAID array initial sync "], ["；同步期间可以正常读写，速度略慢", "; reads and writes work during the sync, a little slower"],
    ["正常", "normal"], ["未注册忙碌核心: ", "Unregistered busy cores: "], ["/work 存储空间", "/work storage"],
    ["已核实整卡显存 GB", "Verified whole-card VRAM GB"], ["整卡总数", "Whole cards total"], ["空闲整卡", "Free whole cards"],
    // jobs
    ["作业清单还没有采到（下一次刷新后出现）", "The job list has not been collected yet (appears after the next refresh)"], ["没有运行或排队的作业", "No running or queued jobs"],
    ["字号", "Font"], ["作业卡文字大小（%）：点上下箭头每次调 1%，也可以直接输入", "Job card text size (%): arrows change it by 1% per click, or type a value"], ["作业卡文字大小百分比", "Job card text size percent"],
    ["未绑核", "unpinned"], ["核/个", " cores each"], ["（每个）", " (each)"], ["/个", "/each"],
    ["已结束（只剩登记）", "Ended (registration only)"], ["已结束（登记的核上已经没有进程，登记没删）", "Ended (no process left on the registered cores; the registration was not removed)"],
    ["已结束", "Ended"], ["常驻服务，运行中", "Resident service, running"], ["等待前置作业结束", "Waiting for prerequisite jobs to finish"], ["排队等资源", "Queued for resources"], ["我们主动暂停，放行后才排队", "Held by us; it joins the queue when released"], ["被我们主动暂停", " is held by us"], ["我们主动暂停", "Held by us"], ["已暂停", "Held"], ["真正排队 = 在等资源或等前置作业；我们主动暂停 = 我们自己按住、放行后才参加排队", "Really queued = waiting for resources or for an earlier job; held by us = we hold it, it joins the queue when released"], ["，已等 ", ", waited "],
    ["登记的核上已经没有进程：任务已结束，登记没删", "No process is left on the registered cores: the task has ended but the registration was not removed"],
    ["没走排队系统、直接绑核启动，CORES.tsv 里也没有登记", "Started directly on pinned cores, not through the queue system, and not registered in CORES.tsv"],
    ["由本机排队系统（Slurm）分配核，不需要登记", "Cores assigned by this machine's queue system (Slurm); no registration needed"], ["常驻服务，不需要登记", "Resident service; no registration needed"],
    ["排队系统", "queue system"], ["调度器", "scheduler"],
    ["每个作业分到 ", "Each job gets "], [" 核；节点 ", " cores; node "], ["登记的核号：", "Registered cores: "], ["（已经没有进程）", " (no process left)"],
    ["正在用的核号：未采到", "Cores in use: not sampled"], ["正在用的核号：", "Cores in use: "], ["（每分钟采样一次；进程不绑核，会在核之间移动）", " (sampled once a minute; processes are not pinned and move between cores)"],
    ["此刻在忙 ", "Busy right now: "], ["，Slurm 记账 ", ", Slurm accounting "], ["Slurm 记账的核号：", "Slurm accounted cores: "],
    ["（各作业可以共享核，这只是记账，不限制进程跑在哪里）", " (jobs can share cores; this is accounting only and does not limit where processes run)"],
    ["作业实测峰值内存（sstat）", "Measured peak memory of the job (sstat)"], ["作业申请的内存（实测还没取到）", "Memory requested by the job (no measurement yet)"],
    ["进程当前占用的内存（RSS，含子进程）", "Memory currently used by the process (RSS, including child processes)"], ["，取各元素最大", ", maximum over the elements"],
    ["（取最久的一个）", " (the longest one)"], ["（当前占用）", " (current use)"], ["（实测峰值）", " (measured peak)"], ["（申请值）", " (requested)"],
    ["未知（这个作业没有可读的运行记录）", "Unknown (this job has no readable run record)"],
    ["（这个作业没有写进度：不是标准仿真运行、不是数组，也没有写进度文件）", "(This job writes no progress: not a standard simulation run, not an array, and no progress file)"],
    ["粗估：按已用时间和已完成的比例推算，离算完还剩 ", "Rough estimate: from elapsed time and the fraction done; time left to finish "], ["；分阶段的作业，后面每个阶段按已经走过的阶段平均耗时估计", "; for staged jobs, each later stage is estimated from the average time of the stages already done"],
    ["按最近几个时隙的速度估算，离算完还剩 ", "Estimated from the speed of the last few slots; time left to finish "],
    ["（粗估；分阶段作业的后续阶段按已过阶段平均耗时估计）", " (rough; later stages of staged jobs are estimated from the average time of stages already done)"],
    ["离 Slurm 时限还剩 ", "Time left before the Slurm limit: "], ["（时限到了作业会被强制结束；这不是离算完还剩多久）", " (the job is killed when the limit is reached; this is not the time left to finish)"],
    ["本地进程没有时限", "A local process has no time limit"], ["无（本地进程不受时限约束）", "None (local processes have no time limit)"], ["，还剩 ", ", left "],
    ["（这个作业没有写进度", "(This job writes no progress"],
    ["等 ", " and "],
    ["最近 24 小时", "last 24 h"],
    ["（不算失败）", " (not counted as failures)"], ["已取消", "Cancelled"], ["完成", "Completed"], [" · 最长 ", " · longest "],
    ["无", "None"], ["（作业已结束或只剩登记，CORES.tsv 里的登记还没删）", " (job ended or only the registration is left; the CORES.tsv entry has not been removed)"],
    ["状态说明", "Status note"], ["未填写", "Not filled in"],
    ["作业 ", "job "], ["个进程", " processes"],
    ["Slurm 作业 ", "Slurm job "], ["Slurm 数组 ", "Slurm array "], [" · 登记人 ", " · registered by "], [" · 登记时间 ", " · registered at "], [" · 目录 ", " · directory "],
    ["排队原因 ", "Queue reason "], ["目录 ", "directory "],
    ["等资源（空闲核、内存或显卡不够，或已到本机核数上限）", "Waiting for resources (not enough free cores, memory or GPU, or the machine's core limit reached)"],
    ["等资源，前面还有优先级更高的作业", "Waiting for resources; jobs with higher priority are ahead"], ["数组同时运行数到了上限", "Array concurrency limit reached"],
    ["还没到指定的开始时间", "Start time not reached yet"], ["需要的节点暂不可用", "Required nodes temporarily unavailable"], ["QOS 每人作业数到了上限", "QOS per-user job limit reached"],
    ["QOS 每人核数到了上限", "QOS per-user core limit reached"], ["时限超过分区上限", "Time limit exceeds the partition limit"], ["被提交者暂停", "Held by the submitter"],
    ["被管理员暂停", "Held by an administrator"], ["刚提交，调度器还没排到", "Just submitted, not yet scheduled"], ["组配额到了上限（", "Group quota limit reached ("],
    ["全部成功结束", " all finished successfully"], ["对应子任务成功结束", "matching subtask finished successfully"], ["同名作业结束", "same-name job finished"], ["前置作业", "prerequisite jobs"],
    ["成功结束", " finished successfully"], ["失败结束", " failed"],
    // job status notes and tracking
    ["作业失败，退出码未记录", "Job failed, exit code not recorded"], ["作业失败，退出码 ", "Job failed, exit code "], ["，被信号 ", ", killed by signal "], ["终止", ""],
    ["已取消，取消者原因未记录", "Cancelled, canceller's reason not recorded"], ["被本人取消（scancel）", "Cancelled by the owner (scancel)"], ["被用户 uid ", "Cancelled by user uid "], [" 取消", ""],
    ["超过时限被终止", "Killed for exceeding the time limit"], ["内存不足被终止", "Killed for running out of memory"], ["被更高优先级作业抢占", "Preempted by a higher-priority job"], ["所在节点故障", "Node failure"],
    ["已结束，成败未核实（本地无记账）", "Ended, outcome unverified (no local accounting)"], ["本地机器无记账，成败未核实", "No accounting on local machines; outcome unverified"],
    ["；结束 ", "; ended "], ["；已运行 ", "; ran "], ["；最后进度未记录", "; last progress not recorded"], ["最后进度未记录", "last progress not recorded"],
    ["推进中：上次 ", "Advancing: last "], ["推进中", "Advancing"], ["；进度文件", "; progress file"], ["进度文件 ", "Progress file "], ["进度文件", "Progress file"],
    ["刚刚更新", " just updated"], ["（刚刚）", "(just now)"], ["刚刚", "just now"], ["更新", " updated"],
    ["进入第 ", "Entered stage "], [" 阶段，进度重新计数", ", progress counter restarted"], ["第 ", "Stage "], [" 阶段", " stage"],
    ["未写进度文件（不是排队系统作业），无进度与剩余时间", "No progress file written (not a queue-system job), no progress or time left"], ["未写进度文件，无进度与剩余时间", "No progress file written, no progress or time left"],
    ["未写进度文件", "no progress file written"], ["核登记残留：未见对应进程或作业", "Stale core registration: no matching process or job"], ["只有核登记，未见对应进程", "Only a core registration, no matching process"],
    ["个按数组计数", " counted by array"], ["个未写进度文件", " without a progress file"], ["个推进中", " advancing"], ["个进度文件超 30 分钟未更新", " with progress file not updated for over 30 min"],
    ["超 30 分钟无增加", "no gain for over 30 min"], ["进度文件超 30 分钟未更新", "progress file not updated for over 30 min"], ["进度文件已完成", "progress file marked done"],
    ["进度文件标失败", "progress file marked failed"], ["按数组计数", "counted by array"], ["刚开始跟踪", "tracking just started"], ["刚换阶段", "just changed stage"],
    ["采样不足，不给剩余时间", "not enough samples, no time left given"], ["刚开始，样本不足，不给剩余时间", "just started, not enough samples, no time left given"],
    ["总数未定，不给剩余时间", "total not fixed, no time left given"], ["进度总数在变，不给剩余时间", "progress total is changing, no time left given"],
    ["没有已结束子任务可参照，不给剩余时间", "no finished subtasks to refer to, no time left given"], ["进度来自检查点记录，样本不足，不给剩余时间", "progress comes from checkpoint records, not enough samples, no time left given"],
    ["剩余时间不可靠", "time left unreliable"], ["在跑的已超过已结束子任务均值，估不出剩余", "running ones exceed the average of finished subtasks, time left cannot be estimated"],
    ["进度文件没有更新时间", "progress file has no update time"], ["进度文件标记已完成，作业尚未退出", "progress file marked done, job has not exited yet"], ["进度文件标记为失败，作业仍在运行", "progress file marked failed, job still running"],
    ["刚开始跟踪，尚无前次读数对比", "tracking just started, no previous reading to compare"], ["未更新", " not updated"],
    ["无进度增加", "no progress gain"], ["已用时限 ", "used "], ["问题：", "Problem: "], ["，发现 ", ", found "], ["，未发现问题", ", no problems found"], ["未发现问题", "no problems found"],
    ["最后一行", "last line"], ["（空）", "(empty)"], ["写入，查时已是 ", "written, at check time it was "], ["采集数据里没有这个作业的日志", "No log for this job in the collected data"], ["（检查脚本原文）", "(original check script)"],
    ["采集数据 ", "Collected data "], ["（采集作业 @TRACK_FEED@ 可能停了）", "(collection job @TRACK_FEED@ may have stopped)"], ["可能在时限内跑不完：已跑 ", "may not finish within the limit: ran "],
    ["，按当前速度还要约 ", ", at the current rate about "], ["，按当前速度约还要 ", ", at the current rate about "], ["，超过时限 ", ", exceeds "], ["的 80%", " of the 80% line"],
    ["已结束：状态 ", "ended: state "], ["，退出码 ", ", exit code "], ["进度文件写的状态是失败（", "the progress file says failed ("], ["个子任务已结束（", " subtasks finished ("], ["个在跑，", " running, "], ["个在排队）", " queued)"],
    ["已完成 ", "Done "], ["（总数还没定）", " (total not fixed yet)"], ["个种子", " seeds"], ["时隙", "slots"], ["次更新", " updates"], ["次评估", " evaluations"],
    ["个子任务已结束", " subtasks finished"], ["个在跑", " running"], ["个在排队", " queued"], ["个子任务", " subtasks"], ["个元素", " elements"],
    ["在 ", " at "], [" 查过", " checked"], ["（之后 ", "(then "], [" 分钟没有再查）", " min without a recheck)"], ["日志 ", "Log "], ["（旧）", " (old)"], ["（估）", " (est.)"],
    ["共 ", "Total "], ["暂不可用：", "Temporarily unavailable: "],
    ["已登记", "registered"], ["登记过期", "registration expired"], ["暂停", "paused"], ["队列不可用", "queue unavailable"],
    ["一个", "one"], ["与", " and "],
    // legacy tabs (page-generated)
    ["重置", "Reset"], ["实测核", "measured cores"], ["工作 ", "Work "], ["集群空闲 CPU", "cluster idle CPU"], ["CPU 负载", "CPU load"], ["用量", "Usage"], ["空闲卡", "free cards"],
    ["个百分点/小时", " pp/h"], ["没更新", "not updated"], ["最后进度", "last progress"], ["张整卡的标称容量已核实。", " whole cards have verified nominal capacity. "],
    ["未知（", "Unknown ("], ["未注册忙碌核心", "Unregistered busy cores"], ["（", " ("], ["）", ")"],
  ];

  // ---- exact strings that need a context-specific rendering (parent selector -> map) ----
  const CTX = [
    [".ov-jhead", { "作业": "Job", "类型": "Type", "平台": "Platform", "内存": "Memory", "已运行": "Elapsed", "进度": "Progress", "剩余": "Left", "距时限": "To limit", "详情": "Details" }],
    [".ov-whead", { "窗口": "Window", "平台": "Platform", "模型": "Model", "上下文": "Context", "已用 / 压缩线": "Used / compact line", "时长": "Time" }],
    [".raw-links", { "用量": "Usage", "资源": "Resources", "作业": "Jobs", "窗口": "Windows" }],
    ["h3", { "窗口": "Windows", "作业": "Jobs" }],
    [".ov-title", { "资源": "Resources", "作业与窗口": "Jobs and windows" }],
    [".qg-num", { "周": "wk" }],
    [".qg-line", { "本周": "Week" }],
    [".ov-gpu-pct", { "休眠": "asleep" }],
  ];
  const BILINGUAL = /^(\s*)[^()]*[㐀-鿿][^()]*?\s*\(([A-Z][^()]*)\)(\s*[:：]?\s*)$/;

  // ---- structured rules run before the phrase list (they need digits or word order) ----
  const PRE = [
    [/^(\s*)Sign in to view the board \([^()]*\)/, "$1Sign in to view the board"],
    [/(\d+)\s*小时后\s*→\s*约\s*/g, "In $1h → ~"],
    [/不到\s*1\s*分钟?/g, "<1m"], [/至少\s*1\s*年/g, "≥1y"],
    [/^本周(?= · )/, "Week"],
    [/重置(?=[\d<])/g, "resets in "], [/耗尽已达限/g, "limit reached"], [/耗尽(?=[\d<])/g, "out in "],
    [/(\d[\d,]*)\s*个进程/g, "$1 processes"], [/(\d[\d,]*)\s*个空闲/g, "$1 idle"], [/(\d[\d,]*)\s*个运行中/g, "$1 running"],
    [/(\d[\d,]*)\s*个节点未报告内存/g, "$1 nodes did not report memory"],
    [/共\s*(\d[\d,]*)\s*排队/g, "$1 queued in total"], [/前面\s*(\d[\d,]*)\s*个/g, "$1 ahead"], [/前(\d[\d,]*)/g, "↑$1"],
    [/近\s*(\d+)\s*小时失败\s*(\d+)/g, "Failed in last $1 h: $2"], [/近\s*(\d+)\s*小时主动取消\s*(\d+)/g, "Cancelled in last $1 h: $2"],
    [/近\s*(\d+)\s*小时成功完成\s*(\d+)/g, "Completed in last $1 h: $2"],
    [/(·\s*\d+)\s*个(?=\s*$)/g, "$1"], [/(\d+)\s*个窗口/g, "$1 windows"],
    [/(\S+) 的模型跑在这张卡上（窗口里写的 (@SERVER_GPU@-\d+) 是模型服务自己的设备编号，和这里 rocm-smi 的卡号不是一套编号）/g, "$1's model runs on this card (the $2 shown in the window is the model server's own device number, not the same numbering as the rocm-smi card number here)"],
    [/(\S+) 的模型（(@SERVER_GPU@-\d+)）/g, "model of $1 ($2)"], [/其他用户 (\S+) 在用/g, "other user $1 is using it"],
    [/额度用完（提示 (.*?) 后再试）/g, "quota used up (notice: retry after $1)"],
    [/已\s*((?:\d+\s*(?:天|小时|分钟|秒)\s*)+)无进度增加/g, "no progress gain for $1"],
    [/共\s*(\d+)\s*个：/g, "$1 in total: "], [/(\d+)\s*个元素：/g, "$1 elements: "], [/元素（(\d+) 个）/g, "Elements ($1)"],
    [/\s等\s(\d+)\s个/g, " and others ($1 in total)"], [/(\d+)\s*个种子/g, "$1 seeds"],
    [/(\d+[,.\d]*)\s*张(?!整卡)/g, "$1 cards"], [/(\d+)\s*个子任务已结束/g, "$1 subtasks finished"], [/(\d+)\s*个在跑/g, "$1 running"], [/(\d+)\s*个在排队/g, "$1 queued"], [/\s等$/, ", etc."], [/(\d[\d,]*)\s*核/g, "$1 cores"],
  ];
  // ---- number + unit forms, after the phrases: 3天18时5分 -> 3d18h5m, 约 2 天 -> ~2d ----
  const POST = [
    [/(\d+(?:\.\d+)?)\s*天/g, "$1d"], [/(\d+(?:\.\d+)?)\s*小时/g, "$1h"], [/(\d+(?:\.\d+)?)\s*时(?![隙限间长刻])/g, "$1h"],
    [/(\d+)\s*分钟/g, "$1m"], [/(\d+)\s*分(?![区组类配])/g, "$1m"], [/(\d+)\s*秒/g, "$1s"], [/%\/时/g, "%/h"],
    [/(\d+[smhd])\s*前更新/g, "updated $1 ago"], [/(\d+[smhd])\s*前/g, "$1 ago"],
    [/约\s*(?=[\d<~])/g, "~"], [/[“”]/g, "\""],
  ];
  const PUNCT = { "，": ", ", "；": "; ", "：": ": ", "、": ", ", "。": ". ", "（": " (", "）": ") ", "！": "! ", "？": "? " };

  let phRe = null, phMap = null;
  function compile() {
    phMap = new Map();
    for (const [z, e] of PH) if (!phMap.has(z)) phMap.set(z, e);
    const keys = [...phMap.keys()].sort((a, b) => b.length - a.length);
    phRe = new RegExp(keys.map(esc).join("|"), "g");
  }
  function translate1(zh, node) {
    if (!CJK.test(zh)) return zh;
    const lead = /^\s*/.exec(zh)[0], trail = /\s*$/.exec(zh)[0];
    const core = zh.slice(lead.length, zh.length - trail.length);
    if (node) {
      const p = node.parentElement || node;
      for (const [sel, map] of CTX) if (Object.prototype.hasOwnProperty.call(map, core) && p.closest && p.closest(sel)) return lead + map[core] + trail;
    }
    const bi = BILINGUAL.exec(zh);
    if (bi) return bi[1] + zh.replace(BILINGUAL, "$2$3").trimStart();
    if (!phRe) compile();
    let s = zh;
    for (const [re, rep] of PRE) s = s.replace(re, rep);
    s = s.replace(phRe, m => phMap.get(m));
    for (const [re, rep] of POST) s = s.replace(re, rep);
    s = s.replace(/[，；：、。（）！？]/g, c => PUNCT[c]);
    s = s.replace(/[ \t]{2,}/g, " ").replace(/ +([,;:.)])/g, "$1").replace(/\( +/g, "(").replace(/ +\n/g, "\n").replace(/\n +/g, "\n");
    s = lead + s.trim() + trail;
    const had = (zh.match(CJKG) || []).length, left = (s.match(CJKG) || []).length;
    return left && left >= had * 0.15 ? zh : s; // mostly-untranslated text (free text) stays as it is
  }
  function translate(zh, node, strict) {
    const one = l => { const r = translate1(l, node); return strict && CJK.test(r) ? l : r; };
    if (zh.indexOf("\n") < 0) return one(zh);
    return zh.split("\n").map(one).join("\n");
  }

  const root = typeof globalThis !== "undefined" ? globalThis : window;
  if (typeof document === "undefined" || !document.getElementById) { root.__boardI18n = { t: translate, ph: PH }; return; }

  // ---- DOM pass ----
  let lang = "zh";
  try { if (localStorage.getItem(KEY) === "en") lang = "en"; } catch (e) {}
  const textRec = new WeakMap(), attrRec = new WeakMap();
  const btn = document.getElementById("lang-toggle");
  let free = new Set();
  // payload free-text cells (window task columns, core-allocation task): only the page's own placeholders are translated there
  const VERBATIM = "#windows-tbody tr > td:nth-child(5),#windows-tbody tr > td:nth-child(7),#cores-tbody tr > td:nth-child(3)";
  const VERB_OK = { "待核实": "To be verified", "无窗口": "No window", "未填写中文说明": "Description not filled in" };
  const FREE_SEL = [".ov-jdtext", VERBATIM];
  const PLACEHOLDER = new Set(["未填写中文说明", "待核实", "—", ""]);
  function collectFree() {
    free = new Set();
    for (const sel of FREE_SEL) for (const e of document.querySelectorAll(sel)) { const v = zhText(e); if (!PLACEHOLDER.has(v)) free.add(v); }
    for (const dt of document.querySelectorAll("dt")) {
      const f = dt.firstChild;
      if (f && zhOf(f) === "中文说明" && dt.nextElementSibling) { const v = zhText(dt.nextElementSibling); if (!/^未填写/.test(v)) free.add(v); }
    }
  }
  function isFree(t) {
    if (free.has(t)) return true;
    if (t.length > 8 && t.endsWith("…")) { const h = t.slice(0, -1); for (const f of free) if (f.startsWith(h)) return true; }
    return false;
  }
  function zhOf(n) { const r = textRec.get(n); return r && n.data === r.en ? r.zh : n.data; }
  function zhText(e) { let s = ""; const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); let n; while ((n = w.nextNode())) s += zhOf(n); return s.trim(); }
  const skipNode = n => { const p = n.parentElement; return !p || p.closest("#board,script,style,#lang-toggle"); };
  function trLines(zh, node) { // multi-line titles keep free-text lines (job descriptions) as they are
    return zh.split("\n").map(l => translate(l, node, isFree(l.trim()))).join("\n");
  }
  function doText(n) {
    if (skipNode(n)) return;
    const s = n.data, r = textRec.get(n);
    if (r && s === r.en) return;
    if (!CJK.test(s)) { if (r) textRec.delete(n); return; }
    const p = n.parentElement;
    const en = p.closest(VERBATIM) ? (VERB_OK[s.trim()] ? s.replace(s.trim(), VERB_OK[s.trim()]) : s) : translate(s, n, isFree(s.trim())); // free text: only a complete translation of a fixed sentence is used
    textRec.set(n, { zh: s, en });
    if (en !== s) n.data = en;
  }
  function doAttrs(e) {
    if (e.closest && e.closest("#lang-toggle")) return;
    let m = attrRec.get(e);
    for (const a of ATTRS) {
      const v = e.getAttribute(a);
      if (v == null) continue;
      const r = m && m.get(a);
      if (r && v === r.en) continue;
      if (!CJK.test(v)) { if (r) m.delete(a); continue; }
      const en = trLines(v, e);
      if (!m) { m = new Map(); attrRec.set(e, m); }
      m.set(a, { zh: v, en });
      if (en !== v) e.setAttribute(a, en);
    }
  }
  function walk(rootNode) {
    if (rootNode.nodeType === 3) { doText(rootNode); return; }
    if (rootNode.nodeType !== 1) return;
    doAttrs(rootNode);
    const w = document.createTreeWalker(rootNode, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) { if (n.nodeType === 3) doText(n); else doAttrs(n); }
  }
  function restoreAll() {
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      if (n.nodeType === 3) { const r = textRec.get(n); if (r && n.data === r.en) n.data = r.zh; textRec.delete(n); }
      else { const m = attrRec.get(n); if (m) { for (const [a, r] of m) if (n.getAttribute(a) === r.en) n.setAttribute(a, r.zh); attrRec.delete(n); } }
    }
  }
  let docTitleZh = document.title;
  const obs = new MutationObserver(list => {
    collectFree();
    for (const m of list) {
      if (m.type === "childList") for (const x of m.addedNodes) walk(x);
      else if (m.type === "characterData") doText(m.target);
      else if (m.type === "attributes") doAttrs(m.target);
    }
  });
  function startObs() { obs.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS }); }
  function paintButton() {
    if (!btn) return;
    btn.textContent = lang === "en" ? "中" : "EN";
    const t = lang === "en" ? "Switch to Chinese" : "切换为英文 (Switch to English)";
    btn.title = t; btn.setAttribute("aria-label", t); btn.setAttribute("lang", lang === "en" ? "zh-CN" : "en");
  }
  function apply(first) {
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
    if (lang === "en") {
      docTitleZh = document.title && CJK.test(document.title) ? document.title : docTitleZh;
      document.title = "Resource Board";
      collectFree(); walk(document.body); startObs();
    } else {
      obs.disconnect(); obs.takeRecords();
      if (!first) { restoreAll(); document.title = docTitleZh; }
    }
    paintButton();
    if (!first) {
      // column widths were measured on the other language: measure again, and let the usage charts re-measure
      for (const k of ["__ovWinApplyReset", "__ovJobApplyReset"]) if (typeof root[k] === "function") try { root[k](); } catch (e) {}
      try { root.dispatchEvent(new Event("resize")); } catch (e) {}
    }
  }
  if (btn) btn.addEventListener("click", () => {
    lang = lang === "en" ? "zh" : "en";
    try { if (lang === "en") localStorage.setItem(KEY, "en"); else localStorage.removeItem(KEY); } catch (e) {}
    apply(false);
  });
  root.__boardI18n = { t: translate, get lang() { return lang; }, set: l => { lang = l === "en" ? "en" : "zh"; apply(false); } };
  paintButton();
  if (lang === "en") apply(true);
})();
`;

export const PAGE_JS = [
  '(() => {',
  '  const REFRESH_MS = 60 * 1000;',
  '  const STALE_S = 900;',
  "  const BLANK = 'Board unavailable. It will appear here when the next refresh lands.';",
  "  const getEl = (id) => document.getElementById(id);",
  "  const board = getEl('board');",
  "  const gen = getEl('gen');",
  "  const genEastern = getEl('gen_eastern');",
  "  const stale = getEl('stale');",
  "  const fail = getEl('fail');",
  "  const signin = getEl('signin');",
  '  let shown = null;',
  '  let epoch = 0;',
  '  let cachedData = null;',
  '',
  '  function el(tag, cls, text) {',
  '    if (typeof document !== "undefined" && typeof document.createElement === "function") {',
  '      const e = document.createElement(tag);',
  '      if (cls) e.className = cls;',
  '      if (text != null) e.textContent = String(text);',
  '      return e;',
  '    }',
  '    return { className: cls || "", textContent: text != null ? String(text) : "", children: [], setAttribute() {}, style: {} };',
  '  }',
  '',
  '  function txt(val) {',
  '    if (typeof document !== "undefined" && typeof document.createTextNode === "function") {',
  '      return document.createTextNode(String(val != null ? val : ""));',
  '    }',
  '    return { textContent: String(val != null ? val : "") };',
  '  }',
  '',
  '  function ageSeconds(iso) {',
  '    const t = Date.parse(iso);',
  '    if (Number.isNaN(t)) return null;',
  '    return Math.max(0, (Date.now() - t) / 1000);',
  '  }',
  '',
  '  function fmtAge(s) {',
  '    if (s == null) return \'unknown age\';',
  '    const h = Math.floor(s / 3600);',
  '    const m = Math.floor((s % 3600) / 60);',
  '    const sec = Math.floor(s % 60);',
  '    if (h > 0) return h + \'h \' + m + \'m\';',
  '    if (m > 0) return m + \'m \' + sec + \'s\';',
  '    return sec + \'s\';',
  '  }',
  '',
  '  function renderTime(iso) {',
  "    return 'generated ' + iso.replace('Z', '') + ' UTC';",
  '  }',
  '',
  '  function formatEastern(iso) {',
  '    const t = Date.parse(iso);',
  "    if (Number.isNaN(t)) return '';",
  '    try {',
  '      if (typeof Date === "function") {',
  '        const d = new Date(t);',
  '        if (typeof d.toLocaleString === "function") {',
  '          return d.toLocaleString("en-US", {',
  '            timeZone: "America/New_York",',
  '            year: "numeric", month: "2-digit", day: "2-digit",',
  '            hour: "2-digit", minute: "2-digit", second: "2-digit",',
  '            hour12: false, timeZoneName: "short"',
  '          });',
  '        }',
  '      }',
  '    } catch (e) {}',
  "    return '';",
  '  }',
  '',
  '  function renderStale() {',
  '    if (!stale) return;',
  '    if (shown == null) { stale.hidden = true; return; }',
  '    const age = ageSeconds(shown);',
  '    if (age != null && age > STALE_S) {',
  '      stale.hidden = false;',
  "      stale.textContent = 'STALE: this board is ' + fmtAge(age) +",
  "        ' old (' + renderTime(shown) + '). Waiting for the next refresh.';",
  '    } else {',
  '      stale.hidden = true;',
  "      stale.textContent = '';",
  '    }',
  '  }',
  '',
  '  function clearStructuredData() {',
  '    const keyBlock = getEl("overview-keyblock");',
  '    if (keyBlock) keyBlock.hidden = true;',
  '    const rawLinks = getEl("raw-links");',
  '    if (rawLinks) rawLinks.hidden = true;',
  '    const ids = [',
  "      'usage-cards', 'summary-tiles', 'overview-detail', 'overview-keycounts', 'windows-tbody',",
  "      'cluster-tbody', 'cluster-jobs-card', 'cluster-work-card', 'cluster-detail',",
  "      'local-machines-grid', 'cores-tbody', 'python-tbody'",
  '    ];',
  '    for (const id of ids) {',
  '      const elNode = getEl(id);',
  '      if (elNode) {',
  "        elNode.innerHTML = '';",
  '        while (elNode.firstChild) elNode.removeChild(elNode.firstChild);',
  '      }',
  '    }',
  "    const textIds = ['windows-footer', 'cores-footer', 'python-footer', 'sample-times'];",
  '    for (const id of textIds) {',
  '      const elNode = getEl(id);',
  "      if (elNode) elNode.textContent = '';",
  '    }',
  "    const wBox = getEl('overview-warnings');",
  '    if (wBox) {',
  "      wBox.innerHTML = '';",
  '      while (wBox.firstChild) wBox.removeChild(wBox.firstChild);',
  '      wBox.hidden = true;',
  '    }',
  '  }',
  '',
  '  function showBlank() {',
  '    shown = null;',
  '    cachedData = null;',
  '    if (board) board.textContent = BLANK;',
  "    if (gen) gen.textContent = '';",
  "    if (genEastern) genEastern.textContent = '';",
  '    if (stale) { stale.hidden = true; stale.textContent = ""; }',
  '    if (fail) fail.hidden = true;',
  '    if (signin) signin.hidden = true;',
  '    clearStructuredData();',
  '  }',
  '',
  '  function clearForSignIn() {',
  '    epoch += 1;',
  '    shown = null;',
  '    cachedData = null;',
  "    if (board) board.textContent = '';",
  "    if (gen) gen.textContent = '';",
  "    if (genEastern) genEastern.textContent = '';",
  '    if (stale) { stale.hidden = true; stale.textContent = ""; }',
  '    if (fail) fail.hidden = true;',
  '    if (signin) signin.hidden = false;',
  '    clearStructuredData();',
  '  }',
  '',
  '  function showFail(msg) {',
  '    if (fail) {',
  '      fail.hidden = false;',
  '      fail.textContent = msg;',
  '    }',
  '    renderStale();',
  '  }',
  '',
  "  function quotaDuration(seconds) {",
  "    const minutes = Math.ceil(Math.max(0, seconds) / 60);",
  "    if (minutes < 1) return \"不到 1 分钟\";",
  "    const days = Math.floor(minutes / 1440);",
  "    const hours = Math.floor(minutes % 1440 / 60);",
  "    const rest = minutes % 60;",
  "    return [days && days+\" 天\", hours && hours+\" 小时\", rest && rest+\" 分钟\"].filter(Boolean).join(\" \");",
  "  }",
  "",
  OVERVIEW_DIAL,
  OVERVIEW_USAGE,
  OVERVIEW_DETAIL,
  CLUSTER_DETAILS,
  '  function renderSummary(summary) {',
  "    const wBox = getEl('overview-warnings');",
  '    if (wBox) {',
  "      wBox.innerHTML = '';",
  '      while (wBox.firstChild) wBox.removeChild(wBox.firstChild);',
  '      // Operator alerts (near limit, failures, stop-new-rows, low disk) are for the coordinator agent;',
  '      // they stay in the raw text tab and the terminal board, not on the user overview.',
  '      wBox.hidden = true;',
  '    }',
  "    const tiles = getEl('summary-tiles');",
  '    if (!tiles) return;',
  "    tiles.innerHTML = '';",
  '    while (tiles.firstChild) tiles.removeChild(tiles.firstChild);',
  '    if (!summary) {',
  "      tiles.appendChild(el('p', 'section-footer', '暂无摘要数据 (No summary data)'));",
  '      return;',
  '    }',
  '    const s = summary;',
  '    const addTile = (title, val, sub) => {',
  "      const t = el('div', 'tile');",
  "      t.appendChild(el('div', 'tile-title', title));",
  "      t.appendChild(el('div', 'tile-value', val || '未知'));",
  "      if (sub) t.appendChild(el('div', 'tile-sub', sub));",
  '      tiles.appendChild(t);',
  '    };',
  "    addTile('本地空闲通道 (Local Lanes)', s.idle_local_lanes ? (s.idle_local_lanes.count + ' 个空闲') : '未知', s.idle_local_lanes ? s.idle_local_lanes.detail : null);",
  "    addTile('强窗口状态 (Strong Windows)', s.idle_strong_win ? (s.idle_strong_win.count + ' 个空闲') : '未知', s.idle_strong_win ? s.idle_strong_win.detail : null);",
  "    addTile('本地空闲核心 (Idle Cores)', s.idle_local_cores ? (s.idle_local_cores.raw || '未知') : '未知');",
  "    addTile('@CLUSTER_TITLE@ 集群空闲 CPU', s.cluster_idle_cpu ? (s.cluster_idle_cpu.raw || '未知') : '未知');",
  "    addTile('运行作业 (Running Jobs)', s.running_jobs != null ? (s.running_jobs + ' 个运行中') : '未知');",
  "    addTile('排队作业 (Pending / Longest)', s.pending_longest || '未知');",
  "    addTile('临界/失败 (Near limit / Fail)', s.near_limit_fail || '未知');",
  '  }',
  '',
  '  function renderWindows(windows, footerText) {',
  "    const tbody = getEl('windows-tbody');",
  '    if (!tbody) return;',
  "    tbody.innerHTML = '';",
  '    while (tbody.firstChild) tbody.removeChild(tbody.firstChild);',
  '    if (!windows || windows.length === 0) {',
  "      const tr = el('tr');",
  "      const td = el('td', 'section-footer', '无窗口记录');",
  "      td.setAttribute('colspan', '10');",
  '      tr.appendChild(td);',
  '      tbody.appendChild(tr);',
  '      return;',
  '    }',
  "    const typeFilter = getEl('win-filter-type') ? getEl('win-filter-type').value : 'all';",
  "    const stateFilter = getEl('win-filter-state') ? getEl('win-filter-state').value : 'all';",
  "    const sortVal = getEl('win-sort') ? getEl('win-sort').value : 'default';",
  '    let list = windows.slice();',
  '    if (typeFilter !== "all") list = list.filter(w => w.type === typeFilter);',
  '    if (stateFilter !== "all") list = list.filter(w => w.state === stateFilter);',
  '    const idleOf = w => w.state === "IDLE" ? (w.idle_seconds || 0) : 0;',
  '    if (sortVal === "idle_desc") list.sort((a,b) => idleOf(b) - idleOf(a));',
  '    else if (sortVal === "idle_asc") list.sort((a,b) => idleOf(a) - idleOf(b));',
  '    else if (sortVal === "ctx_desc") list.sort((a,b) => (b.context_pct || 0) - (a.context_pct || 0));',
  '    else if (sortVal === "name_asc") list.sort((a,b) => (a.window || "").localeCompare(b.window || ""));',
  '    else { const rank = w => [/^claude/i, /^codex/i, /^gemini/i, /^(27b|ds[_-]?\\d|local|qwen|opencode|api)/i, /^cursor/i].findIndex(re => re.test(w.window || "")); const r = w => { const i = rank(w); return i < 0 ? 9 : i; }; list.sort((a,b) => r(a) - r(b)); }',
  '    for (const w of list) {',
  "      const tr = el('tr');",
  "      const tdWin = el('td');",
  "      tdWin.setAttribute('data-label', '窗口 (Window)');",
  "      tdWin.appendChild(el('strong', null, w.window || ''));",
  '      tr.appendChild(tdWin);',
  '',
  "      const tdTool = el('td');",
  "      tdTool.setAttribute('data-label', '工具/模型 (Tool / Model)');",
  '      tdTool.textContent = w.tool_model || "";',
  '      tr.appendChild(tdTool);',
  '',
  "      const tdCtx = el('td');",
  "      tdCtx.setAttribute('data-label', '上下文 (Context)');",
  '      tdCtx.appendChild(txt(w.context_raw || ""));',
  '      if (w.context_pct != null) {',
  '        const cp = w.context_pct;',
  "        const bCont = el('div', 'bar-container');",
  "        bCont.style.cssText = 'width:70px;display:inline-flex;margin-left:6px;';",
  "        const bFill = el('div', 'bar-fill ' + (cp >= 80 ? 'danger' : (cp >= 60 ? 'warn' : 'safe')));",
  "        bFill.style.width = Math.min(100, Math.max(0, cp)) + '%';",
  '        bCont.appendChild(bFill);',
  '        tdCtx.appendChild(bCont);',
  '      }',
  '      tr.appendChild(tdCtx);',
  '',
  "      const tdState = el('td');",
  "      tdState.setAttribute('data-label', '状态 (State)');",
  '      const sClass = w.state === "WORKING" ? "working" : (w.state === "IDLE" ? "idle" : "stale");',
  "      tdState.appendChild(el('span', 'badge ' + sClass, w.state || ''));",
  '      tr.appendChild(tdState);',
  '',
  "      const tdTask = el('td');",
  "      tdTask.setAttribute('data-label', '当前任务 (Current Task)');",
  '      tdTask.className = "task-value";',
  '      const oldLabel = w.previous_task || (w.is_old_task ? w.task : null);',
  '      tdTask.textContent = w.is_old_task ? "待核实" : (w.task || (w.state === "WORKING" || w.state === "UNKNOWN" ? "待核实" : "—"));',
  '      tr.appendChild(tdTask);',
  '',
  "      const tdIdle = el('td');",
  "      tdIdle.setAttribute('data-label', '空闲 (Idle)');",
  '      tdIdle.textContent = w.state === "IDLE" ? (w.idle || "") : w.state === "WORKING" && w.idle_seconds >= 60 ? "工作 " + w.idle : "";',
  '      if (w.state === "WORKING" && w.idle_seconds >= 60) tdIdle.style.color = "var(--success)";',
  '      tr.appendChild(tdIdle);',
  '      for (const [label, value] of [["旧任务 / 最近登记", oldLabel], ["机器", w.host], ["当前任务依据", w.task_source], ["旧任务时间", w.old_since]]) {',
  '        const td = el("td", "task-value", value || "—");',
  '        td.setAttribute("data-label", label);',
  '        tr.appendChild(td);',
  '      }',
  '      tbody.appendChild(tr);',
  '    }',
  "    const fEl = getEl('windows-footer');",
  '    if (fEl) fEl.textContent = footerText || "";',
  '  }',
  '',
  '  function renderCluster(cluster) {',
  "    const tbody = getEl('cluster-tbody');",
  "    const jCard = getEl('cluster-jobs-card');",
  "    const wCard = getEl('cluster-work-card');",
  "    if (tbody) { tbody.innerHTML = ''; while (tbody.firstChild) tbody.removeChild(tbody.firstChild); }",
  "    if (jCard) { jCard.innerHTML = ''; while (jCard.firstChild) jCard.removeChild(jCard.firstChild); }",
  "    if (wCard) { wCard.innerHTML = ''; while (wCard.firstChild) wCard.removeChild(wCard.firstChild); }",
  '    if (!cluster) return;',
  '    if (jCard && cluster.jobs) {',
  "      const flexDiv = el('div');",
  "      flexDiv.style.cssText = 'display:flex;gap:16px;flex-wrap:wrap;';",
  "      const rDiv = el('div');",
  "      rDiv.appendChild(el('strong', null, '运行中作业 (Running): '));",
  "      rDiv.appendChild(txt(cluster.jobs.running != null ? String(cluster.jobs.running) : '未知'));",
  '      flexDiv.appendChild(rDiv);',
  '',
  "      const pDiv = el('div');",
  "      pDiv.appendChild(el('strong', null, '最长排队 (Longest Pending): '));",
  "      pDiv.appendChild(txt(cluster.jobs.longest_pending || '未知'));",
  '      flexDiv.appendChild(pDiv);',
  '',
  "      const fDiv = el('div');",
  "      fDiv.appendChild(el('strong', null, '近6小时失败 (Last 6h Failures): '));",
  "      fDiv.appendChild(txt(cluster.jobs.last_6h_failures != null ? String(cluster.jobs.last_6h_failures) : '未知'));",
  '      flexDiv.appendChild(fDiv);',
  '      jCard.appendChild(flexDiv);',
  '',
  '      if (cluster.jobs.job_rows && cluster.jobs.job_rows.length > 0) {',
  "        const rowList = el('div');",
  "        rowList.style.cssText = 'margin-top:8px;font-size:12px;border-top:1px solid var(--border);padding-top:6px;';",
  '        for (const jr of cluster.jobs.job_rows) {',
  "          rowList.appendChild(el('div', null, jr.raw || (jr.id + ' ' + (jr.elapsed || ''))));",
  '        }',
  '        jCard.appendChild(rowList);',
  '      }',
  '    }',
  '    if (tbody && cluster.partitions) {',
  '      for (const p of cluster.partitions) {',
  "        const tr = el('tr');",
  "        const tdPart = el('td');",
  "        tdPart.setAttribute('data-label', '分区 (Partition)');",
  "        tdPart.appendChild(el('strong', null, p.name || ''));",
  '        tr.appendChild(tdPart);',
  '',
  "        const tdCpu = el('td');",
  "        tdCpu.setAttribute('data-label', 'CPU 分配/空闲 (Alloc / Idle / Other / Total)');",
  "        tdCpu.appendChild(txt(p.cpu_alloc + '/' + p.cpu_idle + '/' + p.cpu_other + '/' + p.cpu_total + ' '));",
  '        const tot = p.cpu_total || 1;',
  '        const aPct = Math.round((p.cpu_alloc / tot) * 100);',
  '        const iPct = Math.round((p.cpu_idle / tot) * 100);',
  '        const oPct = Math.max(0, 100 - aPct - iPct);',
  "        const cpuBar = el('div', 'bar-container');",
  "        cpuBar.style.marginTop = '4px';",
  "        const bA = el('div', 'bar-fill alloc'); bA.style.width = aPct + '%';",
  "        const bI = el('div', 'bar-fill idle'); bI.style.width = iPct + '%';",
  "        const bO = el('div', 'bar-fill other'); bO.style.width = oPct + '%';",
  '        cpuBar.appendChild(bA); cpuBar.appendChild(bI); cpuBar.appendChild(bO);',
  '        tdCpu.appendChild(cpuBar);',
  '        tr.appendChild(tdCpu);',
  '',
  "        const tdMem = el('td');",
  "        tdMem.setAttribute('data-label', '内存 (Memory Used / Free)');",
  "        const memText = (p.mem_used_gb != null && p.mem_free_gb != null) ? (p.mem_used_gb + ' / ' + p.mem_free_gb + ' GB') : '未知';",
  '        tdMem.appendChild(txt(memText));',
  '        if (p.unreported) {',
  "          const unDiv = el('div', null, '(' + p.unreported + ')');",
  "          unDiv.style.cssText = 'font-size:11px;color:var(--text-muted);';",
  '          tdMem.appendChild(unDiv);',
  '        }',
  '        tr.appendChild(tdMem);',
  '',
  "        const tdGpu = el('td');",
  "        tdGpu.setAttribute('data-label', 'GPU 显存类 (VRAM Classes)');",
  "        const vrams = p.gpu_classes && p.gpu_classes.length > 0 ? p.gpu_classes.map(v => v.class + ':' + v.idle + '/' + v.total).join(', ') : '-';",
  '        tdGpu.textContent = vrams;',
  '        tr.appendChild(tdGpu);',
  '',
  '        tbody.appendChild(tr);',
  '      }',
  '    }',
  '    if (wCard && cluster.work_disk) {',
  '      const wd = cluster.work_disk;',
  "      const mRow = el('div', 'metric-row');",
  "      const mLabel = el('div', 'metric-label');",
  "      mLabel.appendChild(el('span', null, '/work 存储空间'));",
  "      mLabel.appendChild(el('span', null, wd.used_gb + ' / ' + wd.free_gb + ' GB (' + wd.used_pct + '%)'));",
  '      mRow.appendChild(mLabel);',
  "      const bCont = el('div', 'bar-container');",
  "      const bFill = el('div', 'bar-fill ' + (wd.used_pct >= 90 ? 'danger' : 'safe'));",
  "      bFill.style.width = wd.used_pct + '%';",
  '      bCont.appendChild(bFill);',
  '      mRow.appendChild(bCont);',
  '      wCard.appendChild(mRow);',
  '    }',
  '  }',
  '',
  '  function renderLocal(machines) {',
  "    const grid = getEl('local-machines-grid');",
  '    if (!grid) return;',
  "    grid.innerHTML = '';",
  '    while (grid.firstChild) grid.removeChild(grid.firstChild);',
  '    if (!machines || machines.length === 0) {',
  "      grid.appendChild(el('p', 'section-footer', '暂无本地机器数据'));",
  '      return;',
  '    }',
  '    for (const m of machines) {',
  "      const card = el('div', 'machine-card');",
  "      const head = el('div', 'machine-head');",
  "      head.appendChild(el('span', null, m.name || ''));",
  "      head.appendChild(el('span', null, 'Load: ' + (m.load1 != null ? m.load1 + ' / ' + m.load5 : '-')));",
  '      card.appendChild(head);',
  '',
  '      const cTot = m.cpu_total || 1;',
  '      const cPct = Math.round((m.cpu_busy / cTot) * 100);',
  "      const rowCpu = el('div', 'metric-row');",
  "      const lblCpu = el('div', 'metric-label');",
  "      lblCpu.appendChild(el('span', null, 'CPU 负载 (busy/total)'));",
  "      lblCpu.appendChild(el('span', null, m.cpu_busy + ' / ' + m.cpu_total + ' (' + cPct + '%)'));",
  '      rowCpu.appendChild(lblCpu);',
  "      const bContCpu = el('div', 'bar-container');",
  "      const bFillCpu = el('div', 'bar-fill alloc');",
  "      bFillCpu.style.width = cPct + '%';",
  '      bContCpu.appendChild(bFillCpu);',
  '      rowCpu.appendChild(bContCpu);',
  '      card.appendChild(rowCpu);',
  '',
  "      const rowMem = el('div', 'metric-row');",
  "      const lblMem = el('div', 'metric-label');",
  "      lblMem.appendChild(el('span', null, '内存 (used/free)'));",
  '      const hasMem = (m.mem_used_gb != null && m.mem_free_gb != null);',
  "      const memDisplay = hasMem ? (m.mem_used_gb + ' / ' + m.mem_free_gb + ' GB') : '未知';",
  '      lblMem.appendChild(el("span", null, memDisplay));',
  '      rowMem.appendChild(lblMem);',
  '      const mTot = hasMem ? (m.mem_used_gb + m.mem_free_gb) : 1;',
  '      const mPct = hasMem ? Math.round((m.mem_used_gb / mTot) * 100) : 0;',
  "      const bContMem = el('div', 'bar-container');",
  "      const bFillMem = el('div', 'bar-fill warn');",
  "      bFillMem.style.width = mPct + '%';",
  '      bContMem.appendChild(bFillMem);',
  '      rowMem.appendChild(bContMem);',
  '      card.appendChild(rowMem);',
  '',
  '      if (m.disks) {',
  '        for (const d of m.disks) {',
  "          const rowDisk = el('div', 'metric-row');",
  "          rowDisk.style.marginTop = '6px';",
  "          const lblDisk = el('div', 'metric-label');",
  "          const spanMount = el('span');",
  "          spanMount.appendChild(txt(d.mount + ' 磁盘 '));",
  '          if (d.below_floor) {',
  "            const danger = el('span', 'badge danger', '低于 50 GB 警戒线');",
  "            danger.style.marginLeft = '4px';",
  '            spanMount.appendChild(danger);',
  '          }',
  '          lblDisk.appendChild(spanMount);',
  "          lblDisk.appendChild(el('span', null, d.used_gb + ' / ' + d.free_gb + ' GB'));",
  '          rowDisk.appendChild(lblDisk);',
  '          const dTot = d.used_gb + d.free_gb;',
  '          const dPct = dTot > 0 ? Math.round((d.used_gb / dTot) * 100) : 0;',
  "          const bContDisk = el('div', 'bar-container');",
  "          const bFillDisk = el('div', 'bar-fill ' + (d.below_floor ? 'danger' : 'safe'));",
  "          bFillDisk.style.width = dPct + '%';",
  '          bContDisk.appendChild(bFillDisk);',
  '          rowDisk.appendChild(bContDisk);',
  '          card.appendChild(rowDisk);',
  '        }',
  '      }',
  '',
  '      if (m.gpus && m.gpus.length > 0) {',
  '        for (const g of m.gpus) {',
  "          const rowGpu = el('div', 'metric-row');",
  "          const lblGpu = el('div', 'metric-label');",
  "          lblGpu.appendChild(el('span', null, 'GPU ' + g.id + ' 显存'));",
  "          lblGpu.appendChild(el('span', null, g.used_gb + ' / ' + g.free_gb + ' GB'));",
  '          rowGpu.appendChild(lblGpu);',
  '          const gTot = g.used_gb + g.free_gb;',
  '          const gPct = gTot > 0 ? Math.round((g.used_gb / gTot) * 100) : 0;',
  "          const bContGpu = el('div', 'bar-container');",
  "          const bFillGpu = el('div', 'bar-fill safe');",
  "          bFillGpu.style.width = gPct + '%';",
  '          bContGpu.appendChild(bFillGpu);',
  '          rowGpu.appendChild(bContGpu);',
  '          card.appendChild(rowGpu);',
  '        }',
  '      }',
  "      const unreg = el('div', null, '未注册忙碌核心: ' + (m.unregistered_busy_cores != null ? m.unregistered_busy_cores : 'none'));",
  "      unreg.style.cssText = 'font-size:11px;color:var(--text-muted);margin-top:6px;';",
  '      card.appendChild(unreg);',
  '      grid.appendChild(card);',
  '    }',
  '  }',
  '',
  '  function renderCores(coreMap, topPython, cmFooter, pyFooter) {',
  "    const cb = getEl('cores-tbody');",
  "    const pb = getEl('python-tbody');",
  '    if (cb) {',
  "      cb.innerHTML = '';",
  '      while (cb.firstChild) cb.removeChild(cb.firstChild);',
  '      if (coreMap) {',
  '        for (const c of coreMap) {',
  "          const tr = el('tr');",
  "          const tdMach = el('td');",
  "          tdMach.setAttribute('data-label', '机器 (Machine)');",
  "          tdMach.appendChild(el('strong', null, c.machine || ''));",
  '          tr.appendChild(tdMach);',
  '',
  "          const tdCore = el('td');",
  "          tdCore.setAttribute('data-label', '核心 (Cores)');",
  "          tdCore.appendChild(el('code', null, c.cores || ''));",
  '          tr.appendChild(tdCore);',
  '',
  "          const tdTask = el('td');",
  "          tdTask.setAttribute('data-label', '任务说明 (Task)');",
  '          tdTask.textContent = c.task || "";',
  '          tr.appendChild(tdTask);',
  '          cb.appendChild(tr);',
  '        }',
  '      }',
  '    }',
  "    const cf = getEl('cores-footer');",
  '    if (cf) cf.textContent = cmFooter || "";',
  '',
  '    if (pb) {',
  "      pb.innerHTML = '';",
  '      while (pb.firstChild) pb.removeChild(pb.firstChild);',
  '      if (topPython) {',
  '        for (const p of topPython) {',
  "          const tr = el('tr');",
  "          const tdMach = el('td');",
  "          tdMach.setAttribute('data-label', '机器 (Machine)');",
  "          tdMach.appendChild(el('strong', null, p.machine || ''));",
  '          tr.appendChild(tdMach);',
  '',
  "          const tdDet = el('td');",
  "          tdDet.setAttribute('data-label', '进程详情 (Details)');",
  '          tdDet.textContent = p.raw || "";',
  '          tr.appendChild(tdDet);',
  '          pb.appendChild(tr);',
  '        }',
  '      }',
  '    }',
  "    const pf = getEl('python-footer');",
  '    if (pf) pf.textContent = pyFooter || "";',
  '  }',
  '',
  '  function renderDashboard(data) {',
  '    cachedData = data;',
  '    if (!data || !data.board) {',
  '      clearStructuredData();',
  '      return;',
  '    }',
  '    const b = data.board;',
  '    renderUsage(b.usage);',
  '    renderSummary(b.summary);',
  '    renderOverviewDetail(data);',
  '    renderWindows(b.windows, b.windows_footer);',
  '    renderCluster(b.cluster);',
  '    renderClusterDetails(data);',
  '    renderLocal(b.local_machines);',
  '    renderCores(b.core_map, b.top_python, b.core_map_footer, b.top_python_footer);',
  '  }',
  '',
  '  function renderRaw(obj) {',
  '    if (!board) return;',
  '    const links = getEl("raw-links");',
  '    const rich = Array.isArray(obj.sections) && links;',
  '    if (links) links.hidden = !rich;',
  '    if (!rich) { board.textContent = obj.board_text; return; }',
  '    const ids = {"用量":"raw-usage","资源":"raw-resources","作业":"raw-jobs","窗口":"raw-windows"};',
  '    const seen = new Set();',
  '    board.textContent = "";',
  '    for (const line of obj.board_text.split("\\n")) {',
  '      const group = line.match(/^════ (用量|资源|作业|窗口) \\/ /);',
  '      if (group) {',
  '        const span = el("span", "raw-heading", line);',
  '        if (!seen.has(group[1])) { span.id = ids[group[1]]; seen.add(group[1]); }',
  '        board.appendChild(span);',
  '      } else { board.appendChild(txt(line)); }',
  '      board.appendChild(txt("\\n"));',
  '    }',
  '  }',
  '',
  '  function setupUI() {',
  '    if (typeof document === "undefined" || !document.querySelectorAll) return;',
  '    const tabBtns = document.querySelectorAll(".tab-btn");',
  '    const tabPanels = document.querySelectorAll(".tab-panel");',
  '    tabBtns.forEach(btn => {',
  '      btn.addEventListener("click", () => {',
  '        const targetId = btn.getAttribute("data-tab");',
  '        tabBtns.forEach(b => { b.classList.remove("active"); b.setAttribute("aria-selected", "false"); });',
  '        tabPanels.forEach(p => { p.classList.remove("active"); p.hidden = true; });',
  '        btn.classList.add("active");',
  '        btn.setAttribute("aria-selected", "true");',
  '        const p = getEl(targetId);',
  '        if (p) { p.classList.add("active"); p.hidden = false; }',
  '      });',
  '    });',
  '    const winType = getEl("win-filter-type");',
  '    const winState = getEl("win-filter-state");',
  '    const winSort = getEl("win-sort");',
  '    const onWinFilter = () => {',
  '      if (cachedData && cachedData.board) {',
  '        renderWindows(cachedData.board.windows, cachedData.board.windows_footer);',
  '      }',
  '    };',
  '    if (winType) winType.addEventListener("change", onWinFilter);',
  '    if (winState) winState.addEventListener("change", onWinFilter);',
  '    if (winSort) winSort.addEventListener("change", onWinFilter);',
  '  }',
  '',
  '  async function refresh(isExplicit) {',
  '    if (signin && signin.hidden === false && !isExplicit) return;',
  '    const myEpoch = epoch;',
  '    let res;',
  '    try {',
  "      res = await fetch('/api/board', {",
  "        method: 'GET',",
  "        credentials: 'same-origin',",
  "        redirect: 'manual',",
  '      });',
  '    } catch (e) {',
  '      if (myEpoch !== epoch) return;',
  "      showFail('Refresh failed (network). Keeping the last display.');",
  '      return;',
  '    }',
  '    if (myEpoch !== epoch) return;',
  "    if (res.type === 'opaqueredirect' || res.status === 401 || res.status === 403) {",
  '      clearForSignIn();',
  '      return;',
  '    }',
  '    if (!res.ok) {',
  "      showFail('Refresh failed (HTTP ' + res.status + '). Keeping the last display.');",
  '      return;',
  '    }',
  '    let obj;',
  '    try {',
  '      obj = await res.json();',
  '    } catch (e) {',
  '      if (myEpoch !== epoch) return;',
  "      showFail('Refresh failed (unreadable reply). Keeping the last display.');",
  '      return;',
  '    }',
  '    if (myEpoch !== epoch) return;',
  '    if (obj.schema !== 1) {',
  "      showFail('Refresh failed (bad snapshot). Keeping the last display.');",
  '      return;',
  '    }',
  "    if (obj.available === false || typeof obj.board_text !== 'string' || !obj.board_text) {",
  '      if (shown == null) {',
  '        showBlank();',
  '      } else {',
  "        showFail('Refresh failed (snapshot missing). Keeping the last display.');",
  '      }',
  '      return;',
  '    }',
  '    if (typeof obj.generated_at !== \'string\') {',
  "      showFail('Refresh failed (bad snapshot). Keeping the last display.');",
  '      return;',
  '    }',
  '    if (shown != null && Date.parse(obj.generated_at) <= Date.parse(shown)) {',
  '      if (cachedData && cachedData.board) renderUsage(cachedData.board.usage);',
  '      renderStale();',
  '      return;',
  '    }',
  '    shown = obj.generated_at;',
  '    renderRaw(obj);',
  '    const times = getEl("sample-times");',
  '    if (times) times.textContent = obj.observed_at ? ("资源采集 " + formatEastern(obj.resource_generated_at) + " · 窗口观察 " + formatEastern(obj.observed_at)) : "";',
  '    if (gen) {',
  '      gen.textContent = renderTime(obj.generated_at) +',
  "        ' (age ' + fmtAge(ageSeconds(obj.generated_at)) + ')';",
  '    }',
  '    if (genEastern) {',
  '      const est = formatEastern(obj.generated_at);',
  '      if (est) genEastern.textContent = " · " + est;',
  '    }',
  '    if (signin) signin.hidden = true;',
  '    if (fail) {',
  '      fail.hidden = true;',
  "      fail.textContent = '';",
  '    }',
  '    renderStale();',
  '    renderDashboard(obj);',
  '  }',
  '',
  '  function tick(isExplicit) {',
  '    if (document.hidden) return;',
  '    refresh(isExplicit);',
  '  }',
  '',
  '  if (document.addEventListener) {',
  "    document.addEventListener('visibilitychange', () => {",
  '      if (!document.hidden) tick(true);',
  '    });',
  '    if (document.readyState === "loading") {',
  '      document.addEventListener("DOMContentLoaded", setupUI);',
  '    } else {',
  '      setupUI();',
  '    }',
  '  }',
  '',
  '  tick(false);',
  '  setInterval(() => tick(false), REFRESH_MS);',
  '  setInterval(() => { if (!document.hidden && cachedData?.board) renderUsage(cachedData.board.usage); }, 60000);',
  '})();',
  '',
  I18N_JS,
].join('\n');
