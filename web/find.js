// Find: everything from a time, of a subject, or shot on one device; then one video from what you picked.
export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pollJobs, ICON } = ctx;
  const f = (state.find = { q: '', start: '', end: '', device: '', kind: '', res: null, over: null, picked: new Set(), busy: false, box: null, place: '', months: new Set(), map: { mode: 'box' }, geo: null, pts: null });
  const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const nextMonth = (ym) => { const [y, m] = ym.split('-').map(Number); return m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, '0')}-01`; };
  const dayName = (iso) => new Date(iso + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });

  let asked = 0;
  async function run() {
    f.busy = true;
    const mine = ++asked;
    draw();   // show the choice and "Searching" at once; the results follow
    const p = new URLSearchParams();
    if (f.q.trim()) p.set('q', f.q.trim());
    for (const k of ['start', 'end', 'device', 'kind', 'sort', 'around']) if (f[k]) p.set(k, f[k]);
    if (f.box) { p.set('box', f.box.join(',')); if (f.place) p.set('place', f.place); }
    if (f.months.size) p.set('months', [...f.months].join(','));
    try {
      const res = await api('/find?' + p);
      if (mine !== asked) return;   // a newer choice was made while this one was on its way
      f.res = res;
      f.picked = new Set(f.res.items.filter((i) => i.usable).map((i) => i.id));  // what a video can use, to start with
    } catch (e) { if (mine !== asked) return; toast(e.message); }
    f.busy = false;
    draw();
  }

  function drawResults() {
    const r = f.res, el = $('#fdResults');
    if (!el) return;
    if (!r) { el.innerHTML = ''; return; }
    if (!r.total) {
      el.innerHTML = `<div class="empty"><b>Nothing found</b><span>${r.when ? `Nothing in the library was shot in ${esc(r.when.label)}${r.subject ? ` that matches “${esc(r.subject)}”` : ''}.` : r.subject ? `Nothing matches “${esc(r.subject)}”.` : 'The library is empty. Import a card or index a drive from the Studio screen.'}</span>${r.notes.map((n) => `<span class="dim" style="font-size:12.5px">${esc(n)}</span>`).join('')}</div>`;
      return;
    }
    const groups = new Map();
    for (const i of r.items) { const k = r.subject && !r.around ? 'Best matches first' : i.day; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(i); }
    const card = (i) => `<button class="clip fd ${f.picked.has(i.id) ? 'sel' : ''} ${i.final === 'reject' ? 'rejected' : ''}" data-pick="${i.id}" aria-pressed="${f.picked.has(i.id)}" title="${esc(i.name)}${i.usable ? '' : ' · not ready for a video (rejected, a near-duplicate, still being analyzed or its drive is not connected)'}">
        <div class="frame">${i.thumb ? `<img src="/api/clips/${i.id}/thumb" alt="" loading="lazy">` : '<div class="ph">No picture yet</div>'}<span class="badge b-tl">${i.kind === 'photo' ? 'Photo' : fmtDur(i.duration)}</span>${i.score != null ? `<span class="badge b-tr">${i.score}</span>` : ''}${f.picked.has(i.id) ? '<span class="badge b-br tick">✓ In the video</span>' : ''}</div>
        <div class="ln"><b class="mono" style="font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(i.name)}</b></div>
        <div class="ln dim"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(i.camera)}</span><span style="white-space:nowrap">${r.subject ? fmtDate(i.at) : new Date(i.at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}</span></div>
        ${i.why ? `<div class="ln dim"><span>${esc(i.why)}${i.place ? ` · ${esc(i.place)}` : ''}</span></div>` : ''}</button>`;
    const chosen = r.items.filter((i) => f.picked.has(i.id));
    el.innerHTML = `
      <div class="panel pad stack">
        <div class="head" style="align-items:center"><div class="t"><span class="eyebrow">Found</span><h2>${esc(r.title)}</h2>
          <span class="muted" style="font-size:13px">${plural(r.videos, 'video clip')} · ${plural(r.photos, 'photo')} · from ${plural(r.shoots, 'shoot')}${r.total > r.items.length ? ` · showing the first ${r.items.length}` : ''}</span></div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">${Object.entries(r.by_device).map(([d, n]) => `<span class="chip">${esc(d)} <b>${n}</b></span>`).join('')}</div></div>
        ${r.notes.map((n) => `<div class="ai-note">${ICON.spark}<span>${esc(n)}${/not been looked at/.test(n) ? ' <button class="btn sm" id="fdIndex">Look at them now</button>' : ''}</span></div>`).join('')}
        <div data-jobs="lookover vision" hidden></div>
      </div>
      <div class="panel pad stack" id="fdBuild">
        <div class="t"><span class="eyebrow">Stitch a video</span><h2>Make one video from ${plural(chosen.length, 'item')}</h2>
          <span class="muted" style="font-size:13px">Click a picture below to take it out or put it in. Hold <kbd>Shift</kbd> or <kbd>Ctrl</kbd> and click another to select everything in between, or press and drag across pictures. The best moment of each clip is used, in the order it was shot, cut to the music. For a photo reel, press <b style="font-weight:500">Photos only</b>; photos you edited or touched up are shown with their edit.</span></div>
        <div class="fd-form">
          <div class="field"><label for="fdTitle">Title</label><input class="input" id="fdTitle" maxlength="120" value="${esc(f.title ?? r.title)}"></div>
          <div class="field"><label for="fdLen">Length</label><select class="input" id="fdLen">${[['', 'Automatic'], [30, '30 seconds'], [60, '1 minute'], [90, '1½ minutes'], [180, '3 minutes'], [300, '5 minutes']].map(([v, l]) => `<option value="${v}" ${String(f.seconds || '') === String(v) ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
          <div class="field"><label for="fdMusic">Music</label><select class="input" id="fdMusic">
            <option value="auto">Pick a song for me</option><option value="none" ${f.music === 'none' ? 'selected' : ''}>No music</option>
            <optgroup label="Compose a new atmospheric track">${Object.entries(ctx.VIBES).map(([k, n]) => `<option value="gen:${k}" ${f.music === 'gen:' + k ? 'selected' : ''}>New ${n.toLowerCase()} track</option>`).join('')}</optgroup>
            ${state.tracks.some((t) => t.status === 'analyzed') ? `<optgroup label="From your music library">${state.tracks.filter((t) => t.status === 'analyzed').map((t) => `<option value="${t.id}" ${String(f.music) === String(t.id) ? 'selected' : ''}>${esc(t.title)} · ${fmtDur(t.duration)}</option>`).join('')}</optgroup>` : ''}</select></div>
          <div class="field"><label for="fdSync">How cuts follow the music</label><select class="input" id="fdSync"><option value="">As set in Settings</option>${ctx.SYNCS.map(([k, n, about]) => `<option value="${k}" ${f.sync === k ? 'selected' : ''} title="${esc(about)}">${n}${k === 'marks' ? ` (${state.tracks.filter((t) => (t.marks || []).length).length} marked ${state.tracks.filter((t) => (t.marks || []).length).length === 1 ? 'song' : 'songs'})` : ''}</option>`).join('')}</select></div>
          <div class="field"><label for="fdSongs">Songs</label><select class="input" id="fdSongs"><option value="">As set in Settings</option>${ctx.SONGS.map(([k, n]) => `<option value="${k}" ${f.songs === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field"><label for="fdIn">The music comes in</label><select class="input" id="fdIn"><option value="">As set in Settings</option>${ctx.MUSIC_IN.map(([k, n]) => `<option value="${k}" ${f.min === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field"><label for="fdOut">The music goes out</label><select class="input" id="fdOut"><option value="">As set in Settings</option>${ctx.MUSIC_OUT.map(([k, n]) => `<option value="${k}" ${f.mout === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field"><label for="fdHold">Each photo stays for</label><select class="input" id="fdHold">${[['', 'Automatic'], [1, '1 second'], [1.5, '1½ seconds'], [2.5, '2½ seconds'], [4, '4 seconds'], [6, '6 seconds']].map(([v, l]) => `<option value="${v}" ${String(f.hold || '') === String(v) ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
          <label class="fd-check" style="grid-column:1/-1"><input type="checkbox" id="fdShutter" ${f.shutter ? 'checked' : ''}> Camera shutter sound as each photo comes in <span class="dim">(for photo reels and galleries)</span></label>
          <label class="fd-check" style="grid-column:1/-1"><input type="checkbox" id="fdSfx" ${f.sfx ?? state.status?.config?.story_sfx ? 'checked' : ''}> Add sound effects where they fit <span class="dim">(atmosphere under silent shots, a whoosh between scenes)</span></label>
          <div class="field" style="grid-column:1/-1"><label for="fdMix">Which devices the film comes from</label>${ctx.mixHtml('fdMix', f.mix || null, 'Exactly what I selected')}</div>
          <div class="field" style="grid-column:1/-1"><label for="fdAsk">Anything specific? (optional)</label><textarea class="input" id="fdAsk" rows="2" placeholder="For example: vertical, fast cuts, chill music, drone shots first, no photos">${esc(f.ask || '')}</textarea></div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <button class="btn primary" id="fdMake" ${chosen.length ? '' : 'disabled'}>Make the video</button>
          <button class="btn ghost sm" id="fdAll">Select all that can be used (${r.items.filter((i) => i.usable).length})</button>
          <button class="btn ghost sm" id="fdNone">Clear selection</button>
          <button class="btn ghost sm" id="fdVideos">Videos only</button><button class="btn ghost sm" id="fdPhotos">Photos only</button>
        </div>
        <div data-jobs="story" hidden></div>
      </div>
      ${[...groups].map(([k, items]) => `<div class="stack" style="gap:8px"><div class="row-sw"><span class="eyebrow">${r.subject && !r.around ? k : esc(dayName(k))} · ${items.length}</span>${r.subject ? '' : `<a class="btn ghost sm" href="#review/${items[0].shoot_id}">Open ${esc(items[0].shoot || 'shoot')}</a>`}</div><div class="clips">${items.map(card).join('')}</div></div>`).join('')}`;
    const keep = () => { f.title = $('#fdTitle').value; f.seconds = $('#fdLen').value; f.ask = $('#fdAsk').value; f.music = $('#fdMusic').value; f.sync = $('#fdSync').value; f.songs = $('#fdSongs').value; f.min = $('#fdIn').value; f.mout = $('#fdOut').value; f.sfx = $('#fdSfx').checked; f.hold = $('#fdHold').value; f.shutter = $('#fdShutter').checked; f.mix = ctx.mixRead('fdMix'); };
    ctx.mixWire('fdMix');
    // Picking: a click toggles one; Shift or Ctrl and a click selects everything between it and the last one clicked;
    // pressing and dragging across pictures puts them all in (or takes them all out, if the first one was in).
    const tiles = $$('[data-pick]', el), order = tiles.map((b) => +b.dataset.pick);
    const redraw = () => { keep(); const y = $('#main').scrollTop; drawResults(); $('#main').scrollTop = y; };
    const mark = (b, on) => { const id = +b.dataset.pick; on ? f.picked.add(id) : f.picked.delete(id); b.classList.toggle('sel', on); };
    let paint = null;
    const endPaint = () => { removeEventListener('pointerup', endPaint); const p = paint; paint = null; if (p?.moved) { f.skipClick = true; setTimeout(() => (f.skipClick = false), 0); f.last = p.lastId; redraw(); } };
    tiles.forEach((b) => {
      const id = +b.dataset.pick;
      b.onpointerdown = (ev) => { if (ev.button || ev.pointerType === 'touch' || ev.shiftKey || ev.ctrlKey || ev.metaKey) return; paint = { on: !f.picked.has(id), from: b, moved: false, lastId: id }; addEventListener('pointerup', endPaint); };
      b.onpointerenter = (ev) => { if (!paint || !(ev.buttons & 1) || b === paint.from) return; if (!paint.moved) { paint.moved = true; mark(paint.from, paint.on); } mark(b, paint.on); paint.lastId = id; };
      b.ondragstart = (ev) => ev.preventDefault();
      b.onclick = (ev) => {
        if (f.skipClick) return;
        const a = order.indexOf(f.last), z = order.indexOf(id);
        if ((ev.shiftKey || ev.ctrlKey || ev.metaKey) && a >= 0 && a !== z) for (const x of order.slice(Math.min(a, z), Math.max(a, z) + 1)) f.picked.add(x);
        else f.picked.has(id) ? f.picked.delete(id) : f.picked.add(id);
        f.last = id; redraw();
      };
    });
    const set = (ids) => { keep(); f.picked = new Set(ids); drawResults(); };
    $('#fdAll').onclick = () => set(r.items.filter((i) => i.usable).map((i) => i.id));
    $('#fdNone').onclick = () => set([]);
    $('#fdVideos').onclick = () => set(r.items.filter((i) => i.usable && i.kind === 'video').map((i) => i.id));
    $('#fdPhotos').onclick = () => set(r.items.filter((i) => i.usable && i.kind === 'photo').map((i) => i.id));
    if ($('#fdIndex')) $('#fdIndex').onclick = async (ev) => { ev.target.disabled = true; try { await api('/find/index', { method: 'POST' }); toast('Looking at your library. Search again when it is done.'); pollJobs(true); } catch (e) { toast(e.message); } };
    $('#fdMake').onclick = async (ev) => {
      keep(); ev.target.disabled = true;
      try {
        await api('/find/story', { method: 'POST', body: { ids: [...f.picked], title: f.title || r.title, prompt: f.ask || null, seconds: f.seconds ? +f.seconds : null,
          photo_seconds: f.hold ? +f.hold : null, shutter: !!f.shutter, music: f.music === 'none' ? false : f.music === 'auto' ? null : true,
          track_id: /^\d+$/.test(f.music) ? +f.music : null, generate: f.music.startsWith('gen:') ? f.music.slice(4) : null, sync: f.sync || null, songs: f.songs || null, music_in: f.min || null, music_out: f.mout || null, sfx: !!f.sfx, mix: f.mix || null } });
        toast('Cutting the video. It appears on the Stories screen when it is done.'); pollJobs(true);
      } catch (e) { toast(e.message); }
      ev.target.disabled = false;
    };
    ctx.drawJobs();
  }


  // ---------------------------------------------------------------- the map: where it was shot, and what time of year
  // An outline map that ships with the app (Natural Earth): nothing is asked of any map service.
  const RAD = Math.PI / 180;
  const my = (lat) => Math.log(Math.tan(Math.PI / 4 + (Math.max(-84, Math.min(84, lat)) * RAD) / 2)) / RAD;
  const unmy = (m) => (2 * Math.atan(Math.exp(m * RAD)) - Math.PI / 2) / RAD;
  const monthsLabel = (ms) => { const a = [...ms].sort((x, y) => x - y); if (!a.length) return ''; const run = a.every((m, i) => !i || m === a[i - 1] + 1); return run && a.length > 2 ? `${MONTH[a[0] - 1]} to ${MONTH[a[a.length - 1] - 1]}` : a.map((m) => MONTH[m - 1]).join(', '); };
  const km = (aLat, aLon, bLat, bLon) => { const x = (bLon - aLon) * Math.cos(((aLat + bLat) / 2) * RAD), y = bLat - aLat; return Math.sqrt(x * x + y * y) * 111.2; };
  function placeName(box) {
    const [s, w, n, e] = box, cs = f.geo?.cities || [];
    const inside = cs.find((c) => c[3] >= s && c[3] <= n && c[4] >= w && c[4] <= e);   // cities are sorted by size
    if (inside) return inside[0];
    const cLat = (s + n) / 2, cLon = (w + e) / 2;
    let best = null, d = 250;
    for (const c of cs) { const k = km(cLat, cLon, c[3], c[4]); if (k < d) { d = k; best = c; } }
    return best ? `Near ${best[0]}` : `${Math.abs(cLat).toFixed(1)}°${cLat < 0 ? 'S' : 'N'} ${Math.abs(cLon).toFixed(1)}°${cLon < 0 ? 'W' : 'E'}`;
  }
  function fitPoints() {
    const el = $('#fdMap'), pts = f.pts?.points || [];
    const W = el?.clientWidth || 700, H = el?.clientHeight || 340;
    if (!pts.length) { f.map = { ...f.map, lon: 0, lat: 25, z: W / 360 }; return; }
    const lats = pts.map((p) => p[0]), lons = pts.map((p) => p[1]);
    const s = Math.min(...lats), n = Math.max(...lats), w = Math.min(...lons), e = Math.max(...lons);
    const z = Math.min(W / Math.max(0.6, (e - w) * 1.5), H / Math.max(0.6, (my(n) - my(s)) * 1.5));
    f.map = { ...f.map, lon: (w + e) / 2, lat: unmy((my(s) + my(n)) / 2), z: Math.max(W / 360, Math.min(4000, z)) };
  }
  function paintMap(live = null) {
    const el = $('#fdMap');
    if (!el || !f.geo) return;
    const W = el.clientWidth, H = el.clientHeight, dpr = window.devicePixelRatio || 1;
    if (el.width !== Math.round(W * dpr)) { el.width = Math.round(W * dpr); el.height = Math.round(H * dpr); }
    const g = el.getContext('2d'), m = f.map, css = getComputedStyle(document.documentElement);
    const col = (n, d) => css.getPropertyValue(n).trim() || d;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const X = (lon) => (lon - m.lon) * m.z + W / 2, Y = (lat) => (my(m.lat) - my(lat)) * m.z + H / 2;
    g.fillStyle = col('--bg', '#0f1012'); g.fillRect(0, 0, W, H);
    const k = f.geo.scale;
    const ring = (r) => { g.moveTo(X(r[0] / k), Y(r[1] / k)); for (let i = 2; i < r.length; i += 2) g.lineTo(X(r[i] / k), Y(r[i + 1] / k)); g.closePath(); };
    g.beginPath(); f.geo.lands.forEach((c) => c.r.forEach(ring));
    g.fillStyle = col('--raise', '#1d1f23'); g.fill(); g.strokeStyle = col('--line', '#34373d'); g.lineWidth = 1; g.stroke();
    if (m.z > 7) { g.beginPath(); f.geo.states.forEach((c) => c.r.forEach(ring)); g.globalAlpha = 0.6; g.stroke(); g.globalAlpha = 1; }
    g.beginPath(); f.geo.lakes.forEach(ring); g.fillStyle = col('--bg', '#0f1012'); g.fill();
    // your footage: a dot per place, larger where there is more; a ring where the position is an estimate
    const acc = col('--accent', '#f0b24a');
    for (const [lat, lon, n, est] of f.pts?.points || []) {
      const x = X(lon), y = Y(lat);
      if (x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      const r = Math.min(13, 3 + Math.log2(n + 1) * 1.3);
      g.beginPath(); g.arc(x, y, r, 0, 7);
      if (est >= n) { g.strokeStyle = acc; g.lineWidth = 1.6; g.stroke(); } else { g.fillStyle = acc; g.globalAlpha = 0.8; g.fill(); g.globalAlpha = 1; }
    }
    // place names, more of them as you come closer
    const floor = m.z < 5 ? 6e6 : m.z < 12 ? 2e6 : m.z < 30 ? 6e5 : m.z < 80 ? 1.5e5 : 0;
    g.font = '11px ' + (css.getPropertyValue('--sans').trim() || 'system-ui, sans-serif'); g.textBaseline = 'middle';
    let shown = 0; const taken = [];
    for (const c of f.geo.cities) {
      if (c[5] < floor || shown > 70) break;
      const x = X(c[4]), y = Y(c[3]);
      if (x < 0 || y < 0 || x > W || y > H || taken.some((t) => Math.abs(t[0] - x) < 70 && Math.abs(t[1] - y) < 13)) continue;
      taken.push([x, y]); shown++;
      g.fillStyle = col('--mute', '#9aa0a8'); g.fillRect(x - 1.5, y - 1.5, 3, 3); g.fillText(c[0], x + 5, y);
    }
    const b = live || f.box;
    if (b) {
      const x0 = X(b[1]), x1 = X(b[3]), y0 = Y(b[2]), y1 = Y(b[0]);
      g.fillStyle = acc; g.globalAlpha = 0.14; g.fillRect(x0, y0, x1 - x0, y1 - y0); g.globalAlpha = 1;
      g.strokeStyle = acc; g.lineWidth = 2; g.strokeRect(x0, y0, x1 - x0, y1 - y0);
    }
  }
  async function loadPoints() {
    const p = new URLSearchParams();
    if (f.months?.size) p.set('months', [...f.months].join(','));
    try { f.pts = await api('/find/map?' + p); } catch { f.pts = { points: [], placed: 0, estimated: 0, unplaced: 0 }; }
  }
  function wireMap() {
    const el = $('#fdMap');
    if (!el) return;
    const start = async () => {
      if (!f.geo) { try { f.geo = await (await fetch('/map.json')).json(); } catch { $('#fdMapSay').textContent = 'The map could not be loaded.'; return; } }
      if (!f.pts) await loadPoints();
      if (!f.map.z) fitPoints();
      say(); paintMap();
    };
    const say = () => {
      const t = f.pts, el2 = $('#fdMapSay');
      if (!el2 || !t) return;
      el2.textContent = !t.placed ? 'None of your footage has a position yet. Drone, phone and GPS-enabled camera files carry one; others borrow it from a file shot within the hour.'
        : `${plural(t.placed, 'file')} on the map${f.months?.size ? ` from ${monthsLabel(f.months)}` : ''}${t.estimated ? ` (${t.estimated} placed from a nearby shot or their shoot, drawn as rings)` : ''}${t.unplaced ? ` · ${t.unplaced} have no position` : ''}.`;
    };
    const W = () => el.clientWidth, H = () => el.clientHeight;
    const at = (e) => { const r = el.getBoundingClientRect(), m = f.map; return { x: e.clientX - r.left, y: e.clientY - r.top, lon: (e.clientX - r.left - W() / 2) / m.z + m.lon, lat: unmy(my(m.lat) - (e.clientY - r.top - H() / 2) / m.z) }; };
    const zoom = (k, px = W() / 2, py = H() / 2) => {
      const m = f.map, lon = (px - W() / 2) / m.z + m.lon, mm = my(m.lat) - (py - H() / 2) / m.z;
      const z = Math.max(W() / 360, Math.min(6000, m.z * k));
      f.map = { ...m, z, lon: lon - (px - W() / 2) / z, lat: unmy(mm + (py - H() / 2) / z) }; paintMap();
    };
    const setBox = (b) => {
      f.box = b && [Math.max(-85, b[0]), Math.max(-180, b[1]), Math.min(85, b[2]), Math.min(180, b[3])].map((x) => +x.toFixed(4));
      f.place = f.box ? placeName(f.box) : ''; f.title = null; f.q = $('#fdQ').value; run();
    };
    let drag = null;
    el.onpointerdown = (e) => { if (e.button) return; const p = at(e); drag = { p, pan: f.map.mode === 'move' || e.shiftKey, m: { ...f.map }, moved: false }; el.setPointerCapture(e.pointerId); e.preventDefault(); };
    el.onpointermove = (e) => {
      if (!drag) return;
      const r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      if (Math.abs(x - drag.p.x) + Math.abs(y - drag.p.y) > 5) drag.moved = true;
      if (drag.pan) { f.map = { ...drag.m, lon: drag.m.lon - (x - drag.p.x) / drag.m.z, lat: unmy(my(drag.m.lat) + (y - drag.p.y) / drag.m.z) }; paintMap(); return; }
      const q = at(e);
      drag.box = [Math.min(drag.p.lat, q.lat), Math.min(drag.p.lon, q.lon), Math.max(drag.p.lat, q.lat), Math.max(drag.p.lon, q.lon)];
      if (drag.moved) paintMap(drag.box);
    };
    el.onpointerup = () => { const d = drag; drag = null; if (d && !d.pan && d.moved && d.box) setBox(d.box); };
    el.onpointercancel = () => { drag = null; paintMap(); };
    el.onwheel = (e) => { e.preventDefault(); const r = el.getBoundingClientRect(); zoom(e.deltaY < 0 ? 1.3 : 1 / 1.3, e.clientX - r.left, e.clientY - r.top); };
    el.ondblclick = (e) => { const r = el.getBoundingClientRect(); zoom(2, e.clientX - r.left, e.clientY - r.top); };
    el.onkeydown = (e) => {
      const step = 60 / f.map.z, m = f.map;
      const go = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[e.key];
      if (go) { e.preventDefault(); f.map = { ...m, lon: m.lon + go[0], lat: unmy(my(m.lat) + go[1]) }; paintMap(); }
      else if (e.key === '+' || e.key === '=') zoom(1.5); else if (e.key === '-') zoom(1 / 1.5);
      else if (e.key === 'Enter') { const hw = W() / 4 / m.z, hh = H() / 4 / m.z; setBox([unmy(my(m.lat) - hh), m.lon - hw, unmy(my(m.lat) + hh), m.lon + hw]); }   // a box over the middle of the view
    };
    $('#fdZin').onclick = () => zoom(1.6); $('#fdZout').onclick = () => zoom(1 / 1.6);
    $('#fdFit').onclick = () => { fitPoints(); paintMap(); };
    $$('[data-mapmode]').forEach((b) => (b.onclick = () => { f.map.mode = b.dataset.mapmode; $$('[data-mapmode]').forEach((x) => x.classList.toggle('on', x === b)); el.style.cursor = f.map.mode === 'move' ? 'grab' : 'crosshair'; }));
    if ($('#fdBoxClear')) $('#fdBoxClear').onclick = () => setBox(null);
    $$('[data-moy]').forEach((b) => (b.onclick = async () => {
      const mth = +b.dataset.moy; f.months.has(mth) ? f.months.delete(mth) : f.months.add(mth);
      f.title = null; f.q = $('#fdQ').value; await loadPoints();
      if (f.box || f.res) run(); else draw();
    }));
    $('#fdPlace').onsubmit = (ev) => {
      ev.preventDefault();
      const q = $('#fdPlaceQ').value.trim().toLowerCase();
      if (!q || !f.geo) return;
      const words = q.split(/[,\s]+/).filter(Boolean);
      const hit = f.geo.cities.find((c) => c[0].toLowerCase() === q) || f.geo.cities.find((c) => words.every((w) => `${c[0]} ${c[1]} ${c[2]}`.toLowerCase().includes(w)));
      if (!hit) { toast('That place is not on the built-in map. Move the map there and draw a box instead.'); return; }
      const dLat = 0.3, dLon = 0.3 / Math.cos(hit[3] * RAD);   // about 33 km each way
      f.map = { ...f.map, lat: hit[3], lon: hit[4], z: Math.min(W(), H()) / (dLon * 5) };
      setBox([hit[3] - dLat, hit[4] - dLon, hit[3] + dLat, hit[4] + dLon]);
    };
    el.style.cursor = f.map.mode === 'move' ? 'grab' : 'crosshair';
    start();
  }
  const mapHtml = () => `<div class="stack" style="gap:6px"><span class="eyebrow">By place and time of year</span>
      <div class="fd-map"><div class="fd-mapbox"><canvas id="fdMap" tabindex="0" aria-label="Map of where your footage was shot. Drag to draw a box over a place. Arrow keys move the map, plus and minus zoom, Enter puts a box over the middle."></canvas>
          <div class="fd-maptools"><button class="chip ${f.map.mode !== 'move' ? 'on' : ''}" data-mapmode="box" title="Drag across the map to choose everything shot inside">Draw a box</button><button class="chip ${f.map.mode === 'move' ? 'on' : ''}" data-mapmode="move" title="Drag to move the map (or hold Shift and drag)">Move the map</button><button class="chip" id="fdZin" aria-label="Zoom in">+</button><button class="chip" id="fdZout" aria-label="Zoom out">−</button><button class="chip" id="fdFit" title="Show everywhere you have footage">My footage</button></div></div>
        <div class="stack" style="gap:10px">
          <form id="fdPlace" style="display:flex;gap:6px"><input class="input sm" id="fdPlaceQ" placeholder="A city, e.g. Atlanta" aria-label="Go to a city and choose the area around it"><button class="btn sm" style="flex:none">Go</button></form>
          <div><span class="dim" style="font-size:12px">Time of year, any year</span><div class="fd-moy">${MONTH.map((n, i) => `<button class="chip ${f.months.has(i + 1) ? 'on' : ''}" data-moy="${i + 1}">${n}</button>`).join('')}</div></div>
          ${f.box ? `<div class="fd-where"><b>${esc(f.place || 'Chosen area')}</b><span class="dim mono" style="font-size:11.5px">${f.box[0].toFixed(2)}, ${f.box[1].toFixed(2)} to ${f.box[2].toFixed(2)}, ${f.box[3].toFixed(2)}</span><button class="btn ghost sm" id="fdBoxClear">Clear the box</button></div>` : '<span class="dim" style="font-size:12.5px">Drag a box over a place to bring up everything shot there, from every camera, drone and phone. Add months to keep it to one time of year, then make one video of it below.</span>'}
          <span class="dim" id="fdMapSay" style="font-size:12px"></span>
        </div></div></div>`;

  function draw() {
    const v = $('#v-find'), o = f.over || { months: [], devices: [] };
    const years = new Map();
    for (const m of o.months) { const y = m.month.slice(0, 4); if (!years.has(y)) years.set(y, new Map()); years.get(y).set(+m.month.slice(5), m); }
    const active = (ym) => f.start === ym + '-01' && f.end === nextMonth(ym);
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">Whole library</span><h1>Find &amp; build</h1></div></div>
      <div class="panel pad stack">
        <form id="fdForm" class="row-in" style="display:flex;gap:8px"><input class="input" id="fdQ" value="${esc(f.q)}" placeholder="Try: Dec 2024 · surfing last summer · drone sunsets 2023 · photos of waterfalls" aria-label="What are you looking for?" autocomplete="off">
          <select class="input" id="fdKind" style="width:auto;flex:none" aria-label="Kind"><option value="">Videos and photos</option><option value="video" ${f.kind === 'video' ? 'selected' : ''}>Videos</option><option value="photo" ${f.kind === 'photo' ? 'selected' : ''}>Photos</option></select>
          <select class="input" id="fdAround" style="width:auto;flex:none" aria-label="What to include around a subject" title="When you name a subject (“me making bread”), also bring in what was shot around it: the room, the table, the walk there.">${[['', 'Only what matches the subject'], ['15', 'Plus what was shot within 15 minutes'], ['60', 'Plus what was shot within an hour'], ['180', 'Plus what was shot within 3 hours'], ['shoot', 'Plus the rest of the same shoot']].map(([k, l]) => `<option value="${k}" ${(f.around || '') === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
          <button class="btn primary" style="flex:none">Find</button>${f.res ? '<button type="button" class="btn ghost" id="fdClear" style="flex:none">Clear</button>' : ''}</form>
        <span class="dim" style="font-size:12.5px">Type a time, a subject, a camera, or any mix of them. Times can be a month, a year, a season, a day, or a stretch such as “June 2023 to August 2023” or “last 3 months”.</span>
        ${years.size ? `<div class="stack" style="gap:6px"><span class="eyebrow">By month</span>${[...years].map(([y, ms]) => `<div class="fd-year"><button class="chip ${f.start === y + '-01-01' && f.end === (+y + 1) + '-01-01' ? 'on' : ''}" data-year="${y}"><b>${y}</b></button>${MONTH.map((n, i) => { const m = ms.get(i + 1); return m ? `<button class="chip ${active(m.month) ? 'on' : ''}" data-month="${m.month}" title="${plural(m.videos, 'video')}, ${plural(m.photos, 'photo')}">${n} <b>${m.videos + m.photos}</b></button>` : `<span class="chip off">${n}</span>`; }).join('')}</div>`).join('')}</div>` : ''}
        ${mapHtml()}
        ${o.devices.length ? `<div class="stack" style="gap:6px"><span class="eyebrow">By kind of device</span><div class="vibe-filter">${Object.entries(o.device_kinds || {}).map(([k, l]) => { const ds = o.devices.filter((d) => d.sort === k); const n = ds.reduce((a, d) => a + d.videos + d.photos, 0); return n ? `<button class="chip ${f.sort === k ? 'on' : ''}" data-sort="${k}" title="${esc(ds.map((d) => d.name).join(', '))}">${esc(l)} <b>${n}</b></button>` : ''; }).join('')}</div></div>
        <div class="stack" style="gap:6px"><span class="eyebrow">By device</span><div class="vibe-filter">${o.devices.map((d) => `<button class="chip ${f.device === d.name ? 'on' : ''}" data-device="${esc(d.name)}" title="${plural(d.videos, 'video')}, ${plural(d.photos, 'photo')} · ${fmtDate(d.first)} to ${fmtDate(d.last)}">${esc(d.name)} <b>${d.videos + d.photos}</b></button>`).join('')}</div>
          <span class="dim" style="font-size:12px">Read from each file's own details: the camera model a photo records, a phone's name in its videos, a drone's flight log, a Sony camera's sidecar file. Files that say nothing show as Unknown camera.</span></div>` : ''}
      </div>
      <div id="fdBusy" class="loading" ${f.busy ? '' : 'hidden'}><div class="meter busy"><i style="width:35%"></i></div><span class="dim">Searching your library…</span></div>
      <div id="fdResults" class="stack ${f.busy ? 'stale' : ''}"></div>`;
    $('#fdForm').onsubmit = (ev) => { ev.preventDefault(); f.q = $('#fdQ').value; f.kind = $('#fdKind').value; f.around = $('#fdAround').value; f.title = null; run(); };
    $('#fdAround').onchange = () => { f.around = $('#fdAround').value; f.q = $('#fdQ').value; if (f.res?.subject || f.q.trim()) run(); };
    $('#fdKind').onchange = () => { f.kind = $('#fdKind').value; f.q = $('#fdQ').value; run(); };
    if ($('#fdClear')) $('#fdClear').onclick = () => { Object.assign(f, { q: '', start: '', end: '', device: '', sort: '', around: '', kind: '', res: null, title: null, box: null, place: '' }); f.months.clear(); f.pts = null; draw(); };
    const span = (a, b) => { f.q = $('#fdQ').value; f.title = null; if (f.start === a && f.end === b) { f.start = f.end = ''; } else { f.start = a; f.end = b; } run(); };
    $$('[data-month]', v).forEach((b) => (b.onclick = () => span(b.dataset.month + '-01', nextMonth(b.dataset.month))));
    $$('[data-year]', v).forEach((b) => (b.onclick = () => span(b.dataset.year + '-01-01', (+b.dataset.year + 1) + '-01-01')));
    $$('[data-sort]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = null; f.sort = f.sort === b.dataset.sort ? '' : b.dataset.sort; run(); }));
    $$('[data-device]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = null; f.device = f.device === b.dataset.device ? '' : b.dataset.device; run(); }));
    wireMap();
    drawResults();
  }

  render.find = async () => {
    f.pts = null;   // the map looks again: footage may have come in
    if (!f.over) $('#v-find').innerHTML = '<div class="head"><div class="t"><h1>Find &amp; build</h1></div></div><p class="dim">Loading…</p>';
    try { f.over = await api('/find/overview'); } catch (e) { toast(e.message); }
    draw();
  };
}
