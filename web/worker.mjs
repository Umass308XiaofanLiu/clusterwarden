// Worker that serves the board page. fetch() checks the host and the Access audience before any route handler or KV
// read. A wrong host/audience or missing context fails closed even with a forged incoming header, with no KV read.
// During initial provisioning with no AUD config, only the fixed placeholder is available and no route may read KV. A
// missing key or malformed snapshot returns a generic unavailable state. Valid routes are /, /app.js, /style.css,
// /api/board and /robots.txt. No user-controlled route, key or remote fetch.

import { PAGE_HTML, PAGE_CSS, PAGE_JS, BLANK_STATE } from './page.mjs';

const PLACEHOLDER_AUD = 'PLACEHOLDER_AUD';
const UNAVAILABLE = JSON.stringify({ schema: 1, available: false, board_text: '' });
const CANONICAL_TS_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;

const BASE_HEADERS = {
  'Cache-Control': 'private, no-store',
  'X-Robots-Tag': 'noindex, nofollow',
  'X-Content-Type-Options': 'nosniff',
  "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
};

function headers(extra) {
  return Object.assign({}, BASE_HEADERS, extra);
}

function text(body, type, status) {
  return new Response(body, {
    status: status || 200,
    headers: headers({ 'Content-Type': type }),
  });
}

function failClosed(status, body) {
  return text(body, 'text/plain; charset=utf-8', status);
}

const S = 'string', N = 'number', B = 'boolean';
const count = {count:N, detail:S, raw:S};
const boardSchema = {
  header:S, raw_text:S, unparsed_lines:[S], windows_footer:S, core_map_footer:S, top_python_footer:S,
  usage:[{name:S,period:S,pct:N,pct_str:S,pace_val:N,pace_str:S,reset_in:S,to_full:S,ahead:S,hud_age:S,raw:S}],
  summary:{idle_local_lanes:count,idle_strong_win:count,idle_local_cores:{raw:S},cluster_idle_cpu:{raw:S},
    pending_longest:S,near_limit_fail:S,stop_new_rows:S,running_jobs:N,warnings:[S]},
  windows:[{window:S,tool_model:S,type:S,context_raw:S,context_pct:N,state:S,task:S,idle:S,idle_seconds:N,is_old_task:B,raw:S}],
  cluster:{partitions:[{name:S,cpu_alloc:N,cpu_idle:N,cpu_other:N,cpu_total:N,mem_used_gb:N,mem_free_gb:N,unreported:S,
    gpu_classes:[{class:S,idle:N,total:N}]}],work_disk:{used_gb:N,free_gb:N,total_gb:N,used_pct:N},
    jobs:{running:N,longest_pending:S,last_6h_failures:N,job_rows:[{raw:S}]}},
  local_machines:[{name:S,cpu_busy:N,cpu_idle:N,cpu_total:N,load1:N,load5:N,mem_used_gb:N,mem_free_gb:N,
    disks:[{mount:S,used_gb:N,free_gb:N,below_floor:B}],gpus:[{id:S,used_gb:N,free_gb:N}],unregistered_busy_cores:S}],
  core_map:[{machine:S,cores:S,task:S,raw:S}],top_python:[{machine:S,raw:S}]
};
function conforms(value, schema) {
  if (value === null) return true;
  if (typeof schema === 'string') return typeof value === schema && (schema !== N || Number.isFinite(value));
  if (Array.isArray(schema)) return Array.isArray(value) && value.every(x => x !== null && conforms(x,schema[0]));
  return value && typeof value === 'object' && !Array.isArray(value) &&
    Object.entries(value).every(([k,v]) => Object.hasOwn(schema,k) && conforms(v,schema[k]));
}
function sanitizeBoard(board) {
  if (!board || typeof board !== 'object' || Array.isArray(board)) return null;
  const admitted = Object.fromEntries(Object.entries(board).filter(([k]) => Object.hasOwn(boardSchema,k)));
  return conforms(admitted,boardSchema) ? admitted : null;
}

