// Find: everything from a time, of a subject, or shot on one device; then one video from what you picked.
export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pollJobs, ICON } = ctx;
  const f = (state.find = { q: '', start: '', end: '', device: '', kind: '', res: null, over: null, picked: new Set(), busy: false });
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
        ${o.devices.length ? `<div class="stack" style="gap:6px"><span class="eyebrow">By kind of device</span><div class="vibe-filter">${Object.entries(o.device_kinds || {}).map(([k, l]) => { const ds = o.devices.filter((d) => d.sort === k); const n = ds.reduce((a, d) => a + d.videos + d.photos, 0); return n ? `<button class="chip ${f.sort === k ? 'on' : ''}" data-sort="${k}" title="${esc(ds.map((d) => d.name).join(', '))}">${esc(l)} <b>${n}</b></button>` : ''; }).join('')}</div></div>
        <div class="stack" style="gap:6px"><span class="eyebrow">By device</span><div class="vibe-filter">${o.devices.map((d) => `<button class="chip ${f.device === d.name ? 'on' : ''}" data-device="${esc(d.name)}" title="${plural(d.videos, 'video')}, ${plural(d.photos, 'photo')} · ${fmtDate(d.first)} to ${fmtDate(d.last)}">${esc(d.name)} <b>${d.videos + d.photos}</b></button>`).join('')}</div>
          <span class="dim" style="font-size:12px">Read from each file's own details: the camera model a photo records, a phone's name in its videos, a drone's flight log, a Sony camera's sidecar file. Files that say nothing show as Unknown camera.</span></div>` : ''}
      </div>
      <div id="fdBusy" class="loading" ${f.busy ? '' : 'hidden'}><div class="meter busy"><i style="width:35%"></i></div><span class="dim">Searching your library…</span></div>
      <div id="fdResults" class="stack ${f.busy ? 'stale' : ''}"></div>`;
    $('#fdForm').onsubmit = (ev) => { ev.preventDefault(); f.q = $('#fdQ').value; f.kind = $('#fdKind').value; f.around = $('#fdAround').value; f.title = null; run(); };
    $('#fdAround').onchange = () => { f.around = $('#fdAround').value; f.q = $('#fdQ').value; if (f.res?.subject || f.q.trim()) run(); };
    $('#fdKind').onchange = () => { f.kind = $('#fdKind').value; f.q = $('#fdQ').value; run(); };
    if ($('#fdClear')) $('#fdClear').onclick = () => { Object.assign(f, { q: '', start: '', end: '', device: '', sort: '', around: '', kind: '', res: null, title: null }); draw(); };
    const span = (a, b) => { f.q = $('#fdQ').value; f.title = null; if (f.start === a && f.end === b) { f.start = f.end = ''; } else { f.start = a; f.end = b; } run(); };
    $$('[data-month]', v).forEach((b) => (b.onclick = () => span(b.dataset.month + '-01', nextMonth(b.dataset.month))));
    $$('[data-year]', v).forEach((b) => (b.onclick = () => span(b.dataset.year + '-01-01', (+b.dataset.year + 1) + '-01-01')));
    $$('[data-sort]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = null; f.sort = f.sort === b.dataset.sort ? '' : b.dataset.sort; run(); }));
    $$('[data-device]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = null; f.device = f.device === b.dataset.device ? '' : b.dataset.device; run(); }));
    drawResults();
  }

  render.find = async () => {
    if (!f.over) $('#v-find').innerHTML = '<div class="head"><div class="t"><h1>Find &amp; build</h1></div></div><p class="dim">Loading…</p>';
    try { f.over = await api('/find/overview'); } catch (e) { toast(e.message); }
    draw();
  };
}
