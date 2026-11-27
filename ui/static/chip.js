// Chip (icflow) side of the UI: project list, build view, requirements, layout, sources, jobs. Loaded after app.js,
// which owns the chat, the project switch and the shared helpers (`$`, `api`, `open`, `mdEsc`, `renderMarkdown`).
// Every string from the server goes through `esc` before it reaches innerHTML.
const esc = (s) => mdEsc(String(s ?? ''));
const chip = {pdk: null, tab: 'overview', ov: null, job: null, jobTimer: null, layoutTimer: null, offset: 0, token: 0, source: null};
const CHIP_TABS_ALL = [['overview', 'Overview'], ['report', 'Report'], ['trace', 'Requirements'], ['timing', 'Timing'], ['rtl', 'RTL'],
  ['layout', 'Layout'], ['waves', 'Waveforms'], ['thermal', 'Thermal'], ['sources', 'Sources'], ['readme', 'README']];
const STUDY_TABS = ['thermal', 'readme', 'sources'];
const VIEWS = {};   // tab -> {html(o, tok) -> string | Promise, after(o)}; the design views are in chipviews.js
let CHIP_TABS = CHIP_TABS_ALL;
const ST = {pass: ['✓', 'pass'], fail: ['✗', 'fail'], error: ['!', 'error'], skipped: ['–', 'not run'],
  none: ['·', 'no build'], carried: ['↻', 'carried']};
const TILE_MARK = {ok: ['✓', 'within the limit'], bad: ['✗', 'outside the limit'], warn: ['!', 'warning'],
  missing: ['–', 'not available'], info: ['', '']};

async function jget(url) {
  const r = await fetch(url), t = await r.text();
  let j = null; try { j = JSON.parse(t); } catch (e) { /* plain text */ }
  if (!r.ok) throw new Error((j && j.error) || `${r.status} ${r.statusText}`);
  return j === null ? t : j;
}
async function jpost(url, body) {
  const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `${r.status} ${r.statusText}`);
  return j;
}
const badge = (st, label) => { const [g, w] = ST[st] || ['?', st]; return `<span class="st st-${esc(st)}"><i aria-hidden="true">${g}</i>${esc(label || w)}</span>`; };
const bytes = (n) => n == null ? '' : n >= 1e6 ? (n / 1e6).toFixed(1) + ' MB' : n >= 1e3 ? Math.round(n / 1e3) + ' kB' : n + ' B';
const dur = (s) => s == null ? '' : s >= 3600 ? (s / 3600).toFixed(1) + ' h' : s >= 60 ? Math.round(s / 60) + ' min' : s + ' s';
const num = (v, d = 4) => v == null ? '–' : Number.isInteger(v) ? String(v) : Number(v).toPrecision(d).replace(/\.?0+$/, '').replace(/e\+?(-?)0*(\d+)/, 'e$1$2');
const empty = (title, text, extra = '') => `<div class="empty"><h3>${esc(title)}</h3><p>${esc(text)}</p>${extra}</div>`;
const errBox = (e, retry) => `<div class="alert err" role="alert"><b>Could not load.</b> ${esc(e.message || e)} ${retry ? `<button type="button" data-retry>Try again</button>` : ''}</div>`;

