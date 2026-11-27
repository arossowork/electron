// Design views of the chip side: timing paths, RTL hierarchy and schematics, layout with zoom and pan and the maps of the flow,
// waveforms, thermal. Plain JS and canvas/SVG, no library. Uses the helpers of chip.js (`esc`, `jget`, `jpost`, `badge`, `empty`,
// `errBox`, `bytes`, `num`, `chip`, `VIEWS`) and the tokens of app.css. Every server string goes through `esc`.
const nf = (v, d = 3) => { if (v == null || !isFinite(v)) return '–'; const [m, e] = Number(v).toPrecision(d).split('e'); const mm = m.includes('.') ? m.replace(/\.?0+$/, '') : m; return e ? `${mm}e${e.replace('+', '').replace(/^(-?)0+(?=\d)/, '$1')}` : mm; };
const stateBox = (title, text, btn) => `<div class="empty"><h3>${esc(title)}</h3><p>${esc(text)}</p>${btn || ''}</div>`;
const spinBox = (title, text) => `<div class="empty" aria-live="polite"><div class="spin" aria-hidden="true"></div><h3>${esc(title)}</h3><p>${esc(text)}</p></div>`;
const q = (o) => `?pdk=${encodeURIComponent(chip.pdk)}`;
const cssv = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

// ---- colour maps (perceptually uniform: viridis for counts, inferno for temperature) ----------------------------
const VIRIDIS = ['#440154', '#472d7b', '#3b528b', '#2c728e', '#21918c', '#28ae80', '#5ec962', '#addc30', '#fde725'];
const INFERNO = ['#000004', '#1b0c41', '#4a0c6b', '#781c6d', '#a52c60', '#cf4446', '#ed6925', '#fb9b06', '#f7d13d', '#fcffa4'];
function hex(c) { return [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)); }
function ramp(stops, t) {
  t = Math.min(1, Math.max(0, t)); const f = t * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(f)), u = f - i;
  const a = hex(stops[i]), b = hex(stops[i + 1]);
  return `rgb(${a.map((x, k) => Math.round(x + (b[k] - x) * u)).join(',')})`;
}
function legend(host, stops, lo, hi, label) {
  const c = document.createElement('canvas'); c.width = 256; c.height = 1; c.className = 'lgbar'; c.setAttribute('role', 'img'); c.setAttribute('aria-label', `colour scale ${label} from ${nf(lo)} to ${nf(hi)}`);
  const g = c.getContext('2d'); for (let i = 0; i < 256; i++) { g.fillStyle = ramp(stops, i / 255); g.fillRect(i, 0, 1, 1); }
  host.innerHTML = ''; host.append(c);
  const t = document.createElement('div'); t.className = 'lgtxt small muted'; t.innerHTML = `<span>${esc(nf(lo))}</span><span>${esc(label)}</span><span>${esc(nf(hi))}</span>`; host.append(t);
}

// ---- zoom and pan viewport ----------------------------------------------------------------------------------------
// host: element with class .vp holding .vp-inner (the content, natural size nw x nh). opts.coord(u, v) -> text of the cursor, opts.umPerPx -> scale bar.
function viewport(host, nw, nh, opts = {}) {
  const inner = host.querySelector('.vp-inner'), info = host.querySelector('.vp-info'), bar = host.querySelector('.vp-bar');
  let k = 1, x = 0, y = 0, fitK = 1;
  const apply = () => {
    inner.style.transform = `translate(${x}px,${y}px) scale(${k})`;
    if (bar && opts.umPerPx) {
      const per = opts.umPerPx / k;      // um per screen px
      const nice = [1, 2, 5].flatMap(m => [0.1, 1, 10, 100, 1000, 10000].map(e => m * e)).sort((a, b) => a - b).find(v => v / per >= 70) || 10000;
      bar.style.width = (nice / per) + 'px'; bar.textContent = nice >= 1000 ? (nice / 1000) + ' mm' : nice + ' µm'; bar.hidden = false;
    }
  };
  const fit = () => { const r = host.getBoundingClientRect(); fitK = Math.min(r.width / nw, r.height / nh) || 1; k = fitK; x = (r.width - nw * k) / 2; y = (r.height - nh * k) / 2; apply(); };
  const zoomAt = (cx, cy, f) => { const nk = Math.min(Math.max(k * f, fitK * 0.8), fitK * 60); x = cx - (cx - x) * (nk / k); y = cy - (cy - y) * (nk / k); k = nk; apply(); };
  const center = (f) => { const r = host.getBoundingClientRect(); zoomAt(r.width / 2, r.height / 2, f); };
  host.addEventListener('wheel', (e) => { e.preventDefault(); const r = host.getBoundingClientRect(); zoomAt(e.clientX - r.left, e.clientY - r.top, e.deltaY < 0 ? 1.2 : 1 / 1.2); }, {passive: false});
  let drag = null;
  host.addEventListener('pointerdown', (e) => { if (e.target.closest('button')) return; drag = {px: e.clientX, py: e.clientY, x, y}; host.setPointerCapture(e.pointerId); host.classList.add('grab'); });
  host.addEventListener('pointermove', (e) => {
    const r = host.getBoundingClientRect();
    if (drag) { x = drag.x + e.clientX - drag.px; y = drag.y + e.clientY - drag.py; apply(); }
    if (info && opts.coord) { const u = (e.clientX - r.left - x) / k, v = (e.clientY - r.top - y) / k; info.textContent = u >= 0 && v >= 0 && u <= nw && v <= nh ? opts.coord(u, v) : ''; }
  });
  host.addEventListener('pointerup', () => { drag = null; host.classList.remove('grab'); });
  host.addEventListener('dblclick', (e) => { const r = host.getBoundingClientRect(); zoomAt(e.clientX - r.left, e.clientY - r.top, 2); });
  host.addEventListener('keydown', (e) => {
    const m = {'+': () => center(1.3), '=': () => center(1.3), '-': () => center(1 / 1.3), '0': fit, ArrowLeft: () => { x += 40; apply(); }, ArrowRight: () => { x -= 40; apply(); }, ArrowUp: () => { y += 40; apply(); }, ArrowDown: () => { y -= 40; apply(); }}[e.key];
    if (m) { e.preventDefault(); m(); }
  });
  const btn = (sel, fn) => { const b = host.querySelector(sel); if (b) b.onclick = fn; };
  btn('[data-vp=in]', () => center(1.4)); btn('[data-vp=out]', () => center(1 / 1.4)); btn('[data-vp=fit]', fit);
  btn('[data-vp=one]', () => { const r = host.getBoundingClientRect(); k = 1; x = (r.width - nw) / 2; y = (r.height - nh) / 2; apply(); });
  new ResizeObserver(() => { if (Math.abs(k - fitK) < 1e-6) fit(); }).observe(host);
  fit(); return {fit};
}
const vpShell = (inner, extra = '') => `<div class="vp" tabindex="0" role="group" aria-label="Zoomable view. Scroll to zoom, drag to pan, plus and minus keys, 0 to fit"><div class="vp-inner">${inner}</div>`
  + `<div class="vp-tools"><button type="button" data-vp="in" aria-label="Zoom in">+</button><button type="button" data-vp="out" aria-label="Zoom out">−</button><button type="button" data-vp="fit" aria-label="Fit to window">Fit</button><button type="button" data-vp="one" aria-label="Actual size">1:1</button></div>`
  + `<div class="vp-info small" aria-live="off"></div><div class="vp-bar small" hidden></div>${extra}</div>`;
function whenImage(img, fn) { if (img.complete && img.naturalWidth) fn(); else img.addEventListener('load', fn, {once: true}); }