// Older uploaders publish only the audited text. Read it in place so deploying
// this UI requires neither a storage migration nor a change to the uploader.
function parseLegacy(text) {
  if (!text.includes('WINDOWS (tmux @TMUX_SESSION@)') || !text.includes('WEEKLY SUBSCRIPTION USAGE')) return null;
  const summary={warnings:[]}, jobs={job_rows:[]};
  const b={usage:[],summary,windows:[],cluster:{partitions:[],jobs},local_machines:[],core_map:[],top_python:[]};
  let section='', machine, partition;
  for (const original of text.split(/\r?\n/)) {
    const line=original.trim();
    if (!line) continue;
    const heading=/^(WEEKLY SUBSCRIPTION USAGE|SUMMARY|WINDOWS \(tmux @TMUX_SESSION@\)|@CLUSTER_UPPER@ \(read-only\)|LOCAL MACHINES|CORE MAP \(CORES.tsv\)|TOP PYTHON)/.exec(line);
    if (heading) { section=heading[1]; continue; }
    let m;
    if (line.startsWith('...')) {
      const footer={'WINDOWS (tmux @TMUX_SESSION@)':'windows_footer','CORE MAP (CORES.tsv)':'core_map_footer','TOP PYTHON':'top_python_footer'}[section];
      if (footer) b[footer]=line;
    } else if (section==='WEEKLY SUBSCRIPTION USAGE' && (m=/^(\w+)\s+weekly\s+(?:(\d+(?:\.\d+)?)%)?(.*)/.exec(line))) {
      const [,name,pct,rest]=m;
      b.usage.push({name, pct:pct!=null && +pct<=100 ? +pct : null,
        reset_in:rest.match(/reset in:\s*(~?\d+d\d+h)/)?.[1],
        hud_age:rest.match(/(?:HUD capture age|sample age)\s*(\d+m)/)?.[1]});
    } else if (section==='SUMMARY' && (m=/^(.+?)\s*:\s*(.*)$/.exec(line))) {
      const key={'idle local lanes':'idle_local_lanes','idle strong win':'idle_strong_win','idle local cores':'idle_local_cores','@CLUSTER@ idle cpu':'cluster_idle_cpu','pending / longest':'pending_longest','NEAR_LIMIT / fail':'near_limit_fail','STOP_NEW_ROWS':'stop_new_rows'}[m[1]];
      if (!key) continue;
      const raw=m[2];
      if (key==='idle_local_lanes'||key==='idle_strong_win') summary[key]=/^\d+/.test(raw)?{count:parseInt(raw,10),detail:raw}:null;
      else if (key==='idle_local_cores'||key==='cluster_idle_cpu') summary[key]={raw};
      else summary[key]=raw;
      if (key==='near_limit_fail' && (raw.match(/\d+/g)||[]).some(x=>+x>0)) summary.warnings.push(line);
      if (key==='stop_new_rows' && !/no known/i.test(raw)) summary.warnings.push(line);
    } else if (section.startsWith('WINDOWS') && line.includes('|') && !/^window\s*\|/.test(line)) {
      const [window,tool_model,context_raw,state,task,idle]=line.split('|').map(v=>v.trim());
      if (idle==null) continue;
      const pct=context_raw.match(/([\d.]+)%/);
      const idle_seconds=Array.from(idle.matchAll(/(\d+)([dhms])/g)).reduce((sum,[,n,unit])=>sum+n*{d:86400,h:3600,m:60,s:1}[unit],0);
      b.windows.push({window,tool_model,context_raw,state,task,idle,idle_seconds,context_pct:pct?+pct[1]:null,
        type:/^codex/.test(window)?'Codex':/^claude/.test(window)?'Claude':/^(27b|[dD][sS]_|gemini|cursor|opencode)/.test(window)?'Local':'Other',is_old_task:/\?|\(old\)/.test(task)});
    } else if (section.startsWith('@CLUSTER_UPPER@')) {
      if ((m=/^(\S+)\s+(\d+)\/(\d+)\/(\d+)\/(\d+)\s*\|\s*([\d.]+)\/([\d.]+)(?:\s+\(([^)]+)\))?/.exec(line))) {
        partition={name:m[1],cpu_alloc:+m[2],cpu_idle:+m[3],cpu_other:+m[4],cpu_total:+m[5],mem_used_gb:+m[6],mem_free_gb:+m[7],unreported:m[8],gpu_classes:[]};
        b.cluster.partitions.push(partition);
      } else if (line.startsWith('vram') && partition) {
        for (const [,label,idle,total] of line.matchAll(/(vram\d+):(\d+)\/(\d+)/g)) partition.gpu_classes.push({class:label,idle:+idle,total:+total});
      } else if ((m=/^\/work used\/free GB:\s*([\d.]+)\/([\d.]+)/.exec(line))) {
        const used=+m[1],free=+m[2]; b.cluster.work_disk={used_gb:used,free_gb:free,total_gb:used+free,used_pct:Math.round(used/(used+free||1)*100)};
      } else if ((m=/^our jobs:.*RUNNING=(\d+)/.exec(line))) jobs.running=summary.running_jobs=+m[1];
      else if ((m=/^longest PENDING[^:]*:\s*(.*)/.exec(line))) jobs.longest_pending=m[1];
      else if ((m=/^last-(?:6|24)h failures\s*\((\d+)\)/.exec(line))) jobs.last_6h_failures=+m[1];
      else if (/^\d+\s|\b\d+:\d+:\d+\b/.test(line)) jobs.job_rows.push({raw:line});
    } else if (section==='LOCAL MACHINES') {
      if ((m=/^(@CONTROL@|@WSLHOST@|@SERVER@):/.exec(line))) {
        machine={name:m[1],disks:[],gpus:[]}; b.local_machines.push(machine);
        if ((m=/CPU busy\/idle\/total\s+(\d+)\/(\d+)\/(\d+)/.exec(line))) Object.assign(machine,{cpu_busy:+m[1],cpu_idle:+m[2],cpu_total:+m[3]});
        if ((m=/memory used\/free GB\s+([\d.]+)\/([\d.]+)/.exec(line))) Object.assign(machine,{mem_used_gb:+m[1],mem_free_gb:+m[2]});
        if ((m=/load1\/5\s+([\d.]+)\/([\d.]+)/.exec(line))) Object.assign(machine,{load1:+m[1],load5:+m[2]});
      } else if (machine && (m=/^(\S+)\s+disk used\/free GB\s+([\d.]+)\/([\d.]+)/.exec(line))) {
        machine.disks.push({mount:m[1],used_gb:+m[2],free_gb:+m[3],below_floor:+m[3]<50});
        if (+m[3]<50) summary.warnings.push(machine.name+' '+m[1]+' 可用磁盘低于 50 GB');
      } else if (machine && line.includes('GPU memory used/free GB')) {
        for(const [,id,used,free] of line.matchAll(/(\d+):([\d.]+)\/([\d.]+)/g)) machine.gpus.push({id,used_gb:+used,free_gb:+free});
      } else if(machine && line.startsWith('unregistered busy cores')) machine.unregistered_busy_cores=line.slice(23).trim();
    } else if ((m=/^(@CONTROL@|@SERVER@|@WSLHOST@)\s+(.*)/.exec(line))) {
      if(section==='TOP PYTHON') b.top_python.push({machine:m[1],raw:m[2]});
      if(section.startsWith('CORE MAP')) { const [cores,...task]=m[2].split(/\s+/); b.core_map.push({machine:m[1],cores,task:task.join(' ')}); }
    }
  }
  return b;
}
// The 11-column chart form (explicit lower and upper bound series) stays valid for a collector rollback.
const LEGACY_CHART_COLUMNS = ["账户", "周起点 · 秒", "采样 · 秒", "重置 · 秒", "实测 · 每小时 %", "预测 · 每小时 %", "预测下限 %", "预测上限 %", "速度 · %/小时", "预计耗尽 · 秒", "预测方法"];
const detailSections = {
  "用量曲线": ["用量", ["账户", "起点 · 秒", "采样 · 秒", "重置 · 秒", "实测 %", "预测 %", "误差带", "速度 · %/小时", "预计耗尽 · 秒", "预测方法"]],
  "每周订阅": [
    "用量",
    [
      "账户",
      "已用 %",
      "重置时间 · ET",
      "速度 · %/小时",
      "样本时间 · ET"
    ]
  ],
  "平台容量": [
    "资源",
    [
      "平台 / 分区",
      "空闲核",
      "总核",
      "空闲内存 GB",
      "总内存 GB",
      "覆盖情况"
    ]
  ],
  "本地磁盘": [
    "资源",
    [
      "机器",
      "磁盘",
      "已用 GB",
      "可用 GB",
      "余量"
    ]
  ],
  "本地 GPU": [
    "资源",
    [
      "机器",
      "设备",
      "可用显存 GB",
      "总显存 GB",
      "状态"
    ]
  ],
  "@CLUSTER_TITLE@ GPU": [
    "资源",
    [
      "分区 / 汇总",
      "显存门槛 GB",
      "空闲卡",
      "总卡数"
    ]
  ],
  "@CLUSTER_TITLE@ GPU 汇总": [
    "资源",
    ["资源池", "空闲整卡", "整卡总数", "已核实空闲卡显存 GB", "已核实整卡显存 GB", "显存已核实卡数"]
  ],
  "@CLUSTER_TITLE@ 排队前景": [
    "资源",
    ["分区", "排队作业", "排在前面", "近 1 小时同类启动", "等待 P90 分钟", "可立即启动", "样本足够"]
  ],
  "@CLUSTER_TITLE@ 近期失败": [
    "作业",
    ["作业", "名称", "状态", "已运行", "个数", "状态说明", "中文说明"]
  ],
  "@CLUSTER_TITLE@ 调度状态": [
    "资源",
    ["运行作业", "排队作业", "最久排队分钟", "short 占用", "公平份额", "组份额值", "新作业起始分"]
  ],
  "@CLUSTER_TITLE@ GPU 分区": [
    "资源",
    ["分区", "空闲整卡", "整卡总数", "已核实空闲卡显存 GB", "已核实整卡显存 GB", "显存已核实卡数"]
  ],
  "共享存储": [
    "资源",
    [
      "机器",
      "路径",
      "已用 GB",
      "可用 GB"
    ]
  ],
  "@CLUSTER_TITLE@ 调度器": [
    "作业",
    [
      "作业 / 数组元素",
      "名称",
      "分区",
      "调度状态",
      "已运行",
      "时限",
      "请求核",
      "等待原因"
    ]
  ],
  "本地核登记": [
    "作业",
    [
      "机器",
      "核范围",
      "登记项目",
      "登记人",
      "登记时间 · ET",
      "登记状态"
    ]
  ],
  "问题登记": [
    "作业",
    ["编号", "状态", "影响", "发现日期", "问题"]
  ],
  "作业清单": [
    "作业",
    ["名称", "类型", "平台", "核数", "核号或节点", "内存 GB", "内存来源", "已运行秒", "时限秒", "进度", "预计剩余秒", "状态", "核对", "中文说明", "登记", "编号", "命令", "元素数", "在忙核数", "等待原因", "跟踪"]
  ],
  "窗口任务登记": [
    "作业",
    [
      "窗口",
      "登记标题",
      "登记状态",
      "登记人",
      "登记时间 · ET"
    ]
  ]
};

