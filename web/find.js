// Find: everything from a time, of a subject, or shot on one device; then one video from what you picked.
export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pollJobs, ICON } = ctx;
  const f = (state.find = { q: '', start: '', end: '', device: '', kind: '', res: null, over: null, picked: new Set(), busy: false, box: null, place: '', months: new Set(), map: { mode: 'box' }, geo: null, pts: null });
  const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const nextMonth = (ym) => { const [y, m] = ym.split('-').map(Number); return m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, '0')}-01`; };
  const dayName = (iso) => new Date(iso + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });


  // ---------------------------------------------------------------- music and cuts on a timeline
  // The video's own timeline: song blocks you drag into place, gaps where only the camera's sound plays, and the
  // cuts you drop while it plays. Each song shows its own timeline with the part that plays in brackets.
  const st = (f.st = { on: false, total: 60, lanes: [], cuts: [], at: 0, playing: false, next: '' });
  const stAudio = new Audio();
  let stRaf = 0, stWall = 0, stLane = null;
  const KIND_NAMES = { camera: 'Camera', drone: 'Drone', phone: 'Phone', action: 'Action camera' };
  const CUT_NAMES = { ...KIND_NAMES, jump: 'a quick cut (the same shot jumped forward, or the next photo of a run)', hold: 'held, to answer the quick cuts' };
  const LEVELS = { calm: 'Calm: long holds', balanced: 'Balanced: quick cuts into each drop', lively: 'Lively: quick cuts into every change' };
  const trackOf = (id) => state.tracks.find((t) => t.id === id);
  const laneAt = (t) => st.lanes.find((l) => t >= l.start && t < l.end) || null;
  const clampT = (t) => Math.max(0, Math.min(st.total, t));
  const pct = (t, of = st.total) => `${(Math.max(0, Math.min(of, t)) / (of || 1)) * 100}%`;
  function stHtml() {
    const songs = state.tracks.filter((t) => t.status === 'analyzed' && !t.dup_of && !t.missing);
    const head = `<div class="row-sw"><span><b style="font-weight:500">Music and cuts on a timeline</b><br><span class="dim" style="font-size:12.5px">Put songs where you want them, leave gaps where the footage’s own sound should carry it, and drop the cuts yourself while it plays.</span></span>
      <label class="fd-check"><input type="checkbox" id="stOn" ${st.on ? 'checked' : ''}> Use the timeline</label></div>`;
    if (!st.on) return `<div class="st" id="fdSt">${head}</div>`;
    const lanes = st.lanes.map((l, i) => { const t = trackOf(l.track_id); return `<div class="st-lane" data-lane="${i}" style="left:${pct(l.start)};width:${pct(l.end - l.start)}" title="${esc(t?.title || 'Song')}: plays from ${fmtDur(l.start)} to ${fmtDur(l.end)} of the video. Drag to move, drag an edge to trim."><i class="st-h" data-edge="a"></i><span>${esc(t?.tags?.title || t?.title || 'Song')}</span><button data-unlane="${i}" aria-label="Take this song off the timeline">×</button><i class="st-h" data-edge="b"></i></div>`; }).join('');
    const cuts = st.cuts.map((c, i) => `<b class="st-cut ${c.kind ? 'k-' + c.kind : ''}" data-cut="${i}" style="left:${pct(c.t)}" title="Cut at ${fmtDur(c.t)} (${c.t.toFixed(1)} s)${c.kind ? ` · next shot: ${CUT_NAMES[c.kind]}` : ''}. Click to remove"></b>`).join('');
    const rows = st.lanes.map((l, i) => {
      const t = trackOf(l.track_id);
      if (!t) return '';
      const d = t.duration || 1, len = l.end - l.start, e = t.energy || [], n = 90;
      const curve = Array.from({ length: n }, (_, k) => { const a = Math.floor((k / n) * e.length), s = e.slice(a, Math.max(a + 1, Math.floor(((k + 1) / n) * e.length))); return s.length ? s.reduce((x, y) => x + y, 0) / s.length : 0; });
      const secs = (t.sections || []).map((s) => `<span class="sec" style="left:${pct(s.start, d)};width:${pct(s.end - s.start, d)}">${(s.end - s.start) / d > 0.09 ? esc(s.name) : ''}</span>`).join('');
      const ticks = st.cuts.filter((c) => c.t >= l.start && c.t <= l.end).map((c) => `<b class="st-cut ${c.kind ? 'k-' + c.kind : ''}" style="left:${pct(l.offset + c.t - l.start, d)}"></b>`).join('');
      return `<div class="st-song"><div class="row-sw"><span><b style="font-weight:500">${esc(t.tags?.title || t.title)}</b> <span class="dim mono" style="font-size:11.5px">${t.bpm ? Math.round(t.bpm) + ' BPM · ' : ''}plays ${fmtDur(l.offset)} to ${fmtDur(Math.min(d, l.offset + len))} of ${fmtDur(d)}</span></span><span style="display:flex;gap:6px"><button class="btn ghost sm" data-whole="${i}" title="Stretch the bracket over the whole song, from its first second to its last">Whole song</button><button class="btn ghost sm" data-best="${i}" title="Move the bracket to the liveliest part of the song that fits">Best part</button></span></div>
        <div class="ribbon st-rib" data-rib="${i}">${secs}<div class="curve">${curve.map((x) => `<i style="height:${Math.round(x * 100)}%"></i>`).join('')}</div><div class="st-br" style="left:${pct(l.offset, d)};width:${pct(Math.min(len, d - l.offset), d)}" title="The part of the song that plays. Drag it along the song, or drag either end to take more or less of it, up to the whole song. Double-click for the whole song."><i class="st-bh a" data-br="a"></i><i class="st-bh b" data-br="b"></i></div>${ticks}<i class="st-ph" hidden></i></div></div>`;
    }).join('');
    return `<div class="st" id="fdSt">${head}
      <div class="st-bar">
        <button class="btn" id="stPlay">${st.playing ? '❚❚ Pause' : '▶ Play'}</button>
        <button class="btn primary" id="stCut" title="Drop a cut where the playhead is">Cut here <kbd>Enter</kbd></button>
        <select class="input" id="stNext" aria-label="What the shot after this cut comes from" style="width:auto"><option value="">Next shot: the app chooses</option>${Object.entries(KIND_NAMES).map(([k, n]) => `<option value="${k}" ${st.next === k ? 'selected' : ''}>Next shot: ${n}</option>`).join('')}</select>
        <select class="input" id="stAdd" aria-label="Add a song to the timeline" style="width:auto;max-width:230px"><option value="">+ Add a song…</option>${songs.map((t) => `<option value="${t.id}">${esc(t.tags?.title || t.title)} (${fmtDur(t.duration)})</option>`).join('')}</select>
        <select class="input" id="stFill" aria-label="Place cuts for me" style="width:auto" ${st.lanes.length ? '' : 'disabled'}><option value="">Generate cuts…</option><optgroup label="From the song itself">${Object.entries(LEVELS).map(([k, n]) => `<option value="gen:${k}">${n}</option>`).join('')}</optgroup><optgroup label="Evenly"><option value="4">Every bar under the songs</option><option value="8">Every 2 bars</option><option value="16">Every 4 bars</option></optgroup></select>
        ${st.gen ? `<button class="btn sm" id="stVary" title="The same level, arranged differently: another pattern of long and short shots in each part of the song">Another variation</button>` : ''}
        ${st.lanes.length ? `<button class="btn sm" id="stWholeBtn" title="The first song from its first second to its last, and the video as long as the song">Whole song</button>` : ''}
        ${st.lanes.some((l) => (trackOf(l.track_id)?.marks || []).length) ? `<button class="btn sm" id="stMarks" title="Puts a cut on every mark you tapped on these songs in the Music library">Use my marks</button>` : ''}
        <label class="fd-check">Video length <input class="input sm" id="stTotal" type="number" min="5" max="1800" step="1" value="${Math.round(st.total)}" style="width:76px"> s</label>
        <button class="btn ghost sm" id="stUndo" ${st.cuts.length ? '' : 'disabled'} title="Takes back the last cut you dropped, then the one before it">Undo cut <kbd>⌫</kbd></button><button class="btn ghost sm" id="stClear" ${st.cuts.length ? '' : 'disabled'}>Clear cuts</button>
        <select class="input" id="stPhotos" aria-label="Where photos go" style="width:auto" title="Where the photos in your selection go. In the quick cuts: runs of photos take the fast cuts and film takes the paced ones."><option value="">Photos: mixed in</option>${[['fast', 'Photos: in the quick cuts'], ['first', 'Photos: first half, film after'], ['after', 'Film until it runs out, then photos'], ['second', 'Film first, photos: second half'], ['none', 'No photos']].map(([k, n]) => `<option value="${k}" ${st.photos === k ? 'selected' : ''}>${n}</option>`).join('')}</select>
        <select class="input" id="stAir" aria-label="Ground or air" style="width:auto" title="Film from the ground carries the camera’s own sound; views from the air are silent, so the music carries them."><option value="">Ground and air</option>${[['ground', 'Ground first (camera sound)'], ['air', 'Air first (music carries it)']].map(([k, n]) => `<option value="${k}" ${st.air === k ? 'selected' : ''}>${n}</option>`).join('')}</select>
        <span class="mono" id="stAt" style="font-size:12.5px;margin-left:auto">${fmtDur(st.at)} / ${fmtDur(st.total)} · ${plural(st.cuts.length, 'cut')}</span>
      </div>
      <div class="st-tl" id="stTl" tabindex="0" role="group" aria-label="The video's timeline. Song blocks can be dragged and trimmed. Enter drops a cut at the playhead, Space plays and pauses, arrow keys move the playhead."><span class="st-quiet">camera sound only</span>${lanes}${cuts}<i class="st-ph" style="left:${pct(st.at)}"></i></div>
      <div class="tl-ends"><span>0:00</span><span>${fmtDur(st.total)}</span></div>
      ${rows}
      <span class="dim" style="font-size:12.5px">${st.lanes.length ? 'Grey stretches have no music: the footage’s own sound plays there at full volume, which suits people talking. ' : 'No song yet: add one above, or leave it empty for a video on the footage’s own sound. '}Stretches you leave without cuts are cut up for you. Footage is chosen to fit each shot, in the order it was filmed, with the kinds of shot varied.</span>
    </div>`;
  }
  function stSync() {   // the moving parts only, while it plays
    const ph = $('#stTl .st-ph'); if (ph) ph.style.left = pct(st.at);
    const at = $('#stAt'); if (at) at.textContent = `${fmtDur(st.at)} / ${fmtDur(st.total)} · ${plural(st.cuts.length, 'cut')}`;
    st.lanes.forEach((l, i) => { const p = $(`[data-rib="${i}"] .st-ph`), t = trackOf(l.track_id); if (!p || !t) return; const inside = st.at >= l.start && st.at <= l.end; p.hidden = !inside; if (inside) p.style.left = pct(l.offset + st.at - l.start, t.duration || 1); });
  }
  function stStop() { st.playing = false; cancelAnimationFrame(stRaf); stAudio.pause(); stLane = null; const b = $('#stPlay'); if (b) b.textContent = '▶ Play'; }
  function stTick() {
    if (!st.playing) return;
    const now = performance.now(), lane = laneAt(st.at);
    if (lane && lane === stLane && !stAudio.paused && stAudio.readyState > 2) st.at = lane.start + stAudio.currentTime - lane.offset;   // go by what is heard
    else st.at += (now - stWall) / 1000;
    stWall = now;
    if (st.at >= st.total || !$('#fdSt')) { st.at = Math.min(st.at, st.total); stStop(); stSync(); return; }
    const here = laneAt(st.at);
    if (here !== stLane) {
      stLane = here;
      if (!here) stAudio.pause();
      else { const want = here.offset + st.at - here.start; const src = `/api/music/${here.track_id}/audio`; const go = () => { stAudio.currentTime = want; stAudio.play().catch(() => {}); }; if (!stAudio.src.endsWith(src)) { stAudio.src = src; stAudio.addEventListener('loadedmetadata', go, { once: true }); } else go(); }
    }
    stSync(); stRaf = requestAnimationFrame(stTick);
  }
  function stPlay() { if (st.playing) { stStop(); return; } if (st.at >= st.total - 0.2) st.at = 0; st.playing = true; stLane = undefined; stWall = performance.now(); const b = $('#stPlay'); if (b) b.textContent = '❚❚ Pause'; stTick(); }
  function stSeek(t) { st.at = clampT(t); stLane = undefined; stWall = performance.now(); stSync(); }
  function stAddCut() {
    const t = +st.at.toFixed(2);
    if (t < 0.5 || t > st.total - 0.5) { toast('A cut needs half a second of video on each side'); return; }
    if (st.cuts.some((c) => Math.abs(c.t - t) < 0.3)) return;
    st.cuts.push({ t, kind: st.next || null }); st.cuts.sort((a, b) => a.t - b.t); st.lastCut = t; (st.hist = st.hist || []).push(t); st.next = '';
    stPaint();
  }
  // The cut generator: cuts made from each song's own shape (its quiet parts, drops and breakdowns) for the part of it
  // that plays. They replace the cuts under the songs; cuts you dropped where no music plays stay.
  async function stGen(level, variation) {
    const made = [], turn = (st.genTurn = (st.genTurn || 0) + 1);
    toast('Reading the song…');
    for (const l of st.lanes) {
      const r = await api(`/music/${l.track_id}/cuts?level=${level}&variation=${variation}&a=${l.offset}&b=${l.offset + (l.end - l.start)}`).catch(() => null);
      for (const c of r?.cuts || []) { const t = +(l.start + c.t - l.offset).toFixed(2); if (t > l.start + 0.2 && t < st.total - 0.5) made.push({ t, kind: c.kind }); }
    }
    if (turn !== st.genTurn) return;      // a newer choice was made while the song was being read
    if (!made.length) { toast('No beats were found under the songs'); return; }
    st.cuts = [...st.cuts.filter((c) => !laneAt(c.t)), ...made].sort((x, y) => x.t - y.t);
    st.gen = { level, variation };
    const quick = made.filter((c) => c.kind === 'jump').length;
    toast(`${plural(made.length, 'cut')} from the song · ${LEVELS[level].split(':')[0].toLowerCase()}${quick ? ` · ${quick} quick cuts, each run answered by a held shot` : ''}${variation ? ` · variation ${variation + 1}` : ''}`);
    stRedraw();
  }
  // How long a song's part may get: up to the next song on the timeline, and 30 minutes of video in all.
  const stRoom = (l) => { const next = Math.min(1800, ...st.lanes.filter((x) => x !== l && x.start >= l.end - 0.01).map((x) => x.start)); return Math.max(1, next - l.start); };
  const stRedraw = () => { if (st.from) draw(); else stPaint(); };
  // Set which part of its song a block plays: from `off` for `len` seconds. Cuts stay on the moments of the song they
  // were on, the video is as long as its last song, and the marks you tapped on a newly covered part come in as cuts.
  function stSpan(l, off, len) {
    const last = !st.lanes.some((x) => x !== l && x.start >= l.end - 0.01);
    const inside = st.cuts.filter((c) => c.t >= l.start && c.t <= l.end), rest = st.cuts.filter((c) => !inside.includes(c));
    const moved = inside.map((c) => ({ ...c, t: +(l.start + (l.offset + c.t - l.start) - off).toFixed(2) })).filter((c) => c.t > l.start + 0.5 && c.t < l.start + len - 0.5);
    l.offset = +off.toFixed(2); l.end = +(l.start + len).toFixed(2);
    if (last) st.total = Math.max(5, Math.min(1800, Math.round(l.end)));
    st.cuts = [...rest.filter((c) => c.t < st.total - 0.5), ...moved];
    for (const x of marksOn(l)) if (!st.cuts.some((c) => Math.abs(c.t - x) < 0.3)) st.cuts.push({ t: x, kind: null });
    st.cuts.sort((a, b) => a.t - b.t); st.at = clampT(st.at);
  }
  // A whole song on the timeline from its first second, with the cuts you marked on it in the Music library.
  const marksOn = (l) => (trackOf(l.track_id)?.marks || []).map((m) => +(l.start + m - l.offset).toFixed(2)).filter((t) => t > l.start + 0.5 && t < l.end - 0.5 && t < st.total - 0.5);
  function stWhole(id) {
    const t = trackOf(id);
    if (!t) return false;
    st.total = Math.max(5, Math.min(1800, Math.round(t.duration || 60)));
    const l = { track_id: id, start: 0, end: Math.min(st.total, t.duration || st.total), offset: 0 };
    const keep = st.lanes.length ? [] : st.cuts.filter((c) => c.t < st.total - 0.5);      // cuts dropped before any song was there stay
    st.lanes = [l]; st.cuts = marksOn(l).map((x) => ({ t: x, kind: null }));
    for (const c of keep) if (!st.cuts.some((x) => Math.abs(x.t - c.t) < 0.3)) st.cuts.push(c);
    st.cuts.sort((a, b) => a.t - b.t); st.at = 0;
    return true;
  }
  // From the Music library: this song, whole, with its cuts, ready here; what is left is choosing the footage.
  window.cutToSong = (id) => {
    stStop();
    if (!stWhole(id)) { toast('That song is not ready yet'); return; }
    st.on = true; st.from = id; f.music = String(id);
    if (location.hash.startsWith('#find')) draw(); else location.hash = 'find';
  };
  function cutBanner() {
    const t = trackOf(st.from), n = f.picked.size;
    return `<div class="panel pad stack" id="fdCutTo" style="border-color:var(--accent, #c8a24a)">
      <div class="row-sw" style="flex-wrap:wrap;gap:8px"><span><span class="eyebrow">Cut to this song</span><br><b style="font-weight:600">♪ ${esc(t?.tags?.title || t?.title || 'Song')}</b> <span class="dim" style="font-size:12.5px">the whole song, ${fmtDur(st.total)} · ${st.cuts.length ? `${plural(st.cuts.length, 'cut')} from your marks` : 'no cuts marked yet: play it and press Enter where each cut goes, or place them on the beat'}</span></span>
        <span style="display:flex;gap:8px;align-items:center"><a class="btn sm" href="#music" title="Back to the Music library, to mark more cuts on this song">Mark cuts in the Music library</a><button class="btn ghost sm" id="fdCutStop">Stop cutting to this song</button></span></div>
      ${stHtml()}
      <span class="dim" style="font-size:12.5px"><b style="font-weight:600">${n ? `${plural(n, 'item')} chosen.` : 'Now choose the footage:'}</b> ${n ? 'Press <b style="font-weight:600">Make the video</b> below; it is cut on this timeline.' : 'a month or days, a place on the map, a device, or words in the box below. Then press <b style="font-weight:600">Make the video</b>; it is cut on this timeline.'} Stretches you leave without cuts are cut up by the app.</span></div>`;
  }
  function stPaint() { const el = $('#fdSt'); if (!el) return; const focus = document.activeElement?.id; el.outerHTML = stHtml(); stWire(); if (focus && $('#' + focus)) $('#' + focus).focus(); stSync(); }
  async function stBest(l) { const t = trackOf(l.track_id); try { l.offset = (await api(`/music/${l.track_id}/part?seconds=${Math.round(l.end - l.start)}`)).offset; } catch { l.offset = 0; } if (t) l.offset = Math.max(0, Math.min(l.offset, Math.max(0, t.duration - (l.end - l.start)))); }
  function stWire() {
    const el = $('#fdSt');
    if (!el) return;
    $('#stOn').onchange = async (e) => {
      st.on = e.target.checked;
      if (st.on && !st.lanes.length && !st.cuts.length) {
        const id = /^\d+$/.test($('#fdMusic')?.value || '') ? +$('#fdMusic').value : null;   // the song already chosen above starts on the timeline
        const asked = lenSecs($('#fdLen')?.value) || 0;
        if (id && trackOf(id) && !asked) stWhole(id);       // no length asked for: the whole song, with the cuts marked on it
        else {
          st.total = asked || st.total || 60;
          if (id && trackOf(id)) { const l = { track_id: id, start: 0, end: Math.min(st.total, trackOf(id).duration || st.total), offset: 0 }; await stBest(l); st.lanes.push(l); }
        }
      }
      if (!st.on) { stStop(); if (st.from) { st.from = null; draw(); return; } }
      stPaint();
    };
    if (!st.on) return;
    const tl = $('#stTl');
    $('#stPlay').onclick = stPlay;
    $('#stCut').onclick = stAddCut;
    $('#stNext').onchange = (e) => { st.next = e.target.value; };
    $('#stUndo').onclick = () => {      // the cuts you dropped, newest first; then whatever cut is last on the timeline
      st.hist = (st.hist || []).filter((t) => st.cuts.some((c) => c.t === t));
      const t = st.hist.pop(), i = st.cuts.findIndex((c) => c.t === t);
      st.cuts.splice(i >= 0 ? i : st.cuts.length - 1, 1); st.lastCut = null; stPaint();
    };
    $('#stClear').onclick = () => { if (confirm(`Remove all ${st.cuts.length} cuts?`)) { st.cuts = []; stPaint(); } };
    $('#stTotal').onchange = (e) => {
      st.total = Math.max(5, Math.min(1800, +e.target.value || 60));
      st.lanes = st.lanes.filter((l) => l.start < st.total - 0.5).map((l) => ({ ...l, end: Math.min(l.end, st.total) }));
      st.cuts = st.cuts.filter((c) => c.t <= st.total - 0.5); st.at = clampT(st.at); stPaint();
    };
    if ($('#stWholeBtn')) $('#stWholeBtn').onclick = () => {
      const l = st.lanes[0], t = trackOf(l.track_id); if (!t) return;
      stStop(); l.start = 0; l.offset = 0; l.end = Math.min(1800, t.duration || 60);
      st.total = Math.max(5, Math.min(1800, Math.round(Math.max(l.end, ...st.lanes.map((x) => x.end)))));
      st.lanes = [l, ...st.lanes.slice(1).filter((x) => x.start >= l.end - 0.01)];
      toast(`The whole of “${t.tags?.title || t.title}”: ${fmtDur(st.total)}`); if (st.from) draw(); else stPaint();
    };
    if ($('#stMarks')) $('#stMarks').onclick = () => {
      let added = 0;
      for (const l of st.lanes) for (const x of marksOn(l)) if (!st.cuts.some((c) => Math.abs(c.t - x) < 0.3)) { st.cuts.push({ t: x, kind: null }); added++; }
      st.cuts.sort((a, b) => a.t - b.t); toast(added ? `${plural(added, 'cut')} placed on your marks` : 'Your marks are already on the timeline, or fall outside the part of the song that plays'); if (st.from) draw(); else stPaint();
    };
    $('#stAdd').onchange = async (e) => {
      const id = +e.target.value, t = trackOf(id);
      if (!t) return;
      if (!st.lanes.length) { stWhole(id); stRedraw(); return; }      // the first song: all of it, with the cuts marked on it
      let start = st.lanes.length ? Math.max(...st.lanes.map((l) => l.end)) : 0;
      if (start > st.total - 3) st.total = Math.min(1800, Math.round(start + (t.duration || 60)));   // the video grows to take all of it
      const l = { track_id: id, start, end: Math.min(st.total, start + (t.duration || 60)), offset: 0 };
      st.lanes.push(l);
      for (const x of marksOn(l)) if (!st.cuts.some((c) => Math.abs(c.t - x) < 0.3)) st.cuts.push({ t: x, kind: null });
      st.cuts.sort((a, b) => a.t - b.t); stRedraw();
    };
    $('#stPhotos').onchange = (e) => { st.photos = e.target.value; };
    $('#stAir').onchange = (e) => { st.air = e.target.value; };
    if ($('#stVary')) $('#stVary').onclick = () => stGen(st.gen.level, st.gen.variation + 1);
    $('#stFill').onchange = async (e) => {
      if (e.target.value.startsWith('gen:')) return stGen(e.target.value.slice(4), 0);
      const every = +e.target.value; if (!every) return;
      let added = 0;
      for (const l of st.lanes) {
        const beats = (await api(`/music/${l.track_id}/beats`).catch(() => ({ beats: [] }))).beats || [];
        beats.filter((b) => b >= l.offset).filter((_, k) => k % every === 0).forEach((b) => { const t = +(l.start + b - l.offset).toFixed(2); if (t > l.start + 0.5 && t < l.end - 0.5 && t < st.total - 0.5 && !st.cuts.some((c) => Math.abs(c.t - t) < 0.3)) { st.cuts.push({ t, kind: null }); added++; } });
      }
      st.cuts.sort((a, b) => a.t - b.t); toast(added ? `${plural(added, 'cut')} placed on the beat` : 'No beats were found under the songs'); stPaint();
    };
    $$('[data-unlane]', el).forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); st.lanes.splice(+b.dataset.unlane, 1); stStop(); stPaint(); }));
    $$('[data-cut]', el).forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); st.cuts.splice(+b.dataset.cut, 1); stPaint(); }));
    $$('[data-whole]', el).forEach((b) => (b.onclick = () => { const l = st.lanes[+b.dataset.whole], t = trackOf(l.track_id); if (!t) return; stSpan(l, 0, Math.min(t.duration || 60, stRoom(l))); stStop(); stRedraw(); }));
    $$('[data-best]', el).forEach((b) => (b.onclick = async () => { await stBest(st.lanes[+b.dataset.best]); stStop(); stPaint(); }));
    const tAt = (e) => { const r = tl.getBoundingClientRect(); return clampT(((e.clientX - r.left) / r.width) * st.total); };
    let drag = null;
    tl.onpointerdown = (e) => {
      if (e.button || e.target.closest('button') || e.target.dataset.cut != null) return;
      const laneEl = e.target.closest('[data-lane]'), t = tAt(e);
      if (laneEl) { const i = +laneEl.dataset.lane, l = st.lanes[i]; drag = { i, edge: e.target.dataset.edge || 'move', t0: t, was: { ...l }, moved: false }; }
      else drag = { seek: true };
      tl.setPointerCapture(e.pointerId); e.preventDefault(); tl.focus();
      if (drag.seek) stSeek(t);
    };
    tl.onpointermove = (e) => {
      if (!drag) return;
      const t = tAt(e);
      if (drag.seek) { stSeek(t); return; }
      const l = st.lanes[drag.i], w = drag.was, d = t - drag.t0, song = trackOf(l.track_id)?.duration || 1e9;
      if (Math.abs(d) > st.total / 300) drag.moved = true;
      const others = st.lanes.filter((x) => x !== l);
      const lo = Math.max(0, ...others.filter((x) => x.end <= w.start + 0.01).map((x) => x.end)), hi = Math.min(st.total, ...others.filter((x) => x.start >= w.end - 0.01).map((x) => x.start));
      if (drag.edge === 'move') { const s = Math.max(lo, Math.min(hi - (w.end - w.start), w.start + d)); l.start = s; l.end = s + (w.end - w.start); }
      else if (drag.edge === 'a') { const s = Math.max(lo, Math.max(w.start - w.offset, Math.min(w.end - 1, w.start + d))); l.start = s; l.offset = Math.max(0, w.offset + (s - w.start)); }   // trimming the front keeps the rest of the song where it was
      else l.end = Math.max(w.start + 1, Math.min(hi, w.start + (song - w.offset), w.end + d));
      const elx = $(`[data-lane="${drag.i}"]`, tl); elx.style.left = pct(l.start); elx.style.width = pct(l.end - l.start);
    };
    tl.onpointerup = (e) => { const d = drag; drag = null; if (!d) return; if (d.seek) return; if (!d.moved) stSeek(tAt(e)); else { st.lanes.sort((a, b) => a.start - b.start); stStop(); } stPaint(); };
    tl.onkeydown = (e) => {
      if (e.key === ' ') { e.preventDefault(); stPlay(); }
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); stSeek(st.at + (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 5 : 0.5)); }
    };
    $$('[data-rib]', el).forEach((rib) => {
      const l = st.lanes[+rib.dataset.rib], t = trackOf(l.track_id), d = t?.duration || 1;
      let g = null;
      rib.onpointerdown = (e) => { if (e.button) return; const r = rib.getBoundingClientRect(); g = { x: e.clientX, off: l.offset, len: l.end - l.start, w: r.width, onBr: !!e.target.closest('.st-br'), edge: e.target.dataset.br || '', moved: false }; rib.setPointerCapture(e.pointerId); e.preventDefault(); };
      rib.onpointermove = (e) => {
        if (!g || !g.onBr) return;
        if (Math.abs(e.clientX - g.x) > 3) g.moved = true;
        const by = ((e.clientX - g.x) / g.w) * d, br = $('.st-br', rib);
        if (!g.edge) { l.offset = Math.max(0, Math.min(Math.max(0, d - (l.end - l.start)), g.off + by)); br.style.left = pct(l.offset, d); return; }
        // an end of the bracket: more or less of the song plays, and the video is as long as what plays
        const room = stRoom(l);
        let off = g.off, len = g.len;
        if (g.edge === 'a') { off = Math.max(0, Math.max(g.off + g.len - room, Math.min(g.off + g.len - 1, g.off + by))); len = g.off + g.len - off; }
        else len = Math.max(1, Math.min(room, d - g.off, g.len + by));
        g.now = { off, len };
        br.style.left = pct(off, d); br.style.width = pct(len, d);
      };
      rib.onpointerup = (e) => {
        const was = g; g = null; if (!was) return;
        if (was.moved && was.now) { stSpan(l, was.now.off, was.now.len); stStop(); stRedraw(); return; }
        if (was.moved) { stStop(); stPaint(); return; }
        if (was.onBr && st.brClick && Date.now() - st.brClick < 400) { st.brClick = 0; stSpan(l, 0, Math.min(d, stRoom(l))); stStop(); stRedraw(); return; }   // a double click: the whole song
        st.brClick = was.onBr ? Date.now() : 0;
        const r = rib.getBoundingClientRect(), s = ((e.clientX - r.left) / r.width) * d;   // a click inside the bracket moves the playhead there
        if (s >= l.offset && s <= l.offset + (l.end - l.start)) stSeek(l.start + s - l.offset);
      };
    });
  }
  addEventListener('keydown', (e) => {   // Enter drops a cut while the timeline plays, wherever the pointer is
    if (e.key === 'Backspace') {     // Backspace takes back the last cut, unless you are typing
      if (!st.on || !st.cuts.length || !location.hash.startsWith('#find') || !$('#stUndo') || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable) return;
      if (!(st.playing || e.target === document.body || e.target.closest?.('#fdSt'))) return;
      e.preventDefault(); $('#stUndo').click(); return;
    }
    if (e.key !== 'Enter' || !st.on || !location.hash.startsWith('#find') || !$('#fdSt')) return;
    const typing = /^(INPUT|TEXTAREA|SELECT|BUTTON|A)$/.test(e.target.tagName) && e.target.id !== 'stCut';
    if (!(st.playing || e.target.closest?.('#fdSt')) || (typing && !st.playing)) return;
    if (/^(TEXTAREA)$/.test(e.target.tagName) || (e.target.tagName === 'INPUT' && e.target.type !== 'checkbox' && e.target.type !== 'number')) return;
    e.preventDefault(); stAddCut();
  });

  // Plan it with Claude: the app writes the prompt, you paste it into Claude and paste the reply back.
  function drawBrief() {
    const el = $('#fdBrief'); if (!el) return;
    const b = (f.brief = f.brief || { open: true, wish: '', prompt: '', reply: '', res: null });
    el.innerHTML = `<details class="br" ${b.open ? 'open' : ''}><summary><b>Plan it with Claude</b> <span class="dim">by copy and paste: describe what you want, paste the prompt into Claude, paste the reply back</span></summary>
      <div class="stack" style="gap:10px;margin-top:10px">
        <div class="field"><label for="brWish">1 · What you want (the vibe, the story, the kinds of shots)</label><textarea class="input" id="brWish" rows="3" placeholder="For example: a calm morning in the city. Open wide from the drone, then people and small details, slow motion on the water, the talking part in the middle without music, end on the skyline.">${esc(b.wish)}</textarea></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn" id="brMake" type="button">Write the prompt</button><button class="btn sm" type="button" id="brMic" title="Say what you want instead of typing it. The app writes it down on this computer; the recording is not sent anywhere."></button><span class="dim" style="font-size:12px">Uses the footage ticked above, the length you set, and your songs. The app sends nothing: you paste it yourself.</span></div>
        ${b.prompt ? `<div class="field"><label for="brPrompt">2 · Paste this into Claude <span class="dim">(${b.info || ''})</span></label><textarea class="input mono" id="brPrompt" rows="7" readonly style="font-size:11.5px">${esc(b.prompt)}</textarea></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn primary" id="brCopy" type="button">Copy the prompt</button><a class="btn" href="https://claude.ai/new" target="_blank" rel="noopener">Open Claude ↗</a><span class="dim" style="font-size:12px">It holds the file names, the times and places the footage was shot, and any words spoken in it. Read it first if that matters.</span></div>
        <div class="field"><label for="brReply">3 · Paste Claude’s reply here</label><textarea class="input mono" id="brReply" rows="5" style="font-size:11.5px" placeholder="The whole reply is fine: the app finds the plan in it.">${esc(b.reply)}</textarea></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn" id="brCheck" type="button">Check the reply</button>${b.res ? '<button class="btn primary" id="brGo" type="button">Make this video</button>' : ''}</div>
        <div id="brOut">${b.err ? `<div class="br-warn">${esc(b.err)}</div>` : ''}${b.res ? `<div class="stack" style="gap:6px"><b>${esc(b.res.title)} · ${plural(b.res.shots.length, 'shot')} · ${fmtDur(b.res.seconds)}</b>
          ${b.res.music.length ? `<span class="dim" style="font-size:12.5px">Music: ${b.res.music.map((m) => `${esc(m.song)} ${fmtDur(m.from)}–${fmtDur(m.to)}`).join(', ')}${b.res.quiet > 0.5 ? ` · ${Math.round(b.res.quiet)} s with the camera’s own sound` : ''}</span>` : '<span class="dim" style="font-size:12.5px">No music: the camera’s own sound plays.</span>'}
          ${b.res.warnings.map((w) => `<div class="br-warn">${esc(w)}</div>`).join('')}
          <ol class="br-shots">${b.res.shots.map((s) => `<li><span class="mono">${esc(s.name)}</span> <span class="dim">${s.kind === 'photo' ? 'photo' : `from ${fmtDur(s.start)}`} · ${s.seconds} s${s.speed !== 1 ? ` · ${s.speed}×` : ''}</span>${s.why ? ` — ${esc(s.why)}` : ''}</li>`).join('')}</ol></div>` : ''}</div>` : ''}
      </div></details>`;
    const d = $('details', el);
    d.ontoggle = () => { b.open = d.open; };
    $('#brWish').oninput = (e) => { b.wish = e.target.value; };
    window.dictation($('#brMic'), $('#brWish'));
    $('#brMake').onclick = async (ev) => {
      ev.target.disabled = true;
      try {
        const st0 = f.st || {};
        const songs = st0.on && st0.lanes?.length ? [...new Set(st0.lanes.map((x) => x.track_id))] : /^\d+$/.test($('#fdMusic')?.value || '') ? [+$('#fdMusic').value] : null;
        const r = await api('/find/brief', { method: 'POST', body: { ids: [...f.picked], wish: b.wish, seconds: lenSecs($('#fdLen').value) || null, songs } });
        b.prompt = r.prompt; b.res = null; b.err = '';
        b.info = `${plural(r.clips, 'item')}, ${plural(r.songs, 'song')}, ${r.chars.toLocaleString()} characters${r.left_out ? `; the ${r.left_out} lowest-scored were left out to keep it a comfortable length` : ''}`;
        drawBrief();
      } catch (e) { toast(e.message); ev.target.disabled = false; }
    };
    if (!b.prompt) return;
    $('#brCopy').onclick = async () => { try { await navigator.clipboard.writeText(b.prompt); toast('Prompt copied. Paste it into Claude.'); } catch { $('#brPrompt').select(); toast('Could not copy by itself: the text is selected, press Ctrl+C.'); } };
    $('#brReply').oninput = (e) => { b.reply = e.target.value; };
    const send = async (make) => api('/find/brief/reply', { method: 'POST', body: { ids: [...f.picked], reply: b.reply, title: ($('#fdTitle')?.value || '') === (f.res?.title || '') ? '' : $('#fdTitle').value, make } });
    $('#brCheck').onclick = async () => { try { b.res = await send(false); b.err = ''; } catch (e) { b.res = null; b.err = e.message; } drawBrief(); };
    if ($('#brGo')) $('#brGo').onclick = async (ev) => { ev.target.disabled = true; try { await send(true); toast('Cutting the video as planned. It appears on the Videos screen when it is done.'); pollJobs(true); } catch (e) { toast(e.message); } ev.target.disabled = false; };
  }

  // What the shots are of: a slider for each sort in the selection, saying how often it shows up.
  const typesSent = () => { const t = Object.fromEntries(Object.entries(f.types || {}).filter(([, v]) => v < 100)); return Object.keys(t).length ? t : null; };
  const typeWord = (v) => v >= 100 ? 'All of them' : v <= 0 ? 'None' : v >= 70 ? 'Most' : v >= 40 ? 'About half' : 'A few';
  function drawTypes() {
    const el = $('#fdTypes'), r = f.res;
    if (!el || !r) return;
    f.types = f.types || {};
    const chosen = r.items.filter((i) => f.picked.has(i.id));
    const n = {}, m = { moving: 0, still: 0 };
    for (const i of chosen) { if (i.type) n[i.type] = (n[i.type] || 0) + 1; if (i.kind === 'video') m[i.moving ? 'moving' : 'still']++; }
    const row = (k, name, count) => { const v = f.types[k] ?? 100; const keepN = v <= 0 ? 0 : Math.max(1, Math.round(count * v / 100));
      return `<label class="ty-row"><span class="ty-n">${esc(name)} <span class="dim">${count}</span></span><input type="range" min="0" max="100" step="10" value="${v}" data-type="${k}" data-count="${count}" aria-label="${esc(name)}: how often they show up"><span class="ty-v mono" data-tv="${k}">${typeWord(v)}${v < 100 ? ` · ${keepN}` : ''}</span></label>`; };
    const subj = Object.keys(r.shot_types || {}).filter((k) => n[k]);
    const sorted = subj.some((k) => k !== 'other' && k !== 'opening');
    const mot = Object.keys(r.shot_motion || {}).filter((k) => m[k]);
    if (!chosen.length || (!subj.length && !mot.length)) { el.innerHTML = ''; return; }
    el.innerHTML = `<div class="ty"><div class="ty-h"><b>What the shots are of</b> <span class="dim">How often each sort shows up in the video. Turned down, the best ones of that sort are kept.</span>${typesSent() ? '<button class="btn ghost sm" id="tyReset" type="button">All back to full</button>' : ''}</div>
      <div class="ty-grid">${subj.map((k) => row(k, r.shot_types[k], n[k])).join('')}${mot.map((k) => row(k, r.shot_motion[k], m[k])).join('')}</div>
      ${sorted ? '' : `<span class="dim" style="font-size:12px">${r.content_search ? 'These files have not been looked at by content search yet, so only aerial views and camera movement are known. Use <i>Look at them now</i> above to sort them into landscapes, people, objects and close-ups.' : 'Content search is off, so only aerial views and camera movement are known. Turn it on in Settings to sort shots into landscapes, people, objects and close-ups.'}</span>`}</div>`;
    $$('[data-type]', el).forEach((s) => {
      s.oninput = () => { const v = +s.value, c = +s.dataset.count; f.types[s.dataset.type] = v; $(`[data-tv="${s.dataset.type}"]`, el).textContent = typeWord(v) + (v < 100 ? ` · ${v <= 0 ? 0 : Math.max(1, Math.round(c * v / 100))}` : ''); };
      s.onchange = () => drawTypes();
    });
    if ($('#tyReset')) $('#tyReset').onclick = () => { f.types = {}; drawTypes(); };
  }

  let asked = 0;
  async function run() {
    f.busy = true;
    const mine = ++asked;
    draw();   // show the choice and "Searching" at once; the results follow
    const p = new URLSearchParams();
    if (f.q.trim()) p.set('q', f.q.trim());
    for (const k of ['start', 'end', 'device', 'kind', 'sort', 'around', 'park']) if (f[k]) p.set(k, f[k]);
    if (f.wdays && f.wdays.size) p.set('weekdays', [...f.wdays].join(','));
    if (f.fps) p.set('fps', f.fps);
    if (f.box) { p.set('box', f.boxes.map((x) => x.b.join(',')).join(';')); if (f.place) p.set('place', f.place); }
    if (f.months.size) p.set('months', [...f.months].join(','));
    if (f.within) p.set('within', f.within);
    try {
      const res = await api('/find?' + p);
      if (mine !== asked) return;   // a newer choice was made while this one was on its way
      res.all = res.items;
      f.res = res; f.page = 0;
      byDevice();
      f.picked = new Set(f.res.items.filter((i) => i.usable).map((i) => i.id));  // what a video can use, to start with
    } catch (e) { if (mine !== asked) return; toast(e.message); }
    f.busy = false;
    draw();
  }

  // What was found, from one kind of device: a dedicated camera unless you choose otherwise (when the search found
  // camera footage and something else too). Drone, phone and action-camera footage is one click away.
  const DK = [['camera', 'Camera'], ['drone', 'Drone'], ['phone', 'Phone'], ['action', 'Action camera']];
  function byDevice() {
    const r = f.res;
    if (!r?.all) return;
    const has = new Set(r.all.map((i) => i.device || 'camera'));
    let k = f.dk === undefined ? (has.has('camera') && has.size > 1 ? 'camera' : '') : f.dk;
    if (k && !has.has(k)) k = '';
    r.dkNow = k;
    r.items = k ? r.all.filter((i) => (i.device || 'camera') === k) : r.all;
  }
  const dkChips = (r) => {
    if (!r?.all) return '';
    const n = (k) => r.all.filter((i) => (i.device || 'camera') === k).length;
    const kinds = DK.filter(([k]) => n(k));
    if (kinds.length < 2) return '';
    return `<div class="scenes" id="fdDk" role="group" aria-label="Which device"><span class="dim" style="font-size:12px">From</span>${kinds.map(([k, l]) => `<button class="chip ${r.dkNow === k ? 'on' : ''}" data-dk="${k}" aria-pressed="${r.dkNow === k}">${l} <b>${n(k)}</b></button>`).join('')}<button class="chip ${r.dkNow ? '' : 'on'}" data-dk="" aria-pressed="${!r.dkNow}">Every device <b>${r.all.length}</b></button></div>`;
  };

  function drawResults() {
    const r = f.res, el = $('#fdResults');
    if (!el) return;
    if (!r) { el.innerHTML = ''; return; }
    if (!r.total) {
      if (r.box && r.outside_box) {   // the box is what hides everything: say so, and offer the way out
        el.innerHTML = `<div class="empty"><b>Nothing inside the box you drew</b><span>${plural(r.outside_box, 'item')} ${r.outside_box === 1 ? 'matches' : 'match'} the rest of your search${r.when ? ` (${esc(r.when.label)})` : ''}, but ${r.outside_box === 1 ? 'it is' : 'they are'} outside the box or ${r.outside_box === 1 ? 'has' : 'have'} no position the map can use. A camera without GPS is placed by a drone or phone file shot within ${esc(withinWord(r.within))}.</span>
          <span style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center"><button class="btn primary" id="fdNoBox">Show them from everywhere</button>${r.within < 44640 ? '<button class="btn" id="fdWider">Place cameras by GPS files up to a month away</button>' : ''}</span></div>`;
        $('#fdNoBox').onclick = () => { f.box = null; f.place = ''; f.title = null; run(); };
        if ($('#fdWider')) $('#fdWider').onclick = async () => { f.within = '44640'; localStorage.setItem('iss.within', f.within); await loadPoints(); paintMap(); if ($('#fdWithin')) $('#fdWithin').value = f.within; run(); };
        return;
      }
      el.innerHTML = `<div class="empty"><b>Nothing found</b><span>${r.when ? `Nothing in the library was shot in ${esc(r.when.label)}${r.subject ? ` that matches “${esc(r.subject)}”` : ''}.` : r.subject ? `Nothing matches “${esc(r.subject)}”.` : 'The library is empty. Import a card or index a drive from the Studio screen.'}</span>${r.notes.map((n) => `<span class="dim" style="font-size:12.5px">${esc(n)}</span>`).join('')}</div>`;
      return;
    }
    // So many pictures at once can freeze the page: they are shown a page at a time. What is chosen is kept across
    // pages, and the buttons above (All, Best of both, Look-alikes…) still work on everything found.
    const PER = [60, 120, 240, 480, 960];
    f.per = PER.includes(+f.per) || f.per === 'all' ? f.per : +localStorage.getItem('iss.findPer') || 240;
    if (!PER.includes(+f.per) && f.per !== 'all') f.per = 240;
    const per = f.per === 'all' ? r.items.length || 1 : +f.per, pages = Math.max(1, Math.ceil(r.items.length / per));
    f.page = Math.max(0, Math.min(pages - 1, f.page || 0));
    const shown = r.items.slice(f.page * per, (f.page + 1) * per);
    const pager = (where) => (r.items.length > PER[0] ? `<div class="fd-pager" data-pager="${where}">
        <span><b>${(f.page * per + 1).toLocaleString()}–${(f.page * per + shown.length).toLocaleString()}</b> of ${r.items.length.toLocaleString()}${chosenOff ? ` · <span class="dim">${chosenOff.toLocaleString()} chosen on other pages</span>` : ''}</span>
        <label class="dim" style="display:flex;gap:6px;align-items:center">Show <select class="input sm" data-per style="width:auto" aria-label="How many to show at a time">${PER.map((n) => `<option value="${n}" ${+f.per === n ? 'selected' : ''}>${n}</option>`).join('')}<option value="all" ${f.per === 'all' ? 'selected' : ''}>All ${r.items.length.toLocaleString()}${r.items.length > 1000 ? ' (slow)' : ''}</option></select> at a time</label>
        ${pages > 1 ? `<span class="fd-pages"><button class="btn sm" data-pg="0" ${f.page ? '' : 'disabled'} aria-label="First page">«</button><button class="btn sm" data-pg="${f.page - 1}" ${f.page ? '' : 'disabled'}>‹ Earlier</button><span class="mono">Page ${f.page + 1} of ${pages}</span><button class="btn sm" data-pg="${f.page + 1}" ${f.page < pages - 1 ? '' : 'disabled'}>Later ›</button><button class="btn sm" data-pg="${pages - 1}" ${f.page < pages - 1 ? '' : 'disabled'} aria-label="Last page">»</button></span>` : ''}</div>` : '');
    const onPage = new Set(shown.map((i) => i.id)), chosenOff = r.items.filter((i) => f.picked.has(i.id) && !onPage.has(i.id)).length;
    const groups = new Map();
    for (const i of shown) { const k = r.subject && !r.around ? 'Best matches first' : i.day; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(i); }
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
        ${dkChips(r)}
        ${r.notes.map((n) => `<div class="ai-note">${ICON.spark}<span>${esc(n)}${/not been looked at/.test(n) ? ' <button class="btn sm" id="fdIndex">Look at them now</button>' : ''}</span></div>`).join('')}
        <div data-jobs="lookover vision" hidden></div>
      </div>
      <div class="panel pad stack" id="fdBuild">
        <div class="t"><span class="eyebrow">Stitch a video</span><h2>Make one video from ${plural(chosen.length, 'item')}</h2>
          ${(() => { const vids = chosen.filter((i) => i.kind === 'video'); if (!vids.length) return ''; const all = vids.reduce((a, i) => a + (i.duration || 0), 0), best = vids.reduce((a, i) => a + (i.usable ? (i.moment || 0) : 0), 0); const hm = (t) => t >= 3600 ? `${Math.floor(t / 3600)} h ${Math.round((t % 3600) / 60)} min` : fmtDur(t);
            return `<span class="fd-total"><b>${hm(all)}</b> of video in ${plural(vids.length, 'clip')} · <b>${hm(best)}</b> in their best moments, which is about how long a video of these can be before shots repeat or run long</span>`; })()}
          <span class="muted" style="font-size:13px">Click a picture below (or <kbd>Ctrl</kbd>-click) to take it out or put it in. <kbd>Shift</kbd>-click another and everything in between follows the one you clicked first. Press and drag across pictures to do the same to all of them. The best moment of each clip is used, in the order it was shot, cut to the music. For a photo reel, choose <b style="font-weight:500">Best photos</b> or take out all videos; photos you edited or touched up are shown with their edit.</span></div>
        <div class="fd-pickbar"><span class="eyebrow">Choose</span>
          <button class="btn ghost sm" id="fdAll" title="Everything found that can be used">All (${r.items.filter((i) => i.usable).length})</button>
          <button class="btn ghost sm" data-best="both" title="The best-scored third of the videos and of the photos">Best of both</button>
          <button class="btn ghost sm" data-best="video" title="The best-scored third of the videos, no photos">Best videos</button>
          <button class="btn ghost sm" data-best="photo" title="The best-scored third of the photos, no videos">Best photos</button>
          <button class="btn ghost sm" id="fdNone">None</button>
          <span class="eyebrow" style="margin-left:10px">Take out</span>
          <button class="btn ghost sm" data-drop="photo" ${chosen.some((i) => i.kind === 'photo') ? '' : 'disabled'}>All photos (${chosen.filter((i) => i.kind === 'photo').length})</button>
          ${(() => { const n = chosen.length - new Set(chosen.map((i) => i.alike ?? 'x' + i.id)).size; return `<button class="btn ghost sm" id="fdAlike" ${n ? '' : 'disabled'} title="Where several of the chosen pictures look alike (the same subject against the same background), only the best-scored one stays">Look-alikes (${n})</button>`; })()}
          <button class="btn ghost sm" data-drop="video" ${chosen.some((i) => i.kind === 'video') ? '' : 'disabled'}>All videos (${chosen.filter((i) => i.kind === 'video').length})</button>
          <button class="btn sm" id="fdViewBtn" ${chosen.length ? '' : 'disabled'} style="margin-left:auto">${f.view?.open ? 'Close the viewer' : '▶ Look through them one at a time'}</button>
        </div>
        <div id="fdView"></div>
        <div class="fd-form">
          <div class="field"><label for="fdTitle">Title</label><input class="input" id="fdTitle" maxlength="120" value="${esc(f.title ?? r.title)}"></div>
          <div class="field"><label for="fdLen">How long</label><input class="input" id="fdLen" list="fdLens" autocomplete="off" value="${f.seconds ? lenText(+f.seconds) : ''}" placeholder="Automatic, or 45 · 1:30 · 3 min" title="How long the video is. Type seconds (45), minutes and seconds (1:30) or minutes (3 min): anything from 5 seconds to 30 minutes. Empty: the app decides from the footage and the song."><datalist id="fdLens">${['0:15', '0:30', '0:45', '1:00', '1:30', '2:00', '3:00', '5:00', '10:00'].map((v) => `<option value="${v}">`).join('')}</datalist>
            <input type="range" id="fdLenBar" min="0" max="${LEN_STOPS.length}" step="1" value="${lenStop(+f.seconds || 0)}" aria-label="How long the video is" style="width:100%;margin-top:6px">
            <span class="dim" id="fdLenSay" style="font-size:12px">${lenSay(+f.seconds || 0)}</span></div>
          <div class="field"><label for="fdMusic">Music</label><select class="input" id="fdMusic">
            <option value="auto">Pick a song for me</option><option value="none" ${f.music === 'none' ? 'selected' : ''}>No music</option>
            <optgroup label="Compose a new atmospheric track">${Object.entries(ctx.VIBES).map(([k, n]) => `<option value="gen:${k}" ${f.music === 'gen:' + k ? 'selected' : ''}>New ${n.toLowerCase()} track</option>`).join('')}</optgroup>
            ${state.tracks.some((t) => t.status === 'analyzed' && !t.dup_of && !t.missing) ? `<optgroup label="From your music library">${state.tracks.filter((t) => t.status === 'analyzed' && !t.dup_of && !t.missing).map((t) => `<option value="${t.id}" ${String(f.music) === String(t.id) ? 'selected' : ''}>${esc(t.title)} · ${fmtDur(t.duration)}</option>`).join('')}</optgroup>` : ''}</select></div>
          <div class="field" id="fdPl" hidden style="grid-column:1/-1"><label>Added to your playlists around then</label><div id="fdPlList" style="display:flex;gap:6px;flex-wrap:wrap"></div></div>
          <div class="field"><label for="fdStyle">Style</label><select class="input" id="fdStyle" title="Trip vlog: the app picks the best shot of every place and cuts it to the sections and beats of one song, with a title, captions and credits; the choices below about cuts and music are left to it. Cinematic: the song carries the video. Vlog: the camera’s own sound carries it, with music only at the opening and the close. Raw: only what the camera heard, nothing added."><option value="" ${f.style === '' ? 'selected' : ''}>As chosen below</option>${[['trip', 'Trip vlog: the best of every place, cut to one song'], ['cinematic', 'Cinematic music video'], ['vlog', 'Vlog: music and camera sound take turns'], ['raw', 'Raw: no music']].map(([k, n]) => `<option value="${k}" ${(f.style ?? (state.status?.config?.story_style === 'trip' ? 'trip' : '')) === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field"><label for="fdFps">Frames a second</label><select class="input" id="fdFps" title="24 looks like cinema, and lets film shot at 30 frames a second play in gentle slow motion (80%) and film shot at 60 at 40%. 30 is the usual for the web. 60 is smoothest, with no slow motion unless the film was shot at 120. Kept as your default.">${[[24, '24 · cinematic'], [30, '30 · standard'], [60, '60 · smooth']].map(([k, n]) => `<option value="${k}" ${(state.status?.config?.story_fps || 30) === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field" style="grid-column:1/-1"><label for="fdAsk">What should the video be about? (optional)</label><textarea class="input" id="fdAsk" rows="2" placeholder="For example: the beach day, open on the top-down drone shot, then people, fast cuts, no photos, vertical">${esc(f.ask || '')}</textarea><span class="dim" style="font-size:12px"><button class="btn sm" type="button" id="fdMic" title="Say what you want instead of typing it. The app writes it down on this computer; the recording is not sent anywhere."></button> Read by the app itself: subjects to show or leave out, length, pace, shape, music. Subjects are matched against what is in each shot once the footage has been looked at. For a plan written shot by shot, use <b style="font-weight:500">Plan it with Claude</b> below.</span></div>
          <div class="fd-sec">Cuts and music</div>
          <div class="field only-trip"><label for="fdMusicality">How the cuts play with the song</label><select class="input" id="fdMusicality" title="Calm: long holds, no quick cuts. Balanced: the two beats before each drop become four quick cuts inside one shot, and the shot the drop lands on is held. Lively: the same wherever the song picks up again. Used by the Trip vlog style. Kept as your default.">${[['calm', 'Calm: long holds'], ['balanced', 'Balanced: quick cuts into each drop'], ['lively', 'Lively: quick cuts into every change'], ['mine', 'My style: as my own finished videos']].map(([k, n]) => `<option value="${k}" ${(state.status?.config?.story_musicality || 'balanced') === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field only-classic"><label for="fdSync">How cuts follow the music</label><select class="input" id="fdSync"><option value="">As set in Settings</option>${ctx.SYNCS.map(([k, n, about]) => `<option value="${k}" ${f.sync === k ? 'selected' : ''} title="${esc(about)}">${n}${k === 'marks' ? ` (${state.tracks.filter((t) => (t.marks || []).length).length} marked ${state.tracks.filter((t) => (t.marks || []).length).length === 1 ? 'song' : 'songs'})` : ''}</option>`).join('')}</select></div>
          <div class="field only-classic"><label for="fdSongs">Songs</label><select class="input" id="fdSongs"><option value="">As set in Settings</option>${ctx.SONGS.map(([k, n]) => `<option value="${k}" ${f.songs === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field only-classic"><label for="fdAmount">How much music</label><select class="input" id="fdAmount" title="Steps back: where someone talks or a clip's own sound stands out, that shot is held longer and the music fades away for it, then returns. For none at all, choose No music above."><option value="">As set in Settings</option>${[['breaks', 'Steps back for moments worth hearing'], ['full', 'All the way through'], ['little', 'Only at the opening and the close'], ['turns', 'Takes turns with the camera’s own sound']].map(([k, n]) => `<option value="${k}" ${f.amount === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field only-classic"><label for="fdIn">The music comes in</label><select class="input" id="fdIn"><option value="">As set in Settings</option>${ctx.MUSIC_IN.map(([k, n]) => `<option value="${k}" ${f.min === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="field only-classic"><label for="fdOut">The music goes out</label><select class="input" id="fdOut"><option value="">As set in Settings</option>${ctx.MUSIC_OUT.map(([k, n]) => `<option value="${k}" ${f.mout === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <label class="fd-check" style="grid-column:1/-1"><input type="checkbox" id="fdSfx" ${f.sfx ?? state.status?.config?.story_sfx ? 'checked' : ''}> Add sound effects where they fit <span class="dim">(atmosphere under silent shots, a whoosh between scenes)</span></label>
          <div class="fd-sec">Words and finish</div>
          <div class="field"><label for="fdTitleOn">Title on the picture</label><select class="input" id="fdTitleOn" title="The title is set in the middle of the picture, in capitals. In a trip vlog it comes in on the first drop of the song: count 16, or count 32 when that is where the song really opens up. Change its words in the Title box, its colour and font in the Automatic videos bar on the Studio screen.">${[['huge', 'Huge, in the centre, on the first drop'], ['big', 'Big, in the centre'], ['normal', 'Normal size'], ['none', 'No title']].map(([k, n]) => `<option value="${k}" ${(f.titleOn ?? (state.status?.config?.title_size || 'huge')) === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <label class="fd-check"><input type="checkbox" id="fdStamps" ${f.stamps ?? true ? 'checked' : ''}> Place and date in the corner as each scene opens</label>
          <label class="fd-check" style="grid-column:1/-1"><input type="checkbox" id="fdOutro" ${f.outro ?? state.status?.config?.story_outro ? 'checked' : ''}> Outro: the dates and the music credits over the last shot</label>
          <label class="fd-check" style="grid-column:1/-1"><input type="checkbox" id="fdBars" ${f.bars ?? state.status?.config?.story_bars ? 'checked' : ''}> Cinema bars above and below <span class="dim">(2.39:1; the title colour and font are set in the Automatic videos bar on the Studio screen)</span></label>
          ${chosen.some((i) => i.kind === 'photo') ? '<div class="fd-sec">Photos</div>' : ''}
          <div class="field" ${chosen.some((i) => i.kind === 'photo') ? '' : 'hidden'}><label for="fdHold">Each photo stays for</label><select class="input" id="fdHold">${[['', 'Automatic'], [1, '1 second'], [1.5, '1½ seconds'], [2.5, '2½ seconds'], [4, '4 seconds'], [6, '6 seconds']].map(([v, l]) => `<option value="${v}" ${String(f.hold || '') === String(v) ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
          <label class="fd-check" ${chosen.some((i) => i.kind === 'photo') ? '' : 'hidden'} style="grid-column:1/-1"><input type="checkbox" id="fdShutter" ${f.shutter ? 'checked' : ''}> Camera shutter sound as each photo comes in <span class="dim">(for photo reels and galleries)</span></label>
          <div class="fd-sec">Devices</div>
          <div class="field" style="grid-column:1/-1"><label for="fdMix">Which devices the film comes from</label>${ctx.mixHtml('fdMix', f.mix || null, 'Exactly what I selected')}</div>
        </div>
        ${(() => { const vids = chosen.filter((i) => i.kind === 'video'), tall = vids.filter((i) => i.shape === 'tall').length, wide = vids.filter((i) => i.shape === 'wide').length;
          if (!tall) return '';
          const cur = f.shape || 'split';
          return `<div class="field"><label for="fdShape">Vertical and horizontal footage <span class="dim">(${plural(wide, 'horizontal clip')}, ${tall} vertical)</span></label><select class="input" id="fdShape">${[['split', wide ? 'Two videos: a wide one from the horizontal clips, a vertical one from the vertical clips' : 'A vertical video, for phones and reels'], ['mix', 'One video with both mixed together'], ...(wide ? [['wide', 'Only the horizontal clips, as a wide video'], ['tall', 'Only the vertical clips, as a vertical video']] : [])].map(([k, l]) => `<option value="${k}" ${cur === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>`; })()}
        <div id="fdTypes"></div>
        <div id="fdBrief"></div>
        <label class="fd-check"><input type="checkbox" id="fdSpeed" ${f.speed ?? state.status?.config?.story_speed ? 'checked' : ''}> Slow motion and speed-ups where a shot suits them <span class="dim">(slow motion only where the frame rate allows it: film shot at 60 plays at half speed, and in a 24-frame video film shot at 30 plays at 80%; long steady moves at double speed. Set any shot’s speed yourself in the editor, down to 8× slower)</span></label>
        ${st.from ? '<span class="dim" style="font-size:12.5px">The song and the cuts at the top of this page are used: <b style="font-weight:600">Make the video</b> cuts this footage on that timeline.</span>' : stHtml()}
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <div class="fd-out" role="tablist" aria-label="What to make"><button class="chip ${f.out === 'resolve' ? '' : 'on'}" role="tab" aria-selected="${f.out !== 'resolve'}" data-out="video">A finished video</button><button class="chip ${f.out === 'resolve' ? 'on' : ''}" role="tab" aria-selected="${f.out === 'resolve'}" data-out="resolve">A timeline for DaVinci Resolve</button></div>
          ${f.out === 'resolve' ? `<div class="panel pad stack" style="gap:6px;font-size:13px"><b style="font-weight:600">Two video tracks, nothing rendered</b>
            <span><b style="font-weight:500">Lower track (B):</b> every good moment of everything chosen, end to end in the order it was filmed, whether or not it fits the song.</span>
            <span><b style="font-weight:500">Upper track (A):</b> the best of them, cut to the song chosen above at the length set above. The song lies under both.</span>
            <span class="dim">In Resolve, drag a clip up from B to A to swap it in. Saved as a folder in your Stories folder with the timeline, a script that sorts the files into bins by day and place, and the same sorting as a list. Your original files are used where they are; nothing is copied or changed. Of the options above, only the title, the length and the song apply.</span></div>` : ''}
          <button class="btn primary" id="fdMake" ${chosen.length ? '' : 'disabled'}>${f.out === 'resolve' ? 'Make the Resolve timeline' : 'Make the video'}</button>
          <button class="btn sm" id="fdGroups" ${chosen.length > 1 ? '' : 'disabled'} title="Splits your selection into groups shot together (no more than a day and a half apart, within 60 km) and makes one video of each, named for the place and the dates. Uses the choices above.">One video per place</button>
        </div>
        <div data-jobs="story" hidden></div>
      </div>
      ${pager('top')}
      ${[...groups].map(([k, items]) => `<div class="stack" style="gap:8px"><div class="row-sw"><span class="eyebrow">${r.subject && !r.around ? k : esc(dayName(k))} · ${items.length}</span>${r.subject ? '' : `<a class="btn ghost sm" href="#review/${items[0].shoot_id}">Open ${esc(items[0].shoot || 'shoot')}</a>`}</div><div class="clips">${items.map(card).join('')}</div></div>`).join('')}
      ${pager('bottom')}`;
    const keep = () => { f.title = $('#fdTitle').value; f.seconds = lenSecs($('#fdLen').value) || ''; f.ask = $('#fdAsk').value; f.music = $('#fdMusic').value; f.sync = $('#fdSync').value; f.songs = $('#fdSongs').value; f.amount = $('#fdAmount').value; f.style = $('#fdStyle').value; f.titleOn = $('#fdTitleOn').value; f.stamps = $('#fdStamps').checked; f.words = f.titleOn === 'none' ? (f.stamps ? 'stamps' : 'none') : (f.stamps ? 'both' : 'title'); f.min = $('#fdIn').value; f.mout = $('#fdOut').value; f.sfx = $('#fdSfx').checked; f.outro = $('#fdOutro').checked; f.bars = $('#fdBars').checked; f.hold = $('#fdHold').value; f.shutter = $('#fdShutter').checked; f.mix = ctx.mixRead('fdMix'); };
    ctx.mixWire('fdMix');
    // Picking: a click toggles one; Shift or Ctrl and a click selects everything between it and the last one clicked;
    // pressing and dragging across pictures puts them all in (or takes them all out, if the first one was in).
    $$('[data-per]', el).forEach((x) => (x.onchange = () => { keep(); const first = f.page * per; f.per = x.value === 'all' ? 'all' : +x.value; localStorage.setItem('iss.findPer', f.per); f.page = f.per === 'all' ? 0 : Math.floor(first / +f.per); draw(); }));
    $$('[data-pg]', el).forEach((x) => (x.onclick = () => { keep(); f.page = +x.dataset.pg; draw(); const top = $('[data-pager="top"]', el); if (top && x.closest('[data-pager="bottom"]')) top.scrollIntoView({ block: 'start' }); }));
    const tiles = $$('[data-pick]', el), order = tiles.map((b) => +b.dataset.pick);
    const redraw = () => { keep(); const y = $('#main').scrollTop; drawResults(); $('#main').scrollTop = y; };
    const mark = (b, on) => { const id = +b.dataset.pick; on ? f.picked.add(id) : f.picked.delete(id); b.classList.toggle('sel', on); drawTypes(); };
    let paint = null;
    const endPaint = () => { removeEventListener('pointerup', endPaint); const p = paint; paint = null; if (p?.moved) { f.skipClick = true; setTimeout(() => (f.skipClick = false), 0); f.last = p.lastId; redraw(); } };
    tiles.forEach((b) => {
      const id = +b.dataset.pick;
      b.onpointerdown = (ev) => { if (ev.button || ev.pointerType === 'touch' || ev.shiftKey || ev.ctrlKey || ev.metaKey) return; paint = { on: !f.picked.has(id), from: b, moved: false, lastId: id }; addEventListener('pointerup', endPaint); };
      b.onpointerenter = (ev) => { if (!paint || !(ev.buttons & 1) || b === paint.from) return; if (!paint.moved) { paint.moved = true; mark(paint.from, paint.on); } mark(b, paint.on); paint.lastId = id; };
      b.ondragstart = (ev) => ev.preventDefault();
      b.ondblclick = () => { const it = r.items.find((x) => x.id === id); if (it?.kind === 'video') window.momentDialog(id); };
      b.onclick = (ev) => {
        if (f.skipClick) return;
        const a = order.indexOf(f.last), z = order.indexOf(id);
        // Shift: everything from the last one clicked to this one goes the way that one went (in, or out)
        if (ev.shiftKey && a >= 0 && a !== z) { const on = f.picked.has(f.last); for (const x of order.slice(Math.min(a, z), Math.max(a, z) + 1)) on ? f.picked.add(x) : f.picked.delete(x); }
        else f.picked.has(id) ? f.picked.delete(id) : f.picked.add(id);
        f.last = id; redraw();
      };
    });
    const set = (ids) => { keep(); f.picked = new Set(ids); drawResults(); };
    $('#fdAll').onclick = () => set(r.items.filter((i) => i.usable).map((i) => i.id));
    $('#fdNone').onclick = () => set([]);
    $$('[data-dk]', el).forEach((b) => (b.onclick = () => { f.dk = b.dataset.dk; byDevice(); f.page = 0; f.picked = new Set(f.res.items.filter((i) => i.usable).map((i) => i.id)); drawResults(); }));
    // Of pictures that look alike (the same subject against the same background), only one: the app's pick, from the
    // middle of the set and well composed (if that one is not among them, the best-scored of those that are).
    const oneEach = (items) => { const seen = new Set(); return [...items].sort((x, y) => (y.alike_pick ? 1 : 0) - (x.alike_pick ? 1 : 0) || (y.score || 0) - (x.score || 0)).filter((i) => { if (i.alike == null) return true; if (seen.has(i.alike)) return false; seen.add(i.alike); return true; }); };
    const best = (kind) => { const of = oneEach(r.items.filter((i) => i.usable && i.kind === kind)); return of.slice(0, Math.max(Math.min(3, of.length), Math.ceil(of.length / 3))).map((i) => i.id); };
    $$('[data-best]', el).forEach((b) => (b.onclick = () => set(b.dataset.best === 'both' ? [...best('video'), ...best('photo')] : best(b.dataset.best))));
    $('#fdAlike').onclick = () => set(oneEach(r.items.filter((i) => f.picked.has(i.id))).map((i) => i.id));
    $$('[data-drop]', el).forEach((b) => (b.onclick = () => { const kind = Object.fromEntries(r.items.map((i) => [i.id, i.kind])); set([...f.picked].filter((id) => kind[id] !== b.dataset.drop)); }));
    // The viewer: what is chosen, one at a time, in the order it was shot. Left and right arrows step; X takes one out or puts it back.
    $('#fdViewBtn').onclick = () => { keep(); f.view = f.view?.open ? { open: false } : { open: true, i: 0, ids: r.items.filter((i) => f.picked.has(i.id)).sort((x, y) => String(x.at || '').localeCompare(String(y.at || ''))).map((i) => i.id) }; drawResults(); if (f.view.open) $('#fdView')?.scrollIntoView({ block: 'nearest' }); };
    const drawView = () => {
      const box = $('#fdView'), vw = f.view; if (!box) return;
      if (!vw?.open || !vw.ids.length) { box.innerHTML = ''; return; }
      const byId = Object.fromEntries(r.items.map((i) => [i.id, i]));
      vw.ids = vw.ids.filter((id) => byId[id]); vw.i = Math.max(0, Math.min(vw.ids.length - 1, vw.i));
      const it = byId[vw.ids[vw.i]]; if (!it) { box.innerHTML = ''; return; }
      const inn = f.picked.has(it.id), from = (it.best || [0])[0] || 0;
      box.innerHTML = `<div class="fd-view" tabindex="0" aria-label="The chosen footage, one at a time. Left and right arrows step through it; X takes this one out or puts it back.">
        <div class="frame vf ${inn ? '' : 'out'}">${it.kind === 'video' ? `<video preload="metadata" playsinline controls muted autoplay src="/api/clips/${it.id}/video#t=${from}" poster="/api/clips/${it.id}/thumb"></video>` : `<img src="/api/clips/${it.id}/thumb" alt="">`}</div>
        <div class="fd-view-bar"><button class="btn" data-step="-1" ${vw.i ? '' : 'disabled'} aria-label="The one before">◀</button><b class="mono">${vw.i + 1} of ${vw.ids.length}</b><button class="btn" data-step="1" ${vw.i < vw.ids.length - 1 ? '' : 'disabled'} aria-label="The next one">▶</button>
          <span class="fd-view-say"><b style="font-weight:500">${esc(it.name)}</b> <span class="dim">· ${esc(dayName(it.day))}${it.place ? ' · ' + esc(it.place) : ''} · ${esc(it.camera)}${it.kind === 'video' ? ` · ${fmtDur(it.duration)}${it.fps ? ` · ${Math.round(it.fps)} fps` : ''}${it.best ? ` · best moment ${fmtDur(it.best[0])}–${fmtDur(it.best[1])}` : ''}` : ' · photo'}${it.score != null ? ` · scored ${Math.round(it.score)}` : ''}${it.type && it.type !== 'other' ? ` · ${esc(it.type)}` : ''}</span>${it.why ? `<br><span class="dim">${esc(it.why)}</span>` : ''}</span>
          ${it.kind === 'video' ? `<button class="btn sm" data-moment title="Mark the part of this clip to use, and its speed">Choose the moment</button>` : ''}
          <button class="btn ${inn ? '' : 'primary'}" data-toggle>${inn ? 'Take out' : 'Put back in'} <kbd>X</kbd></button></div>
        <div class="fd-strip">${vw.ids.map((id, k) => `<button class="${k === vw.i ? 'on' : ''} ${f.picked.has(id) ? '' : 'out'}" data-at="${k}" title="${esc(byId[id].name)}">${byId[id].thumb ? `<img src="/api/clips/${id}/thumb" alt="" loading="lazy">` : ''}</button>`).join('')}</div></div>`;
      const go = (k) => { vw.i = Math.max(0, Math.min(vw.ids.length - 1, k)); drawView(); $('.fd-view', box)?.focus({ preventScroll: true }); };
      const toggle = () => { inn ? f.picked.delete(it.id) : f.picked.add(it.id); const tile = $(`[data-pick="${it.id}"]`, el); if (tile) tile.classList.toggle('sel', !inn); drawTypes(); drawView(); $('.fd-view', box)?.focus({ preventScroll: true }); };
      $$('[data-step]', box).forEach((b) => (b.onclick = () => go(vw.i + +b.dataset.step)));
      $$('[data-at]', box).forEach((b) => (b.onclick = () => go(+b.dataset.at)));
      $('[data-toggle]', box).onclick = toggle;
      if ($('[data-moment]', box)) $('[data-moment]', box).onclick = () => window.momentDialog(it.id);
      $('.fd-view', box).onkeydown = (ev) => { if (ev.target.closest('input,textarea,select')) return; if (ev.key === 'ArrowRight') { ev.preventDefault(); go(vw.i + 1); } else if (ev.key === 'ArrowLeft') { ev.preventDefault(); go(vw.i - 1); } else if (ev.key.toLowerCase() === 'x') { ev.preventDefault(); toggle(); } };
      $('.fd-strip .on', box)?.scrollIntoView({ block: 'nearest', inline: 'center' });
    };
    drawView();
    if ($('#fdIndex')) $('#fdIndex').onclick = async (ev) => { ev.target.disabled = true; try { await api('/find/index', { method: 'POST' }); toast('Looking at your library. Search again when it is done.'); pollJobs(true); } catch (e) { toast(e.message); } };
    api('/playlists/around', { method: 'POST', body: { ids: chosen.map((i) => i.id) } }).then((r) => {
      if (!r.songs.length || !$('#fdPl')) return;
      $('#fdPl').hidden = false;
      $('#fdPlList').innerHTML = r.songs.slice(0, 14).map((s) => s.track_id ? `<button class="chip" type="button" data-pl="${s.track_id}" title="Added to “${esc(s.playlist)}” on ${esc(s.added_on)}. Click to use it for this video.">♪ ${esc(s.title)}</button>` : s.link ? `<a class="chip" href="${esc(s.link)}" target="_blank" rel="noopener" title="Added to “${esc(s.playlist)}” on ${esc(s.added_on)}. Not in your music library; opens in Spotify.">${esc(s.title)} ↗</a>` : '').join('');
      $$('[data-pl]', $('#fdPlList')).forEach((b) => (b.onclick = () => { $('#fdMusic').value = b.dataset.pl; f.music = b.dataset.pl; toast('That song is set for this video.'); }));
    }).catch(() => {});
    if ($('#fdShape')) $('#fdShape').onchange = (e) => { f.shape = e.target.value; };
    drawTypes();
    drawBrief();
    stWire();
    $('#fdSpeed').onchange = (e) => { f.speed = e.target.checked; };
    // only the choices that apply to the style show: a trip vlog lays its own cuts and music onto the song
    const byStyle = () => { const trip = $('#fdStyle').value === 'trip'; $$('.only-trip', $('#fdBuild')).forEach((x) => (x.hidden = !trip)); $$('.only-classic', $('#fdBuild')).forEach((x) => (x.hidden = trip)); };
    byStyle(); $('#fdStyle').addEventListener('change', byStyle);
    $('#fdLen').addEventListener('change', (e) => {       // shown back as minutes and seconds, so what was understood is plain
      const s = lenSecs(e.target.value);
      if (e.target.value.trim() && !s) toast('Type a length such as 45, 1:30 or 3 min; left empty, the app decides');
      e.target.value = s ? lenText(s) : '';
      $('#fdLenBar').value = lenStop(s); $('#fdLenSay').textContent = lenSay(s);
    });
    $('#fdLenBar').addEventListener('input', (e) => {     // the slider and the box say the same thing
      const s = +e.target.value ? LEN_STOPS[+e.target.value - 1] : 0;
      $('#fdLen').value = s ? lenText(s) : ''; $('#fdLenSay').textContent = lenSay(s);
    });
    window.dictation($('#fdMic'), $('#fdAsk'));
    $('#fdTitleOn').onchange = async (e) => { const v = e.target.value; if (v === 'none') return; try { await api('/config', { method: 'PUT', body: { title_size: v } }); if (state.status?.config) state.status.config.title_size = v; } catch (err) { toast(err.message); } };
    for (const [id, key, num] of [['fdFps', 'story_fps', true], ['fdMusicality', 'story_musicality', false]]) {
      $('#' + id).onchange = async (e) => { const v = num ? +e.target.value : e.target.value; try { await api('/config', { method: 'PUT', body: { [key]: v } }); if (state.status?.config) state.status.config[key] = v; toast('Kept as your default'); } catch (err) { toast(err.message); } };
    }
    $('#fdGroups').onclick = async (ev) => {
      keep(); ev.target.disabled = true;
      try { await api('/find/story', { method: 'POST', body: { ids: [...f.picked], group: 'place', seconds: f.seconds ? +f.seconds : null, music: f.music !== 'none', track_id: /^\d+$/.test(f.music) ? +f.music : null, sync: f.sync || null, amount: f.amount || null, style: f.style || null, words: f.words || null, shutter: !!f.shutter, shape: $('#fdShape') ? $('#fdShape').value : null } }); toast('Making one video for each place. They appear on the Videos screen as they finish.'); pollJobs(true); } catch (e) { toast(e.message); }
      ev.target.disabled = false;
    };
    $$('[data-out]', el).forEach((b) => (b.onclick = () => { keep(); f.out = b.dataset.out; draw(); }));
    $('#fdMake').onclick = async (ev) => {
      keep(); ev.target.disabled = true;
      try {
        if (f.out === 'resolve') {
          await api('/find/resolve', { method: 'POST', body: { ids: [...f.picked], title: f.title || r.title, seconds: f.seconds ? +f.seconds : null, track_id: +f.music > 0 ? +f.music : null } });
          toast('Making the Resolve timeline: every good moment on the lower track, the cut to the song over it. The folder opens when it is done.'); pollJobs(true); ev.target.disabled = false; return;
        }
        if (st.on) {   // cut where you marked, with the songs where you put them
          stStop();
          await api('/find/cuts', { method: 'POST', body: { ids: [...f.picked], title: f.title || r.title, total: st.total, cuts: st.cuts, lanes: st.lanes, speed: !!$('#fdSpeed').checked, types: typesSent(), photos: st.photos || null, air: st.air || null } });
          toast('Cutting the video on your timeline. It appears on the Videos screen when it is done.'); pollJobs(true); ev.target.disabled = false; return;
        }
        await api('/find/story', { method: 'POST', body: { ids: [...f.picked], title: f.title || r.title, prompt: f.ask || null, seconds: f.seconds ? +f.seconds : null,
          photo_seconds: f.hold ? +f.hold : null, shutter: !!f.shutter, music: f.music === 'none' ? false : f.music === 'auto' ? null : true,
          track_id: /^\d+$/.test(f.music) ? +f.music : null, generate: f.music.startsWith('gen:') ? f.music.slice(4) : null, sync: f.sync || null, songs: f.songs || null, amount: f.amount || null, style: f.style || null, outro: f.outro ?? null, bars: f.bars ?? null, words: f.words || null, music_in: f.min || null, music_out: f.mout || null, sfx: !!f.sfx, mix: f.mix || null, speed: !!$('#fdSpeed').checked, types: typesSent(), shape: $('#fdShape') ? $('#fdShape').value : null } });
        toast('Cutting the video. It appears on the Videos screen when it is done.'); pollJobs(true);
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
  const withinWord = (m) => ({ 60: 'the hour', 360: '6 hours', 1440: 'a day', 10080: 'a week', 44640: 'a month' }[m] || `${Math.round(m / 60)} hours`);
  if (!f.within && localStorage.getItem('iss.within')) f.within = localStorage.getItem('iss.within');
  // A calendar of exact days: the days with footage are marked with how much there is; click one, then another for a stretch.
  const calMonth = (o) => f.cal || (f.start ? f.start.slice(0, 7) : (o.months[0] || {}).month || new Date().toISOString().slice(0, 7));
  const shiftMonth = (m, by) => { const [y, mo] = m.split('-').map(Number); const t = new Date(Date.UTC(y, mo - 1 + by, 1)); return t.toISOString().slice(0, 7); };
  function calHtml(o) {
    const m = calMonth(o), [y, mo] = m.split('-').map(Number), days = o.days || {};
    const first = new Date(Date.UTC(y, mo - 1, 1)).getUTCDay(), n = new Date(Date.UTC(y, mo, 0)).getUTCDate();
    const lastDay = (() => { if (!f.end) return ''; const t = new Date(f.end + 'T12:00:00'); t.setDate(t.getDate() - 1); return t.toISOString().slice(0, 10); })();
    const cells = Array.from({ length: first }, () => '<span></span>').concat(Array.from({ length: n }, (_, i) => {
      const d = `${m}-${String(i + 1).padStart(2, '0')}`, c = days[d] || 0, on = f.start && d >= f.start && d <= lastDay;
      return `<button type="button" class="cal-d ${c ? 'has' : ''} ${on ? 'on' : ''}" data-day="${d}" ${c ? '' : 'disabled'} title="${c ? plural(c, 'file') : 'Nothing shot'} on ${d}">${i + 1}${c ? `<small>${c}</small>` : ''}</button>`;
    }));
    return `<div class="stack" style="gap:6px" id="fdCal"><span class="eyebrow">By exact day</span>
      <div class="cal-row"><div class="cal"><div class="cal-h"><button type="button" class="btn ghost sm" id="fdCalPrev" aria-label="Month before">‹</button><b>${new Date(Date.UTC(y, mo - 1, 1)).toLocaleString('en', { month: 'long', year: 'numeric', timeZone: 'UTC' })}</b><button type="button" class="btn ghost sm" id="fdCalNext" aria-label="Month after">›</button></div>
        <div class="cal-g wk"><i></i>${['S', 'M', 'T', 'W', 'T', 'F', 'S'].map((x, i) => `<button type="button" class="cal-wd ${f.wdays && f.wdays.has((i + 6) % 7) ? 'on' : ''}" data-wd="${(i + 6) % 7}" title="Only ${['Sundays', 'Mondays', 'Tuesdays', 'Wednesdays', 'Thursdays', 'Fridays', 'Saturdays'][i]}, in whatever time is chosen">${x}</button>`).join('')}
          ${Array.from({ length: Math.ceil(cells.length / 7) }, (_, w) => { const row = cells.slice(w * 7, w * 7 + 7); const d1 = Math.max(1, w * 7 - first + 1), d2 = Math.min(n, w * 7 - first + 7); const a = `${m}-${String(d1).padStart(2, '0')}`, b = `${m}-${String(d2).padStart(2, '0')}`; return `<button type="button" class="cal-wk" data-week="${a},${b}" title="The whole week, ${a} to ${b}">›</button>${row.join('')}${'<span></span>'.repeat(7 - row.length)}`; }).join('')}</div></div>
        <div class="stack" style="gap:8px;font-size:12.5px"><span class="dim">Days with footage show how many files there are. Click a day; click a second day to take everything from the first to it. The arrow at the start of a row takes that whole week. The letters on top keep only those days of the week (Saturdays and Sundays, say), across whatever time is chosen.</span>
          <button type="button" class="btn sm key" id="fdEverything" style="align-self:flex-start">Show everything in the library</button>
          <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">From <input class="input" type="date" id="fdFrom" value="${esc(f.start || '')}" style="width:auto"> to <input class="input" type="date" id="fdTo" value="${esc(lastDay)}" style="width:auto"></span></div></div></div>`;
  }
  // A length as typed: "45" and "45s" are seconds, "1:30" minutes and seconds, "3 min" or "2m 15s" minutes. Kept to
  // what a video can be (5 seconds to 30 minutes); nothing, or anything unreadable, is 0: the app decides.
  function lenSecs(v) {
    const t = String(v || '').trim().toLowerCase(); let s = 0, m;
    if (!t) return 0;
    if ((m = t.match(/^(\d+):(\d{1,2})$/))) s = +m[1] * 60 + +m[2];
    else if ((m = t.match(/^(\d+(?:\.\d+)?)\s*(s|sec|secs|seconds?)?$/))) s = +m[1];
    else if ((m = t.match(/^(\d+(?:\.\d+)?)\s*(m|min|mins|minutes?)(?:\s*(\d+)\s*(s|sec|secs|seconds?)?)?$/))) s = +m[1] * 60 + (+m[3] || 0);
    return s ? Math.round(Math.max(5, Math.min(1800, s))) : 0;
  }
  // The slider's stops: far left is "the app decides", then steps that are fine where videos are short and wide where long.
  const LEN_STOPS = [10, 15, 20, 30, 45, 60, 75, 90, 120, 150, 180, 240, 300, 420, 600, 900, 1200, 1800];
  const lenStop = (s) => (s ? 1 + LEN_STOPS.reduce((best, v, k) => (Math.abs(v - s) < Math.abs(LEN_STOPS[best] - s) ? k : best), 0) : 0);
  const lenSay = (s) => (!s ? 'Automatic: as long as the footage and the song make it' : s < 60 ? `${s} seconds` : `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ''}`);
  const lenText = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
  // Several places at once: each box drawn on the map, or city found by name, is kept until it is taken off. `f.box`
  // still reads as the first of them (and setting it to nothing clears them all), for everything that only asks "is there one".
  delete f.box; f.boxes = [];
  Object.defineProperty(f, 'box', { get: () => (f.boxes[0] ? f.boxes[0].b : null), set: (v) => { f.boxes = v ? [{ b: v, name: '' }] : []; } });
  // The map as a picture to show where you have been: what is on screen now, drawn larger, with a caption under it.
  async function saveMap() {
    const el = $('#fdMap');
    if (!el || !f.geo) return;
    const boxes = f.boxes;
    f.boxes = []; f.mapScale = Math.max(1, Math.min(4, 3200 / (el.clientWidth * (window.devicePixelRatio || 1))));
    paintMap();
    const t = f.pts || {}, pad = Math.round(el.width * 0.018), bar = Math.round(el.width * 0.06);
    const out = document.createElement('canvas');
    out.width = el.width; out.height = el.height + bar;
    const g = out.getContext('2d'), css = getComputedStyle(document.documentElement), col = (n, d) => css.getPropertyValue(n).trim() || d;
    g.fillStyle = col('--bg', '#0f1012'); g.fillRect(0, 0, out.width, out.height);
    g.drawImage(el, 0, 0);
    const font = css.getPropertyValue('--sans').trim() || 'system-ui, sans-serif';
    g.textBaseline = 'middle'; g.fillStyle = col('--fg', '#f2f2f2'); g.font = `600 ${Math.round(bar * 0.36)}px ${font}`;
    const title = (f.mapTitle || '').trim() || 'Where I have filmed';
    g.fillText(title, pad, el.height + bar / 2);
    const months = f.months?.size ? ' · ' + [...f.months].sort((a, b) => a - b).map((m) => ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1]).join(', ') : '';
    g.fillStyle = col('--mute', '#9aa0a8'); g.font = `${Math.round(bar * 0.26)}px ${font}`; g.textAlign = 'right';
    g.fillText(`${(t.placed || 0).toLocaleString()} photos and videos · ${(t.points || []).length.toLocaleString()} places${months}`, out.width - pad, el.height + bar / 2);
    f.boxes = boxes; f.mapScale = 1; paintMap();
    const blob = await new Promise((r) => out.toBlob(r, 'image/png'));
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = title.replace(/[^\w\- ]+/g, '').trim().replace(/\s+/g, '-').toLowerCase() + '.png';
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    toast(`Map saved as a picture (${out.width} × ${out.height}) in your Downloads folder. It shows what is on screen: zoom or use “Show all” first to change it.`);
  }

  function paintMap(live = null) {
    const el = $('#fdMap');
    if (!el || !f.geo) return;
    const W = el.clientWidth, H = el.clientHeight, dpr = (window.devicePixelRatio || 1) * (f.mapScale || 1);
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
    for (const b of [...f.boxes.map((x) => x.b), ...(live ? [live] : [])]) {
      const x0 = X(b[1]), x1 = X(b[3]), y0 = Y(b[2]), y1 = Y(b[0]);
      g.fillStyle = acc; g.globalAlpha = 0.14; g.fillRect(x0, y0, x1 - x0, y1 - y0); g.globalAlpha = 1;
      g.strokeStyle = acc; g.lineWidth = 2; g.strokeRect(x0, y0, x1 - x0, y1 - y0);
    }
  }
  async function loadPoints() {
    const p = new URLSearchParams();
    if (f.months?.size) p.set('months', [...f.months].join(','));
    if (f.within) p.set('within', f.within);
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
        : `${plural(t.placed, 'file')} on the map${f.months?.size ? ` from ${monthsLabel(f.months)}` : ''}${t.estimated ? ` (${t.estimated} without GPS, placed by a drone or phone file shot around the same time, or by their shoot; rings are places with only such files)` : ''}${t.unplaced ? ` · ${t.unplaced} have no position` : ''}.`;
    };
    const W = () => el.clientWidth, H = () => el.clientHeight;
    const at = (e) => { const r = el.getBoundingClientRect(), m = f.map; return { x: e.clientX - r.left, y: e.clientY - r.top, lon: (e.clientX - r.left - W() / 2) / m.z + m.lon, lat: unmy(my(m.lat) - (e.clientY - r.top - H() / 2) / m.z) }; };
    const zoom = (k, px = W() / 2, py = H() / 2) => {
      const m = f.map, lon = (px - W() / 2) / m.z + m.lon, mm = my(m.lat) - (py - H() / 2) / m.z;
      const z = Math.max(W() / 360, Math.min(6000, m.z * k));
      f.map = { ...m, z, lon: lon - (px - W() / 2) / z, lat: unmy(mm + (py - H() / 2) / z) }; paintMap();
    };
    const setBox = (b, name) => {      // adds a place to the ones already chosen; nothing clears them all
      if (!b) f.boxes = [];
      else {
        const box = [Math.max(-85, b[0]), Math.max(-180, b[1]), Math.min(85, b[2]), Math.min(180, b[3])].map((x) => +x.toFixed(4));
        if (f.boxes.length >= 24) { toast('That is as many places as fit at once. Take one off first.'); return; }
        if (!f.boxes.some((x) => x.b.every((v, k) => Math.abs(v - box[k]) < 0.01))) { let nm = name || placeName(box) || 'Chosen area', k = 1; const base = nm; while (f.boxes.some((x) => x.name === nm)) nm = base + ' ' + (++k); f.boxes.push({ b: box, name: nm }); }
      }
      f.place = [...new Set(f.boxes.map((x) => x.name))].join(' + ').slice(0, 80); f.title = null; f.q = $('#fdQ').value; run();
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
    $('#fdMapTitle').oninput = (e) => { f.mapTitle = e.target.value; };
    $('#fdMapSave').onclick = () => saveMap().catch((e) => toast(e.message));
    $('#fdWithin').onchange = async (e) => { f.within = e.target.value; localStorage.setItem('iss.within', f.within); f.q = $('#fdQ').value; await loadPoints(); if (f.box) run(); else { say(); paintMap(); } };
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
      $('#fdPlaceQ').value = '';
      setBox([hit[3] - dLat, hit[4] - dLon, hit[3] + dLat, hit[4] + dLon], hit[0]);
    };
    $$('[data-unbox]').forEach((x) => (x.onclick = () => { f.boxes.splice(+x.dataset.unbox, 1); f.place = [...new Set(f.boxes.map((y) => y.name))].join(' + ').slice(0, 80); f.title = null; f.q = $('#fdQ').value; if (f.boxes.length || f.res) run(); else draw(); }));
    el.style.cursor = f.map.mode === 'move' ? 'grab' : 'crosshair';
    start();
  }
  const mapHtml = () => `<div class="stack" style="gap:6px"><span class="eyebrow">By place and time of year</span>
      <div class="fd-map"><div class="fd-mapbox"><canvas id="fdMap" tabindex="0" aria-label="Map of where your footage was shot. Drag to draw a box over a place. Arrow keys move the map, plus and minus zoom, Enter puts a box over the middle."></canvas>
          <div class="fd-maptools"><button class="chip ${f.map.mode !== 'move' ? 'on' : ''}" data-mapmode="box" title="Drag across the map to choose everything shot inside">Draw a box</button><button class="chip ${f.map.mode === 'move' ? 'on' : ''}" data-mapmode="move" title="Drag to move the map (or hold Shift and drag)">Move the map</button><button class="chip" id="fdZin" aria-label="Zoom in">+</button><button class="chip" id="fdZout" aria-label="Zoom out">−</button><button class="chip" id="fdFit" title="Show everywhere you have footage">My footage</button></div></div>
        <div class="stack" style="gap:10px">
          <form id="fdPlace" style="display:flex;gap:6px"><input class="input sm" id="fdPlaceQ" placeholder="A city, e.g. Atlanta; then another" aria-label="Go to a city and add the area around it to the places chosen"><button class="btn sm" style="flex:none">Go</button></form>
          <div><span class="dim" style="font-size:12px">Time of year, any year</span><div class="fd-moy">${MONTH.map((n, i) => `<button class="chip ${f.months.has(i + 1) ? 'on' : ''}" data-moy="${i + 1}">${n}</button>`).join('')}</div></div>
          ${f.box ? `<div class="fd-where"><div style="display:flex;gap:6px;flex-wrap:wrap">${f.boxes.map((x, k) => `<span class="chip on" title="${x.b[0].toFixed(2)}, ${x.b[1].toFixed(2)} to ${x.b[2].toFixed(2)}, ${x.b[3].toFixed(2)}">${esc(x.name)} <button data-unbox="${k}" aria-label="Take ${esc(x.name)} off" style="all:unset;cursor:pointer;margin-left:4px">✕</button></span>`).join('')}</div><span class="dim" style="font-size:12px">Footage from ${f.boxes.length === 1 ? 'this place' : `any of these ${f.boxes.length} places`}. Draw another box or search another city to add it.</span><button class="btn sm" id="fdBoxClear" title="Back to footage from everywhere">✕ Clear ${f.boxes.length === 1 ? 'it' : 'them all'}: show everywhere</button></div>` : '<span class="dim" style="font-size:12.5px">Drag a box over a place, or search a city, to bring up everything shot there, from every camera, drone and phone. Do it again to add another place. Add months to keep it to one time of year, then make one video of it below.</span>'}
          <label class="dim" style="font-size:12px;display:flex;gap:6px;align-items:center;flex-wrap:wrap">Cameras without GPS take the place of a drone or phone file shot within <select class="input sm" id="fdWithin" style="width:auto">${[[60, '1 hour'], [360, '6 hours'], [1440, 'a day'], [10080, 'a week'], [44640, 'a month']].map(([v, l]) => `<option value="${v}" ${+(f.within || 1440) === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
          <span class="dim" id="fdMapSay" style="font-size:12px"></span>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><input class="input sm" id="fdMapTitle" placeholder="Where I have filmed" value="${esc(f.mapTitle || '')}" aria-label="Title on the saved map" style="width:240px"><button class="btn sm" id="fdMapSave" type="button" title="Saves the map as you see it now, drawn large, with every place you have footage from and a caption. The box you drew is left out.">Save the map as a picture</button></div>
        </div></div></div>`;

  function draw() {
    const v = $('#v-find'), o = f.over || { months: [], devices: [] };
    const years = new Map();
    for (const m of o.months) { const y = m.month.slice(0, 4); if (!years.has(y)) years.set(y, new Map()); years.get(y).set(+m.month.slice(5), m); }
    const active = (ym) => f.start === ym + '-01' && f.end === nextMonth(ym);
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">Whole library</span><h1>Find &amp; build</h1></div></div>
      ${st.from && trackOf(st.from) ? cutBanner() : ''}
      <div class="panel pad stack">
        <form id="fdForm" class="row-in" style="display:flex;gap:8px"><input class="input" id="fdQ" value="${esc(f.q)}" placeholder="Try: Dec 2024 · surfing last summer · drone sunsets 2023 · photos of waterfalls" aria-label="What are you looking for?" autocomplete="off">
          <select class="input" id="fdKind" style="width:auto;flex:none" aria-label="Kind"><option value="">Videos and photos</option><option value="video" ${f.kind === 'video' ? 'selected' : ''}>Videos</option><option value="photo" ${f.kind === 'photo' ? 'selected' : ''}>Photos</option></select>
          <select class="input" id="fdAround" style="width:auto;flex:none" aria-label="What to include around a subject" title="When you name a subject (“me making bread”), also bring in what was shot around it: the room, the table, the walk there.">${[['', 'Only what matches the subject'], ['15', 'Plus what was shot within 15 minutes'], ['60', 'Plus what was shot within an hour'], ['180', 'Plus what was shot within 3 hours'], ['shoot', 'Plus the rest of the same shoot']].map(([k, l]) => `<option value="${k}" ${(f.around || '') === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
          <button class="btn primary" style="flex:none">Find</button>${f.res ? '<button type="button" class="btn ghost" id="fdClear" style="flex:none">Clear</button>' : ''}</form>
        <span class="dim" style="font-size:12.5px">Type a time, a subject, a camera, or any mix of them. Times can be a month, a year, a season, a day, or a stretch such as “June 2023 to August 2023” or “last 3 months”.</span>
        ${years.size ? `<div class="stack" style="gap:6px"><span class="eyebrow">By month</span>${[...years].map(([y, ms]) => `<div class="fd-year"><button class="chip ${f.start === y + '-01-01' && f.end === (+y + 1) + '-01-01' ? 'on' : ''}" data-year="${y}"><b>${y}</b></button>${MONTH.map((n, i) => { const m = ms.get(i + 1); return m ? `<button class="chip ${active(m.month) ? 'on' : ''}" data-month="${m.month}" title="${plural(m.videos, 'video')}, ${plural(m.photos, 'photo')}">${n} <b>${m.videos + m.photos}</b></button>` : `<span class="chip off">${n}</span>`; }).join('')}</div>`).join('')}</div>` : ''}
        ${calHtml(o)}
        ${mapHtml()}
        ${(o.rates || []).length ? `<div class="stack" style="gap:6px"><span class="eyebrow">By frames a second</span><div class="vibe-filter">${o.rates.some((x) => x.slow) ? `<button class="chip ${+f.fps === 59.9 ? 'on' : ''}" data-fps="59.9" title="Video filmed at 60 frames a second or more. Only this footage is ever played in slow motion: at half speed every frame is still a real one.">Can play in slow motion <b>${o.rates.filter((x) => x.slow).reduce((a, x) => a + x.videos, 0)}</b></button>` : ''}${o.rates.map((x) => `<button class="chip ${+f.fps === x.fps ? 'on' : ''}" data-fps="${x.fps}" title="Video filmed at ${x.fps} frames a second or more">${x.fps} fps and up <b>${o.rates.filter((y) => y.fps >= x.fps).reduce((a, y) => a + y.videos, 0)}</b></button>`).join('')}</div>
          <span class="dim" style="font-size:12px">Slow motion is only ever made from video filmed at 60 frames a second or more. You can also type “slow motion” or “60fps” in the box.</span></div>` : ''}
        ${o.devices.length ? `<div class="stack" style="gap:6px"><span class="eyebrow">By kind of device</span><div class="vibe-filter">${Object.entries(o.device_kinds || {}).map(([k, l]) => { const ds = o.devices.filter((d) => d.sort === k); const n = ds.reduce((a, d) => a + d.videos + d.photos, 0); return n ? `<button class="chip ${f.sort === k ? 'on' : ''}" data-sort="${k}" title="${esc(ds.map((d) => d.name).join(', '))}">${esc(l)} <b>${n}</b></button>` : ''; }).join('')}</div></div>
        <div class="stack" style="gap:6px"><span class="eyebrow">By national park</span><div class="vibe-filter">${(o.parks || []).length ? `<button class="chip ${f.park === 'any' ? 'on' : ''}" data-park="any">Any park or site <b>${o.parks.reduce((a, x) => a + x.videos + x.photos, 0)}</b></button>` : ''}${(o.parks || []).map((x) => `<button class="chip ${f.park === x.name ? 'on' : ''}" data-park="${esc(x.name)}" title="${esc(x.kind_name)} · ${plural(x.videos, 'video')}, ${plural(x.photos, 'photo')} · ${fmtDate(x.first)} to ${fmtDate(x.last)}${x.estimated ? ` · ${x.estimated} placed by a nearby GPS file` : ''}">${esc(x.name)} <b>${x.videos + x.photos}</b></button>`).join('')}<button class="btn sm" id="fdParks" title="Goes through every video and photo and says which national park or National Park Service site it was shot in. Cameras without GPS are placed the same way as on the map above, by a drone or phone file shot within the time you chose there.">${(o.parks || []).length ? 'Check again' : 'Find the national parks in my library'}</button></div>
          <span class="dim" style="font-size:12px">Park boundaries ship with the app; nothing is looked up online. United States national parks and National Park Service sites only.</span></div>
        <div class="stack" style="gap:6px"><span class="eyebrow">By device</span><div class="vibe-filter">${o.devices.map((d) => `<button class="chip ${f.device === d.name ? 'on' : ''}" data-device="${esc(d.name)}" title="${plural(d.videos, 'video')}, ${plural(d.photos, 'photo')} · ${fmtDate(d.first)} to ${fmtDate(d.last)}">${esc(d.name)} <b>${d.videos + d.photos}</b></button>`).join('')}</div>
          <span class="dim" style="font-size:12px">Read from each file's own details: the camera model a photo records, a phone's name in its videos, a drone's flight log, a Sony camera's sidecar file. Files that say nothing show as Unknown camera.</span></div>` : ''}
      </div>
      <div id="fdBusy" class="loading" ${f.busy ? '' : 'hidden'}><div class="meter busy"><i style="width:35%"></i></div><span class="dim">Searching your library…</span></div>
      <div id="fdResults" class="stack ${f.busy ? 'stale' : ''}"></div>`;
    $('#fdForm').onsubmit = (ev) => { ev.preventDefault(); f.q = $('#fdQ').value; f.kind = $('#fdKind').value; f.around = $('#fdAround').value; f.title = null; run(); };
    $('#fdAround').onchange = () => { f.around = $('#fdAround').value; f.q = $('#fdQ').value; if (f.res?.subject || f.q.trim()) run(); };
    $('#fdKind').onchange = () => { f.kind = $('#fdKind').value; f.q = $('#fdQ').value; run(); };
    if ($('#fdClear')) $('#fdClear').onclick = () => { Object.assign(f, { q: '', start: '', end: '', device: '', sort: '', fps: '', around: '', kind: '', res: null, title: null, box: null, place: '' }); f.months.clear(); f.pts = null; draw(); };
    const span = (a, b) => { f.q = $('#fdQ').value; f.title = null; if (f.start === a && f.end === b) { f.start = f.end = ''; } else { f.start = a; f.end = b; } run(); };
    if ($('#fdCal')) {
      $('#fdCalPrev').onclick = () => { f.cal = shiftMonth(calMonth(o), -1); draw(); };
      $('#fdCalNext').onclick = () => { f.cal = shiftMonth(calMonth(o), 1); draw(); };
      $$('[data-day]', v).forEach((b) => (b.onclick = (ev) => {
        const d = b.dataset.day, next = (x) => { const t = new Date(x + 'T12:00:00'); t.setDate(t.getDate() + 1); return t.toISOString().slice(0, 10); };
        // a first click picks one day; a click on another day (or Shift-click) makes it a stretch from the first to it
        const one = f.calFrom && f.start === f.calFrom && f.end === next(f.calFrom);
        if ((one || ev.shiftKey) && f.calFrom && d !== f.calFrom) { const [a, b2] = [f.calFrom, d].sort(); f.calFrom = null; span(a, next(b2)); }
        else { f.calFrom = d; span(d, next(d)); }
      }));
      $$('[data-week]', v).forEach((b) => (b.onclick = () => { const [a, b2] = b.dataset.week.split(','); const t = new Date(b2 + 'T12:00:00'); t.setDate(t.getDate() + 1); f.calFrom = null; span(a, t.toISOString().slice(0, 10)); }));
      $$('[data-wd]', v).forEach((b) => (b.onclick = () => { f.wdays = f.wdays || new Set(); const k = +b.dataset.wd; if (f.wdays.has(k)) f.wdays.delete(k); else f.wdays.add(k); f.q = $('#fdQ').value; run(); }));
      $('#fdEverything').onclick = () => { f.q = ''; f.start = f.end = f.device = f.kind = f.park = ''; f.box = null; f.place = ''; f.months = new Set(); f.wdays = new Set(); f.title = 'Everything'; run(); };
      for (const [id, k] of [['fdFrom', 'from'], ['fdTo', 'to']]) $('#' + id).onchange = () => { const a = $('#fdFrom').value, b2 = $('#fdTo').value; if (!a && !b2) return; const t = new Date((b2 || a) + 'T12:00:00'); t.setDate(t.getDate() + 1); f.calFrom = null; span(a || b2, t.toISOString().slice(0, 10)); };
    }
    $$('[data-month]', v).forEach((b) => (b.onclick = () => span(b.dataset.month + '-01', nextMonth(b.dataset.month))));
    $$('[data-year]', v).forEach((b) => (b.onclick = () => span(b.dataset.year + '-01-01', (+b.dataset.year + 1) + '-01-01')));
    $$('[data-fps]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = null; f.fps = +f.fps === +b.dataset.fps ? '' : b.dataset.fps; run(); }));
    $$('[data-sort]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = null; f.sort = f.sort === b.dataset.sort ? '' : b.dataset.sort; run(); }));
    $$('[data-park]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = b.dataset.park === 'any' ? 'National parks' : b.dataset.park; f.park = f.park === b.dataset.park ? '' : b.dataset.park; run(); }));
    if ($('#fdParks')) $('#fdParks').onclick = async (ev) => { ev.target.disabled = true; try { await api('/places/locate', { method: 'POST', body: { within: f.within ? +f.within : null } }); toast('Placing every file. The parks appear here when it is done.'); ctx.pollJobs && ctx.pollJobs(true); const t = setInterval(async () => { const j = (await api('/jobs')).find((x) => x.title.startsWith('National parks')); if (!j || ['done', 'error', 'stopped'].includes(j.status)) { clearInterval(t); f.over = await api('/find/overview'); draw(); } }, 1500); } catch (e) { toast(e.message); ev.target.disabled = false; } };
    $$('[data-device]', v).forEach((b) => (b.onclick = () => { f.q = $('#fdQ').value; f.title = null; f.device = f.device === b.dataset.device ? '' : b.dataset.device; run(); }));
    wireMap();
    drawResults();
    if ($('#fdCutTo')) { stWire(); stSync(); $('#fdCutStop').onclick = () => { stStop(); st.from = null; st.on = false; st.lanes = []; st.cuts = []; draw(); }; }
  }

  render.find = async () => {
    f.pts = null;   // the map looks again: footage may have come in
    if (!f.over) $('#v-find').innerHTML = '<div class="head"><div class="t"><h1>Find &amp; build</h1></div></div><p class="dim">Loading…</p>';
    try { f.over = await api('/find/overview'); } catch (e) { toast(e.message); }
    draw();
  };
}
