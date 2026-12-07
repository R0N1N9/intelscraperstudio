// Tribute: a video (or a photo gallery) of one person. The app groups the faces in your footage on this PC;
// you pick the person, the days and the song. Nothing is sent anywhere, and a group has no name until you type one.
export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, plural, pollJobs, songFinder } = ctx;
  const t = (state.tribute = { kind: 'video', person: null, detail: null, since: '', until: '', song: '', seconds: 0, photos: false, style: '', data: null, all: false });
  const LENS = [[0, 'As long as the footage makes it'], [30, '30 seconds'], [60, '1 minute'], [90, '1½ minutes'], [120, '2 minutes'], [180, '3 minutes'], [300, '5 minutes']];
  const nice = (day) => { const d = new Date(day + 'T12:00:00'); return isNaN(d) ? 'no date' : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }); };

  async function load() {
    if (!state.tracks?.length) { try { state.tracks = await api('/music'); } catch { /* no songs listed */ } }
    try { t.data = await api('/tribute' + (t.all ? '?hidden=true' : '')); } catch (e) { t.data = { status: { ready: false, error: e.message }, people: [] }; }
    if (t.person && !t.data.people.some((p) => p.id === t.person)) { t.person = null; t.detail = null; }
    draw();
  }
  async function pick(id) {
    t.person = id; t.since = ''; t.until = '';
    try { t.detail = await api(`/tribute/people/${id}`); } catch (e) { toast(e.message); t.detail = null; }
    draw();
  }
  function inRange() {
    const d = t.detail;
    if (!d) return { videos: 0, photos: 0, days: 0 };
    const days = d.days.filter((x) => (!t.since || x.day >= t.since) && (!t.until || x.day <= t.until));
    return { videos: days.reduce((n, x) => n + x.videos, 0), photos: days.reduce((n, x) => n + x.photos, 0), days: days.length };
  }

  function draw() {
    const v = $('#v-tribute');
    if (!v || !t.data) return;
    const st = t.data.status, people = t.data.people, d = t.detail;
    const tracks = (state.tracks || []).filter((x) => x.status === 'analyzed' && !x.dup_of && !x.missing);
    const n = inRange();
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">A video for someone</span><h1>Tribute</h1></div></div>
      <div class="ai-note"><span>The app looks through your analyzed footage for faces and groups the ones that look like the same person. It runs on this computer with two small open models (about ${st.download_mb} MB, downloaded once); no picture or face leaves it, and your files are not changed. A group has no name until you type one. Groups can be wrong: join two that are the same person, or hide one you do not need.</span></div>
      <div class="panel pad stack" style="gap:10px">
        <div class="row-sw"><span>${!st.ready ? 'People are not set up yet.' : st.waiting ? `${plural(st.waiting, 'file')} not looked through yet (of ${st.files}).` : `All ${plural(st.files, 'analyzed file')} looked through · ${plural(st.people, 'person', 'people')} found.`}</span>
          <span style="display:flex;gap:6px;flex-wrap:wrap">${!st.ready ? `<button class="btn primary" id="tbSetup">Set up people (${st.download_mb} MB)</button>` : `<button class="btn ${st.waiting ? 'primary' : ''}" id="tbScan" ${st.waiting ? '' : 'disabled'}>Look for people${st.waiting ? '' : ' (nothing new)'}</button>`}
          ${st.looked_at ? '<button class="btn ghost sm" id="tbForget" title="Forgets the groups and names. Footage is not touched.">Forget everyone…</button>' : ''}</span></div>
      </div>
      ${people.length ? `<div class="panel pad stack" style="gap:12px">
        <div class="row-sw"><b style="font-weight:500">1 · Who is it for?</b><span style="display:flex;gap:12px;align-items:center"><span class="seg" role="group" aria-label="What to make"><button class="btn sm ${t.kind === 'video' ? 'key' : ''}" data-kind="video">Video</button><button class="btn sm ${t.kind === 'gallery' ? 'key' : ''}" data-kind="gallery">Photo gallery</button></span>
          <label class="dim" style="font-size:12.5px;display:inline-flex;gap:5px;align-items:center"><input type="checkbox" id="tbAll" ${t.all ? 'checked' : ''}> show hidden</label></span></div>
        <div class="tb-people">${people.map((p) => `<button class="tb-person ${t.person === p.id ? 'on' : ''}" data-person="${p.id}" style="${p.hidden ? 'opacity:.5' : ''}"><img src="/api/tribute/people/${p.id}/face" alt="" loading="lazy"><b style="font-weight:500">${esc(p.label)}</b><small class="dim">${[p.videos ? plural(p.videos, 'video') : '', p.photos ? plural(p.photos, 'photo') : ''].filter(Boolean).join(', ')}</small></button>`).join('')}</div>
      </div>` : st.ready && !st.waiting ? '<div class="empty"><b>No one found yet</b><span>No clear face was found in the analyzed footage. Faces have to be reasonably large and turned toward the camera.</span></div>' : ''}
      ${d ? `<div class="panel pad stack" style="gap:12px">
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end">
          <div class="field" style="flex:1;min-width:200px"><label for="tbName">Name</label><input class="input" id="tbName" value="${esc(d.name || '')}" placeholder="${esc(d.label)}"></div>
          <button class="btn sm" id="tbSave">Save name</button>
          <div class="field" style="min-width:200px"><label for="tbSame">Same person as</label><select class="input" id="tbSame"><option value="">—</option>${people.filter((p) => p.id !== d.id).map((p) => `<option value="${p.id}">${esc(p.label)}</option>`).join('')}</select></div>
          <button class="btn sm" id="tbJoin">Join them</button>
          <button class="btn sm ghost" id="tbHide">${d.hidden ? 'Show again' : 'Hide'}</button>
        </div>
        <div class="stack" style="gap:6px"><b style="font-weight:500">2 · Which days?</b>
          <span class="dim" style="font-size:12.5px">${esc(d.label)} is in ${[d.videos ? plural(d.videos, 'video') : '', d.photos ? plural(d.photos, 'photo') : ''].filter(Boolean).join(' and ')} over ${plural(d.days.length, 'day')}. Click a day to start the range there, and another to end it; or set the dates.</span>
          <div class="tb-days">${d.days.map((x) => `<button type="button" class="chip ${(!t.since || x.day >= t.since) && (!t.until || x.day <= t.until) && (t.since || t.until) ? 'on' : ''}" data-day="${esc(x.day)}" ${x.day ? '' : 'disabled'}>${esc(x.day ? nice(x.day) : 'no date')} · ${[x.videos ? x.videos + ' v' : '', x.photos ? x.photos + ' p' : ''].filter(Boolean).join(' ')}</button>`).join('')}</div>
          <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">from <input class="input" type="date" id="tbSince" value="${esc(t.since)}" style="width:auto"> to <input class="input" type="date" id="tbUntil" value="${esc(t.until)}" style="width:auto"> <button class="btn sm ghost" id="tbAllDays">All days</button></span>
        </div>
        <div class="tb-grid">
          <div class="field"><label for="tbSong">3 · Song</label><select class="input" id="tbSong"><option value="">Pick one for me (from playlists around those days)</option>${tracks.map((x) => `<option value="${x.id}" ${String(t.song) === String(x.id) ? 'selected' : ''}>${esc(x.title)}</option>`).join('')}</select></div>
          <div class="field"><label for="tbLen">Length</label><select class="input" id="tbLen">${LENS.map(([s, l]) => `<option value="${s}" ${+t.seconds === s ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
          ${t.kind === 'video' ? `<div class="field"><label for="tbStyle">Style</label><select class="input" id="tbStyle">${[['', 'Cinematic music video'], ['vlog', 'Vlog: music and camera sound take turns'], ['raw', 'Raw: no music']].map(([k, l]) => `<option value="${k}" ${t.style === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
            <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center;margin-top:6px"><input type="checkbox" id="tbPhotos" ${t.photos ? 'checked' : ''}> set their photos between the clips</label></div>` : ''}
        </div>
        <div class="row-sw"><span class="dim" style="font-size:12.5px">In those days: ${[plural(n.videos, 'video'), plural(n.photos, 'photo')].join(', ')} of ${esc(d.label)}, placed in the order they were shot.</span>
          <button class="btn primary" id="tbGo">${t.kind === 'gallery' ? 'Make the photo gallery' : 'Make the video'}</button></div>
      </div>` : ''}`;
    if ($('#tbSetup')) $('#tbSetup').onclick = async (ev) => { ev.target.disabled = true; try { await api('/tribute/setup', { method: 'POST' }); toast('Downloading the face models. Come back here when the task is done.'); pollJobs(true); } catch (e) { toast(e.message); ev.target.disabled = false; } };
    if ($('#tbScan')) $('#tbScan').onclick = async (ev) => { ev.target.disabled = true; try { await api('/tribute/scan', { method: 'POST' }); toast('Looking for people. People appear here when the task is done.'); pollJobs(true); } catch (e) { toast(e.message); ev.target.disabled = false; } };
    if ($('#tbForget')) $('#tbForget').onclick = async () => { if (!confirm('Forget every person found, and the names you gave them? Your footage is not touched. You can look for people again afterwards.')) return; try { await api('/tribute', { method: 'DELETE' }); t.person = null; t.detail = null; load(); } catch (e) { toast(e.message); } };
    $$('[data-kind]', v).forEach((b) => (b.onclick = () => { t.kind = b.dataset.kind; draw(); }));
    if ($('#tbAll')) $('#tbAll').onchange = (ev) => { t.all = ev.target.checked; load(); };
    $$('[data-person]', v).forEach((b) => (b.onclick = () => pick(+b.dataset.person)));
    if (!d) return;
    const edit = async (body, done) => { try { await api(`/tribute/people/${d.id}`, { method: 'PUT', body }); toast(done); } catch (e) { toast(e.message); return; } if (body.same_as) t.person = body.same_as; await load(); if (t.person) pick(t.person); };
    $('#tbSave').onclick = () => edit({ name: $('#tbName').value }, 'Name saved.');
    $('#tbJoin').onclick = () => { const o = +$('#tbSame').value; if (!o) { toast('Choose who it is the same person as.'); return; } edit({ same_as: o }, 'Joined into one person.'); };
    $('#tbHide').onclick = () => edit({ hidden: !d.hidden }, d.hidden ? 'Shown again.' : 'Hidden. Tick “show hidden” to see it.');
    $$('[data-day]', v).forEach((b) => (b.onclick = () => {
      const day = b.dataset.day;
      if (!t.since || (t.since && t.until && t.since !== t.until)) { t.since = day; t.until = day; }
      else if (day < t.since) t.since = day; else t.until = day;
      draw();
    }));
    $('#tbSince').onchange = (ev) => { t.since = ev.target.value; draw(); };
    $('#tbUntil').onchange = (ev) => { t.until = ev.target.value; draw(); };
    $('#tbAllDays').onclick = () => { t.since = ''; t.until = ''; draw(); };
    songFinder($('#tbSong'));
    $('#tbSong').onchange = (ev) => { t.song = ev.target.value; };
    $('#tbLen').onchange = (ev) => { t.seconds = +ev.target.value; };
    if ($('#tbStyle')) $('#tbStyle').onchange = (ev) => { t.style = ev.target.value; };
    if ($('#tbPhotos')) $('#tbPhotos').onchange = (ev) => { t.photos = ev.target.checked; };
    $('#tbGo').onclick = async (ev) => {
      ev.target.disabled = true;
      try {
        await api('/tribute/video', { method: 'POST', body: { person: d.id, kind: t.kind, since: t.since || null, until: t.until || null, track_id: t.song ? +t.song : null, seconds: t.seconds || null, photos: t.photos, style: t.kind === 'video' && t.style ? t.style : null } });
        toast('Making it. It appears on the Stories screen when it is done.'); pollJobs(true);
      } catch (e) { toast(e.message); }
      ev.target.disabled = false;
    };
  }
  render.tribute = () => { draw(); load(); };
}