const windowFields = {
  window:S, tool_model:S, context_raw:S, state:S, current_task:S, old_task:S,
  idle_seconds:N, host:S, task_source:S, old_since:S, attention:S, idle_reason:S, state_source:S, work_kind:S
};
const windowStates = new Set(['WORKING', 'IDLE', 'SERVICE', 'EXITED', 'UNKNOWN']);
function isoUtc(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{3})?Z$/.test(value)) return false;
  const ms = Date.parse(value);
  return Number.isFinite(ms) && new Date(ms).toISOString() ===
    (value.includes('.') ? value : value.replace('Z', '.000Z'));
}
function validSections(sections) {
  if (!Array.isArray(sections)) return false;
  const seen = new Set();
  return sections.every(section => {
    if (!section || !Object.hasOwn(detailSections,section.title) || seen.has(section.title)) return false;
    seen.add(section.title);
    const [group, columns] = detailSections[section.title];
    return Object.keys(section).every(key => ['title','group','columns','rows','note'].includes(key)) &&
      // 本地 GPU gained a 状态 column; the four-column form stays valid so a rollback of the collector alone cannot stop
      // the board.
      section.group === group && (JSON.stringify(section.columns) === JSON.stringify(columns) ||
        section.title === '本地 GPU' && JSON.stringify(section.columns) === JSON.stringify(columns.slice(0, 4)) ||
        // 作业清单 gained a 跟踪 column; the 20-column form stays valid for a collector rollback.
        section.title === '作业清单' && JSON.stringify(section.columns) === JSON.stringify(columns.slice(0, 20)) ||
        // Cluster 近期失败 gained 状态说明 and 中文说明; the five-column form stays valid until the first new upload.
        section.title === '@CLUSTER_TITLE@ 近期失败' && JSON.stringify(section.columns) === JSON.stringify(columns.slice(0, 5)) ||
        section.title === '用量曲线' && JSON.stringify(section.columns) === JSON.stringify(LEGACY_CHART_COLUMNS)) &&
      (section.note == null || typeof section.note === 'string') && Array.isArray(section.rows) &&
      section.rows.every(row => Array.isArray(row) && row.length === section.columns.length &&
        row.every(value => value === null || typeof value === 'string' || Number.isFinite(value)));
  }) && Object.keys(detailSections).every(title => ['@CLUSTER_TITLE@ GPU 汇总','@CLUSTER_TITLE@ GPU 分区','@CLUSTER_TITLE@ 排队前景','@CLUSTER_TITLE@ 调度状态','@CLUSTER_TITLE@ 近期失败','作业清单','用量曲线','问题登记'].includes(title) || seen.has(title));
}