// ---- timing ------------------------------------------------------------------------------------------------------------
VIEWS.timing = {
  async html(o) {
    const T = await jget(`api/chip/projects/${cur}/timing${q()}`);
    chip.timing = T;
    if (T.state !== 'ready') return stateBox('No timing paths', T.reason || 'The build holds no STA reports.');
    const corners = T.corners.map(c => `<option>${esc(c)}</option>`).join('');
    return `<div class="toolbar"><div class="segs" role="radiogroup" aria-label="Check type"><label><input type="radio" name="tkind" value="setup" checked> Setup</label><label><input type="radio" name="tkind" value="hold"> Hold</label></div>
      <label class="inl">Corner <select id="tcorner" aria-label="Corner"><option value="">all ${T.corners.length}</option>${corners}</select></label>
      <label class="inl"><input type="checkbox" id="tall"> every path (${T.rows.length}), not only the worst per corner</label></div>
      <div id="tbl"></div><div id="tdet" aria-live="polite"></div><p class="muted small">Source: ${esc(T.source)} (OpenSTA reports of the post-route analysis). Slack must be at least 0.</p>`;
  },
  after() {
    const T = chip.timing; if (!T || T.state !== 'ready') return;
    const draw = () => {
      const kind = document.querySelector('input[name=tkind]:checked').value, c = $('#tcorner').value, all = $('#tall').checked;
      let rows = T.rows.filter(r => r.kind === kind && (!c || r.corner === c));
      if (!all) { const seen = new Set(); rows = rows.filter(r => !seen.has(r.corner) && seen.add(r.corner)); }
      rows.sort((a, b) => a.slack - b.slack);
      $('#tbl').innerHTML = rows.length ? `<div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Corner</th><th scope="col">Start point</th><th scope="col">End point</th><th scope="col" class="n">Slack ns</th><th scope="col">Result</th></tr></thead><tbody>`
        + rows.map((r, i) => `<tr class="clickrow" tabindex="0" data-i="${T.rows.indexOf(r)}"><th scope="row">${esc(r.corner)}</th><td class="wrap"><code>${esc(r.start)}</code><div class="muted small">${esc(r.start_kind)}</div></td><td class="wrap"><code>${esc(r.end)}</code><div class="muted small">${esc(r.end_kind)}</div></td><td class="n${r.met ? '' : ' bad'}">${nf(r.slack, 4)}</td><td>${r.met ? badge('pass', 'met') : badge('fail', 'violated')}</td></tr>`).join('') + '</tbody></table></div>'
        : '<p class="muted">No path for this selection.</p>';
      for (const tr of $('#tbl').querySelectorAll('tr.clickrow')) {
        const open = () => { const r = T.rows[+tr.dataset.i]; $('#tdet').innerHTML = `<div class="srchead"><b>${esc(r.start)} → ${esc(r.end)}</b><span class="muted small">${esc(r.corner)}, ${esc(r.kind)}, arrival ${nf(r.arrival, 4)} ns, required ${nf(r.required, 4)} ns</span></div><pre class="code" tabindex="0">${esc(r.text)}</pre>`; $('#tdet').scrollIntoView({block: 'nearest'}); };
        tr.onclick = open; tr.onkeydown = (e) => { if (e.key === 'Enter') open(); };
      }
    };
    for (const e of document.querySelectorAll('input[name=tkind], #tcorner, #tall')) e.onchange = draw;
    draw();
  },
};

// ---- RTL ---------------------------------------------------------------------------------------------------------------
VIEWS.rtl = {
  async html(o, tok) {
    const R = await jget(`api/chip/projects/${cur}/rtl`);
    chip.rtl = R;
    if (R.state === 'no-project') return stateBox('RTL not available', R.reason);
    if (R.state === 'rendering') { chip.layoutTimer = setTimeout(() => { if (tok === chip.token) chipShow('rtl'); }, 2500); return spinBox('Drawing the RTL…', 'Yosys reads the sources and draws every module in the tool container. The page stays usable.'); }
    if (R.state === 'not-rendered') {
      return stateBox('RTL not drawn yet', `Yosys will read the ${R.files} source file${R.files === 1 ? '' : 's'}, build the module hierarchy and draw one schematic per module. Drawings are cached by the source hash.`,
        (R.can_render ? '<button type="button" class="primary" id="rtlgo">Draw the RTL</button>' : `<p class="alert warn" role="status">Drawing needs docker and the tool image. ${esc(R.reason)}</p><button type="button" id="rtlgo" disabled>Draw the RTL</button>`)
        + (R.error ? `<p class="alert err" role="alert">The last run failed: ${esc(R.error)}</p>` : '') + '<p id="rtlmsg" class="muted small" role="status"></p>');
    }
    return `<div class="rtl"><section><h3>Module hierarchy</h3><div id="rtltree" class="tree" role="tree" aria-label="Module hierarchy"></div></section><section><h3 id="rtlname">Schematic</h3><div id="rtlmeta" class="muted small"></div><div id="rtlfig"></div></section><section><h3>Source</h3><div id="rtlsrc"></div></section></div>`;
  },
  after() {
    const R = chip.rtl;
    if (R.state === 'not-rendered') {
      const b = $('#rtlgo'); if (b && !b.disabled) b.onclick = async () => { b.disabled = true; try { await jpost(`api/chip/projects/${cur}/render-rtl`, {}); chipShow('rtl'); } catch (e) { b.disabled = false; $('#rtlmsg').innerHTML = `<span class="bad"><i aria-hidden="true">✗</i> ${esc(e.message)}</span>`; } };
      return;
    }
    if (R.state !== 'ready') return;
    const mods = R.modules; const byDisp = {};
    const tree = (mn, mult, depth, path) => {
      const m = mods[mn]; if (!m) return '';
      const kids = path.includes(mn) ? '' : m.children.map(c => tree(c.module, c.count, depth + 1, [...path, mn])).join('');
      return `<div class="tnode" role="treeitem" aria-level="${depth + 1}"><button type="button" class="tbtn" data-mod="${esc(mn)}" style="padding-left:${6 + depth * 16}px"><b>${esc(m.name)}</b>${mult > 1 ? ` <span class="prio">×${mult}</span>` : ''}<span class="muted small"> ${m.cells} cells${m.flipflops ? `, ${m.flipflops} flip-flops` : ''}${m.file ? `, ${esc(m.file)}:${m.line0 ?? ''}` : ''}</span></button>${kids}</div>`;
    };
    $('#rtltree').innerHTML = tree(R.top, 1, 0, []);
    const pick = async (mn) => {
      const m = mods[mn];
      for (const b of $('#rtltree').querySelectorAll('.tbtn')) b.classList.toggle('active', b.dataset.mod === mn);
      $('#rtlname').textContent = `Schematic: ${m.name}`;
      $('#rtlmeta').textContent = `${m.inputs} inputs, ${m.outputs} outputs, ${m.cells} cells (${Object.entries(m.types).map(([k, v]) => v + ' ' + k.replace(/^\$/, '')).join(', ') || 'instances only'})`;
      const fig = $('#rtlfig');
      if (m.svg) {
        fig.innerHTML = (m.drawn === 'hierarchy' ? `<p class="alert warn" role="status">${esc(m.note)}</p>` : '') + vpShell(`<img id="rtlimg" src="api/chip/projects/${cur}/rtl/svg?m=${encodeURIComponent(m.id)}" alt="Schematic of ${esc(m.name)}" draggable="false">`).replace('class="vp"', 'class="vp tall"');
        const img = $('#rtlimg'); whenImage(img, () => { const f = Math.min(1, 4000 / Math.max(img.naturalWidth, img.naturalHeight)), w = Math.round(img.naturalWidth * f), h = Math.round(img.naturalHeight * f); img.style.width = w + 'px'; img.style.height = h + 'px'; viewport(fig.querySelector('.vp'), w, h, {}); });
      } else fig.innerHTML = stateBox(m.cells ? 'Too large to draw' : 'Nothing to draw', m.note || '');
      const box = $('#rtlsrc');
      if (!m.file) { box.innerHTML = '<p class="muted">No source location for this module.</p>'; return; }
      box.innerHTML = '<p class="muted loading">Loading…</p>';
      try {
        const txt = await jget(`api/chip/projects/${cur}/source?path=${encodeURIComponent(m.file)}`);
        const lines = String(txt).split('\n');
        box.innerHTML = `<div class="srchead"><b>${esc(m.file)}</b><span class="muted small">lines ${m.line0}–${m.line1} are this module, read only</span></div><div class="code numbered" tabindex="0">` + lines.map((l, i) => `<div class="ln${i + 1 >= m.line0 && i + 1 <= m.line1 ? ' hit' : ''}" id="L${i + 1}"><span class="no">${i + 1}</span><span class="tx">${esc(l) || ' '}</span></div>`).join('') + '</div>';
        const first = box.querySelector('.hit'); if (first) first.closest('.code').scrollTop = Math.max(0, first.offsetTop - 40);
      } catch (e) { box.innerHTML = errBox(e); }
    };
    for (const b of $('#rtltree').querySelectorAll('.tbtn')) b.onclick = () => pick(b.dataset.mod);
    pick(chip.rtlSel && mods[chip.rtlSel] ? chip.rtlSel : R.top);
    for (const b of $('#rtltree').querySelectorAll('.tbtn')) b.addEventListener('click', () => { chip.rtlSel = b.dataset.mod; });
  },
};

