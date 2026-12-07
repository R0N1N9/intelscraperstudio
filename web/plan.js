// Plan & build: say what you want, the app gathers footage and songs and writes a prompt for Claude; you paste
// Claude's reply back and the app builds the video from it. Copy and paste only: the app sends nothing.
export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pollJobs, VIBES, dictation } = ctx;
  const p = (state.plan = { wish: '', footage: '', since: '', until: '', photos: true, music: 'auto', songs: [], seconds: 60, aspect: '16:9', out: null, reply: '', res: null, err: '', title: '' });
  const IDEAS = [
    ['A trip', 'A travel video of our trip in July 2025: open on wide drone shots of where we are, then people and details, end on everyone walking away. Upbeat, cuts on the beat.'],
    ['Calm and slow', 'A calm, slow video: long steady shots, landscapes and water, soft music that fades in slowly. No fast cuts.'],
    ['Vertical reel', 'A 30 second vertical reel: the most striking moments only, fast cuts on the beat, a title on the first shot.'],
    ['Talking and b-roll', 'Start on the clip where someone is talking, keep the music out while they talk, then bring the song in over b-roll of what they describe.'],
    ['Photos and film', 'A mix of photos and video from that week in the order it happened, photos held about two seconds, one song all the way through.'],
  ];
  const LENS = [[0, 'Let Claude decide (1:00 to 1:30)'], [15, '15 seconds'], [30, '30 seconds'], [60, '1 minute'], [90, '1½ minutes'], [120, '2 minutes'], [180, '3 minutes'], [300, '5 minutes']];

  function draw() {
    const v = $('#v-plan'), o = p.out;
    const tracks = (state.tracks || []).filter((t) => t.status === 'analyzed' && !t.dup_of && !t.missing);
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">By copy and paste with Claude</span><h1>Plan &amp; build</h1></div></div>
      <div class="ai-note"><span>Describe the video in your own words. The app gathers the footage and songs that fit, and writes a prompt that tells Claude about each clip (its good moments, how steady it is, where and when it was shot) and each song. You paste that into Claude, paste the reply back, and the app builds the video. No AI runs in this app and it sends nothing: you do the copying.</span></div>
      <div class="panel pad stack" style="gap:12px">
        <div class="field"><label for="plWish">1 · What do you want?</label>
          <textarea class="input" id="plWish" rows="4" placeholder="e.g. A one-minute video of the Yellowstone trip in July 2025. Open on the drone over the valley, then the geysers and us walking the boardwalk. Upbeat song, cuts on the beat, slow motion on the waterfall, end on the sunset.">${esc(p.wish)}</textarea>
          <div><button class="btn sm" type="button" id="plMic" title="Say what you want instead of typing it. The app writes it down on this computer; the recording is not sent anywhere."></button></div>
          <div class="scenes">${IDEAS.map(([n, t], i) => `<button class="chip" type="button" data-idea="${i}">+ ${n}</button>`).join('')}</div></div>
        <div class="pl-grid">
          <div class="field"><label for="plFootage">Footage to offer Claude</label><input class="input" id="plFootage" value="${esc(p.footage)}" placeholder="Empty = go by the dates. Or: July 2025 drone · the beach · Sony">
            <span class="dim" style="font-size:12px">The same words Find &amp; build understands. A time named above, like “July 2025”, is used when nothing is set here.</span></div>
          <div class="field"><label>Dates</label><span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">from <input class="input" type="date" id="plSince" value="${esc(p.since)}" style="width:auto"> to <input class="input" type="date" id="plUntil" value="${esc(p.until)}" style="width:auto"></span>
            <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center;margin-top:6px"><input type="checkbox" id="plPhotosOn" ${p.photos ? 'checked' : ''}> Offer photos as well as video</label></div>
          <div class="field"><label for="plMusic">Music to offer</label><select class="input" id="plMusic">
            <option value="auto" ${p.music === 'auto' ? 'selected' : ''}>Songs from my playlists around then, then the rest of my library</option>
            ${Object.entries(VIBES).map(([k, n]) => `<option value="${k}" ${p.music === k ? 'selected' : ''}>Only songs filed under ${esc(n)}</option>`).join('')}
            <option value="pick" ${p.music === 'pick' ? 'selected' : ''}>Songs I choose…</option><option value="none" ${p.music === 'none' ? 'selected' : ''}>No music</option></select>
            ${p.music === 'pick' ? `<div class="pl-pick">${tracks.length ? tracks.map((t) => `<label><input type="checkbox" data-song="${t.id}" ${p.songs.includes(t.id) ? 'checked' : ''}> ${esc(t.title)}</label>`).join('') : '<span class="dim">The music library is empty.</span>'}</div>` : ''}</div>
          <div class="field"><label for="plLen">Length and shape</label><span style="display:flex;gap:6px;flex-wrap:wrap"><select class="input" id="plLen" style="width:auto">${LENS.map(([s, l]) => `<option value="${s}" ${+p.seconds === s ? 'selected' : ''}>${l}</option>`).join('')}</select>
            <select class="input" id="plAspect" style="width:auto">${[['16:9', 'Widescreen 16:9'], ['9:16', 'Vertical 9:16'], ['1:1', 'Square 1:1']].map(([k, n]) => `<option value="${k}" ${p.aspect === k ? 'selected' : ''}>${n}</option>`).join('')}</select></span></div>
        </div>
        <div class="row-sw"><span class="dim" style="font-size:12.5px">${p.err ? `<span style="color:var(--bad)">${esc(p.err)}</span>` : ''}</span><button class="btn primary" id="plWrite">${o ? 'Write the prompt again' : 'Gather footage and write the prompt'}</button></div>
      </div>
      ${o ? `<div class="panel pad stack" style="gap:10px">
        <div class="head"><h2>2 · Paste this into Claude</h2></div>
        <span class="dim" style="font-size:12.5px">Offering ${[o.videos ? plural(o.videos, 'video') : '', o.photos ? plural(o.photos, 'photo') : ''].filter(Boolean).join(' and ')}${o.first ? `, shot ${fmtDate(o.first)}${fmtDate(o.last) !== fmtDate(o.first) ? ' to ' + fmtDate(o.last) : ''}` : ''}${o.read_from ? ` (dates read from ${esc(o.read_from)})` : ''}${o.left_out ? `; the ${o.left_out} lowest-scored are left out to keep the prompt a comfortable length` : ''}.
          Music: ${esc(o.song_note)}${o.song_titles.length ? ` (${o.song_titles.map(esc).join(', ')})` : ''}. ${o.chars.toLocaleString()} characters; it holds ${esc(o.holds)}.</span>
        ${(o.search_notes || []).map((n) => `<span class="dim" style="font-size:12px">${esc(n)}</span>`).join('')}
        <textarea class="input mono" id="plPrompt" rows="8" readonly style="font-size:11.5px">${esc(o.prompt)}</textarea>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button class="btn primary" id="plCopy">Copy the prompt</button><a class="btn" href="https://claude.ai/new" target="_blank" rel="noopener">Open Claude ↗</a><a class="btn ghost" href="#find">Pick the footage by hand in Find &amp; build instead</a></div>
      </div>
      <div class="panel pad stack" style="gap:10px">
        <div class="head"><h2>3 · Paste Claude’s reply here</h2></div>
        <textarea class="input mono" id="plReply" rows="6" style="font-size:11.5px" placeholder="The whole reply is fine: the app finds the plan in it.">${esc(p.reply)}</textarea>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><input class="input" id="plTitle" value="${esc(p.title)}" placeholder="Title (empty = the one Claude gave)" style="max-width:320px"><button class="btn" id="plCheck">Check the reply</button><button class="btn primary" id="plBuild">Build the video</button></div>
        ${p.res ? `<div class="stack" style="gap:6px"><b style="font-weight:500">“${esc(p.res.title)}”: ${plural(p.res.shots.length, 'shot')}, ${fmtDur(p.res.seconds)}</b>
          ${(p.res.warnings || []).map((w) => `<span class="dim" style="font-size:12.5px">• ${esc(w)}</span>`).join('')}
          <ol class="br-shots">${p.res.shots.map((s) => `<li><span class="mono">${esc(s.name)}</span> <span class="dim">${s.kind === 'photo' ? 'photo' : `from ${fmtDur(s.start)}`} · ${s.seconds} s${s.speed !== 1 ? ` · ${s.speed}×` : ''}</span>${s.why ? ` — ${esc(s.why)}` : ''}</li>`).join('')}</ol></div>` : ''}
      </div>` : ''}`;
    const keep = () => {
      p.wish = $('#plWish').value; p.footage = $('#plFootage').value; p.since = $('#plSince').value; p.until = $('#plUntil').value;
      p.photos = $('#plPhotosOn').checked; p.music = $('#plMusic').value; p.seconds = +$('#plLen').value; p.aspect = $('#plAspect').value;
      if (p.music === 'pick') p.songs = $$('[data-song]:checked', v).map((x) => +x.dataset.song);
      if ($('#plReply')) { p.reply = $('#plReply').value; p.title = $('#plTitle').value; }
    };
    $$('[data-idea]', v).forEach((b) => (b.onclick = () => { keep(); p.wish = IDEAS[+b.dataset.idea][1]; draw(); $('#plWish').focus(); }));
    dictation($('#plMic'), $('#plWish'));
    $('#plMusic').onchange = () => { keep(); draw(); };
    $('#plWrite').onclick = async (ev) => {
      keep(); ev.target.disabled = true; p.err = '';
      try {
        p.out = await api('/plan/prompt', { method: 'POST', body: { wish: p.wish, footage: p.footage, since: p.since || null, until: p.until || null, photos: p.photos, music: p.music, songs: p.music === 'pick' ? p.songs : null, seconds: p.seconds || null, aspect: p.aspect } });
        p.res = null;
      } catch (e) { p.err = e.message; }
      draw();
      if (p.out && !p.err) $('#plPrompt').scrollIntoView({ block: 'center', behavior: 'smooth' });
    };
    if (!o) return;
    $('#plCopy').onclick = async () => { try { await navigator.clipboard.writeText(o.prompt); toast('Prompt copied. Paste it into Claude.'); } catch { $('#plPrompt').select(); toast('Could not copy by itself: the text is selected, press Ctrl+C.'); } };
    const send = async (make) => { keep(); return api('/find/brief/reply', { method: 'POST', body: { ids: o.ids, reply: p.reply, title: p.title, aspect: p.aspect, make } }); };
    $('#plCheck').onclick = async () => { try { p.res = await send(false); draw(); } catch (e) { toast(e.message); } };
    $('#plBuild').onclick = async (ev) => {
      ev.target.disabled = true;
      try { p.res = await send(true); toast('Building the video. It appears on the Stories screen when it is done.'); pollJobs(true); draw(); }
      catch (e) { toast(e.message); ev.target.disabled = false; }
    };
  }
  render.plan = () => draw();
}
