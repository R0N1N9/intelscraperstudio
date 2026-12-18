// Autopilot: the AI keeps working on the app's goal while the PC has room, and asks before anything that publishes,
// spends, sends or deletes. A sidebar card and a pill at the top show what it is doing and how many things wait
// for you; the panel has the mode, "How hard", what waits for approval, the queue, recent results and the log.
export function install(ctx) {
  const { $, $$, esc, api, toast } = ctx;
  const me = { st: null, box: null, pending: 0, logSince: 0, open: new Set() };

  const css = document.createElement('style');
  css.textContent = `
.ai-combo{border:1px solid var(--line);border-radius:var(--r-sm);overflow:hidden;margin-top:6px}
.ai-combo>.ai-side,.ai-combo>.ap-side{border:0;border-radius:0;margin:0}
.ai-combo>.ap-side{border-top:1px solid var(--line)}
.ap-side{display:flex;align-items:center;gap:8px;width:100%;text-align:left;padding:9px 10px;margin-top:6px;border:1px solid var(--line);border-radius:var(--r-sm);background:transparent;color:var(--mute);font:inherit;cursor:pointer}
.ap-side:hover{background:var(--hover);color:var(--fg)}
.ap-side-t{display:flex;flex-direction:column;min-width:0;flex:1}
.ap-side-t b{font-weight:500;color:var(--fg);font-size:13px}
.ap-side-t small{font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ap-dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--line);flex:none}
.ap-dot.on{background:var(--good)} .ap-dot.wait{background:var(--accent)} .ap-dot.pulse{animation:apPulse 1.2s ease-in-out infinite}
@keyframes apPulse{50%{opacity:.35}}
.ap-count{min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:var(--accent);color:var(--accent-ink);font-size:12px;font-weight:600;display:inline-flex;align-items:center;justify-content:center;font-family:var(--mono)}
.ap-pill{position:fixed;top:12px;right:16px;z-index:60;display:flex;align-items:center;gap:8px;padding:7px 12px;border-radius:999px;border:1px solid var(--accent);background:var(--panel);color:var(--fg);font:inherit;font-size:13px;cursor:pointer;box-shadow:0 6px 24px rgba(0,0,0,.35)}
.ap-pill:hover{background:var(--hover)}
.ap-seg{display:inline-flex;border:1px solid var(--line);border-radius:var(--r-sm);overflow:hidden}
.ap-seg button{border:0;background:transparent;padding:6px 12px;font-size:13px;color:var(--mute)}
.ap-seg button+button{border-left:1px solid var(--line)}
.ap-seg button.on{background:var(--accent-soft);color:var(--fg)}
.ap-row{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.ap-meter{height:6px;border-radius:3px;background:var(--raise);overflow:hidden;flex:1;min-width:120px}
.ap-meter i{display:block;height:100%;background:var(--accent)}
.ap-nums{font-family:var(--mono);font-size:12px;color:var(--mute)}
.ap-card{border:1px solid var(--line);border-radius:var(--r-sm);padding:10px 12px;display:flex;flex-direction:column;gap:6px}
.ap-card.wait{border-color:var(--accent)}
.ap-card small{color:var(--mute);font-size:12px}
.ap-card .ap-acts{display:flex;gap:6px;flex-wrap:wrap}
.ap-chip{font-size:11px;padding:1px 7px;border-radius:999px;border:1px solid var(--line);color:var(--mute);font-family:var(--mono)}
.ap-chip.gate{border-color:var(--accent);color:var(--accent)}
.ap-chip.done{border-color:var(--good);color:var(--good)} .ap-chip.failed{border-color:var(--bad);color:var(--bad)}
.ap-list{display:flex;flex-direction:column;gap:6px}
.ap-log{max-height:260px;overflow:auto;border:1px solid var(--line);border-radius:var(--r-sm);font-size:12.5px}
.ap-log div{display:grid;grid-template-columns:62px 82px 1fr;gap:8px;padding:5px 10px;border-top:1px solid var(--line)}
.ap-log div:first-child{border-top:0}
.ap-log em{font-style:normal;color:var(--dim);display:block;font-size:11.5px}
.ap-h{display:flex;align-items:baseline;justify-content:space-between;gap:10px}
.ap-set label{display:flex;flex-direction:column;gap:4px;font-size:12.5px;color:var(--mute)}
.ap-set input,.ap-set textarea,.ap-set select{background:var(--raise);border:1px solid var(--line);border-radius:var(--r-sm);padding:6px 8px}
.ap-rev{border-top:1px solid var(--line);padding-top:8px;display:flex;flex-direction:column;gap:8px}
.ap-rev dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 12px;margin:0;font-size:13px}
.ap-rev dt{color:var(--mute)} .ap-rev dd{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
.ap-rev .ap-media{display:flex;gap:10px;flex-wrap:wrap}
.ap-rev img,.ap-rev video{max-width:320px;max-height:200px;border-radius:var(--r-sm);background:var(--raise)}
.ap-does{font-size:12.5px;color:var(--fg);background:var(--accent-soft);border-radius:var(--r-sm);padding:6px 9px}
.ap-set .ap-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}`;
  document.head.append(css);

  const time = (t) => (t ? new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '');
  const pct = (v) => (v == null ? '–' : `${Math.round(v)}%`);
  const MODES = [['off', 'Off', 'Nothing runs and nothing is suggested'], ['suggest', 'Suggest', 'Finds work and lists it; runs only what you approve'],
    ['safe', 'Safe', 'Runs low-risk work by itself, with a rest between tasks'], ['nonstop', 'Nonstop', 'Keeps working back to back while the PC has room']];
  const EFFORTS = [['25', '25%'], ['50', '50%'], ['100', '100%'], ['auto', 'Auto']];
  const GATE = { publish: 'publishes', deploy: 'deploys', spend: 'spends money', message: 'messages people', delete: 'deletes' };

  // ---------------------------------------------------------- sidebar card and the "waiting for you" pill
  async function side() {
    let b;
    try { b = await api('/autopilot/brief'); } catch { return; }
    const nav = $('#nav');
    let el = $('#apSide');
    if (nav && !el) {
      el = document.createElement('button');
      el.id = 'apSide'; el.type = 'button'; el.className = 'ap-side';
      el.title = 'Autopilot: the AI keeps working while the PC has room. Click for the queue and approvals.';
      nav.after(el);
      el.onclick = () => open();
    }
    const ais = $('#aiSide');      // AI helpers and Autopilot share one card: the model on top, what it is doing below
    if (el && ais && !ais.parentElement.classList.contains('ai-combo')) {
      const wrap = document.createElement('div');
      wrap.className = 'ai-combo'; wrap.id = 'aiCombo';
      ais.before(wrap);
      wrap.append(ais, el);
    }
    const line = b.mode === 'off' ? 'Off' : b.paused ? `Resting: ${b.why || 'PC busy'}` : b.doing ? `Working: ${b.doing}` : `${b.mode[0].toUpperCase()}${b.mode.slice(1)} · idle`;
    if (el) el.innerHTML = `<span class="ap-dot ${b.pending ? 'wait' : b.mode !== 'off' ? 'on' : ''} ${b.doing ? 'pulse' : ''}"></span><span class="ap-side-t"><b>Autopilot</b><small>${esc(line)}</small></span>${b.pending ? `<span class="ap-count" title="Waiting for your approval">${b.pending}</span>` : ''}`;
    let pill = $('#apPill');
    if (b.pending && !pill) {
      pill = document.createElement('button');
      pill.id = 'apPill'; pill.type = 'button'; pill.className = 'ap-pill';
      pill.onclick = () => open();
      document.body.append(pill);
    }
    if (pill) {
      if (!b.pending) pill.remove();
      else pill.innerHTML = `<span class="ap-count">${b.pending}</span> waiting for your approval`;
    }
    if (b.pending > me.pending && me.pending !== null) toast(`Autopilot: ${b.pending} waiting for your approval`);
    me.pending = b.pending;
  }

  // ---------------------------------------------------------- the panel
  function open(focus) {
    me.focus = focus ? +focus : null;
    if (me.box) { draw(); return; }
    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = `<div class="panel modal stack" role="dialog" aria-modal="true" aria-label="Autopilot" style="max-width:820px;max-height:90vh;overflow:auto">
      <div data-ap class="stack"></div><div class="row-sw"><span></span><button class="btn" data-close>Close</button></div></div>`;
    document.body.append(bg);
    me.box = $('[data-ap]', bg);
    me.logSince = 0;
    const close = () => { me.box = null; me.close = null; me.open.clear(); bg.remove(); if (new URLSearchParams(location.search).has('autopilot')) history.replaceState(null, '', location.pathname + location.hash); side(); };
    me.close = close;
    $$('[data-close]', bg).forEach((x) => x.addEventListener('click', close));
    bg.onclick = (e) => { if (e.target === bg) close(); };
    addEventListener('keydown', function k(e) { if (e.key === 'Escape') { removeEventListener('keydown', k); if (bg.isConnected) close(); } });
    draw();
  }

  function card(t, acts) {
    const a = t.args || {};
    const res = t.result && t.result.summary ? `<small>${esc(t.result.summary)}</small>` : '';
    const cost = t.cost && (t.cost.seconds || t.cost.tokens) ? `est. ${t.cost.seconds ? `${t.cost.seconds}s` : ''}${t.cost.tokens ? ` · ${t.cost.tokens.toLocaleString()} tokens` : ''}${t.cost.gpu && t.cost.gpu !== 'none' ? ` · GPU ${t.cost.gpu}` : ''}` : '';
    return `<div class="ap-card ${t.status === 'waiting' ? 'wait' : ''}">
      <div class="ap-h"><b>${esc(t.title)}</b><span class="ap-row" style="gap:6px">${t.gate ? `<span class="ap-chip gate">${esc(GATE[t.gate] || t.gate)}</span>` : ''}<span class="ap-chip ${esc(t.status)}">${esc(t.status)}</span></span></div>
      <small>Why: ${esc(t.why || '')}${t.source === 'ai' ? ' · suggested by the AI' : t.source === 'you' ? ' · you asked' : ''}${t.model ? ` · model: ${esc(t.model)}` : ''}</small>
      ${res}${t.error ? `<small>${esc(t.error)}</small>` : ''}
      ${acts ? `<div class="ap-row" style="justify-content:space-between"><span class="ap-nums">${esc(cost)}</span><span class="ap-acts">${acts}</span></div>` : ''}
      <div class="ap-rev" data-rev="${t.id}" ${me.open.has(t.id) ? '' : 'hidden'}></div></div>`;
  }
  const review = (t) => `<button class="btn sm ghost" data-review="${t.id}" aria-expanded="${me.open.has(t.id)}">${me.open.has(t.id) ? 'Hide' : 'Review'}</button>`;
  const btns = (t) => `${review(t)}<button class="btn sm" data-act="approve" data-id="${t.id}" title="Do it now">Approve</button><button class="btn sm ghost" data-act="dismiss" data-id="${t.id}" title="Don't do it">Dismiss</button>`;
  const qbtns = (t) => `${review(t)}<button class="btn sm" data-act="run" data-id="${t.id}" title="Start it now">Run now</button><button class="btn sm ghost" data-act="dismiss" data-id="${t.id}">Dismiss</button>`;

  async function showReview(id) {
    const el = me.box && $(`[data-rev="${id}"]`, me.box);
    if (!el) return;
    el.hidden = false;
    el.innerHTML = '<p class="muted">Loading…</p>';
    let r;
    try { r = await api(`/autopilot/tasks/${id}`); } catch (e) { el.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
    el.innerHTML = `${r.does ? `<p class="ap-does">${esc(r.does)}</p>` : ''}
      ${r.image || r.video ? `<div class="ap-media">${r.video ? `<video src="${esc(r.video)}" controls preload="none" ${r.image ? `poster="${esc(r.image)}"` : ''}></video>` : `<img src="${esc(r.image)}" alt="">`}</div>` : ''}
      ${r.fields.length ? `<dl>${r.fields.map((f) => `<dt>${esc(f.label)}</dt><dd>${esc(f.value)}</dd>`).join('')}</dl>` : ''}
      ${r.link ? `<a class="btn sm ghost" href="${esc(r.link.href)}" data-close-ap>${esc(r.link.label)}</a>` : ''}`;
    const go = $('[data-close-ap]', el);
    if (go) go.onclick = () => me.close?.();
  }

  async function draw() {
    const box = me.box;
    if (!box) return;
    let s;
    try { s = await api('/autopilot/status'); } catch (e) { box.innerHTML = `<p class="muted">Autopilot is not reachable: ${esc(e.message)}</p>`; return; }
    me.st = s;
    const cap = s.capacity || {}, p = cap.plan || {}, sm = cap.sample || {};
    const set = s.settings;
    const kinds = Object.entries(s.kinds).filter(([, k]) => k.uses_model);
    const where = (k) => (set.autopilot_models || {})[k] || 'local';
    box.innerHTML = `
      <div class="ap-h"><h2>Autopilot</h2><span class="ap-nums">${s.model_ready ? 'model on this PC ready' : 'no model running on this PC: AI tasks wait, other work goes on'}</span></div>
      <div class="ap-row"><div class="ap-seg" data-mode>${MODES.map(([v, l, t]) => `<button data-v="${v}" title="${esc(t)}" class="${s.mode === v ? 'on' : ''}">${l}</button>`).join('')}</div>
        <span class="muted" style="font-size:12.5px">${esc((MODES.find((m) => m[0] === s.mode) || [])[2] || '')}</span></div>
      <div class="ap-row"><span>How hard</span><div class="ap-seg" data-effort>${EFFORTS.map(([v, l]) => `<button data-v="${v}" class="${s.effort === v ? 'on' : ''}">${l}</button>`).join('')}</div>
        <div class="ap-meter" title="Capacity in use"><i style="width:${Math.round((p.level || 0) * 100)}%"></i></div>
        <span class="ap-nums">${p.paused ? 'paused' : `${p.workers || 0} at a time · rest ${p.rest ?? '–'}s`}</span></div>
      <p class="ap-nums">${esc(p.why || 'Sampling the PC…')} · CPU ${pct(sm.cpu)} (others ${pct(sm.others_cpu)}) · RAM ${pct(sm.ram)} · GPU ${sm.gpu_source ? pct(sm.gpu) : 'n/a'}${sm.busy_apps && sm.busy_apps.length ? ` · open: ${esc(sm.busy_apps.join(', '))}` : ''}</p>

      ${s.waiting.length ? `<h3>Waiting for your approval <span class="ap-count">${s.waiting.length}</span></h3><p class="muted" style="font-size:12.5px">Review shows exactly what it will do. Approve does it now. Dismiss drops it.</p><div class="ap-list">${s.waiting.map((t) => card(t, btns(t))).join('')}</div>` : ''}
      <h3>Doing now</h3><div class="ap-list">${s.now.length ? s.now.map((t) => card(t)).join('') : '<p class="muted">Nothing right now.</p>'}</div>
      <div class="ap-h"><h3>Queue</h3><button class="btn sm ghost" data-refill>Look for work now</button></div>
      <div class="ap-list">${s.queue.length ? s.queue.map((t) => card(t, qbtns(t))).join('') : '<p class="muted">Empty. It fills itself from your library when the mode is on.</p>'}</div>
      <form class="ap-row" data-ask><input name="text" placeholder="Ask it to look into something (it reports back, never changes or posts)" style="flex:1;min-width:240px"><button class="btn sm">Add to queue</button></form>
      <h3>Recent results</h3><div class="ap-list">${s.recent.length ? s.recent.map((t) => card(t)).join('') : '<p class="muted">None yet.</p>'}</div>
      <details class="ap-set"><summary>Models, budget and phone</summary><div class="stack" style="margin-top:10px">
        <label>What should it work towards? (your notes; it plans from these and from your library)<textarea name="autopilot_notes" rows="2">${esc(set.autopilot_notes || '')}</textarea></label>
        <div class="ap-grid">${kinds.map(([k, v]) => `<label>${esc(v.label)}<select data-model="${k}">${['local', 'helper', 'online'].map((w) => `<option value="${w}" ${where(k) === w ? 'selected' : ''}>${{ local: 'This PC', helper: 'Helper PC', online: 'Online (Claude)' }[w]}</option>`).join('')}</select></label>`).join('')}</div>
        <label style="flex-direction:row;align-items:center;gap:8px"><input type="checkbox" name="autopilot_online" ${set.autopilot_online ? 'checked' : ''}> Allow online models (needs <span class="mono">ant auth login</span> or ANTHROPIC_API_KEY on this PC)</label>
        <div class="ap-grid"><label>Online model<input name="autopilot_online_model" value="${esc(set.autopilot_online_model)}"></label>
          <label>Tokens a day<input name="autopilot_daily_tokens" type="number" min="0" value="${set.autopilot_daily_tokens}"></label>
          <label>Spend a day ($)<input name="autopilot_daily_usd" type="number" min="0" step="0.1" value="${set.autopilot_daily_usd}"></label></div>
        <p class="ap-nums">Today online: ${s.spend.tokens.toLocaleString()} of ${s.spend.cap_tokens.toLocaleString()} tokens · $${s.spend.usd.toFixed(2)} of $${s.spend.cap_usd.toFixed(2)}</p>
        <label>Helper PCs, one a line: name, address, model (e.g. Desk PC, http://100.64.0.2:11434, gemma3:27b)<textarea name="helpers" rows="2">${esc((set.autopilot_helpers || []).map((h) => [h.name, h.url, h.model].join(', ')).join('\n'))}</textarea></label>
        <div class="ap-grid"><label>Phone push (ntfy topic URL)<input name="autopilot_ntfy" placeholder="https://ntfy.sh/your-private-topic" value="${esc(set.autopilot_ntfy || '')}"></label>
          <label>This app's address from your phone (for Approve buttons)<input name="autopilot_ntfy_base" placeholder="http://100.x.y.z:8765" value="${esc(set.autopilot_ntfy_base || '')}"></label>
          <label>Stop new drafts at<input name="autopilot_backlog" type="number" min="1" value="${set.autopilot_backlog}"></label></div>
        <div><button class="btn sm" data-save>Save</button></div></div></details>
      <details open><summary>Log</summary><div class="ap-log" data-log style="margin-top:8px"></div></details>`;

    $$('[data-mode] button', box).forEach((b) => b.onclick = () => save({ autopilot_mode: b.dataset.v }));
    $$('[data-effort] button', box).forEach((b) => b.onclick = () => save({ autopilot_effort: b.dataset.v }));
    $$('[data-act]', box).forEach((b) => b.onclick = async () => {
      b.disabled = true;
      try { await api(`/autopilot/tasks/${b.dataset.id}/${b.dataset.act}`, { method: 'POST' }); } catch (e) { toast(e.message); }
      draw(); side();
    });
    $$('[data-review]', box).forEach((b) => b.onclick = () => {
      const id = +b.dataset.review;
      if (me.open.has(id)) { me.open.delete(id); $(`[data-rev="${id}"]`, box).hidden = true; b.textContent = 'Review'; }
      else { me.open.add(id); b.textContent = 'Hide'; showReview(id); }
    });
    me.open.forEach((id) => { if ($(`[data-rev="${id}"]`, box)) showReview(id); else me.open.delete(id); });
    if (me.focus) { const id = me.focus; me.focus = null; const c = $(`[data-rev="${id}"]`, box); if (c) { me.open.add(id); showReview(id); c.closest('.ap-card').scrollIntoView({ block: 'center' }); } }
    $('[data-refill]', box).onclick = async () => { try { const r = await api('/autopilot/refill', { method: 'POST' }); toast(r.added.length ? `Found ${r.added.length} new task${r.added.length > 1 ? 's' : ''}` : 'Nothing new to do right now'); } catch (e) { toast(e.message); } draw(); };
    $('[data-ask]', box).onsubmit = async (e) => {
      e.preventDefault();
      const text = e.target.text.value.trim();
      if (!text) return;
      try { await api('/autopilot/tasks', { method: 'POST', body: { text } }); toast('Added to the queue'); } catch (err) { toast(err.message); }
      draw();
    };
    $('[data-save]', box).onclick = () => {
      const f = (n) => $(`[name="${n}"]`, box);
      const models = {};
      $$('[data-model]', box).forEach((x) => { models[x.dataset.model] = x.value; });
      const helpers = f('helpers').value.split('\n').map((l) => l.split(',').map((x) => x.trim())).filter((x) => x[1]).map(([name, url, model]) => ({ name, url, model }));
      save({ autopilot_notes: f('autopilot_notes').value, autopilot_online: f('autopilot_online').checked, autopilot_online_model: f('autopilot_online_model').value,
        autopilot_daily_tokens: +f('autopilot_daily_tokens').value, autopilot_daily_usd: +f('autopilot_daily_usd').value, autopilot_models: models,
        autopilot_helpers: helpers, autopilot_ntfy: f('autopilot_ntfy').value.trim(), autopilot_ntfy_base: f('autopilot_ntfy_base').value.trim(),
        autopilot_backlog: +f('autopilot_backlog').value || 20 }, 'Saved');
    };
    drawLog(true);
  }

  async function save(body, said) {
    try { await api('/autopilot/settings', { method: 'POST', body }); if (said) toast(said); } catch (e) { toast(e.message); }
    draw(); side();
  }

  async function drawLog(fresh) {
    const el = me.box && $('[data-log]', me.box);
    if (!el) return;
    let r;
    try { r = await api(`/autopilot/log?limit=150`); } catch { return; }
    el.innerHTML = r.items.length ? r.items.map((h) => `<div><span class="ap-nums">${time(h.at)}</span><span class="ap-chip">${esc(h.action)}</span><span>${esc(h.text)}<em>because ${esc(h.cause)}</em></span></div>`).join('') : '<div><span></span><span></span><span class="muted">Nothing yet.</span></div>';
    if (fresh) el.scrollTop = 0;
  }

  setInterval(() => { if (!document.hidden) side(); }, 8000);
  setInterval(() => { if (!document.hidden && me.box && !me.box.contains(document.activeElement) && !$('details.ap-set[open]', me.box) && !me.open.size) draw(); }, 5000);
  const hash = () => { const q = new URLSearchParams(location.search); if (q.has('autopilot')) open(q.get('task')); };   // the Open button of a phone push
  me.pending = null;
  side().then(hash);
  window.openAutopilot = open;
}