// ---- layout ------------------------------------------------------------------------------------------------------------
VIEWS.layout = {
  async html(o, tok) {
    const [L, M] = await Promise.all([jget(`api/chip/projects/${cur}/layout${q()}`), jget(`api/chip/projects/${cur}/maps${q()}`).catch(() => ({state: 'missing', reason: 'the maps could not be read'}))]);
    chip.layout = L; chip.maps = M;
    if (L.layers === 'rendering') chip.layoutTimer = setTimeout(() => { if (tok === chip.token) chipShow('layout'); }, 3000);
    if (L.state === 'no-gds' && M.state !== 'ready') return stateBox('No layout yet', L.reason);
    if (L.state === 'too-large' && !L.images.length) return stateBox('Too large to draw', L.reason);
    const views = [...L.images.map(i => ({id: 'img:' + i.id, label: i.label})), ...(M.state === 'ready' ? [{id: 'map:pins', label: 'Pins'}, ...(M.density ? [{id: 'map:density', label: 'Placement density'}] : []), ...Object.keys(M.ir || {}).map(n => ({id: 'map:ir:' + n, label: 'IR drop ' + n}))] : [])];
    chip.lviews = views; if (!views.some(v => v.id === chip.lview)) chip.lview = views[0] && views[0].id;
    let note = '';
    if (L.layers === 'not-rendered') note = `<div class="alert" role="status"><b>Layer renders:</b> the flow's image is shown. KLayout can render every metal layer, the vias and the cells separately, with a scale bar. `
      + (L.can_render ? '<button type="button" class="primary" id="layrender">Render layers</button>' : `<span class="muted">Needs docker and the tool image. ${esc(L.reason)}</span> <button type="button" id="layrender" disabled>Render layers</button>`)
      + (L.error ? `<div class="bad small" role="alert"><i aria-hidden="true">✗</i> The last render failed: ${esc(L.error)}</div>` : '') + ' <span id="rmsg" class="muted small" role="status"></span></div>';
    else if (L.layers === 'rendering') note = '<div class="alert" role="status" aria-live="polite"><span class="spin inl" aria-hidden="true"></span> Rendering the layers with KLayout. The page stays usable; the buttons appear when it is done.</div>';
    else if (L.layers === 'too-large') note = `<div class="alert warn" role="status"><b>Too large to render layers.</b> ${esc(L.reason)}</div>`;
    const die = M.state === 'ready' ? `die ${nf(M.die[2] - M.die[0], 4)} × ${nf(M.die[3] - M.die[1], 4)} µm` : '';
    return `${note}<div class="toolbar"><div class="segs" id="lviews" role="radiogroup" aria-label="Layout view">${views.map(v => `<label class="seg"><input type="radio" name="lview" value="${esc(v.id)}"${v.id === chip.lview ? ' checked' : ''}><span>${esc(v.label)}</span></label>`).join('')}</div></div>`
      + `<div id="lstage"></div><p class="muted small" id="lcap">${esc(die)}${L.gds ? `, GDS ${esc(L.gds)} ${bytes(L.gds_bytes)}` : ''}${M.state !== 'ready' && M.reason ? `. Maps: ${esc(M.reason)}` : ''}</p>`;
  },
  after() {
    const L = chip.layout, M = chip.maps;
    const rb = $('#layrender'); if (rb && !rb.disabled) rb.onclick = async () => { rb.disabled = true; try { await jpost(`api/chip/projects/${cur}/render`, {pdk: chip.pdk}); chipShow('layout'); } catch (e) { rb.disabled = false; $('#rmsg').innerHTML = `<span class="bad"><i aria-hidden="true">✗</i> ${esc(e.message)}</span>`; } };
    const draw = () => {
      const id = (document.querySelector('input[name=lview]:checked') || {}).value; chip.lview = id; const st = $('#lstage');
      if (!id) { st.innerHTML = ''; return; }
      if (id.startsWith('img:')) {
        const im = L.images.find(i => 'img:' + i.id === id.slice(0)), gid = id.slice(4);
        const src = `api/chip/projects/${cur}/layout/image?g=${encodeURIComponent(gid)}&pdk=${encodeURIComponent(chip.pdk)}&v=${im.bytes}`;
        st.innerHTML = vpShell(`<img id="limg" src="${src}" alt="${esc(im.label)} of ${esc(cur)} on ${esc(chip.pdk)}" draggable="false">`).replace('class="vp"', 'class="vp tall"');
        const img = $('#limg');
        whenImage(img, () => {
          let opts = {};
          if (im.scaled && L.meta) { const w = L.meta.box[2] - L.meta.box[0], h = L.meta.box[3] - L.meta.box[1], b = L.meta.bbox; opts = {umPerPx: w / img.naturalWidth, coord: (u, v) => `x ${nf(L.meta.box[0] + u * w / img.naturalWidth, 4)} µm, y ${nf(L.meta.box[3] - v * h / img.naturalHeight, 4)} µm`}; }
          viewport(st.querySelector('.vp'), img.naturalWidth, img.naturalHeight, opts);
        });
        return;
      }
      const kind = id.split(':')[1], net = id.split(':')[2];
      const die = M.die, W = 1200, w = die[2] - die[0], h = die[3] - die[1], H = Math.max(200, Math.round(W * h / w)), s = W / w;
      st.innerHTML = vpShell(`<canvas id="lmap" width="${W}" height="${H}" role="img" aria-label="${esc(id)} map of the die"></canvas>`).replace('class="vp"', 'class="vp tall"') + '<div id="lgd" class="lgd"></div><p class="muted small" id="lnote"></p>';
      const cv = $('#lmap'), g = cv.getContext('2d');
      g.fillStyle = '#ffffff'; g.fillRect(0, 0, W, H);
      let coord = (u, v) => `x ${nf(u / s + die[0], 4)} µm, y ${nf((H - v) / s + die[1], 4)} µm`;
      if (kind === 'density') {
        const d = M.density, bw = W / d.nx, bh = H / d.ny;
        for (let j = 0; j < d.ny; j++) for (let i = 0; i < d.nx; i++) { g.fillStyle = ramp(VIRIDIS, d.bins[j * d.nx + i] / (d.max || 1)); g.fillRect(i * bw, H - (j + 1) * bh, bw + 0.5, bh + 0.5); }
        legend($('#lgd'), VIRIDIS, 0, d.max, 'logic instances per bin');
        $('#lnote').textContent = `${d.total} logic instances in ${d.nx} × ${d.ny} bins from the final DEF (fillers, decaps and tap cells left out). Cell area is not in the DEF, so this is a count, not a utilisation.`;
        coord = (u, v) => { const i = Math.min(d.nx - 1, Math.floor(u / bw)), j = Math.min(d.ny - 1, Math.floor((H - v) / bh)); return `x ${nf(u / s + die[0], 4)} µm, y ${nf((H - v) / s + die[1], 4)} µm: ${d.bins[j * d.nx + i]} instances`; };
      } else if (kind === 'ir') {
        const r = M.ir[net], low = net.toUpperCase().includes('GND') || net.toUpperCase().includes('VSS');
        const ref = low ? r.vmin : r.vmax, mag = (p) => Math.abs(p[2] - ref), top = Math.max(...r.points.map(mag), 1e-12);
        for (const p of r.points) { g.fillStyle = ramp(INFERNO, mag(p) / top); g.fillRect((p[0] - die[0]) * s - 3, H - (p[1] - die[1]) * s - 3, 6, 6); }
        legend($('#lgd'), INFERNO, 0, top * 1e3, `drop in mV (${low ? 'bounce above' : 'below'} ${nf(ref, 5)} V)`);
        $('#lnote').textContent = `${r.n} nodes of the ${net} grid from the flow's IR-drop report (${r.points.length} drawn); worst drop ${nf(top * 1e3, 3)} mV.`;
      }
      // outline and pins on every map
      g.strokeStyle = '#334155'; g.lineWidth = 2; g.strokeRect(1, 1, W - 2, H - 2);
      if (kind === 'pins' || kind === 'density' || kind === 'ir') {
        const many = M.pins.length > 60;
        g.font = '13px system-ui'; g.fillStyle = '#0f172a';
        for (const p of M.pins) {
          const X = (p.x - die[0]) * s, Y = H - (p.y - die[1]) * s;
          g.fillStyle = p.dir === 'input' ? '#2563eb' : p.dir === 'output' ? '#c2410c' : '#475569'; g.strokeStyle = '#ffffff'; g.lineWidth = 1.5;
          g.beginPath();
          if (p.dir === 'input') g.arc(X, Y, 5, 0, 7); else if (p.dir === 'output') { g.moveTo(X, Y - 6); g.lineTo(X + 6, Y); g.lineTo(X, Y + 6); g.lineTo(X - 6, Y); g.closePath(); } else g.rect(X - 5, Y - 5, 10, 10);
          g.fill(); g.stroke();
          if (kind === 'pins' && !many) { g.fillStyle = '#0f172a'; g.textAlign = X < W / 2 ? 'left' : 'right'; g.fillText(p.name, X + (X < W / 2 ? 9 : -9), Y + 4); }
        }
        if (kind === 'pins') { legend($('#lgd'), ['#ffffff', '#ffffff'], 0, 0, ''); $('#lgd').innerHTML = '<span class="small"><span class="pinkey in" aria-hidden="true"></span> input &nbsp; <span class="pinkey out" aria-hidden="true"></span> output &nbsp; <span class="pinkey io" aria-hidden="true"></span> inout</span>'; $('#lnote').textContent = `${M.pin_count} signal pins from the final DEF${many ? '; names are hidden above 60 pins, hover is not available on the die edge' : ''}.`; }
      }
      viewport(st.querySelector('.vp'), W, H, {umPerPx: 1 / s, coord});
    };
    for (const e of document.querySelectorAll('input[name=lview]')) e.onchange = draw;
    draw();
  },
};