// ---- mode switch, theme, hash ---------------------------------------------------------------------------
function setMode(m, keep) {
  mode = m; document.body.classList.toggle('mode-chip', m === 'chip');
  for (const b of document.querySelectorAll('#modes button')) b.setAttribute('aria-selected', String(b.dataset.mode === m));
  $('#new').hidden = m === 'chip'; $('#sidehint').hidden = m !== 'chip';
  $('#build').hidden = m === 'chip'; $('#chiphead').hidden = m !== 'chip';
  $('#msg').placeholder = m === 'chip' ? 'Ask the chip designer: the next step, a failing stage, a change to the RTL' : 'Describe the product, answer, or give direction';
  try { localStorage.setItem('hwui-mode', m); } catch (e) { /* private mode */ }
  if (keep) return;
  if (es) { es.close(); es = null; }
  cur = null; chipStopTimers(); $('#pname').textContent = ''; $('#chiphead').innerHTML = ''; $('#tabs').innerHTML = '';
  $('#log').innerHTML = ''; $('#qform').hidden = true; $('#jobbox').hidden = true; $('#usage').hidden = true;
  $('#view').innerHTML = `<p class="muted">${m === 'chip' ? 'Pick a chip project.' : 'Pick or create a product.'}</p>`;
  history.replaceState(null, '', location.pathname + location.search);
  loadProjects();
}
for (const b of document.querySelectorAll('#modes button')) b.onclick = () => setMode(b.dataset.mode);
for (const b of document.querySelectorAll('#panes button')) b.onclick = () => {
  document.body.dataset.pane = b.dataset.pane;
  for (const x of document.querySelectorAll('#panes button')) x.setAttribute('aria-selected', String(x === b));
};
document.body.dataset.pane = 'panel';
function applyTheme(t) {
  if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
}
(() => {
  let t = new URLSearchParams(location.search).get('theme');
  try { t = t || localStorage.getItem('hwui-theme'); } catch (e) { /* ignore */ }
  applyTheme(t);
})();
$('#theme').onclick = () => {
  const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  const t = dark ? 'light' : 'dark'; applyTheme(t);
  try { localStorage.setItem('hwui-theme', t); } catch (e) { /* ignore */ }
};
function startFromHash() {
  const h = decodeURIComponent(location.hash.slice(1));
  let m = 'pcb';
  try { m = localStorage.getItem('hwui-mode') || 'pcb'; } catch (e) { /* ignore */ }
  if (h.startsWith('chip/')) m = 'chip'; else if (h) m = 'pcb';
  setMode(m, true);
  const sp = new URLSearchParams(location.search);   // ?tab=timing&pdk=sky130A opens a view directly (also used for screenshots)
  if (sp.get('tab')) chip.tab = sp.get('tab');
  if (sp.get('pdk')) chip.want = sp.get('pdk');
  if (m === 'chip' && !h.startsWith('chip/')) { loadProjects(); return; }
  loadProjects();
  if (h) open(h.replace(/^chip\//, ''));
}

// ---- project list -----------------------------------------------------------------------------------------
async function chipLoadProjects() {
  const ul = $('#projects');
  let ps;
  try { ps = await jget('api/chip/projects'); } catch (e) { ul.innerHTML = `<li class="noitem">${errBox(e)}</li>`; return; }
  if (mode !== 'chip') return;
  ul.innerHTML = '';
  if (!ps.length) { ul.innerHTML = '<li class="noitem muted">No chip project found.</li>'; return; }
  let root = null;
  for (const p of ps) {
    if (p.root !== root) { root = p.root; const h = document.createElement('li'); h.className = 'group'; h.textContent = root; h.setAttribute('role', 'presentation'); ul.append(h); }
    const li = document.createElement('li');
    li.className = p.name === cur ? 'active' : ''; li.tabIndex = 0; li.setAttribute('role', 'button');
    const pd = Object.entries(p.builds).map(([k, b]) => `<span class="pd ${b.ok ? 'ok' : 'bad'}" title="${esc(k)}: ${b.ok ? 'PASS' : 'FAIL'}"><i aria-hidden="true">${b.ok ? '✓' : '✗'}</i>${esc(k)}<span class="sr"> ${b.ok ? 'passes' : 'fails'}</span></span>`).join('');
    const running = (p.jobs || []).length;
    li.innerHTML = `<span class="dot ${p.busy || running ? 'busy' : ''}" title="${running ? 'a job is running' : p.busy ? 'the agent is working' : ''}"></span>${esc(p.name)}`
      + `<small>${pd || 'no build yet'}</small>`;
    li.onclick = () => open(p.name);
    li.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(p.name); } };
    ul.append(li);
  }
}