function windowType(name) {
  if (name.startsWith('codex')) return 'Codex';
  if (name.startsWith('claude')) return 'Claude';
  return /^(27b|[dD][sS]_|gemini|cursor|opencode)/.test(name) ? 'Local' : 'Other';
}
function publicWindow(w) {
  const pct = (w.context_raw || '').match(/([\d.]+)%/);
  return {
    window:w.window, tool_model:w.tool_model, host:w.host, type:windowType(w.window),
    context_raw:w.context_raw, context_pct:pct ? Number(pct[1]) : null,
    state:w.state, task:w.current_task, previous_task:w.old_task, old_since:w.old_since,
    task_source:w.task_source, idle_seconds:w.idle_seconds, attention:w.attention ?? null, idle_reason:w.idle_reason ?? null, state_source:w.state_source ?? null, work_kind:w.work_kind ?? null,
    idle:w.idle_seconds==null?'—':Math.floor(w.idle_seconds / 60)+'m'
  };
}
function cellWidth(value) {
  return Array.from(value).reduce((width, c) => width + (/[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\uff01-\uff60]/u.test(c) ? 2 : 1), 0);
}
function formatDetailText(detail, generated, observed) {
  const lines = ['资源看板    资源采集 '+generated+'    窗口观察 '+observed];
  for (const s of detail) {
    if (s.title === '用量曲线') continue;
    lines.push('', '════ '+s.group+' / '+s.title+'  ·  '+s.rows.length+' 行 ════');
    const rows = [s.columns,...s.rows].map(row => row.map(v => String(v ?? '—').replace(/[\r\n\t]+/g,' ')));
    const widths = s.columns.map((_, c) => rows.reduce((w,row) => Math.max(w,Math.min(42,cellWidth(row[c]))),0));
    for (const row of rows) {
      lines.push(row.map((v,c) => c===row.length-1?v:v+' '.repeat(Math.max(0,widths[c]-cellWidth(v)))).join('  '));
    }
    if (s.note) lines.push(s.note);
  }
  return lines.join('\n');
}
// Read the collector's ET wall clock without depending on the Worker's host timezone.
// At a repeated DST hour the original five-column format cannot identify the instant.
const easternClock = new Intl.DateTimeFormat('en-GB', {
  timeZone:'America/New_York', year:'numeric', month:'2-digit', day:'2-digit',
  hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23'
});
function easternInstant(value, generatedMs) {
  const match = /^(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})$/.exec(value || '');
  if (!match) return null;
  const [,month,day,hour,minute,second] = match;
  const currentYear = new Date(generatedMs).getUTCFullYear();
  const choices = [];
  for (let year = currentYear-1; year <= currentYear+1; year++) {
    for (const offset of [4,5]) {
      const ms = Date.UTC(year,+month-1,+day,+hour+offset,+minute,+second);
      if (Math.abs(ms-generatedMs) > 183*86400000) continue;
      const local = Object.fromEntries(easternClock.formatToParts(ms).map(p => [p.type,p.value]));
      if (local.year === String(year) && local.month===month && local.day===day &&
          local.hour===hour && local.minute===minute && local.second===second) choices.push(ms);
    }
  }
  return choices.length===1 ? new Date(choices[0]).toISOString() : null;
}
function weeklyUsage(rows, generated) {
  const generatedMs = Date.parse(generated);
  return rows.map(([name,used,reset,rate,sampled]) => ({
    name, pct:Number.isFinite(used) && used>=0 && used<=100 ? used : null,
    sampled_at:easternInstant(sampled,generatedMs), sample_et:sampled,
    resets_at:easternInstant(reset,generatedMs), reset_et:reset,
    rate_per_hour:Number.isFinite(rate) && rate>=0 ? rate : null
  }));
}
// herdr agent groups: optional; anything malformed is dropped, the rest of the board is unaffected. Row = [name,
// model, ctx_pct, used, limit, state, seconds, attention].
const herdrStates = new Set(['WORKING', 'IDLE', 'UNKNOWN']);
function herdrGroups(groups) {
  if (!Array.isArray(groups) || groups.length > 8) return [];
  const str = (v, n) => v === null || (typeof v === S && v.length > 0 && v.length <= n);
  return groups.filter(g => g && typeof g === 'object' && typeof g.group === S && g.group && str(g.model, 60) &&
      typeof g.ws === S && Array.isArray(g.rows) && g.rows.length <= 16 &&
      g.rows.every(r => Array.isArray(r) && r.length === 8 && typeof r[0] === S && r[0] &&
        str(r[1], 60) && (r[2] === null || Number.isInteger(r[2]) && r[2] >= 0 && r[2] <= 100) &&
        str(r[3], 12) && str(r[4], 12) && herdrStates.has(r[5]) && Number.isInteger(r[6]) && r[6] >= 0 && str(r[7], 80)))
    .map(g => ({group:g.group, ws:g.ws, model:g.model, rows:g.rows.map(r => r.slice())}));
}
function richSnapshot(obj) {
  // A section this Worker does not know is dropped, so a newer collector never blanks the page.
  if (Array.isArray(obj.sections)) obj = {...obj, sections:obj.sections.filter(x => x && Object.hasOwn(detailSections,x.title))};
  if (typeof obj.board_text !== S || !isoUtc(obj.generated_at) || !isoUtc(obj.observed_at) ||
      !validSections(obj.sections) || !Array.isArray(obj.windows)) return null;
  const seen = new Set();
  for (const w of obj.windows) {
    if (!w || !conforms(w, windowFields) || typeof w.window !== S || !w.window ||
        seen.has(w.window) || !windowStates.has(w.state) ||
        (w.idle_seconds != null && w.idle_seconds < 0)) return null;
    seen.add(w.window);
  }
  const board = parseLegacy(obj.board_text) || {};
  board.usage = weeklyUsage(obj.sections.find(s=>s.title==='每周订阅').rows,obj.generated_at);
  const series = v => typeof v === S && v.length <= 4000 ? v.split(',').map(x => x === '' ? null : Number(x)).map(x => Number.isFinite(x) ? x : null) : [];
  const chartSection = obj.sections.find(s=>s.title==='用量曲线');
  const legacyChart = chartSection?.columns.length === LEGACY_CHART_COLUMNS.length;
  for (const row of chartSection?.rows || []) {
    const [name,start,now,reset,actual,fc] = row;
    const [rate,eta,method] = row.slice(-3);
    const u = board.usage.find(x => x.name === name);
    if (!u || ![start,now,reset].every(Number.isFinite) || !(start < now && now <= reset)) continue;
    const mid = series(fc);
    let lo = [], hi = [];
    if (legacyChart) { lo = series(row[6]); hi = series(row[7]); }
    else if (Number.isFinite(row[6]) && row[6] >= 0 && row[6] < 5 && u.pct != null) {
      // The collector widens each forecast increment by the band: bound = used + (forecast - used) * (1 -/+ band).
      const band = row[6], round = v => v == null ? null : Math.round(v * 10) / 10;
      lo = mid.map(v => round(v == null ? null : u.pct + (v - u.pct) * (1 - band)));
      hi = mid.map(v => round(v == null ? null : u.pct + (v - u.pct) * (1 + band)));
    }
    u.chart = {start,now,reset,actual:series(actual),fc:mid,lo,hi,
      rate:Number.isFinite(rate)?rate:null,eta:Number.isFinite(eta)?eta:null,method:typeof method===S?method:''};
  }
  board.windows = obj.windows.map(publicWindow);
  board.herdr = herdrGroups(obj.herdr);
  board.windows_footer = '本次观察到 '+board.windows.length+' 个窗口';
  board.summary ||= {};
  for (const [key,pattern] of [['idle_strong_win',/^(?:claude_|codex_|@DISPLAY_WINDOW@$)/],['idle_local_lanes',/^(?:27b_|[dD][sS]_)/]]) {
    const names=board.windows.filter(w => pattern.test(w.window) && w.state==='IDLE').map(w=>w.window);
    board.summary[key]={count:names.length,detail:names.join(' · ')};
  }
  const windowSection = {
    group:'窗口',title:'窗口逐项明细',
    columns:['窗口','机器','模型','上下文','状态','空闲时间','当前任务','任务来源','旧任务 / 最近登记','旧任务时间'],
    rows:board.windows.map(w => [w.window,w.host,w.tool_model,w.context_raw,w.state,w.idle,w.task,w.task_source,w.previous_task,w.old_since])
  };
  const sections = [...obj.sections,windowSection];
  return {
    schema:1, generated_at:Date.parse(obj.observed_at)>=Date.parse(obj.generated_at)?obj.observed_at:obj.generated_at,
    resource_generated_at:obj.generated_at, observed_at:obj.observed_at,
    board_text:formatDetailText(sections,obj.generated_at,obj.observed_at), sections, board
  };
}