// ---- waveforms ---------------------------------------------------------------------------------------------------------
VIEWS.waves = {
  async html() {
    const W = await jget(`api/chip/projects/${cur}/waves${q()}`);
    chip.waves = W;
    const logs = W.logs.length ? `<details class="prov"${W.files.length ? '' : ' open'}><summary>Simulation logs (${W.logs.length})</summary>${W.logs.map(l => `<div class="srchead"><b>${esc(l.test)}</b></div><pre class="code" tabindex="0">${esc(l.text)}</pre>`).join('')}</details>` : '';
    if (!W.files.length) return `${stateBox('No waveform kept by this build', 'The simulation stage keeps the log and the test result, not a value change dump, and this build has no formal cover trace. The flow is not changed to produce one; the logs are below.')}${logs}`;
    return `<div class="toolbar"><label class="inl">Trace <select id="vfile" aria-label="Waveform file">${W.files.map(f => `<option value="${esc(f.path)}">${esc(f.label)} (${esc(f.kind)}, ${bytes(f.bytes)})</option>`).join('')}</select></label></div><div id="wv"></div>${logs}`;
  },
  after() {
    const W = chip.waves; if (!W.files.length) return;
    const load = async () => {
      const box = $('#wv'); box.innerHTML = '<p class="muted loading">Loading the trace…</p>';
      try { const d = await jget(`api/chip/projects/${cur}/waves${q()}&file=${encodeURIComponent($('#vfile').value)}`); if (d.state !== 'ready') { box.innerHTML = stateBox('Too large to draw', d.reason); return; } waveViewer(box, d); }
      catch (e) { box.innerHTML = errBox(e); }
    };
    $('#vfile').onchange = load; load();
  },
};
function waveViewer(box, d) {
  const sigs = d.signals.filter(s => s.name !== 'smt_step' || d.signals.length === 1);
  const depth = (s) => s.name.split('.').length;
  let shown = new Set(sigs.filter(s => depth(s) <= 2).slice(0, 14).map(s => s.id));
  if (!shown.size) shown = new Set(sigs.slice(0, 14).map(s => s.id));
  box.innerHTML = `<div class="wave"><details class="prov"><summary>Signals (${sigs.length}, ${shown.size} shown)</summary><input type="search" id="wfilter" placeholder="Filter signals" aria-label="Filter signals"><div class="siglist" id="siglist"></div></details>`
    + `<div class="toolbar small"><button type="button" id="wzin" aria-label="Zoom in">+</button><button type="button" id="wzout" aria-label="Zoom out">−</button><button type="button" id="wfit">Fit</button><span class="muted" id="wcur" aria-live="off"></span></div><canvas id="wcv" tabindex="0" role="img" aria-label="Waveforms. Scroll to zoom, drag to pan, move the cursor to read values"></canvas>`
    + `<p class="muted small">${sigs.length} signals, timescale ${esc(d.timescale || '?')}, ${d.end} units long${d.truncated ? ', truncated at the size limit' : ''}. Buses in hex.</p></div>`;
  const cv = $('#wcv'), RH = 26, LW = 190, ctx = cv.getContext('2d');
  let t0 = 0, t1 = Math.max(1, d.end), cursor = null;
  const rows = () => sigs.filter(s => shown.has(s.id));
  const valAt = (id, t) => { const ch = d.changes[id]; let lo = 0, hi = ch.length - 1, r = null; while (lo <= hi) { const m = (lo + hi) >> 1; if (ch[m][0] <= t) { r = ch[m][1]; lo = m + 1; } else hi = m - 1; } return r; };
  const fmt = (v, w) => v == null ? '?' : w === 1 ? v : /[xz]/.test(v) ? v : '0x' + parseInt(v, 2).toString(16);
  function draw() {
    const dpr = window.devicePixelRatio || 1, R = rows(), cw = cv.parentElement.clientWidth - 2, H = 26 + R.length * RH + 6;
    cv.style.width = cw + 'px'; cv.style.height = H + 'px'; cv.width = cw * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const fg = cssv('--fg') || '#0f172a', mu = cssv('--muted') || '#64748b', ln = cssv('--line') || '#e2e8f0', ac = cssv('--accent') || '#2563eb', bad = cssv('--bad') || '#b91c1c';
    ctx.clearRect(0, 0, cw, H); ctx.font = '12px ui-monospace,monospace';
    const X = (t) => LW + (t - t0) / (t1 - t0) * (cw - LW - 8);
    // time axis
    const span = t1 - t0, step = [1, 2, 5].flatMap(m => [1, 10, 100, 1e3, 1e4, 1e5, 1e6, 1e7].map(e => m * e)).sort((a, b) => a - b).find(v => v / span * (cw - LW) >= 70) || span;
    ctx.fillStyle = mu; ctx.textAlign = 'center'; ctx.strokeStyle = ln; ctx.lineWidth = 1;
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) { const x = X(t); ctx.beginPath(); ctx.moveTo(x, 20); ctx.lineTo(x, H); ctx.stroke(); ctx.fillText(t + (d.timescale ? ' ' + d.timescale.replace(/^1/, '') : ''), x, 13); }
    R.forEach((s, i) => {
      const y = 26 + i * RH, mid = y + RH / 2, ch = d.changes[s.id];
      ctx.textAlign = 'left'; ctx.fillStyle = fg; ctx.fillText(s.name.length > 26 ? '…' + s.name.slice(-25) : s.name, 6, mid + 4);
      if (cursor != null) { ctx.fillStyle = ac; ctx.textAlign = 'right'; ctx.fillText(fmt(valAt(s.id, cursor), s.width), LW - 8, mid + 4); }
      ctx.strokeStyle = fg; ctx.lineWidth = 1.5; ctx.fillStyle = fg;
      let prev = null;
      for (let k = 0; k < ch.length; k++) {
        const [t, v] = ch[k], tn = k + 1 < ch.length ? ch[k + 1][0] : t1, xa = Math.max(LW, X(t)), xb = Math.min(cw - 8, X(tn));
        if (xb < LW || xa > cw - 8) { prev = v; continue; }
        if (s.width === 1) {
          const yy = v === '1' ? y + 5 : v === '0' ? y + RH - 5 : mid; ctx.strokeStyle = /[xz]/.test(v) ? bad : fg;
          ctx.beginPath(); if (prev != null && k) { const py = prev === '1' ? y + 5 : prev === '0' ? y + RH - 5 : mid; ctx.moveTo(xa, py); ctx.lineTo(xa, yy); } else ctx.moveTo(xa, yy); ctx.lineTo(xb, yy); ctx.stroke();
        } else {
          ctx.strokeStyle = /[xz]/.test(v) ? bad : fg; ctx.beginPath(); ctx.moveTo(xa + 3, y + 5); ctx.lineTo(xb - 3, y + 5); ctx.lineTo(xb, mid); ctx.lineTo(xb - 3, y + RH - 5); ctx.lineTo(xa + 3, y + RH - 5); ctx.lineTo(xa, mid); ctx.closePath(); ctx.stroke();
          if (xb - xa > 40) { ctx.fillStyle = fg; ctx.textAlign = 'center'; ctx.fillText(fmt(v, s.width), (xa + xb) / 2, mid + 4); }
        }
        prev = v;
      }
    });
    if (cursor != null) { const x = X(cursor); ctx.strokeStyle = ac; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x, 18); ctx.lineTo(x, H); ctx.stroke(); }
  }
  const tAt = (e) => { const r = cv.getBoundingClientRect(); return t0 + (e.clientX - r.left - LW) / (r.width - LW - 8) * (t1 - t0); };
  cv.addEventListener('mousemove', (e) => { const t = tAt(e); cursor = t >= t0 && t <= t1 ? Math.round(t) : null; $('#wcur').textContent = cursor == null ? '' : `cursor at ${cursor} ${d.timescale || ''}`; draw(); });
  cv.addEventListener('mouseleave', () => { cursor = null; $('#wcur').textContent = ''; draw(); });
  cv.addEventListener('wheel', (e) => { e.preventDefault(); const t = tAt(e), f = e.deltaY < 0 ? 0.8 : 1.25; t0 = Math.max(0, t - (t - t0) * f); t1 = Math.min(d.end || 1, t + (t1 - t) * f); if (t1 - t0 < 2) t1 = t0 + 2; draw(); }, {passive: false});
  let drag = null; cv.addEventListener('pointerdown', (e) => { drag = {x: e.clientX, a: t0, b: t1}; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener('pointermove', (e) => { if (!drag) return; const dt = (drag.x - e.clientX) / (cv.getBoundingClientRect().width - LW) * (drag.b - drag.a); const w = drag.b - drag.a; t0 = Math.min(Math.max(0, drag.a + dt), Math.max(0, (d.end || 1) - w)); t1 = t0 + w; draw(); });
  cv.addEventListener('pointerup', () => { drag = null; });
  const zoom = (f) => { const m = (t0 + t1) / 2, h = (t1 - t0) * f / 2; t0 = Math.max(0, m - h); t1 = Math.min(d.end || 1, m + h); draw(); };
  $('#wzin').onclick = () => zoom(0.6); $('#wzout').onclick = () => zoom(1.6); $('#wfit').onclick = () => { t0 = 0; t1 = Math.max(1, d.end); draw(); };
  cv.addEventListener('keydown', (e) => { if (e.key === '+') zoom(0.6); else if (e.key === '-') zoom(1.6); else if (e.key === '0') { t0 = 0; t1 = Math.max(1, d.end); draw(); } });
  const list = () => {
    const f = ($('#wfilter').value || '').toLowerCase();
    $('#siglist').innerHTML = sigs.filter(s => s.name.toLowerCase().includes(f)).slice(0, 300).map(s => `<label><input type="checkbox" data-id="${esc(s.id)}"${shown.has(s.id) ? ' checked' : ''}> ${esc(s.name)} <span class="muted small">${s.width > 1 ? '[' + (s.width - 1) + ':0]' : ''}</span></label>`).join('');
    for (const c of $('#siglist').querySelectorAll('input')) c.onchange = () => { c.checked ? shown.add(c.dataset.id) : shown.delete(c.dataset.id); box.querySelector('summary').textContent = `Signals (${sigs.length}, ${shown.size} shown)`; draw(); };
  };
  $('#wfilter').oninput = list; list(); draw();
  new ResizeObserver(() => draw()).observe(cv.parentElement);
}

// ---- thermal -----------------------------------------------------------------------------------------------------------
// Reads thermal.json schema 1 (docs/chip-yaml.md, "Package study"). `cases` (one summary per case), `search` (cooler resistance
// search), `tables`, `description`, `transient_status`, `t_peak_c` are optional: a missing one is simply not shown, never invented.
const lum = (rgb) => { const [r, g, b] = rgb.match(/\d+/g).map(Number).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const onRamp = (t, stops = INFERNO) => lum(ramp(stops, t)) > 0.3 ? '#000000' : '#ffffff';   // black or white text, whichever reads better
function thermalGroups(blocks) {
  // blocks "stack.part" with the same rectangle are dies of one stack; everything else is a block of its own
  const g = new Map();
  for (const b of blocks) {
    const dot = b.name.indexOf('.'), key = (dot > 0 ? b.name.slice(0, dot) : b.name) + '|' + (b.rect_um || []).join(',');
    if (!g.has(key)) g.set(key, {name: dot > 0 ? b.name.slice(0, dot) : b.name, rect: b.rect_um, layer: b.layer, members: []});
    g.get(key).members.push({...b, part: dot > 0 ? b.name.slice(dot + 1) : b.name});
  }
  return [...g.values()];
}
VIEWS.thermal = {
  async html(o) {
    if (chip.thFor !== cur + chip.pdk) { chip.thFor = cur + chip.pdk; chip.thCase = null; }
    const T = await jget(`api/chip/projects/${cur}/thermal${q()}${chip.thCase ? '&case=' + encodeURIComponent(chip.thCase) : ''}`);
    chip.thermal = T;
    const run = `<button type="button" class="primary" id="th-run">Run thermal analysis</button><span id="th-msg" class="muted small" role="status"></span>`;
    if (T.state === 'missing') return stateBox('No thermal result yet', T.reason, run);
    if (T.state === 'error') return `${stateBox('Thermal result not readable', T.reason, run)}`;
    const lim = T.limit_c, cases = T.cases || [], sel = T.case || (cases[0] || {}).name;
    const tile = (label, text, unit, state, note) => tileHtml({label, text, unit, state, note: note || '', source: ''});
    const cc = (T.solver || {}).crosscheck;
    const tiles = [
      tile('Maximum temperature', nf(T.t_max_c, 4), '°C', T.t_max_c == null ? 'missing' : lim != null ? (T.t_max_c <= lim ? 'ok' : 'bad') : 'info', lim != null ? `limit ${nf(lim, 4)} °C, ${T.t_max_c <= lim ? 'margin' : 'over by'} ${nf(Math.abs(lim - T.t_max_c), 3)} K` : 'no limit given'),
      tile('Verdict', T.verdict || '–', '', T.verdict === 'PASS' ? 'ok' : T.verdict === 'FAIL' || T.verdict === 'ERROR' ? 'bad' : 'warn', T.verdict === 'UNVERIFIED' ? 'not enough input to decide' : (T.reasons || [])[0] || ''),
      tile('Rise above ambient', T.rise_max_c != null ? nf(T.rise_max_c, 4) : T.t_rise_c != null ? nf(T.t_rise_c, 4) : '', 'K', T.rise_max_c == null && T.t_rise_c == null ? 'missing' : 'info', `ambient ${nf(T.ambient_c, 3)} °C`),
      ...(T.t_peak_c != null ? [tile('Transient peak', nf(T.t_peak_c, 4), '°C', lim != null && T.t_peak_c > lim ? 'bad' : 'info', 'highest value over the transient')] : []),
      tile('Total power', nf(T.total_power_w, 4), 'W', 'info', ''),
      tile('Average temperature', nf(T.t_avg_c, 4), '°C', 'info', ''),
      cc ? tile('Cross-check', cc.status || '–', '', cc.status === 'ok' || /pass|agree/i.test(cc.status || '') ? 'ok' : /fail|disagree|error/i.test(cc.status || '') ? 'bad' : 'warn', `${cc.method || ''}${cc.max_abs_diff_c != null ? `, largest difference ${nf(cc.max_abs_diff_c, 3)} K` : ''}${cc.tolerance_c != null ? ` (tolerance ${nf(cc.tolerance_c, 3)} K)` : ''}`) : tile('Cross-check', '', '', 'missing', 'no cross-check recorded'),
    ].join('');
    const hs = T.hotspot ? `Hotspot ${nf(T.t_max_c, 4)} °C at x ${nf(T.hotspot.x_um, 4)}, y ${nf(T.hotspot.y_um, 4)} µm in layer ${esc(T.hotspot.layer || '?')}${T.hotspot.block ? ', block ' + esc(T.hotspot.block) : ''}.` : 'No hotspot recorded.';
    const sv = T.solver ? `${esc(T.solver.method || '?')}${T.solver.cells ? ', ' + T.solver.cells.join(' × ') + ' cells' : ''}` : '';
    const notes = (T.inputs && T.inputs.notes || []);
    const notRun = T.transient_status && T.transient_status !== 'ok' && T.transient_status !== 'run' ? T.transient_status : (!T.transient ? 'absent' : '');
    const caseTable = cases.length ? `<section><h3>Cases</h3><div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Case</th><th scope="col">Verdict</th><th scope="col" class="n">Power W</th><th scope="col" class="n">Max °C</th><th scope="col" class="n">Transient peak °C</th><th scope="col">What changes</th></tr></thead><tbody>`
      + cases.map(c => `<tr${c.name === sel ? ' class="cur"' : ''}><th scope="row"><button type="button" class="linkbtn" id="th-case-btn-${esc(c.name)}" data-case="${esc(c.name)}" aria-pressed="${c.name === sel}">${esc(c.name)}</button>${c.name === sel ? ' <span class="muted small">(shown)</span>' : ''}</th><td>${c.verdict === 'PASS' ? badge('pass', 'PASS') : c.verdict === 'FAIL' || c.verdict === 'ERROR' ? badge('fail', c.verdict) : badge('skipped', c.verdict || '–')}</td><td class="n">${nf(c.total_power_w, 4)}</td><td class="n">${nf(c.t_max_c, 4)}</td><td class="n">${c.transient_peak_c == null ? '–' : nf(c.transient_peak_c, 4)}</td><td class="wrap">${esc(c.description || '')}</td></tr>`).join('')
      + `</tbody></table></div></section>` : '';
    const S = T.search || [];
    const searchTable = S.length ? `<section><h3>Cooler resistance search</h3><div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Case</th><th scope="col">Target</th><th scope="col">Face</th><th scope="col">Result</th><th scope="col" class="n">Largest R K/W</th><th scope="col">Limiting block</th><th scope="col" class="n">Margin K</th></tr></thead><tbody>`
      + S.map(s => `<tr><th scope="row">${esc(s.case)}</th><td>${esc(s.target)}</td><td>${esc(s.face || '')}</td><td>${s.status === 'found' ? badge('pass', 'found') : badge('skipped', String(s.status || '–').replace(/_/g, ' '))}</td><td class="n">${nf(s.r_k_w, 4)}</td><td>${esc(s.limiting_block || '–')}</td><td class="n">${nf(s.margin_c, 3)}</td></tr>`).join('')
      + `</tbody></table></div><p class="muted small">The largest thermal resistance of the cooler at which the target is still met. "at lower bound": even the smallest resistance searched does not meet it.</p></section>` : '';
    return `${T.description ? `<p>${esc(T.description)}</p>` : ''}<div class="tiles">${tiles}</div><p class="muted small">${hs} Solver: ${sv}. ${T.inputs && T.inputs.source ? 'Inputs: ' + esc(T.inputs.source) + '.' : ''}</p>`
      + (T.reasons && T.reasons.length ? `<div class="alert ${T.verdict === 'PASS' ? '' : 'err'}" role="note"><b>Why ${esc(T.verdict || 'this verdict')}</b><ul>${T.reasons.map(n => `<li>${esc(n)}</li>`).join('')}</ul></div>` : '')
      + (notRun ? `<div class="alert warn" role="note"><b>Transient not checked</b> <code>transient_status: ${esc(notRun)}</code>. ${T.transient ? '' : 'This result has no transient run, so no peak above the steady temperature was looked for.'}</div>` : '')
      + (notes.length ? `<details class="alert warn"><summary>Inputs and estimates (${notes.length})</summary><ul>${notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul></details>` : '')
      + caseTable + searchTable
      + (cases.length > 1 ? `<div class="toolbar"><label class="inl">Case <select id="th-case" aria-label="Case">${cases.map(c => `<option value="${esc(c.name)}"${c.name === sel ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}</select></label>${T.case_missing ? '<span class="muted small">no maps were written for this case</span>' : ''}</div>` : '')
      + `<section><h3>Heat map${sel && cases.length > 1 ? ' of case ' + esc(sel) : ''}</h3><div class="toolbar"><label class="inl">Layer <select id="th-layer" aria-label="Layer">${(T.layers || []).map((l, i) => `<option value="${i}">${esc(l.name)}</option>`).join('')}</select></label>
        <div class="segs" role="radiogroup" aria-label="Quantity"><label class="seg"><input type="radio" name="thq" value="t" checked><span>Temperature</span></label><label class="seg"><input type="radio" name="thq" value="p"><span>Power density</span></label></div>
        <label class="inl"><input type="checkbox" id="th-fixed"> same colour range for all layers</label></div><div id="th-stage"></div><div id="th-lgd" class="lgd"></div></section>`
      + `<section><h3>Blocks</h3><div id="th-blocks"></div></section><section><h3>Layer stack</h3><div id="th-stack"></div></section><section id="th-dies-s" hidden><h3>Die stacks</h3><div id="th-dies"></div></section>`
      + (T.transient ? `<section><h3>Transient</h3><div id="th-tr"></div></section>` : '')
      + `<div class="row">${run}</div>`;
  },
  after() {
    const T = chip.thermal;
    const run = $('#th-run');
    if (run) { run.onclick = () => startJob('thermal'); run.disabled = !!(chip.job && chip.job.status === 'running'); }
    if (T.state !== 'ready') return;
    const pick = (name, id) => { chip.thCase = name; chip.thFocus = id; chipShow(chip.tab); };
    for (const b of document.querySelectorAll('[data-case]')) b.onclick = () => pick(b.dataset.case, 'th-case-btn-' + b.dataset.case);
    if ($('#th-case')) $('#th-case').onchange = (e) => pick(e.target.value, 'th-case');
    if (chip.thFocus) { const f = document.getElementById(chip.thFocus) || $('#th-case'); if (f) f.focus(); chip.thFocus = null; }
    const layers = T.layers || [], lim = T.limit_c, B = T.blocks || [], groups = thermalGroups(B);
    const stat = (arr) => { let lo = Infinity, hi = -Infinity; for (const r of arr || []) for (const v of r) { if (v < lo) lo = v; if (v > hi) hi = v; } return [lo, hi]; };
    const draw = () => {
      const li = +($('#th-layer') || {value: 0}).value, L = layers[li]; if (!L) { $('#th-stage').innerHTML = stateBox('No layer maps', 'thermal.json holds no layers.'); return; }
      const mode = document.querySelector('input[name=thq]:checked').value, field = mode === 't' ? L.t_c : L.power_w_mm2;
      if (!field) { $('#th-stage').innerHTML = stateBox('Not in this result', mode === 't' ? 'This layer has no temperature map.' : 'This layer has no power-density map.'); $('#th-lgd').innerHTML = ''; return; }
      const ny = field.length, nx = field[0].length, fixed = $('#th-fixed').checked;
      let [lo, hi] = fixed ? layers.map(l => stat(mode === 't' ? l.t_c : l.power_w_mm2)).reduce(([a, b], [c, d]) => [Math.min(a, c), Math.max(b, d)], [Infinity, -Infinity]) : stat(field);
      if (!isFinite(lo)) { lo = 0; hi = 1; } if (hi - lo < 1e-9) hi = lo + 1e-9;
      const ext = T.extent_um || [nx, ny], S = 1400 / Math.max(ext[0], ext[1]), W = Math.round(ext[0] * S), H = Math.round(ext[1] * S);
      // the frame has the aspect ratio of the map: no empty band, at any width
      const stage = $('#th-stage'); stage.innerHTML = vpShell(`<canvas id="thc" width="${W}" height="${H}" role="img" aria-label="${mode === 't' ? 'Temperature' : 'Power density'} map of layer ${esc(L.name)}"></canvas>`).replace('class="vp"', `class="vp fitmap" style="aspect-ratio:${W} / ${H};width:min(100%, calc(66vh * ${(W / H).toFixed(4)}))"`);
      const c = $('#thc'), g = c.getContext('2d'), cw = W / nx, ch = H / ny;
      for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) { g.fillStyle = ramp(INFERNO, (field[j][i] - lo) / (hi - lo)); g.fillRect(i * cw, H - (j + 1) * ch, cw + 0.6, ch + 0.6); }
      const shown = Math.max(240, stage.getBoundingClientRect().width), fs = Math.min(44, Math.max(14, 12.5 * W / shown));   // label text about 12.5 px on screen
      g.font = `600 ${fs}px system-ui, sans-serif`; g.textBaseline = 'middle'; g.lineJoin = 'round';
      const mine = groups.filter(b => b.layer === L.name && b.rect);
      // large outlines first, so a small block inside a big one stays on top
      mine.sort((a, b) => (b.rect[2] - b.rect[0]) * (b.rect[3] - b.rect[1]) - (a.rect[2] - a.rect[0]) * (a.rect[3] - a.rect[1]));
      const placed = [];
      for (const b of mine) {
        const [x0, y0, x1, y1] = b.rect, X = x0 * S, Y = H - y1 * S, w = (x1 - x0) * S, h = (y1 - y0) * S;
        g.strokeStyle = '#ffffff'; g.lineWidth = Math.max(2, fs / 9); g.setLineDash([]); g.strokeRect(X, Y, w, h);
        let label = b.members.length > 1 ? `${b.name} (${b.members.length} dies)` : b.name, tw = g.measureText(label).width;
        if (tw + fs * 0.7 > w && label !== b.name) { label = b.name; tw = g.measureText(label).width; }   // short name when the long one does not fit
        let lx = X + fs * 0.35, ly = Y + fs * 0.8;
        if (tw + fs * 0.7 > w) { lx = X + w + fs * 0.3; ly = Y + h / 2; if (lx + tw > W) { lx = X - tw - fs * 0.3; } }
        for (const p of placed) if (Math.abs(p.y - ly) < fs && lx < p.x + p.w && lx + tw > p.x) ly = p.y + fs * 1.05;   // keep labels from overprinting
        placed.push({x: lx, y: ly, w: tw});
        g.lineWidth = fs / 4; g.strokeStyle = '#000000'; g.strokeText(label, lx, ly); g.fillStyle = '#ffffff'; g.fillText(label, lx, ly);
      }
      const hp = T.hotspot; if (hp && hp.layer === L.name) { const X = hp.x_um * S, Y = H - hp.y_um * S; g.strokeStyle = '#000000'; g.lineWidth = fs / 5 + 3; for (const col of ['#000000', '#00e5ff']) { g.strokeStyle = col; g.lineWidth = col === '#000000' ? fs / 5 + 3 : fs / 8 + 1; g.beginPath(); g.arc(X, Y, fs * 0.6, 0, 7); g.moveTo(X - fs, Y); g.lineTo(X + fs, Y); g.moveTo(X, Y - fs); g.lineTo(X, Y + fs); g.stroke(); } }
      legend($('#th-lgd'), INFERNO, lo, hi, mode === 't' ? '°C' : 'W/mm²');
      const unit = mode === 't' ? '°C' : 'W/mm²';
      viewport(stage.querySelector('.vp'), W, H, {umPerPx: 1 / S, coord: (u, v) => { const x = u / S, y = (H - v) / S, i = Math.min(nx - 1, Math.floor(u / cw)), j = Math.min(ny - 1, Math.floor((H - v) / ch)); const hit = B.filter(b => b.layer === L.name && b.rect_um && x >= b.rect_um[0] && x <= b.rect_um[2] && y >= b.rect_um[1] && y <= b.rect_um[3]); hit.sort((a, b) => (a.rect_um[2] - a.rect_um[0]) * (a.rect_um[3] - a.rect_um[1]) - (b.rect_um[2] - b.rect_um[0]) * (b.rect_um[3] - b.rect_um[1])); const blk = hit.length ? (hit.length > 3 ? `${hit[0].name.split('.')[0]}, ${hit.length} dies` : hit.map(h => h.name).join(', ')) : ''; return `x ${nf(x, 4)}, y ${nf(y, 4)} µm: ${nf(field[j][i], 4)} ${unit}${blk ? ' · ' + blk : ''}`; }});
    };
    for (const e of document.querySelectorAll('#th-layer, input[name=thq], #th-fixed')) e.onchange = draw;
    const hot = layers.findIndex(l => T.hotspot && l.name === T.hotspot.layer); if (hot >= 0) $('#th-layer').value = hot;
    draw();
    let rz; const onResize = () => { clearTimeout(rz); rz = setTimeout(() => { if (document.getElementById('thc')) draw(); else removeEventListener('resize', onResize); }, 200); }; addEventListener('resize', onResize);
    // blocks table: hottest first, filterable
    const lim0 = (b) => b.limit_c != null ? b.limit_c : lim;
    const rowsOf = (f, all) => { const k = f.toLowerCase(), rs = B.filter(b => b.name.toLowerCase().includes(k)).sort((a, b) => b.t_max_c - a.t_max_c); return [rs.length, (all ? rs : rs.slice(0, 24)).map(b => `<tr><th scope="row">${esc(b.name)}</th><td>${esc(b.layer)}</td><td class="n">${nf(b.power_w, 3)}</td><td class="n">${nf(b.t_max_c, 4)}</td><td class="n">${nf(b.t_avg_c, 4)}</td><td class="n">${b.t_peak_c != null ? nf(b.t_peak_c, 4) : '–'}</td><td class="n">${nf(lim0(b), 4)}</td><td>${b.ok == null ? badge('skipped', 'unknown') : b.ok ? badge('pass', 'yes') : badge('fail', 'no')}</td></tr>`).join('')]; };
    if (!B.length) $('#th-blocks').innerHTML = '<p class="muted">No blocks in this result.</p>';
    else {
      $('#th-blocks').innerHTML = `${B.length > 12 ? `<div class="toolbar"><label class="inl">Filter <input type="search" id="th-bf" placeholder="block name" aria-label="Filter blocks by name"></label><span class="muted small" id="th-bn"></span></div>` : ''}<div class="tablewrap"><table class="grid"><thead><tr><th scope="col">Block</th><th scope="col">Layer</th><th scope="col" class="n">Power W</th><th scope="col" class="n">Max °C</th><th scope="col" class="n">Average °C</th><th scope="col" class="n">Transient peak °C</th><th scope="col" class="n">Limit °C</th><th scope="col">Within limit</th></tr></thead><tbody id="th-bb"></tbody></table></div><button type="button" id="th-ball" hidden></button>`;
      let all = false; const fill = () => { const [n, h] = rowsOf(($('#th-bf') || {value: ''}).value, all); $('#th-bb').innerHTML = h; if ($('#th-bn')) $('#th-bn').textContent = `${n} of ${B.length} blocks, hottest first`; const bt = $('#th-ball'); bt.hidden = all || n <= 24; bt.textContent = `Show all ${n} blocks`; };
      $('#th-ball').onclick = () => { all = true; fill(); }; if ($('#th-bf')) $('#th-bf').oninput = () => { all = false; fill(); }; fill();
    }
    // layer stack: a vertical cross-section, hottest layer marked
    const rows = layers.map(l => ({l, tmax: stat(l.t_c)[1]})).reverse();
    const all = rows.map(r => r.tmax).filter(isFinite), lo = Math.min(...all), hi = Math.max(...all);
    const hottest = rows.reduce((a, r) => r.tmax > a.tmax ? r : a, rows[0] || {tmax: -Infinity});
    $('#th-stack').innerHTML = rows.length ? `<svg class="stack" viewBox="0 0 680 ${rows.length * 34 + 8}" role="img" aria-label="Vertical cross-section of the layer stack, top layer first, with the maximum temperature of each layer">${rows.map((r, i) => { const t = isFinite(r.tmax) ? (r.tmax - lo) / ((hi - lo) || 1) : 0, col = isFinite(r.tmax) ? ramp(INFERNO, t) : cssv('--tool');
      return `<g><rect x="4" y="${4 + i * 34}" width="190" height="30" fill="${col}" stroke="${cssv('--line')}"/><text x="14" y="${23 + i * 34}" fill="${onRamp(t)}" font-size="13" font-weight="600">${nf(r.tmax, 4)} °C</text><text x="206" y="${23 + i * 34}" fill="${cssv('--fg')}" font-size="13">${esc(r.l.name)} <tspan fill="${cssv('--muted')}">${esc(r.l.material || '')}${r.l.z_um ? ', ' + nf(r.l.z_um[1] - r.l.z_um[0], 4) + ' µm thick' : ''}</tspan></text>${r === hottest && rows.length > 1 ? `<text x="676" y="${23 + i * 34}" text-anchor="end" fill="${cssv('--fg')}" font-size="13" font-weight="600">◄ hottest layer</text>` : ''}</g>`; }).join('')}</svg><p class="muted small">Top of the stack first. Colour is the maximum temperature of the layer (${nf(lo, 4)} to ${nf(hi, 4)} °C); the number is always written. Row height does not follow the thickness.</p>` : '<p class="muted">No layers in this result.</p>';
    // die stacks: blocks "stack.part" of one rectangle are dies of one stack
    const stacks = groups.filter(gr => gr.members.length >= 4);
    if (stacks.length) {
      $('#th-dies-s').hidden = false;
      const vals = stacks.flatMap(gr => gr.members.map(m => m.t_max_c)).filter(isFinite), dlo = Math.min(...vals), dhi = Math.max(...vals);
      const isDie = (m) => !/^bond/i.test(m.part), hd = (m) => isDie(m) ? 24 : 7, colW = 104, lx = 52, Hs = Math.max(...stacks.map(gr => gr.members.reduce((a, m) => a + hd(m), 0)));
      const svg = [`<svg class="stack" viewBox="0 0 ${lx + stacks.length * colW + 8} ${Hs + 54}" role="img" aria-label="Cross-section of ${stacks.length} die stacks of ${Math.max(...stacks.map(s => s.members.filter(isDie).length))} dies, base at the bottom, with the maximum temperature of each die">`];
      const first = stacks[0].members.slice().reverse(); let yy = 24;
      for (const m of first) { const h = hd(m); if (isDie(m)) svg.push(`<text x="${lx - 6}" y="${yy + h / 2 + 4}" text-anchor="end" font-size="11" fill="${cssv('--muted')}">${esc(m.part)}</text>`); yy += h; }
      stacks.forEach((gr, si) => {
        const x0 = lx + si * colW + 4; let y = 24; svg.push(`<text x="${x0 + (colW - 12) / 2}" y="14" text-anchor="middle" font-size="12" font-weight="600" fill="${cssv('--fg')}">${esc(gr.name)}</text>`);
        let hotM = gr.members.reduce((a, m) => m.t_max_c > a.t_max_c ? m : a, gr.members[0]);
        for (const m of gr.members.slice().reverse()) {
          const h = hd(m), t = (m.t_max_c - dlo) / ((dhi - dlo) || 1);
          svg.push(`<rect x="${x0}" y="${y}" width="${colW - 12}" height="${h}" fill="${ramp(INFERNO, t)}" stroke="${cssv('--line')}" stroke-width="0.5"><title>${esc(m.name)}: ${nf(m.t_max_c, 4)} °C, ${nf(m.power_w, 3)} W</title></rect>`);
          if (isDie(m)) svg.push(`<text x="${x0 + (colW - 12) / 2}" y="${y + h / 2 + 4}" text-anchor="middle" font-size="11" fill="${onRamp(t)}">${nf(m.t_max_c, 4)}</text>`);
          y += h;
        }
        svg.push(`<text x="${x0 + (colW - 12) / 2}" y="${Hs + 24 + 18}" text-anchor="middle" font-size="11" fill="${cssv('--muted')}">hottest ${esc(hotM.part)}</text>`);
      });
      svg.push('</svg>');
      $('#th-dies').innerHTML = svg.join('') + `<p class="muted small">Each column is one stack, heat sink side at the top, base die at the bottom. Numbers are the maximum °C of each die; the thin bands are the bond layers. Colour scale ${nf(dlo, 4)} to ${nf(dhi, 4)} °C. Hover a die for its power.</p>`;
    }
    // transient chart: log time axis when it spans decades; the maximum and the hottest blocks
    const tr = T.transient; if (tr && tr.time_s && tr.t_max_c) {
      const pb = Object.entries(tr.per_block_t_max_c || {}).sort((a, b) => Math.max(...b[1]) - Math.max(...a[1]));
      const seen = new Set(), top = []; for (const e of pb) { const key = Math.max(...e[1]).toFixed(2); if (!seen.has(key) && top.length < 6) { seen.add(key); top.push(e); } }
      const series = [['max', tr.t_max_c], ...top], ts = tr.time_s;
      const t1 = Math.max(...ts), t0 = Math.min(...ts.filter(t => t > 0)), logx = t1 / t0 > 50, vals = series.flatMap(s => s[1]).concat(lim != null ? [lim] : []), v0 = Math.min(...vals), v1 = Math.max(...vals);
      const W = 680, H = 280, m = {l: 54, r: 12, t: 12, b: 38}, XF = (t) => logx ? Math.log10(Math.max(t, t0) / t0) / Math.log10(t1 / t0) : t / t1, X = (t) => m.l + XF(t) * (W - m.l - m.r), Y = (v) => m.t + (1 - (v - v0) / ((v1 - v0) || 1)) * (H - m.t - m.b);
      const dash = ['', '6 3', '2 3', '8 3 2 3', '4 4', '10 3 2 3 2 3', '1 3'], col = (k) => k ? ramp(VIRIDIS, (k - 1) / Math.max(1, series.length - 1) * 0.85) : cssv('--fg');
      const xt = logx ? Array.from({length: Math.floor(Math.log10(t1 / t0)) + 1}, (_, i) => t0 * 10 ** i) : [0, 1, 2, 3, 4].map(i => i * t1 / 4);
      $('#th-tr').innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Maximum temperature against time${logx ? ' (logarithmic time axis)' : ''}, the die and the hottest blocks, with the limit"><g stroke="${cssv('--line')}">${[0, 1, 2, 3, 4].map(i => `<line x1="${m.l}" x2="${W - m.r}" y1="${m.t + i * (H - m.t - m.b) / 4}" y2="${m.t + i * (H - m.t - m.b) / 4}"/>`).join('')}</g>`
        + [0, 1, 2, 3, 4].map(i => `<text x="${m.l - 6}" y="${m.t + i * (H - m.t - m.b) / 4 + 4}" text-anchor="end" font-size="11" fill="${cssv('--muted')}">${nf(v1 - i * (v1 - v0) / 4, 4)}</text>`).join('')
        + xt.map(t => `<line x1="${X(t)}" x2="${X(t)}" y1="${H - m.b}" y2="${H - m.b + 4}" stroke="${cssv('--muted')}"/><text x="${X(t)}" y="${H - 18}" text-anchor="middle" font-size="11" fill="${cssv('--muted')}">${nf(t, 3)}</text>`).join('')
        + `<text x="${(m.l + W - m.r) / 2}" y="${H - 3}" text-anchor="middle" font-size="11" fill="${cssv('--muted')}">time (s)${logx ? ', logarithmic' : ''}</text><text x="12" y="${H / 2}" font-size="11" fill="${cssv('--muted')}" transform="rotate(-90 12 ${H / 2})" text-anchor="middle">°C</text>`
        + (lim != null ? `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(lim)}" y2="${Y(lim)}" stroke="${cssv('--bad')}" stroke-width="2" stroke-dasharray="10 4"/><text x="${m.l + 6}" y="${Y(lim) - 4}" font-size="11" font-weight="600" fill="${cssv('--bad')}">limit ${nf(lim, 4)} °C</text>` : '')
        + series.map(([n, v], k) => `<polyline fill="none" stroke="${col(k)}" stroke-width="${k ? 1.8 : 2.6}" stroke-dasharray="${dash[k % dash.length]}" points="${v.map((y, i) => X(ts[i]) + ',' + Y(y)).join(' ')}"/>`).join('') + '</svg>'
        + `<ul class="chartkey small">${series.map(([n, v], k) => `<li><svg width="34" height="8" aria-hidden="true"><line x1="0" x2="34" y1="4" y2="4" stroke="${col(k)}" stroke-width="2.4" stroke-dasharray="${dash[k % dash.length]}"/></svg> ${esc(n === 'max' ? 'maximum of the package' : n)}: peak ${nf(Math.max(...v), 4)} °C</li>`).join('')}</ul>`
        + (pb.length > top.length ? `<p class="muted small">${top.length} of ${pb.length} blocks drawn: the hottest, without repeating a curve that is identical to the peak.</p>` : '');
    }
  },
};

addEventListener("hashchange", () => location.reload());   // a pasted or edited link opens its project
startFromHash();