// ---- entering a project ---------------------------------------------------------------------------------------
function chipStopTimers() { clearTimeout(chip.jobTimer); clearTimeout(chip.layoutTimer); chip.jobTimer = chip.layoutTimer = null; }
async function chipEnter(name, info) {
  chipStopTimers(); chip.ov = null; chip.pdk = chip.want || null; chip.want = null; chip.job = null; chip.offset = 0; chip.token++;
  $('#jobbox').hidden = true; $('#joblog').textContent = '';
  if (info && info.skill === false) {
    const d = document.createElement('div'); d.className = 'msg status';
    d.textContent = 'The /ic-design skill is not installed in this repository yet. The chat still works: the agent uses docs/chip-flow.md and the icflow commands.';
    logAdd(d);
  }
  chip.kind = ((await jget('api/chip/projects').catch(() => [])).find(p => p.name === name) || {}).kind || 'chip';
  CHIP_TABS = chip.kind === 'study' ? CHIP_TABS_ALL.filter(([k]) => STUDY_TABS.includes(k)) : CHIP_TABS_ALL;
  if (!CHIP_TABS.some(([k]) => k === chip.tab)) chip.tab = CHIP_TABS[0][0];
  renderChipTabs();
  await chipRefresh(true);
}
function renderChipTabs() {
  const nav = $('#tabs'); nav.innerHTML = ''; nav.setAttribute('role', 'tablist');
  for (const [k, label] of CHIP_TABS) {
    const b = document.createElement('button'); b.textContent = label; b.type = 'button'; b.setAttribute('role', 'tab');
    b.setAttribute('aria-selected', String(k === chip.tab)); b.className = k === chip.tab ? 'active' : '';
    b.onclick = () => chipShow(k); b.onkeydown = (e) => tabKeys(e, k);
    nav.append(b);
  }
}
function tabKeys(e, k) {
  const i = CHIP_TABS.findIndex(([x]) => x === k), n = CHIP_TABS.length;
  const j = e.key === 'ArrowRight' ? (i + 1) % n : e.key === 'ArrowLeft' ? (i + n - 1) % n : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1;
  if (j < 0) return; e.preventDefault(); chipShow(CHIP_TABS[j][0]); $('#tabs').children[j].focus();
}
async function chipShow(k) {
  if (!cur) return; chip.tab = k; chip.token++; clearTimeout(chip.layoutTimer);
  renderChipTabs();
  const view = $('#view'), tok = chip.token;
  view.setAttribute('aria-busy', 'true'); view.innerHTML = '<p class="muted loading">Loading…</p>';
  try {
    if (!chip.ov) await chipLoadOverview();
    if (tok !== chip.token) return;
    const html = await chipTab(k, tok);
    if (tok !== chip.token) return;
    if (html !== null) view.innerHTML = html;
    afterRender(k);
  } catch (e) { view.innerHTML = errBox(e, true); view.querySelector('[data-retry]').onclick = () => { chip.ov = null; chipShow(k); }; }
  finally { view.removeAttribute('aria-busy'); }
}
async function chipLoadOverview() {
  const q = chip.pdk ? `?pdk=${encodeURIComponent(chip.pdk)}` : '';
  chip.ov = await jget(`api/chip/projects/${cur}/overview${q}`);
  chip.pdk = chip.ov.pdk;
  renderChipHead();
  pollJob(true);
}
async function chipRefresh(first) {
  if (!cur || mode !== 'chip') return;
  try { await chipLoadOverview(); } catch (e) { chip.ov = null; $('#chiphead').innerHTML = ''; }
  chipShow(chip.tab);
}