export default {
  async fetch(request, env, ctx) {
    let url;
    try {
      url = new URL(request.url);
    } catch (e) {
      return failClosed(400, 'bad request');
    }
    if (url.protocol !== 'https:' || url.hostname !== env.BOARD_HOST) {
      return failClosed(403, 'unknown host');
    }
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return failClosed(405, 'method not allowed');
    }
    const aud = env.ACCESS_AUD;
    if (aud && aud !== PLACEHOLDER_AUD) {
      const acc = ctx && ctx.access;
      if (!acc || acc.aud !== aud) {
        return failClosed(403, 'access required');
      }
    } else {
      if (url.pathname !== '/') {
        return failClosed(404, 'not found');
      }
      return text(
        '<!DOCTYPE html><meta charset="utf-8"><title>Resource board</title>' +
        '<p>' + BLANK_STATE + '</p>',
        'text/html; charset=utf-8');
    }
    switch (url.pathname) {
      case '/':
        return text(PAGE_HTML, 'text/html; charset=utf-8');
      case '/app.js':
        return text(PAGE_JS, 'text/javascript; charset=utf-8');
      case '/style.css':
        return text(PAGE_CSS, 'text/css; charset=utf-8');
      case '/robots.txt':
        return text('User-agent: *\nDisallow: /\n', 'text/plain; charset=utf-8');
      case '/api/board': {
        const snap = await env.BOARD_KV.get('board-current');
        if (snap == null) {
          return text(UNAVAILABLE, 'application/json; charset=utf-8');
        }
        let obj = null;
        try {
          obj = JSON.parse(snap);
        } catch (e) {
          obj = null;
        }
        if (obj?.schema === 2) {
          const rich = richSnapshot(obj);
          return text(rich ? JSON.stringify(rich) : UNAVAILABLE, 'application/json; charset=utf-8');
        }
        // The snapshot must be a schema-1 object with a string board_text and
        // a canonical UTC timestamp. Only then is the timestamp round-tripped
        // through Date, so an impossible date such as Feb 30 - which
        // Date.parse would normalize to a neighbouring day - is rejected.
        // Extra stored fields never leave the Worker.
        if (!obj || obj.schema !== 1 || typeof obj.board_text !== 'string' ||
            typeof obj.generated_at !== 'string' ||
            !CANONICAL_TS_RE.test(obj.generated_at)) {
          return text(UNAVAILABLE, 'application/json; charset=utf-8');
        }
        const instant = new Date(obj.generated_at);
        const roundTrip = Number.isNaN(instant.getTime())
          ? null
          : instant.toISOString();
        if (roundTrip !== obj.generated_at.replace('Z', '.000Z')) {
          return text(UNAVAILABLE, 'application/json; charset=utf-8');
        }
        const out = {
          schema: 1,
          generated_at: obj.generated_at,
          board_text: obj.board_text,
        };
        if (obj.board && typeof obj.board === 'object') {
          const cleanBoard = sanitizeBoard(obj.board);
          if (cleanBoard && Object.keys(cleanBoard).length > 0) {
            out.board = cleanBoard;
          }
        }
        if (!Object.hasOwn(obj, 'board')) {
          const parsed = parseLegacy(obj.board_text);
          if (parsed) out.board = parsed;
        }
        return text(JSON.stringify(out), 'application/json; charset=utf-8');
      }
      default:
        return failClosed(404, 'not found');
    }
  },
};