// ---- head: verdict, PDK, actions --------------------------------------------------------------------------------
function renderChipHead() {
  const o = chip.ov, st = o.status, head = $('#chiphead');
  if (o.kind === 'study') {
    head.innerHTML = `<div class="hrow"><div class="htitle"><h2>${esc(o.name)}</h2><span class="verdict none">THERMAL STUDY</span></div></div>
      <p class="hdesc">${esc(o.description)}</p>
      <div class="hrow actions"><button type="button" id="act-thermal" class="primary" title="Run the thermal analysis of this study as a background job">Run thermal analysis</button>
      <span id="act-msg" class="muted small" role="status"></span></div>`;
    $('#act-thermal').onclick = () => startJob('thermal');
    syncActions(); return;
  }
  const v = st ? (st.verdict.ok ? `<span class="verdict pass"><i aria-hidden="true">✓</i>PASS</span>` : `<span class="verdict fail"><i aria-hidden="true">✗</i>FAIL</span>`)
    : `<span class="verdict none"><i aria-hidden="true">·</i>NO BUILD</span>`;
  const pd = o.pdks.map(p => `<button type="button" role="tab" data-pdk="${esc(p)}" aria-selected="${p === chip.pdk}" class="${p === chip.pdk ? 'active' : ''}">${esc(p)}${o.built.includes(p) ? '' : ' <small>(no build)</small>'}</button>`).join('');
  const stages = o.stage_names.map(s => `<option value="${esc(s)}"${s === o.stage_names[o.stage_names.length - 1] ? ' selected' : ''}>${esc(s)}</option>`).join('');
  head.innerHTML = `<div class="hrow"><div class="htitle"><h2>${esc(o.name)}</h2>${v}</div>
    <div class="segs" role="tablist" aria-label="PDK">${pd}</div></div>
    <p class="hdesc">${esc(o.description)}</p>
    <div class="hrow actions"><button type="button" id="act-check" title="icflow check: static checks, a few seconds">Check</button>
      <button type="button" id="act-build" class="primary" title="icflow build: runs the stages in a container; place and route can take minutes to hours">Build</button>
      <label class="inl">until <select id="act-until" aria-label="Build until stage">${stages}</select></label>
      <span id="act-msg" class="muted small" role="status"></span></div>`;
  for (const b of head.querySelectorAll('[data-pdk]')) b.onclick = () => { chip.pdk = b.dataset.pdk; chip.ov = null; chipStopTimers(); chip.offset = 0; $('#joblog').textContent = ''; chipRefresh(); };
  $('#act-check').onclick = () => startJob('check');
  $('#act-build').onclick = () => startJob('build');
  syncActions();
}
function syncActions() {
  const running = chip.job && chip.job.status === 'running';
  for (const id of ['act-check', 'act-build', 'act-until', 'act-thermal']) { const e = $('#' + id); if (e) e.disabled = !!running; }
  const m = $('#act-msg'); if (m && running) m.textContent = `${chip.job.kind} is running${chip.job.pdk === "study" ? "" : " on " + chip.job.pdk}`;
  else if (m && chip.job && chip.job.status !== 'none' && chip.job.status !== 'earlier') m.textContent = `last job: ${chip.job.kind} ${chip.job.status}`;
  else if (m) m.textContent = '';
}
async function startJob(kind) {
  const msg = $('#act-msg'); msg.textContent = 'starting…';
  try {
    const body = {pdk: chip.pdk}; if (kind === 'build') body.until = $('#act-until').value;
    const r = await jpost(`api/chip/projects/${cur}/${kind}`, body);
    chip.job = r.job; chip.offset = 0; $('#joblog').textContent = ''; showJob(r.job); pollJob(false);
  } catch (e) { msg.textContent = ''; msg.innerHTML = `<span class="bad"><i aria-hidden="true">✗</i> ${esc(e.message)}</span>`; }
}

// ---- jobs: live log tail ------------------------------------------------------------------------------------
function showJob(j) {
  const box = $('#jobbox'), log = $('#joblog');
  if (!j || j.status === 'none') { box.hidden = true; return; }
  box.hidden = false;
  const label = j.status === 'earlier' ? 'earlier run' : j.status;
  box.querySelector('summary').innerHTML = `Job log: ${esc(j.command || 'last run')} ${badge(j.status === 'running' ? 'none' : j.status === 'passed' ? 'pass' : j.status === 'failed' ? 'fail' : 'skipped', label)}`;
  if (j.reset) log.textContent = '';
  log.dataset.empty = j.status === 'running' ? 'Running. No output yet: check and the thermal analysis print their result when they end.' : 'This run wrote no output.';
  if (j.log) { const atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 20; log.append(j.log); if (atEnd) log.scrollTop = log.scrollHeight; }
  if (j.status === 'running') box.open = true;
  chip.offset = j.offset ?? chip.offset;
}
async function pollJob(first) {
  clearTimeout(chip.jobTimer);
  if (!cur || mode !== 'chip' || !chip.pdk) return;
  const name = cur, pdk = chip.pdk;
  try {
    const j = await jget(`api/chip/projects/${name}/job?pdk=${encodeURIComponent(pdk)}&offset=${first ? 0 : chip.offset}`);
    if (name !== cur || pdk !== chip.pdk) return;
    const wasRunning = chip.job && chip.job.status === 'running';
    if (first) $('#joblog').textContent = '';
    chip.job = j; showJob(j); syncActions();
    if (j.status === 'running') chip.jobTimer = setTimeout(() => pollJob(false), 1500);
    else if (wasRunning) { chip.ov = null; chipRefresh(); loadProjects(); }
  } catch (e) { chip.jobTimer = setTimeout(() => pollJob(false), 5000); }
}

// ---- tabs -----------------------------------------------------------------------------------------------------
async function chipTab(k, tok) {
  const o = chip.ov;
  if (k === 'overview') return overviewHtml(o);
  if (k === 'report') {
    if (!o.report) return empty('No report yet', o.status ? 'This build has no REPORT.md.' : `There is no build for ${o.pdk}. Start one with Build.`);
    return `<article class="md report">${renderMarkdown(await jget(`api/chip/projects/${cur}/report?pdk=${encodeURIComponent(chip.pdk)}`))}</article>`;
  }
  if (k === 'trace') return traceHtml(o);
  if (VIEWS[k]) return VIEWS[k].html(o, tok);
  if (k === 'sources') return sourcesTab(tok);
  if (k === 'readme') {
    if (!o.readme) return empty('No README', `${o.name} has no README.md.`);
    return `<article class="md">${renderMarkdown(await jget(`api/chip/projects/${cur}/readme`))}</article>`;
  }
  return null;
}
function afterRender(k) {
  const v = $('#view');
  if (k === 'overview') for (const b of v.querySelectorAll('[data-pdkcol]')) b.onclick = () => { chip.pdk = b.dataset.pdkcol; chip.ov = null; chipRefresh(); };
  if (VIEWS[k] && VIEWS[k].after) VIEWS[k].after(chip.ov);
  if (k === 'sources') wireSources();
}

function overviewHtml(o) {
  const st = o.status, parts = [];
  if (!o.icflow) parts.push(`<div class="alert warn" role="status"><b>icflow is not installed</b> in this environment, so the requirement trace and the project checks are unavailable.</div>`);
  const errs = (o.load_issues || []).filter(i => i.severity === 'error');
  if (errs.length) parts.push(`<div class="alert err" role="alert"><b>chip.yaml does not pass the check.</b><ul>${errs.slice(0, 5).map(i => `<li>${esc(i.where ? i.where + ': ' : '')}${esc(i.message)}</li>`).join('')}</ul></div>`);
  if (st && st.stale) parts.push(`<div class="alert warn" role="status"><b>Stale build.</b> The sources or chip.yaml changed after this build on ${esc(o.pdk)}; <code>icflow trace</code> ignores these results. Run Build to refresh.</div>`);
  if (st && st.attention.length) parts.push(`<div class="alert warn" role="status"><b>The verdict is PASS, but ${st.attention.length} metric${st.attention.length > 1 ? 's are' : ' is'} outside the limits</b> the current flow gates on (${esc(st.attention.join(', '))}). The build is older than that gate; run Build to refresh the verdict.</div>`);
  parts.push(verdictHtml(o));
  parts.push(`<section aria-labelledby="h-pipe"><h3 id="h-pipe">Stages</h3>${pipelineHtml(o)}${failDetails(o)}</section>`);
  if (st) {
    for (const g of st.groups) parts.push(`<section aria-labelledby="h-${esc(g.id)}"><h3 id="h-${esc(g.id)}">${esc(g.title)}</h3><div class="tiles">${g.tiles.map(tileHtml).join('')}</div></section>`);
    parts.push(`<section aria-labelledby="h-corners"><h3 id="h-corners">Timing corners</h3>${cornersHtml(st)}</section>`);
    parts.push(`<section aria-labelledby="h-ir"><h3 id="h-ir">IR drop</h3>${irHtml(st)}</section>`);
    if (st.tests.length) parts.push(`<section aria-labelledby="h-tests"><h3 id="h-tests">Tests and proofs</h3>${testsHtml(st)}</section>`);
    parts.push(provHtml(o, st));
  } else parts.push(empty(`No build on ${o.pdk}`, 'There is no status.json for this PDK. Start a Check or a Build above, or pick a PDK that has a build.'));
  return parts.join('');
}
function verdictHtml(o) {
  const st = o.status;
  if (!st) return '';
  const v = st.verdict, r = st.requirements;
  const built = st.mtime ? new Date(st.mtime * 1000).toLocaleString() : '';
  return `<div class="vcard ${v.ok ? 'pass' : 'fail'}"><div><b class="vbig">${v.ok ? '✓ PASS' : '✗ FAIL'}</b> <span class="muted">on ${esc(o.pdk)}, ran until ${esc(st.until)}${built ? ', ' + esc(built) : ''}</span></div>`
    + (v.reasons.length ? `<ul>${v.reasons.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '')
    + (r ? `<div class="muted">Requirements: ${r.covered} of ${r.total} verified, ${r.failing} failing, ${r.unverified} unverified (${r.unverified_must} must)</div>` : '') + `</div>`;
}
function pipelineHtml(o) {
  const cols = o.pdks;
  const head = `<tr><th scope="col">Stage</th>${cols.map(p => `<th scope="col"><button type="button" class="linkish${p === o.pdk ? ' cur' : ''}" data-pdkcol="${esc(p)}" aria-label="Show ${esc(p)}">${esc(p)}</button></th>`).join('')}</tr>`;
  const rows = o.stage_names.map((s, i) => {
    const cells = cols.map(p => {
      const r = o.pipeline[p].stages[i];
      if (!o.pipeline[p].present) return `<td>${badge('none')}</td>`;
      return `<td>${badge(r.carried ? 'carried' : r.status)}${r.carried ? ` <span class="muted small">was ${esc(r.status)}</span>` : ''}${r.wall_s != null && !r.carried && r.status !== 'skipped' && s !== 'check' ? ` <span class="muted small">${dur(r.wall_s)}</span>` : ''}</td>`;
    }).join('');
    const h = o.pipeline[o.pdk].stages[i].help;
    return `<tr><th scope="row" title="${esc(h)}">${esc(s)}<span class="sr">: ${esc(h)}</span></th>${cells}</tr>`;
  }).join('');
  const verdicts = `<tr class="total"><th scope="row">Verdict</th>${cols.map(p => { const b = o.pipeline[p]; return `<td>${!b.present ? badge('none') : b.ok ? badge('pass', 'PASS') : badge('fail', 'FAIL')}${b.stale ? ' <span class="muted small">stale</span>' : ''}</td>`; }).join('')}</tr>`;
  return `<div class="tablewrap"><table class="grid pipe"><caption class="sr">Stage status per PDK</caption><thead>${head}</thead><tbody>${rows}${verdicts}</tbody></table></div>`;
}
function failDetails(o) {
  const rows = o.pipeline[o.pdk].stages.filter(r => (r.status === 'fail' || r.status === 'error') && r.messages.length);
  return rows.map(r => `<details class="alert err" open><summary>${esc(r.stage)}: ${esc(r.status)}</summary><pre>${esc(r.messages.join('\n'))}</pre></details>`).join('');
}
function tileHtml(t) {
  const [m, w] = TILE_MARK[t.state] || ['', ''];
  const val = t.state === 'missing' ? '<span class="na">not in this build</span>' : `<b>${esc(t.text)}</b>${t.unit ? `<span class="unit">${esc(t.unit)}</span>` : ''}`;
  return `<div class="tile ${esc(t.state)}" title="${esc(t.source)}"><span class="tl">${esc(t.label)}</span><div class="tv">${m ? `<i class="mark" aria-hidden="true">${m}</i><span class="sr">${esc(w)}: </span>` : ''}${val}</div>`
    + `<span class="tn">${esc(t.note)}</span></div>`;
}
function cornersHtml(st) {
  if (!st.corners.length) return `<p class="muted">This build holds no per-corner table (<code>sta.corners</code> and <code>raw/sta.metrics.json</code> are absent).</p>`;
  const f = (v, bad) => `<td class="n${bad ? ' bad' : ''}">${v == null ? '–' : bad ? '<i aria-hidden="true">✗</i> ' + num(v) : num(v)}</td>`;
  const rows = st.corners.map(c => `<tr><th scope="row">${esc(c.corner)}</th>${f(c.setup_slack_ns, c.setup_slack_ns < 0)}${f(c.hold_slack_ns, c.hold_slack_ns < 0)}${f(c.max_slew_violations, c.max_slew_violations > 0)}${f(c.max_cap_violations, c.max_cap_violations > 0)}${f(c.max_fanout_violations, false)}</tr>`).join('');
  return `<div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Corner</th><th scope="col" class="n">Setup slack ns</th><th scope="col" class="n">Hold slack ns</th><th scope="col" class="n">Max slew viol.</th><th scope="col" class="n">Max cap viol.</th><th scope="col" class="n">Max fanout viol.</th></tr></thead><tbody>${rows}</tbody></table></div>`
    + `<p class="muted small">Source: ${esc(st.corners_source)}. Slack must be at least 0; slew and capacitance violations must be 0; fanout is a guideline.</p>`;
}
function irHtml(st) {
  if (!st.ir_drop.length) return `<p class="muted">No IR drop result in this build.</p>`;
  const rows = st.ir_drop.map(r => `<tr><th scope="row">${esc(r.net)}</th><td>${esc(r.corner || '–')}</td><td class="n">${num(r.supply_v, 3)}</td><td class="n">${r.worst_drop_v == null ? '–' : num(r.worst_drop_v * 1e3, 3)}</td><td class="n">${r.worst_pct == null ? '–' : num(r.worst_pct, 3)}</td><td>${r.ok == null ? badge('skipped', 'n/a') : r.ok ? badge('pass', 'within') : badge('fail', 'over limit')}</td></tr>`).join('');
  return `<div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Net</th><th scope="col">Corner</th><th scope="col" class="n">Supply V</th><th scope="col" class="n">Worst drop mV</th><th scope="col" class="n">% of supply</th><th scope="col">Limit ${st.ir_limit_pct == null ? '' : num(st.ir_limit_pct) + ' %'}</th></tr></thead><tbody>${rows}</tbody></table></div><p class="muted small">Source: ${esc(st.ir_source)}.</p>`;
}
function testsHtml(st) {
  const rows = st.tests.map(t => `<tr><th scope="row">${esc(t.name)}</th><td>${esc(t.kind)}${t.level ? ' ' + esc(t.level) : ''}</td><td>${t.ok == null ? badge('skipped', 'open') : t.ok ? badge('pass') : badge('fail')}</td><td class="wrap">${esc(t.message)}</td></tr>`).join('');
  return `<div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Name</th><th scope="col">Kind</th><th scope="col">Result</th><th scope="col">Message</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function provHtml(o, st) {
  const m = st.manifest;
  if (!m) return '';
  const tv = Object.entries(m.tool_versions || {}).map(([k, v]) => `<tr><th scope="row">${esc(k)}</th><td>${esc(String(v).split('\n')[0])}</td></tr>`).join('');
  return `<details class="prov"><summary>Tool versions and image</summary><p class="muted small">Image <code>${esc(m.image || '')}</code>, cell library <code>${esc(m.cell_library || '')}</code></p><div class="tablewrap"><table class="grid"><tbody>${tv}</tbody></table></div></details>`;
}

function traceHtml(o) {
  const t = o.trace;
  if (!t) return empty('No requirement trace', o.icflow ? 'chip.yaml does not load, so the requirements cannot be matched with results.' : 'icflow is not installed in this environment.');
  const rows = t.rows.map(r => {
    const b = r.status === 'FAIL' ? badge('fail', 'FAIL') : r.status === 'UNVERIFIED' ? badge('skipped', 'unverified')
      : badge('pass', r.status === 'pass' ? 'verified' : `verified (${r.status})`);
    return `<tr><th scope="row">${esc(r.id)}</th><td><span class="prio ${esc(r.priority)}">${esc(r.priority)}</span></td><td class="wrap">${esc(r.text)}${r.reason ? `<div class="muted small">${esc(r.reason)}</div>` : ''}</td>`
      + `<td class="wrap"><b>${esc(r.method)}</b>${r.measures.map(m => { const ok = m.endsWith(':ok'), bad = m.endsWith(':FAIL'); return `<div class="small ${bad ? 'bad' : ''}">${bad ? '<i aria-hidden="true">✗</i> ' : ok ? '<i aria-hidden="true">✓</i> ' : ''}${esc(m.replace(/:(ok|FAIL|n\/a)$/, ''))}</div>`; }).join('')}</td><td>${b}</td></tr>`;
  }).join('');
  const lim = t.limits.length ? `<h3>Limits</h3><div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Name</th><th scope="col">Metric</th><th scope="col">Needs</th><th scope="col" class="n">Value</th><th scope="col">Result</th></tr></thead><tbody>${t.limits.map(l => `<tr><th scope="row">${esc(l.name)}</th><td><code>${esc(l.metric)}</code></td><td>${esc(l.bound)}</td><td class="n">${num(l.value, 5)}</td><td>${l.ok == null ? badge('skipped', 'no value') : l.ok ? badge('pass', 'ok') : badge('fail')}</td></tr>`).join('')}</tbody></table></div>` : '';
  return `${t.note ? `<div class="alert warn" role="status">${esc(t.note)}</div>` : ''}<p class="sumline"><b>${t.covered} of ${t.total}</b> verified, ${t.failing} failing, ${t.unverified} unverified (${t.unverified_must} must). Same data as <code>icflow trace</code>.</p>`
    + `<div class="tablewrap"><table class="grid trace"><thead><tr><th scope="col">ID</th><th scope="col">Priority</th><th scope="col">Requirement</th><th scope="col">Verified by</th><th scope="col">Status</th></tr></thead><tbody>${rows}</tbody></table></div>${lim}`;
}

// ---- sources ------------------------------------------------------------------------------------------------------
async function sourcesTab() {
  const s = await jget(`api/chip/projects/${cur}/sources`);
  chip.sources = s;
  if (!s.groups.length) return empty('No source files', 'chip.yaml names no file that exists.');
  const groups = s.groups.map(g => `<section><h3>${esc(g.title)}</h3><ul class="files">${g.files.map(f => `<li><button type="button" class="file${chip.source === f.path ? ' active' : ''}" data-path="${esc(f.path)}"${f.shown ? '' : ' disabled'}>${esc(f.path)} <small>${bytes(f.bytes)}${f.shown ? '' : ', not shown'}</small></button></li>`).join('')}</ul></section>`).join('');
  return `<div class="sources">${groups}</div><div id="srcview" aria-live="polite"></div>`;
}
function wireSources() {
  for (const b of $('#view').querySelectorAll('[data-path]')) b.onclick = async () => {
    chip.source = b.dataset.path;
    for (const x of $('#view').querySelectorAll('[data-path]')) x.classList.toggle('active', x === b);
    const box = $('#srcview'); box.innerHTML = '<p class="muted loading">Loading…</p>';
    try {
      const txt = await jget(`api/chip/projects/${cur}/source?path=${encodeURIComponent(b.dataset.path)}`);
      const lines = String(txt).split('\n');
      box.innerHTML = `<div class="srchead"><b>${esc(b.dataset.path)}</b><span class="muted small">${lines.length} lines, read only</span></div><pre class="code" tabindex="0">${esc(txt)}</pre>`;
      box.scrollIntoView({block: 'nearest'});
    } catch (e) { box.innerHTML = errBox(e); }
  };
}
