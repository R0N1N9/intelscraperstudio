// The video editor, post approval, schedule and blog screens. Nothing here uploads anything:
// posting is done by you, on the platform's own page, with the caption already copied.
import { LOOK_CSS, createEditorPlayer } from './editor_player.js';

export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pickFolder, pollJobs, refreshStories, ICON, SYNCS, MUSIC_IN, MUSIC_OUT, SONGS } = ctx;

  const LOOK_NAMES = { '': 'Natural', polish: 'Polished', golden: 'Golden hour', moody: 'Moody', cinema: 'Cinema (teal and warm)', faded: 'Faded film', dreamy: 'Dreamy', crisp: 'Crisp', vivid: 'Vivid', warm: 'Warm', cool: 'Cool', bw: 'Black & white', film: 'Black & white film' };
  const ASPECT_NAMES = { '16:9': 'Widescreen 16:9', '9:16': 'Vertical 9:16', '1:1': 'Square 1:1' };
  const SYNC_NAMES = { ...Object.fromEntries(SYNCS.map(([k, n]) => [k, n])), off: 'Ignore the beat', loose: 'Nudge onto nearby beats', tight: 'Every cut on a beat' };
  const thumbOf = (p) => `/api/posts/${p.id}/thumb?v=${encodeURIComponent(p.thumb || '')}`;
  const localInput = (iso) => { if (!iso) return ''; const d = new Date(iso); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
  const tagsIn = (s) => s.split(/[\s,]+/).filter(Boolean);
  async function copyWords(p) {
    try { await navigator.clipboard.writeText([p.caption, (p.hashtags || []).join(' ')].filter(Boolean).join('\n\n')); return true; } catch { return false; }
  }
  // "Post now": copy the words, show the file, open the platform's upload page. You do the rest.
  async function postNow(p) {
    const ok = await copyWords(p);
    api(`/posts/${p.id}/reveal`, { method: 'POST' }).catch(() => {});
    if (p.upload_url) open(p.upload_url, '_blank', 'noopener');
    toast(ok ? 'Caption copied and the file’s folder is open. Drop it into the upload page, then mark it posted.' : 'The file’s folder is open. Drop it into the upload page, then mark it posted.');
  }

  async function loadPosts() {
    const r = await api('/posts');
    state.posts = r.posts; state.platforms = r.platforms;
    badges();
    return r.posts;
  }
  function badges() {
    const ps = state.posts || [];
    const drafts = ps.filter((p) => p.status === 'draft' && p.exists).length;
    const due = ps.filter((p) => p.due).length;
    window.navCount('approve', drafts, 'post to approve');
    $('#navSchedule').hidden = !due; $('#navSchedule').textContent = due;
  }

  // ---------------------------------------------------------------- video editor
  render.editor = async (arg) => {
    const v = $('#v-editor');
    if (!arg) {
      const k = (state.edPick ||= { q: '', sort: 'new', song: '', min: 0, ssort: 'new', sel: new Set(), last: null, photos: false });
      const draw = () => {
        const words = k.q.toLowerCase().split(/\s+/).filter(Boolean);
        const songs = [...new Set(state.stories.flatMap((s) => s.songs || []))].sort((x, y) => x.localeCompare(y));
        const SORTS = { new: ['Newest first', (x, y) => y.id - x.id], old: ['Oldest first', (x, y) => x.id - y.id], long: ['Longest first', (x, y) => (y.duration || 0) - (x.duration || 0)], short: ['Shortest first', (x, y) => (x.duration || 0) - (y.duration || 0)],
          most: ['Most clips first', (x, y) => (y.clips || 0) - (x.clips || 0)], few: ['Fewest clips first', (x, y) => (x.clips || 0) - (y.clips || 0)], name: ['By title', (x, y) => String(x.title).localeCompare(String(y.title))] };
        const list = state.stories.filter((s) => words.every((w) => `${s.title} ${(s.songs || []).join(' ')}`.toLowerCase().includes(w)) && (!k.song || (s.songs || []).includes(k.song)) && (s.clips || 0) >= k.min).sort(SORTS[k.sort][1]);
        const SH = { new: ['Newest first', (x, y) => String(y.started_at || '').localeCompare(String(x.started_at || ''))], old: ['Oldest first', (x, y) => String(x.started_at || '').localeCompare(String(y.started_at || ''))],
          most: ['Most clips first', (x, y) => (y.clips || 0) - (x.clips || 0)], long: ['Most film first', (x, y) => (y.seconds || 0) - (x.seconds || 0)], short: ['Least film first', (x, y) => (x.seconds || 0) - (y.seconds || 0)] };
        const allShoots = (state.shoots || []).filter((x) => x.clips || x.photos);
        const sday = (x) => { const d = new Date(x.started_at); return Number.isNaN(+d) ? '' : `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
        const swords = (x) => { const d = new Date(x.started_at); return `${x.name} ${Number.isNaN(+d) ? '' : `${d.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })} ${d.toLocaleDateString(undefined, { month: 'short' })} ${sday(x)}`}`.toLowerCase(); };
        const sq = (k.sq || '').toLowerCase().split(/\s+/).filter(Boolean);
        const shoots = allShoots.filter((x) => sq.every((w) => swords(x).includes(w)) && (!k.from || (sday(x) && sday(x) >= k.from)) && (!k.to || (sday(x) && sday(x) <= k.to))).sort(SH[k.ssort][1]);
        const chosen = allShoots.filter((x) => k.sel.has(x.id));
        v.innerHTML = `<div class="head"><div class="t"><span class="eyebrow">Video editor</span><h1>Choose a video to edit</h1></div></div>
        <div class="ai-note">${ICON.spark}<span>Change the order of clips, where each one starts and how long it runs, the song, the format and the look. Rendering makes a new video; the original stays as it is.</span></div>
        ${state.stories.length ? `<div class="row-sw" style="gap:8px;flex-wrap:wrap"><input class="input" id="epQ" type="search" placeholder="Search by title or song…" value="${esc(k.q)}" style="flex:1;min-width:180px">
          <span style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><select class="input" id="epSort" style="width:auto" aria-label="Sort videos">${Object.entries(SORTS).map(([n, [l]]) => `<option value="${n}" ${k.sort === n ? 'selected' : ''}>${l}</option>`).join('')}</select>
          <select class="input" id="epSong" style="width:auto" aria-label="Song"><option value="">Any song</option>${songs.map((n) => `<option ${k.song === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>
          <select class="input" id="epMin" style="width:auto" aria-label="Number of clips">${[[0, 'Any number of clips'], [5, '5 clips or more'], [10, '10 or more'], [20, '20 or more'], [40, '40 or more']].map(([n, l]) => `<option value="${n}" ${k.min === n ? 'selected' : ''}>${l}</option>`).join('')}</select>
          <span class="dim" style="font-size:12.5px">${list.length} of ${state.stories.length}</span></span></div>
        <div class="stack">${list.map((s) => { const cover = (s.scenes || []).find((x) => x.cover)?.cover; return `<a class="card-detect ed-pick" href="#editor/${s.id}" aria-label="Edit ${esc(s.title)}"><div class="ed-thumb"><img src="/api/stories/${s.id}/thumbnail" alt="" loading="lazy" ${cover ? `data-alt="/api/clips/${cover}/thumb"` : ''} onerror="if(this.dataset.alt){this.src=this.dataset.alt;delete this.dataset.alt}else{this.remove()}"></div><div class="txt"><b>${esc(s.title)}</b><small>${fmtDur(s.duration)} · ${plural(s.clips, 'clip')} · ${esc(s.aspect || '16:9')}${s.made_of ? ` · ${{ video: 'video only', photos: 'photos only', both: 'video and photos' }[s.made_of]}` : ''}${(s.songs || []).length ? ` · ${esc(s.songs.join(', '))}` : ''}</small></div><span class="btn">Edit</span></a>`; }).join('') || '<div class="empty" style="border:0"><span>No video fits that search and those filters.</span></div>'}</div>`
          : '<div class="empty"><b>No videos yet</b><span>Build a video first on the Videos screen or from shoots below, then fine-tune it here.</span></div>'}
        ${allShoots.length ? `<div class="panel pad stack" style="gap:10px;margin-top:14px">
          <div class="row-sw" style="gap:8px;flex-wrap:wrap"><span><b style="font-weight:500">Or start a new video from shoots</b><small class="dim" style="display:block">Click a shoot to choose it. Shift-click takes every shoot in between, Ctrl-click (⌘ on a Mac) adds or removes one, and dragging one shoot onto another puts the two together. The video is cut from all of them in the order they were shot.</small></span>
            <select class="input" id="epSsort" style="width:auto" aria-label="Sort shoots">${Object.entries(SH).map(([n, [l]]) => `<option value="${n}" ${k.ssort === n ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
          <div class="row-sw" style="gap:8px;flex-wrap:wrap"><input class="input" id="epSq" type="search" placeholder="Search shoots by name or date: june 2025, saturday, 2025-06-14…" value="${esc(k.sq || '')}" style="flex:1;min-width:200px" aria-label="Search shoots by name or date">
            <span style="display:flex;gap:6px;flex-wrap:wrap;align-items:center"><label class="dim" style="font-size:12.5px;display:inline-flex;gap:5px;align-items:center">From <input class="input sm" type="date" id="epFrom" value="${esc(k.from || '')}" style="width:auto" aria-label="Shoots from this date on"></label><label class="dim" style="font-size:12.5px;display:inline-flex;gap:5px;align-items:center">to <input class="input sm" type="date" id="epTo" value="${esc(k.to || '')}" style="width:auto" aria-label="Shoots up to this date"></label>
            <button class="btn sm" id="epAllShown" ${shoots.length ? '' : 'disabled'} title="Chooses every shoot the search and dates show">Choose all ${shoots.length} shown</button><span class="dim" style="font-size:12.5px">${shoots.length} of ${allShoots.length}</span></span></div>
          <div class="ep-shoots">${shoots.length ? '' : '<span class="dim" style="font-size:12.5px">No shoot fits that search and those dates.</span>'}${shoots.map((x, i) => `<button type="button" class="ep-shoot ${k.sel.has(x.id) ? 'on' : ''}" data-shoot="${x.id}" data-i="${i}" draggable="true" aria-pressed="${k.sel.has(x.id)}"><b>${esc(x.name)}</b><small class="dim">${[x.clips ? plural(x.clips, 'clip') : '', x.seconds ? fmtDur(x.seconds) + ' of film' : '', x.photos ? plural(x.photos, 'photo') : ''].filter(Boolean).join(' · ')}</small></button>`).join('')}</div>
          <div class="row-sw" style="gap:8px;flex-wrap:wrap"><span class="dim" style="font-size:12.5px">${chosen.length ? `${plural(chosen.length, 'shoot')} chosen · ${plural(chosen.reduce((n, x) => n + (x.clips || 0), 0), 'clip')} · ${fmtDur(chosen.reduce((n, x) => n + (x.seconds || 0), 0))} of film` : 'No shoot chosen yet.'}</span>
            <span style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><label class="dim" style="font-size:12.5px;display:inline-flex;gap:5px;align-items:center"><input type="checkbox" id="epPhotos" ${k.photos ? 'checked' : ''}> photos too</label>
            <button class="btn sm ghost" id="epClear" ${chosen.length ? '' : 'disabled'}>Clear</button><button class="btn primary" id="epMake" ${chosen.length ? '' : 'disabled'}>Make one video from ${chosen.length > 1 ? `these ${chosen.length} shoots` : 'this shoot'}</button></span></div>
        </div>` : ''}`;
        const on = (id, ev, fn) => { const el = $(id); if (el) el[ev] = fn; };
        on('#epQ', 'oninput', (ev) => { k.q = ev.target.value; const at = ev.target.selectionStart; draw(); const q = $('#epQ'); q.focus(); q.setSelectionRange(at, at); });
        on('#epSort', 'onchange', (ev) => { k.sort = ev.target.value; draw(); });
        on('#epSong', 'onchange', (ev) => { k.song = ev.target.value; draw(); });
        on('#epMin', 'onchange', (ev) => { k.min = +ev.target.value; draw(); });
        on('#epSq', 'oninput', (ev) => { k.sq = ev.target.value; k.last = null; const at = ev.target.selectionStart; draw(); const q = $('#epSq'); q.focus(); q.setSelectionRange(at, at); });
        on('#epFrom', 'onchange', (ev) => { k.from = ev.target.value; k.last = null; draw(); });
        on('#epTo', 'onchange', (ev) => { k.to = ev.target.value; k.last = null; draw(); });
        on('#epAllShown', 'onclick', () => { shoots.forEach((x) => k.sel.add(x.id)); draw(); });
        on('#epSsort', 'onchange', (ev) => { k.ssort = ev.target.value; k.last = null; draw(); });
        on('#epPhotos', 'onchange', (ev) => { k.photos = ev.target.checked; });
        on('#epClear', 'onclick', () => { k.sel.clear(); k.last = null; draw(); });
        $$('.ep-shoot', v).forEach((b) => {
          const id = +b.dataset.shoot, i = +b.dataset.i;
          b.onclick = (ev) => {
            if (ev.shiftKey && k.last != null) { const [lo, hi] = [Math.min(k.last, i), Math.max(k.last, i)]; shoots.slice(lo, hi + 1).forEach((x) => k.sel.add(x.id)); }
            else if (k.sel.has(id)) k.sel.delete(id); else k.sel.add(id);
            k.last = i; draw();
          };
          b.ondragstart = (ev) => { ev.dataTransfer.setData('text/plain', String(id)); ev.dataTransfer.effectAllowed = 'link'; };
          b.ondragover = (ev) => { ev.preventDefault(); b.classList.add('over'); };
          b.ondragleave = () => b.classList.remove('over');
          b.ondrop = (ev) => { ev.preventDefault(); const from = +ev.dataTransfer.getData('text/plain'); if (from && from !== id) { k.sel.add(from); k.sel.add(id); k.last = i; } draw(); };
        });
        on('#epMake', 'onclick', async (ev) => {
          ev.target.disabled = true;
          try { await api('/shoots/story', { method: 'POST', body: { shoot_ids: [...k.sel], photos: k.photos } }); toast('Making the story. It appears here and on the Videos screen when it is done.'); pollJobs(true); k.sel.clear(); draw(); }
          catch (e) { toast(e.message); ev.target.disabled = false; }
        });
      };
      draw();
      return;
    }
    v.innerHTML = '<div class="empty">Loading the video…</div>';
    let d;
    try { d = await api(`/stories/${arg}/plan`); } catch (e) { v.innerHTML = `<div class="empty"><b>${esc(e.message)}</b><a class="btn" href="#editor">Back</a></div>`; return; }
    const plan = d.plan || {};
    const byId = Object.fromEntries(d.clips.map((c) => [c.id, c]));
    state.ed = {
      id: +arg, clips: d.clips, byId,
      segs: (plan.scenes || []).flatMap((sc) => sc.segments.map((s) => ({ clip_id: s.clip_id, start: +(s.start || 0).toFixed(2), length: +(s.length || 3).toFixed(2), speed: s.speed || 1, label: sc.label, words: s.words || [], pin: !!s.pin, mute: !!s.mute, dip: s.dip || 0, rise: s.rise || 0, tone: s.tone || null }))),
      span: Array.isArray(plan.window) ? plan.window : null, unrendered: !!plan.unrendered,
      track0: plan.track?.id || 0, offset0: plan.track?.offset ?? (plan.tracks || [])[0]?.offset ?? null,
      title: plan.title || d.story.title, track_id: plan.track?.id || 0,
      fps: plan.render?.fps || null, aspect: plan.render?.aspect || '16:9', look: plan.render?.look || '', bars: !!plan.render?.bars, even: !!plan.render?.even, sync: plan.sync || 'off',
      camera_sound: plan.render?.camera_sound !== false, shutter: !!plan.render?.shutter, sel: 0,
      photo_style: ['card', 'full'].includes(plan.render?.photo_style) ? plan.render.photo_style : state.status?.config?.photo_style === 'full' ? 'full' : 'card',
      music_in: plan.render?.music_in || 'quick', music_out: plan.render?.music_out || 'soft', songs: (plan.tracks || []).length > 1 ? 'several' : 'one',
      sfx: (plan.sfx || []).map((x) => ({ key: x.key, at: x.at, length: x.length, volume: x.volume })), sfx_auto: false,
      manySongs: new Set((plan.tracks || []).map((x) => x.id)).size > 1,
      outro: (plan.scenes || []).some((sc) => sc.segments.some((s) => (s.words || []).some((w) => w.role === 'credits'))),
    };
    if (plan.work?.state?.segs?.length) {        // changes saved in the editor and not rendered yet: they come back
      const w = plan.work.state;
      for (const k of WORK_KEYS) if (k in w) state.ed[k] = w[k];
      state.ed.segs = state.ed.segs.filter((s) => byId[s.clip_id]);
      state.ed.workAt = plan.work.saved_at;
      setTimeout(() => toast(`Your changes from ${new Date(plan.work.saved_at).toLocaleString(undefined, { weekday: 'short', hour: 'numeric', minute: '2-digit' })} are back: ${plural(state.ed.segs.length, 'shot')}, not rendered yet. “Discard changes” beside Saved goes back to the ${plan.unrendered ? 'clips as first laid out' : 'video as rendered'}.`), 600);
    }
    state.ed.savedKey = workKey(state.ed);
    state.ed.lib = (await api('/sfx').catch(() => ({ sounds: [] }))).sounds;
    if (location.hash.endsWith('/cut')) { const e0 = state.ed; e0.cut = { open: true, cuts: [], total: Math.max(5, Math.round(e0.segs.reduce((a, s) => a + s.length, 0))), at: 0 }; await cutSong(e0); }
    drawEditor();
  };

  const moreList = (e, show) => (e.more?.clips || []).filter((c) => (!e.more.hideUsed || !e.segs.some((s) => s.clip_id === c.id))
    && (!show || (show === 'video' || show === 'photo' ? c.kind === show : (!c.sort || c.sort === 'unknown' ? 'camera' : c.sort) === show)));

  // ---- cut to the song, in the editor: play it, tap the cuts, and the app fills them with footage
  const cutAudio = new Audio(); cutAudio.preload = 'auto';
  const player = createEditorPlayer({ $, $$, fmtDur });
  const { playAll, stopAll } = player;
  window.addEventListener('hashchange', stopAll);
  // the song never plays on by itself: another video starting, the window hidden, or Space pauses it with the picture
  document.addEventListener('play', (ev) => { if (ev.target instanceof HTMLVideoElement && !ev.target.closest('#edAll') && $('#edAll')) stopAll(); if (ev.target instanceof HTMLVideoElement && !ev.target.closest('#edAll')) cutStop(); }, true);
  document.addEventListener('visibilitychange', () => { if (document.hidden && player.isPlaying() && !$('#edAll.paused')) player.togglePause(); });
  addEventListener('keydown', (ev) => {
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) || ev.target.isContentEditable || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === ' ' && player.isPlaying() && $('#edAll') && !/^(BUTTON|VIDEO)$/.test(ev.target.tagName)) { ev.preventDefault(); player.togglePause(); return; }
    if (!$('#v-editor')?.offsetParent || $('.modal-bg') || $('#edAll')) return;
    const vid = $('#edVid');
    if (!vid) return;
    const k = ev.key.toLowerCase();
    if (k === 'i' && $('#edIn')) { ev.preventDefault(); $('#edIn').click(); }
    else if (k === 'o' && $('#edOut')) { ev.preventDefault(); $('#edOut').click(); }
    else if (k === 'j') { ev.preventDefault(); vid.currentTime = Math.max(0, vid.currentTime - 2); }
    else if (k === 'k') { ev.preventDefault(); vid.pause(); }
    else if (k === 'l') { ev.preventDefault(); vid.paused ? vid.play().catch(() => {}) : (vid.currentTime = Math.min(vid.duration || vid.currentTime + 2, vid.currentTime + 2)); }
  });
  let cutTick = 0;
  const cutStop = () => { cutAudio.pause(); cancelAnimationFrame(cutTick); const b = $('#ecPlay'); if (b) b.textContent = '▶ Play the song'; };
  const cutAt = () => { const c = state.ed?.cut; return c ? Math.max(0, Math.min(c.total, cutAudio.currentTime - (c.offset || 0))) : 0; };
  function cutPaint() {
    const c = state.ed?.cut, tl = $('#ecTl');
    if (!c || !tl) return;
    $('#ecCuts').innerHTML = c.cuts.map((x, i) => `<button class="st-cut ${x.kind ? 'k-' + x.kind : ''}" data-ec="${i}" style="left:${(x.t / c.total) * 100}%" title="Cut at ${clock(x.t)}${x.kind ? ' · then a ' + x.kind + ' shot' : ''} · click to remove"></button>`).join('');
    $$('[data-ec]', tl).forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); c.cuts.splice(+b.dataset.ec, 1); cutPaint(); }));
    $('#ecSay').textContent = `${plural(c.cuts.length, 'cut')} · ${plural(c.cuts.length + 1, 'shot')} · ${fmtDur(c.total)}`;
    $('#ecHead').style.left = `${(c.at / c.total) * 100}%`;
    $('#ecFill').disabled = false;
  }
  function cutAdd() {
    const c = state.ed?.cut; if (!c) return;
    const t = +(cutAudio.paused ? c.at : cutAt()).toFixed(2);
    if (t < 0.5 || t > c.total - 0.5 || c.cuts.some((x) => Math.abs(x.t - t) < 0.3)) return;
    c.cuts.push({ t, kind: $('#ecNext')?.value || null }); c.cuts.sort((a, b) => a.t - b.t); cutPaint();
  }
  async function cutSong(e) {
    const c = e.cut;
    if (!e.track_id) return;
    if (c.song !== e.track_id) {
      c.song = e.track_id;
      c.offset = e.track0 === e.track_id && e.offset0 != null ? e.offset0 : (await api(`/music/${e.track_id}/part?seconds=${Math.round(c.total)}`).catch(() => ({ offset: 0 }))).offset;
      cutAudio.src = `/api/music/${e.track_id}/audio`;
    }
  }
  function cutHtml(e) {
    const c = e.cut;
    if (!c?.open) return `<div class="row-sw"><span class="dim" style="font-size:12.5px">Play the song and tap where each cut goes; the app fills the cuts with footage.</span><button class="btn" id="ecOpen">Cut to the song…</button></div>`;
    const t = state.tracks.find((x) => x.id === e.track_id);
    return `<div class="panel pad stack ec" id="ecBox">
      <div class="row-sw" style="flex-wrap:wrap;gap:8px"><span><b style="font-weight:600">Cut to the song</b> <span class="dim" style="font-size:12.5px">${t ? `♪ ${esc(t.title)}${t.bpm ? ` · ${Math.round(t.bpm)} BPM` : ''}` : 'Choose a song on the right first'}</span></span><button class="btn ghost sm" id="ecClose">Close</button></div>
      ${t ? `<div class="st-bar"><button class="btn primary" id="ecPlay">▶ Play the song</button><button class="btn" id="ecCut" title="Or press Enter while it plays">✂ Cut here <kbd>Enter</kbd></button>
        <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center">Next shot from<select class="input sm" id="ecNext" style="width:auto"><option value="">anything</option><option value="drone">the drone</option><option value="camera">the camera</option><option value="phone">the phone</option><option value="action">the action camera</option></select></label>
        <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center">On the beat<select class="input sm" id="ecBeat" style="width:auto" ${t.bpm ? '' : 'disabled'}><option value="">place cuts…</option><option value="4">every 4 beats</option><option value="8">every 8 beats</option><option value="16">every 16 beats</option></select></label>
        <button class="btn sm" id="ecWhole" title="The song from its first second to its last, and the video as long as the song">Whole song</button>
        ${(t.marks || []).length ? `<button class="btn sm" id="ecMarks" title="Puts a cut on every mark you tapped on this song in the Music library">Use my ${plural(t.marks.length, 'mark')}</button>` : ''}
        <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center">Length<input class="input sm mono" id="ecTotal" type="number" min="5" max="1800" step="1" value="${Math.round(c.total)}" style="width:76px"> s</label>
        <button class="btn ghost sm" id="ecUndo">Undo</button><button class="btn ghost sm" id="ecClear">Clear</button></div>
      <div class="st-tl" id="ecTl" tabindex="0" title="Click to move the playhead. Click a cut to remove it."><div id="ecCuts"></div><div class="st-ph" id="ecHead"></div></div>
      <div class="row-sw" style="flex-wrap:wrap;gap:8px"><span class="mono dim" id="ecSay" style="font-size:12px"></span>
        <span style="display:flex;gap:8px;align-items:center"><span class="dim" style="font-size:12px">Uses this video’s clips at their good moments; brings in more from around that time if there are more shots than clips.</span><button class="btn primary" id="ecFill">Fill the cuts with footage</button></span></div>
      ${c.notes?.length ? `<div class="dim" style="font-size:12.5px">${c.notes.map(esc).join(' · ')}. Check the list below, then <b>Render</b>.</div>` : ''}` : ''}</div>`;
  }
  function cutWire(e) {
    if ($('#ecOpen')) $('#ecOpen').onclick = async () => { e.cut = e.cut || { cuts: [], total: Math.max(5, Math.round(e.segs.reduce((a, s) => a + s.length, 0))), at: 0 }; e.cut.open = true; await cutSong(e); drawEditor(); };
    const c = e.cut;
    if (!c?.open || !$('#ecBox')) return;
    $('#ecClose').onclick = () => { c.open = false; cutStop(); drawEditor(); };
    if (!$('#ecPlay')) return;
    cutSong(e);
    const tick = () => { c.at = cutAt(); const h = $('#ecHead'); if (h) h.style.left = `${(c.at / c.total) * 100}%`; if (c.at >= c.total - 0.02 || cutAudio.ended) { cutStop(); return; } cutTick = requestAnimationFrame(tick); };
    $('#ecPlay').onclick = async () => {
      if (!cutAudio.paused) { cutStop(); return; }
      await cutSong(e);
      if (c.at >= c.total - 0.1) c.at = 0;
      cutAudio.currentTime = (c.offset || 0) + c.at;
      try { await cutAudio.play(); } catch { toast('The song could not be played here'); return; }
      $('#ecPlay').textContent = '❚❚ Pause'; cutTick = requestAnimationFrame(tick);
    };
    $('#ecCut').onclick = cutAdd;
    $('#ecUndo').onclick = () => { c.cuts.pop(); cutPaint(); };
    $('#ecClear').onclick = () => { c.cuts = []; cutPaint(); };
    $('#ecTotal').onchange = (ev) => { c.total = Math.max(5, Math.min(1800, +ev.target.value || c.total)); c.cuts = c.cuts.filter((x) => x.t < c.total - 0.5); c.at = Math.min(c.at, c.total); cutPaint(); };
    $('#ecWhole').onclick = () => {
      const t = state.tracks.find((x) => x.id === e.track_id); if (!t) return;
      cutStop(); c.offset = 0; c.at = 0; c.total = Math.max(5, Math.min(1800, Math.round(t.duration || c.total)));
      toast(`The whole song: ${Math.floor(c.total / 60)}:${String(c.total % 60).padStart(2, '0')}. Mark the cuts, then fill them with footage.`); drawEditor();
    };
    if ($('#ecMarks')) $('#ecMarks').onclick = () => {
      const t = state.tracks.find((x) => x.id === e.track_id); let added = 0;
      for (const m of t?.marks || []) { const x = +(m - (c.offset || 0)).toFixed(2); if (x > 0.5 && x < c.total - 0.5 && !c.cuts.some((y) => Math.abs(y.t - x) < 0.3)) { c.cuts.push({ t: x, kind: null }); added++; } }
      c.cuts.sort((a, b) => a.t - b.t); toast(added ? `${plural(added, 'cut')} placed on your marks` : 'Your marks are already here, or fall outside the part of the song that plays (try Whole song first)'); cutPaint();
    };
    $('#ecBeat').onchange = (ev) => {
      const n = +ev.target.value, t = state.tracks.find((x) => x.id === e.track_id); ev.target.value = '';
      if (!n || !t?.bpm) return;
      const step = (60 / t.bpm) * n; c.cuts = [];
      for (let x = step; x < c.total - 0.5; x += step) c.cuts.push({ t: +x.toFixed(2), kind: null });
      cutPaint();
    };
    $('#ecTl').onclick = (ev) => { const r = ev.currentTarget.getBoundingClientRect(); c.at = Math.max(0, Math.min(c.total, ((ev.clientX - r.left) / r.width) * c.total)); if (!cutAudio.paused) cutAudio.currentTime = (c.offset || 0) + c.at; cutPaint(); };
    $('#ecFill').onclick = async (ev) => {
      ev.target.disabled = true; cutStop();
      try {
        const r = await api(`/stories/${e.id}/cuts`, { method: 'POST', body: { cuts: c.cuts, total: c.total, track_id: e.track_id, offset: c.offset } });
        for (const cl of r.clips) if (!e.byId[cl.id]) { e.byId[cl.id] = cl; e.clips.push(cl); }
        e.segs = r.segments.map((s) => ({ clip_id: s.clip_id, start: +(+s.start).toFixed(2), length: +(+s.length).toFixed(2), speed: s.speed || 1, label: s.label || '' }));
        e.sel = 0; e.sync = 'off'; e.lane = { track_id: e.track_id, offset: r.offset ?? c.offset, total: r.total }; c.notes = r.notes;
        toast(`${plural(e.segs.length, 'shot')} set on your cuts${r.added.length ? `, with ${plural(r.added.length, 'more clip')} from around that time` : ''}. Check them, then render.`);
        drawEditor();
      } catch (err) { toast(err.message); ev.target.disabled = false; }
    };
    cutPaint();
  }
  addEventListener('keydown', (ev) => {
    if (ev.key !== 'Enter' || !$('#ecBox') || !$('#v-editor')?.offsetParent || /INPUT|TEXTAREA/.test(ev.target.tagName) || (/BUTTON|A|SELECT/.test(ev.target.tagName) && !ev.target.closest('#ecBox')) || $('.modal-bg')) return;
    ev.preventDefault(); cutAdd();   // also when Play still has the focus: Enter cuts, it does not pause
  });
  addEventListener('hashchange', () => { if (!location.hash.startsWith('#editor/')) cutStop(); });

  // A new cut from Extend / shorten or Regenerate comes onto the timeline shot by shot, so you see it being made.
  // Nothing is written: Render does that.
  const takeDraft = async (e, d) => {
    const plan = d.plan || {};
    for (const c of d.clips || []) if (!e.byId[c.id]) { e.byId[c.id] = c; e.clips.push(c); }
    const next = (plan.scenes || []).flatMap((sc) => sc.segments.map((s) => ({ clip_id: s.clip_id, start: +(+s.start || 0).toFixed(2), length: +(+s.length || 3).toFixed(2), speed: s.speed || 1, label: sc.label, words: (s.words || []).filter((w) => w.role !== 'credits') })));
    const pins = e.segs.map((s, i) => [s, i]).filter(([s]) => s.pin);
    for (const [pn, i] of pins) {    // a pinned shot stays as you set it; one the new cut left out goes back in
      const k = next.findIndex((s) => s.clip_id === pn.clip_id);
      if (k >= 0) next[k] = { ...pn }; else next.splice(Math.min(next.length, Math.round((i / Math.max(1, e.segs.length)) * next.length)), 0, { ...pn });
    }
    const had = new Set(e.segs.map((s) => `${s.clip_id}@${s.start.toFixed(1)}`));
    const fresh = next.filter((s) => !had.has(`${s.clip_id}@${s.start.toFixed(1)}`)).length;
    e.lane = null; e.sel = 0; e.draft = (plan.notes || []).slice(0, 6); e.noHist = true; e.segs = [];
    const step = Math.max(1, Math.ceil(next.length / 30));
    for (let i = 0; i < next.length; i += step) {
      if (state.ed !== e || !location.hash.startsWith('#editor/')) { e.noHist = false; return; }
      e.segs = next.slice(0, i + step); e.sel = Math.min(e.segs.length - 1, i + step - 1);
      drawEditor();
      await new Promise((r) => setTimeout(r, 45));
    }
    e.segs = next; e.sel = 0; e.noHist = false; drawEditor();
    const secs = next.reduce((a, s) => a + s.length, 0);
    toast(`The timeline now runs ${Math.floor(secs / 60)}:${String(Math.round(secs % 60)).padStart(2, '0')} with ${plural(next.length, 'shot')}${fresh ? `, ${fresh} of them new or moved` : ''}. Play it, change it, then press Render.`);
  };

  // Cut the shots to the song. With `use` ({a, b} seconds of the song) the video is fitted to that stretch: more scenes
  // are brought in first when it is longer than the video, and the shots are retimed onto it.
  async function recut(e, use) {
    try {
      const cur = e.segs.reduce((x, q) => x + q.length, 0), n0 = e.segs.length;
      let grew = 0;
      if (use && cur > 0 && n0 && use.b - use.a > cur * 1.1) grew = winFiner(e, Math.round(n0 * ((use.b - use.a) / cur - 1)), true);
      const r = await api(`/stories/${e.id}/refit`, { method: 'POST', body: { segments: editBody(e).segments, track_id: e.track_id, level: edLevel() || null, fps: outFps(e), variation: e.vary || 0, ...(use ? { offset: use.a, total: use.b - use.a } : {}) } });
      const labels = Object.fromEntries(e.segs.map((q) => [q.clip_id, q.label]));
      e.segs = r.segments.map((q) => ({ clip_id: q.clip_id, start: +(+q.start).toFixed(2), length: +(+q.length).toFixed(2), speed: q.speed || 1, label: labels[q.clip_id] || '', words: q.words || [], pin: !!q.pin, ...(q.mute ? { mute: true } : {}), dip: q.dip || 0, rise: q.rise || 0, tone: q.tone || null }));
      e.sel = 0; e.sync = 'off'; e.lane = { track_id: e.track_id, offset: r.offset, total: r.total }; e.cutFor = e.track_id; e.draft = r.notes; e.songUse = null;
      drawEditor();
      const tight = r.notes.find((x) => x.startsWith('You have'));
      const thin = use && n0 && (use.b - use.a) / Math.max(1, n0 + grew) > (cur / n0) * 1.6;
      const bal = r.notes.filter((x) => /^(The balance|No clip is chopped|\d+ photos brought|\d+ held shots)/.test(x)).join('. ');
      toast(`${r.notes[0]}. ${bal ? `${bal}. ` : ''}${use ? `The video now takes ${fmtDur(r.offset)} to ${fmtDur(r.offset + r.total)} of the song. ` : ''}${grew ? `${plural(grew, 'more scene')} brought in to fill it. ` : ''}${plural(e.segs.length, 'shot')}, ${fmtDur(r.total)}. ${thin ? 'There was not enough unused footage to fill that much song, so shots are held longer or repeat as quick cuts: drag the song bar shorter, or reach further on the time bar and try again.' : tight ? tight + '.' : 'Play the whole edit to hear it, then render.'} Undo puts the old cuts back.`);
    } catch (err) { toast(err.message); drawEditor(); }
  }
  // The whole song as a bar, with a box over the part the video takes: drag the box to start elsewhere, an end to take more or less.
  const songLane = (e, total) => {
    const t = state.tracks.find((x) => x.id === e.track_id);
    if (!t || !(t.duration > 10) || e.manySongs || !total) return '';
    const use = e.songUse && e.songUse.track_id === e.track_id ? e.songUse : null;
    const a = use ? use.a : Math.max(0, Math.min(songAt(e), t.duration - 5)), b = use ? use.b : Math.min(t.duration, a + total);
    const whole = a < 0.5 && b > t.duration - 0.5;
    return `<div class="ed-lane-head"><span class="dim">Song <b>“${esc(t.title)}”</b>, ${fmtDur(t.duration)} · the video takes <b id="edLaneSay">${whole ? 'all of it' : `${fmtDur(a)} to ${fmtDur(b)} (${fmtDur(b - a)})`}</b>${use ? ' · not cut yet: press “Cut to the new song”, or drag the box' : ''}</span>${whole && !use ? '' : `<button class="btn ghost sm" id="edLaneAll" title="Fits the video to the song from its first beat to its end. More scenes are brought in to fill it.">Use the whole song</button>`}</div>
      <div class="ed-win-bar ed-lane" id="edLane" data-dur="${t.duration}" title="The part of the song the video uses. Drag the box to move it, or an end to take more or less.">${(t.sections || []).map((x) => `<em style="left:${(x.start / t.duration) * 100}%;width:${((x.end - x.start) / t.duration) * 100}%;background:rgba(232,176,74,${(0.1 + 0.45 * Math.min(1, x.energy || 0)).toFixed(2)})">${esc(x.name)}</em>`).join('')}
        <div class="ed-win-sel ${use ? 'wait' : ''}" id="edLaneSel" data-a="${a}" data-b="${b}" style="left:${(a / t.duration) * 100}%;width:${Math.max(0.6, ((b - a) / t.duration) * 100)}%"><span class="h l" data-lh="0" aria-label="Where in the song the video starts"></span><span class="h r" data-lh="1" aria-label="Where in the song the video ends"></span></div></div>`;
  };
  // The song under the shots: its sections by name and a tick on every bar, lined up with the video's time.
  const songRuler = (e, total) => {
    const t = state.tracks.find((x) => x.id === e.track_id);
    if (!t || !total || e.manySongs) return '';
    const off = +(e.lane?.offset ?? (e.track_id === e.track0 ? e.offset0 : 0) ?? 0);
    const parts = (t.sections || []).map((x) => ({ n: x.name, a: (x.start - off) / total, b: (x.end - off) / total, e: x.energy || 0 })).filter((x) => x.b > 0 && x.a < 1);
    const bar = t.bpm ? ((240 / t.bpm) / total) * 100 : 0;
    return `<div class="ed-song" title="“${esc(t.title)}” under this cut: its sections, and a tick on every bar (four beats). Brighter sections are louder.">${parts.map((x) => `<span style="left:${Math.max(0, x.a) * 100}%;width:${(Math.min(1, x.b) - Math.max(0, x.a)) * 100}%;background:rgba(232,176,74,${(0.12 + 0.6 * Math.min(1, x.e)).toFixed(2)})">${esc(x.n)}</span>`).join('')}</div>
      ${bar ? `<div class="ed-bars" style="background-size:${bar.toFixed(3)}% 100%"></div>` : ''}`;
  };
  // In plain words: how good the clip is, what the app saw in it, and what job the shot does in this cut.
  const whyShot = (e, c, i) => {
    if (!c) return 'The clip is missing.';
    const job = i === 0 ? 'It opens the video.' : i === e.segs.length - 1 ? 'It closes the video.' : '';
    const again = e.segs.filter((x) => x.clip_id === c.id).length > 1 ? 'Another good moment of a clip used more than once.' : '';
    const verdict = { keep: 'a keeper', review: 'a close call', reject: 'rejected' }[c.final || c.verdict] || '';
    return `<b style="font-weight:500">${c.score != null ? `Score ${Math.round(c.score)}` : 'Not scored'}${verdict ? `, ${verdict}` : ''}.</b> ${esc((c.reasons || []).join('. '))}${(c.reasons || []).length ? '.' : ''} ${job} ${again}`;
  };
  // ---- sound effects stay with the shot they are on: when shots before it are trimmed, moved or taken out, the
  // effect moves with its shot; when its shot is taken out, it goes too; nothing is left after the end of the video.
  function fxFollow(e) {
    const lay = []; let t = 0;
    for (const s of e.segs) { lay.push([s, t, s.length]); t += s.length; }
    const old = e.fxLay, before = (e.sfx || []).length;
    let went = 0, cut = 0;
    if (old && before && lay.some(([s]) => old.some(([q]) => q === s))) {      // the same shots, changed: each effect follows its own
      e.sfx = e.sfx.filter((x) => {
        // a whoosh leads into the shot that starts just after it; anything else belongs to the shot it plays over
        const o = old.find(([, a]) => a > x.at + 1e-6 && a - x.at <= 0.6) || old.find(([, a, l]) => x.at >= a - 1e-6 && x.at < a + l - 1e-6);
        if (!o) return true;
        const n = lay.find(([s]) => s === o[0]);
        if (!n) { went += 1; return false; }
        x.at = +Math.max(0, n[1] + Math.min(x.at - o[1], Math.max(0, n[2] - 0.05))).toFixed(2);
        return true;
      });
    }
    if (e.sfx) {
      const n0 = e.sfx.length;
      e.sfx = e.sfx.filter((x) => x.at < t - 0.05);      // after the end: gone
      cut = n0 - e.sfx.length;
      for (const x of e.sfx) if (x.length) x.length = +Math.max(0.5, Math.min(x.length, t - x.at)).toFixed(2);       // atmosphere stops at the end
    }
    e.fxLay = lay;
    if (old && (went || cut)) setTimeout(() => toast(`${plural(went + cut, 'sound effect')} taken out with ${went && cut ? 'their shots and the end of the video' : went ? (went === 1 ? 'the shot it was on' : 'the shots they were on') : 'the end of the video, which is now earlier'}. Undo brings the shots back; add effects again under Sound effects.`), 50);
  }
  // ---- every change is saved as it is made (not rendered): the shots, the song and the settings
  const WORK_KEYS = ['segs', 'title', 'track_id', 'lane', 'songUse', 'span', 'aspect', 'fps', 'look', 'bars', 'even', 'sync', 'camera_sound', 'shutter', 'photo_style', 'music_in', 'music_out', 'sfx', 'outro', 'vary', 'cutFor', 'zoom'];
  const workOf = (e) => Object.fromEntries(WORK_KEYS.filter((k) => e[k] !== undefined).map((k) => [k, k === 'segs' ? e.segs.map(({ fresh, intro, added, sprinkle, ...s }) => s) : e[k]]));
  const workKey = (e) => JSON.stringify(workOf(e));
  let workTimer = 0;
  function workSay(e) {
    const el = $('#edSaved');
    if (!el) return;
    const at = e.workAt ? new Date(e.workAt).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) : '';
    el.innerHTML = e.saving ? 'Saving…' : e.saveErr ? `<span style="color:#e5484d">Not saved: ${esc(e.saveErr)}</span>` : e.workAt ? `✓ Saved ${at} · not rendered <button class="btn ghost sm" id="edDiscard" title="Forgets the saved changes and opens the video as it was ${e.unrendered ? 'first laid out' : 'last rendered'}">Discard changes</button>` : e.unrendered ? 'Laid out, not rendered yet: your changes save as you make them' : '✓ Nothing changed since the last render';
    const d = $('#edDiscard'); if (d) d.onclick = async () => { if (!confirm('Forget every change since the last render?')) return; clearTimeout(workTimer); e.discarding = true; await api(`/stories/${e.id}/work`, { method: 'DELETE' }).catch(() => {}); const st = state.stories?.find((x) => x.id === e.id); if (st) st.work_at = null; render.editor(String(e.id)); };
  }
  async function workSave(e, now = false) {
    clearTimeout(workTimer);
    const go = async () => {
      if (state.ed !== e || e.discarding) return;
      const key = workKey(e);
      if (key === e.savedKey) return;
      e.saving = true; workSay(e);
      try { const r = await api(`/stories/${e.id}/work`, { method: 'PUT', body: { state: workOf(e) } }); e.savedKey = key; e.workAt = r.saved_at; e.saveErr = ''; const st = state.stories?.find((x) => x.id === e.id); if (st) st.work_at = r.saved_at; }
      catch (err) { e.saveErr = err.message; }
      e.saving = false; workSay(e);
    };
    if (now) await go(); else workTimer = setTimeout(go, 900);
  }
  addEventListener('hashchange', () => { const e = state.ed; if (e && !location.hash.startsWith(`#editor/${e.id}`) && workKey(e) !== e.savedKey && !e.discarding) fetch(`/api/stories/${e.id}/work`, { method: 'PUT', keepalive: true, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ state: workOf(e) }) }); });
  addEventListener('beforeunload', () => { const e = state.ed; if (e && location.hash.startsWith(`#editor/${e.id}`) && workKey(e) !== e.savedKey && !e.discarding) fetch(`/api/stories/${e.id}/work`, { method: 'PUT', keepalive: true, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ state: workOf(e) }) }); });
  const editBody = (e) => ({ title: e.title, segments: e.segs.map(({ clip_id, start, length, speed, words, pin, mute, dip, rise, tone }) => ({ clip_id, start, length, speed: speed || 1, words: (words || []).filter((w) => w.text), pin: !!pin, mute: !!mute, dip: dip || 0, rise: rise || 0, tone: tone || null })), track_id: e.track_id || null, music: e.lane && e.lane.track_id === e.track_id && e.sync === 'off' ? [{ start: 0, end: e.segs.reduce((a, s) => a + s.length, 0), track_id: e.track_id, offset: e.lane.offset }] : null, aspect: e.aspect, fps: e.fps || null, look: e.look || null, bars: !!e.bars, even: !!e.even, title_auto: !!e.title_auto, outro: !!e.outro, sync: e.track_id ? e.sync : 'off', camera_sound: e.camera_sound, shutter: e.shutter, photo_style: e.photo_style || 'card', songs: e.songs, music_in: e.music_in, music_out: e.music_out, sfx: e.sfx, sfx_auto: e.sfx_auto });
  // ---- the time the footage comes from: a bar over the shots. Its two ends are dragged to reach further back or
  // forward (hours, days, months); More scenes brings in shots from inside it, each where it belongs in time.
  const DAY = 864e5;
  const tOf = (c) => (c && c.recorded_at ? +new Date(c.recorded_at) : NaN);
  const ymd = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
  const winSay = (a, b) => {
    const o = b - a > 300 * DAY ? { month: 'short', day: 'numeric', year: 'numeric' } : { month: 'short', day: 'numeric' };
    const x = new Date(a).toLocaleDateString(undefined, o), y = new Date(b).toLocaleDateString(undefined, o);
    const span = b - a < 36 * 36e5 ? `${Math.max(1, Math.round((b - a) / 36e5))} hours` : b - a < 60 * DAY ? `${Math.round((b - a) / DAY)} days` : `${Math.round((b - a) / (30.4 * DAY))} months`;
    return `${x === y ? x : `${x} to ${y}`} · ${span}`;
  };
  const winView = (a, b) => { const pad = Math.max(DAY, (b - a) * 0.6); return [a - pad, b + pad]; };
  async function winLoad(e) {
    const w = e.win, turn = (w.turn = (w.turn || 0) + 1);
    w.loading = true;
    try { const r = await api(`/stories/${e.id}/nearby?since=${ymd(w.view[0])}&until=${ymd(w.view[1])}&limit=3000`); if (w.turn === turn) { w.clips = r.clips; w.total = r.total; } }
    catch (err) { if (w.turn === turn) w.clips = w.clips || []; }
    if (w.turn === turn) { w.loading = false; if (state.ed === e && location.hash.startsWith('#editor/')) drawEditor(); }
  }
  function winStart(e) {
    const ts = e.segs.map((s) => tOf(e.byId[s.clip_id])).filter(Number.isFinite);
    if (e.span) { const a = +new Date(`${e.span[0]}T00:00`), b = +new Date(`${e.span[1]}T23:59:59`); if (b > a) { e.win = { sel: [a, b], view: winView(a, b), clips: [] }; winLoad(e); return; } }      // the days the video was asked for
    if (!ts.length) { e.win = { none: true }; return; }
    const a = Math.min(...ts) - 36e5, b = Math.max(...ts) + 36e5;
    e.win = { sel: [a, b], view: winView(a, b), clips: [] };
    winLoad(e);
  }
  const winIn = (e) => (e.win?.clips || []).filter((c) => { const t = tOf(c); return t >= e.win.sel[0] && t <= e.win.sel[1]; });
  // What More scenes may bring in: video clips unless told otherwise, photos only when switched on. Remembered.
  // How the cuts are laid on the song: the song's own musicality unless another is chosen. Remembered.
  const ED_LEVELS = [['layers', 'Instruments and phrases'], ['song', 'The song’s loudness'], ['calm', 'Calm'], ['balanced', 'Balanced'], ['lively', 'Lively'], ['', 'Closest to my cuts']];
  const edLevel = () => { const v = localStorage.getItem('iss.edLevel'); return ED_LEVELS.some(([k]) => k === v) ? v : 'layers'; };
  // A photo intro: photos alone for the sixteen counts of the song that lead into its first drop, cut to its beat; the
  // video's own first shot then lands on the drop. A song with no drop: the sixteen counts before the first shot.
  async function photoIntro(e, kind = 'photo', air = false) {
    const what = (air || airOnly() ? 'aerial ' : '') + (kind === 'photo' ? 'photo' : 'video clip');
    const had = e.segs.filter((s) => s.intro);
    if (had.length) {
      e.segs = e.segs.filter((s) => !s.intro); if (e.introWas) { e.lane = e.introWas.lane; e.sync = e.introWas.sync; } e.introWas = null; e.sel = 0; drawEditor();
      toast('The intro is out, and the song starts where it did before.'); return;
    }
    if (!e.track_id) { toast('Choose a song first: the intro is cut to its beat.'); return; }
    const w = e.win, used = new Set(e.segs.map((s) => s.clip_id));
    const ok = (c) => c.kind === kind && c.usable && c.final !== 'reject' && !used.has(c.id) && airOk(c, air);
    let pool = thinPhotos(e, winIn(e).filter(ok));
    if (pool.length < 5) pool = thinPhotos(e, (w?.clips || []).filter(ok));
    if (!pool.length) { toast(`No ${what}s from around this time that are not already in the video. Drag an end of the time bar, or press Wider, to reach more.`); return; }
    const offset = e.lane && e.lane.track_id === e.track_id ? e.lane.offset : e.track_id === e.track0 ? e.offset0 || 0 : 0;
    const r = await api(`/stories/${e.id}/intro`, { method: 'POST', body: { track_id: e.track_id, offset, drop: true } });
    let lens = r.lengths.slice();
    while (lens.length > pool.length && lens.length > 1) { let k = 0; for (let j = 1; j < lens.length - 1; j += 1) if (lens[j] + lens[j + 1] < lens[k] + lens[k + 1] - 1e-6) k = j; lens.splice(k, 2, lens[k] + lens[k + 1]); }   // fewer than the cuts: the two shortest neighbours share one, so the holds stay even
    pool.sort((x, y) => tOf(x) - tOf(y));
    const n = lens.length;
    const got = Array.from({ length: n }, (_, k) => pool.slice(Math.floor((k * pool.length) / n), Math.floor(((k + 1) * pool.length) / n)).sort((x, y) => (y.score || 0) - (x.score || 0))[0]).filter(Boolean);
    for (const c of got) { e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c); }
    const total = e.segs.reduce((a, s) => a + s.length, 0) + lens.reduce((a, x) => a + x, 0);
    e.introWas = { lane: e.lane, sync: e.sync };
    e.segs.unshift(...got.map((c, k) => ({ clip_id: c.id, start: clipIn(c, lens[k]), length: +lens[k].toFixed(2), label: 'Intro', intro: true, fresh: true, ...(kind === 'video' ? { mute: true } : {}) })));
    e.lane = { track_id: e.track_id, offset: r.offset, total }; e.sync = 'off'; e.cutFor = e.track_id; e.sel = 0;
    drawEditor();
    toast(`${plural(got.length, what)} open the video over sixteen counts at ${Math.round(r.bpm)} BPM: held at first, quicker toward the end. ${r.to === 'drop' ? `They are the sixteen counts before the song’s first drop (${fmtDur(r.drop)} into it), so your first shot now lands on the drop. The song moved under the rest of the video: press Cut to the beat if you want those cuts laid on it again.` : r.before ? 'The song now starts sixteen counts sooner, so every cut after it is where it was on the song.' : 'This song has no sixteen counts before where the video starts, so the rest moved back by exactly sixteen counts and stays on the beat.'} Press the button again to take it out.`);
  }
  // ---- photos where they work best: before a drop, over a breakdown, at the end, at a new day, between the shots
  const PH_WAYS = [['', '+ Add photos…'], ['intro', 'Intro: the 16 counts before the first drop'], ['drops', 'A burst into each drop'], ['breaks', 'Held over each breakdown'], ['outro', 'Outro: after the last shot'], ['days', 'One at the start of each new day'], ['between', 'Between the shots, where they were taken'], ['places', 'One at the start of each new place'], ['sets', 'One moment, a frame on each beat'], ['walk', 'Someone walking into frame, whole body, a frame on each beat'], ['steps', 'One shot cut in steps into each drop']];
  const PH_ONLY = { photo: ['between', 'walk'], video: ['steps'] };       // ways that exist for one kind alone
  const farKm = (a, b) => { const r = Math.PI / 180, x = (b.lon - a.lon) * r * Math.cos(((a.lat + b.lat) / 2) * r), y = (b.lat - a.lat) * r; return Math.hypot(x, y) * 6371; };
  const NEW_PLACE_KM = 20;
  const phMoment = () => localStorage.getItem('iss.edPhMoment') !== '0';
  // ---- photos taken in a cluster (one spot, one moment, often dozens): only 1 to 3 of each come in, the best of
  // each set first (bursts and recomposed shots, as the library sorted them), never two of the same set.
  const CLUSTER_GAP = 120e3;      // ms: photos this close one after another are one cluster
  const clusterCap = (n) => (n <= 5 ? 1 : n <= 15 ? 2 : 3);
  // Video clips the same way, a little stricter: takes of one spot a minute apart (a drone flown over the same view
  // again, a shot started twice) are near duplicates, so 1 of up to 3, 2 of up to 10, else 3; the drone's own kept apart.
  const clusterCapV = (n) => (n <= 3 ? 1 : n <= 10 ? 2 : 3);
  function thinPhotos(e, list) {
    const all = new Map();
    for (const c of [...(e.win?.clips || []), ...(e.clips || [])]) if (Number.isFinite(tOf(c))) all.set(c.id, c);
    const group = new Map(), size = new Map(), lane = (c) => (c.kind === 'photo' ? 'p' : c.sort === 'drone' ? 'a' : 'v');
    for (const ln of ['p', 'v', 'a']) {       // photos, video from the ground and video from the air, each clustered on its own
      const ps = [...all.values()].filter((c) => lane(c) === ln).sort((x, y) => tOf(x) - tOf(y));
      let g = 0;
      ps.forEach((c, k) => { if (k && tOf(c) - tOf(ps[k - 1]) > CLUSTER_GAP) g += 1; const key = `${ln}${g}`; group.set(c.id, key); size.set(key, (size.get(key) || 0) + 1); });
    }
    const usedIn = new Map(), sets = new Set();
    for (const s of e.segs) { const c = e.byId[s.clip_id]; if (c && group.has(c.id)) { usedIn.set(group.get(c.id), (usedIn.get(group.get(c.id)) || 0) + 1); sets.add(c.set_id || c.similar_to || c.id); } }
    const byG = new Map(), out = [];
    for (const c of list) { if (!group.has(c.id)) { out.push(c); continue; } const k = group.get(c.id); if (!byG.has(k)) byG.set(k, []); byG.get(k).push(c); }
    for (const [k, cs] of byG) {
      let room = (k[0] === 'p' ? clusterCap : clusterCapV)(size.get(k)) - (usedIn.get(k) || 0);
      cs.sort((x, y) => (!!x.similar_to - !!y.similar_to) || (y.score || 0) - (x.score || 0));
      const took = [];
      for (const c of cs) { if (room <= 0) break; const key = c.set_id || c.similar_to || c.id; if (sets.has(key) || sets.has(c.id)) continue; sets.add(key); sets.add(c.id); took.push(c); room -= 1; }
      while (room > 0) {      // still room, and the rest all of a set already in: the frame furthest in time from those taken
        const have = [...took, ...e.segs.map((s) => e.byId[s.clip_id]).filter((c) => c && group.get(c.id) === k)];
        const rest = cs.filter((c) => !took.includes(c));
        if (!rest.length) break;
        const far = (c) => Math.min(...have.map((h) => Math.abs(tOf(h) - tOf(c))), Infinity);
        const c = rest.reduce((x, y) => (far(y) > far(x) ? y : x));
        if (have.length && far(c) < 3000) break;       // nothing left but frames seconds from one already in
        took.push(c); room -= 1;
      }
      out.push(...took);
    }
    return out;
  }
  // ---- from the air: drone video and photos. A switch makes everything that brings footage in take only those.
  const isAir = (c) => c?.sort === 'drone';
  const airOnly = () => localStorage.getItem('iss.edAir') === '1';
  const airOk = (c, force) => !(force || airOnly()) || isAir(c);
  // where a clip is entered for a shot of this length: its best moment, never past its end
  const clipIn = (c, len) => (c.kind !== 'video' ? 0 : +Math.max(0, Math.min(+(c.best_start || 0), (c.duration || len) - len)).toFixed(2));
  async function addPhotos(e, way, kind = 'photo', air = false) {
    if (way === 'intro') return photoIntro(e, kind, air);
    const what = (air || airOnly() ? 'aerial ' : '') + (kind === 'photo' ? 'photo' : 'video clip');
    const w = e.win, used = new Set(e.segs.map((x) => x.clip_id));
    const ok = (c) => c.kind === kind && c.usable && c.final !== 'reject' && !used.has(c.id) && Number.isFinite(tOf(c)) && airOk(c, air);
    const thin = (x) => (way !== 'sets' && way !== 'walk' ? thinPhotos(e, x) : x);
    let pool = thin(winIn(e).filter(ok));
    if (pool.length < 4) pool = thin((w?.clips || []).filter(ok));
    if (!pool.length && way !== 'steps') { toast(kind === 'photo' && (w?.clips || []).some(ok) ? 'The photos left from around this time are from clusters that already have their 1 to 3 in the video (no more come from one spot and moment). Drag an end of the time bar, or press Wider, to reach other moments.' : `No ${what}s from around this time that are not already in the video. Drag an end of the time bar, or press Wider, to reach more.`); return; }
    const total0 = e.segs.reduce((x, y) => x + y.length, 0);
    const offset = e.lane && e.lane.track_id === e.track_id ? e.lane.offset : e.track_id === e.track0 ? e.offset0 || 0 : 0;
    let song = null;
    if (e.track_id) song = await api(`/stories/${e.id}/song-parts`, { method: 'POST', body: { track_id: e.track_id, offset, total: total0 } }).catch(() => null);
    if (!song && (way === 'drops' || way === 'breaks' || way === 'steps' || way === 'sprinkle')) { toast('Choose a song first: these are placed on its drops and breakdowns.'); return; }
    const beat = song ? song.period : 0.5;
    const starts = () => { let t = 0; return e.segs.map((x) => { const at = t; t += x.length; return at; }); };
    const timeAt = (i, dir) => { for (let k = i; k >= 0 && k < e.segs.length; k += dir) { const t = tOf(e.byId[e.segs[k].clip_id]); if (Number.isFinite(t)) return t; } return NaN; };
    const take = (i, n, only) => {        // n photos for the place before shot i: from that moment, or the best there are
      let from = only ? pool.filter(only) : pool;
      if (!only && (phMoment() || way === 'sprinkle')) {       // sprinkled bursts are always from that point of the trip, in the order taken
        const lo = timeAt(i - 1, -1), hi = timeAt(i, 1), a = Number.isFinite(lo) ? lo : hi, z = Number.isFinite(hi) ? hi : lo;
        const inside = pool.filter((c) => tOf(c) >= Math.min(a, z) && tOf(c) <= Math.max(a, z));
        const mid = (a + z) / 2;
        from = inside.length >= n ? inside : [...pool].sort((x, y) => Math.abs(tOf(x) - mid) - Math.abs(tOf(y) - mid)).slice(0, Math.max(n, inside.length));
      }
      const got = [...from].sort((x, y) => (y.score || 0) - (x.score || 0)).slice(0, n).sort((x, y) => tOf(x) - tOf(y));
      pool = pool.filter((c) => !got.includes(c));
      for (const c of got) { e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c); }
      return got;
    };
    const quiet = kind === 'video' && ['drops', 'steps', 'sets', 'intro'].includes(way);       // quick cuts of video come in silent: the music carries them
    const shot = (c, len) => ({ clip_id: c.id, start: clipIn(c, len), length: +len.toFixed(2), label: kind === 'photo' ? 'Photos' : 'Clips', added: way, fresh: true, ...(quiet ? { mute: true } : {}) });
    const carve = (a, b, news) => {       // photos take the place of the film from a to b: nothing after them moves
      const st = starts(), ends = st.map((t, i) => t + e.segs[i].length);
      for (const t of [...st, ...ends]) { if (Math.abs(t - a) < 0.3) a = t; if (Math.abs(t - b) < 0.3) b = t; }
      if (e.segs.some((x, i) => x.pin && st[i] < b - 1e-3 && ends[i] > a + 1e-3)) return false;       // a pinned shot stays whole
      const asked = news.reduce((t, x) => t + x.length, 0);
      if (asked > 0 && Math.abs(asked - (b - a)) > 1e-3) news = news.map((x) => ({ ...x, length: +((x.length * (b - a)) / asked).toFixed(2) }));   // the place moved to a cut: they fill it exactly
      const out = []; let placed = false;
      e.segs.forEach((x, i) => {
        const s0 = st[i], s1 = ends[i];
        if (s1 <= a + 1e-3) { out.push(x); return; }
        if (s0 >= b - 1e-3) { if (!placed) { out.push(...news); placed = true; } out.push(x); return; }
        if (a - s0 > 1e-3) out.push({ ...x, length: +(a - s0).toFixed(2) });
        if (!placed) { out.push(...news); placed = true; }
        if (s1 - b > 1e-3) out.push({ ...x, start: e.byId[x.clip_id]?.kind === 'video' ? +((x.start || 0) + (b - s0) * (x.speed || 1)).toFixed(2) : 0, length: +(s1 - b).toFixed(2), words: a - s0 > 1e-3 ? [] : x.words });
      });
      if (!placed) out.push(...news);
      e.segs = out; return true;
    };
    const at = (t) => { const st = starts(); let i = st.findIndex((x) => x > t + 1e-3); return i < 0 ? e.segs.length : i; };
    let n = 0, places = 0;
    // the shot playing before a drop, cut in steps: the same clip jumping forward on each beat, up to the drop
    const stepsAt = (d) => {
      const st = starts(), a = d - 4 * beat, i = e.segs.findIndex((x, k) => st[k] <= a + 1e-3 && st[k] + x.length > a + 1e-3);
      const x = e.segs[i], c = x && e.byId[x.clip_id];
      if (!c || c.kind !== 'video' || x.pin) return 0;
      const count = beat < 0.42 ? 2 : 4, len = (4 * beat) / count, sp = x.speed || 1;
      const film = count * len * sp, most = ((c.duration || 0) - film) / (count - 1);
      if (most < 0.15) return 0;                    // too little film in the clip to see it jump
      const skip = Math.min(0.6, most);
      const base = Math.max(0, Math.min((x.start || 0) + (a - st[i]) * sp, (c.duration || 0) - film - skip * (count - 1)));    // from where it was playing, or earlier when the clip ends too soon
      return carve(a, d, Array.from({ length: count }, (_, j) => ({ clip_id: c.id, start: +(base + j * (len * sp + skip)).toFixed(2), length: +len.toFixed(2), ...(sp !== 1 ? { speed: sp } : {}), label: x.label || '', added: way, fresh: true, mute: true }))) ? count : 0;
    };
    let stepped = 0;
    if (way === 'steps') {
      for (const d of [...song.drops].reverse()) { if (d - 4 * beat < 0.5) continue; const k = stepsAt(d); if (k) { n += k; places += 1; stepped += k; } }
    } else if (way === 'drops' || way === 'sprinkle') {
      const per = beat < 0.42 ? 2 : 1, count = 4 / per;                       // four beats: one on each, or every two when the song is fast
      let spots = song.drops;
      if (way === 'sprinkle') {      // where the song turns: into each drop, where it comes back after a quiet part, and, in a song with few of those, at the end of every 32 counts
        const bt = song.beats || [], turns = song.parts.filter((x, k) => k && x.kind === 'groove' && ['intro', 'breakdown'].includes(song.parts[k - 1].kind)).map((x) => x.start);
        let cand = [...song.drops, ...turns];
        if (cand.length < Math.max(2, Math.floor(total0 / 30))) for (let k = (32 - (song.first % 32)) % 32; k < bt.length; k += 32) if (k) cand.push(bt[k]);
        cand = cand.filter((d) => d - 4 * beat >= 4 * beat && d < total0 - 2 * beat && !song.parts.some((x) => x.kind === 'breakdown' && d - 2 * beat > x.start && d - 2 * beat < x.end)).sort((x, y) => x - y);
        const strong = new Set(song.drops);
        spots = [];
        for (const d of [...cand.filter((x) => strong.has(x)), ...cand.filter((x) => !strong.has(x))]) if (spots.every((s) => Math.abs(s - d) >= 16 * beat)) spots.push(d);      // drops first, none within 16 counts of another
        spots.sort((x, y) => x - y);
      }
      for (const d of [...spots].reverse()) {
        if (d - 4 * beat < 0.5) continue;
        const got = pool.length >= 2 ? take(at(d - 2 * beat), count) : [];
        if (got.length >= 2) { const len = (4 * beat) / got.length; if (carve(d - 4 * beat, d, got.map((c) => shot(c, len)))) { n += got.length; places += 1; } continue; }
        if (kind === 'video') { const k = stepsAt(d); if (k) { n += k; places += 1; stepped += k; } }     // too few fresh clips: the shot that is there, in steps
      }
    } else if (way === 'breaks') {
      for (const p of song.parts.filter((x) => x.kind === 'breakdown' && x.end - x.start >= 8 * beat).reverse()) {
        if (!pool.length) break;
        const got = take(at(p.start + beat), Math.min(3, Math.floor((p.end - p.start) / (4 * beat))));
        if (!got.length) continue;
        if (carve(p.start, p.start + got.length * 4 * beat, got.map((c) => shot(c, 4 * beat)))) { n += got.length; places += 1; }
      }
    } else if (way === 'outro') {
      const got = take(e.segs.length, 4), len = song ? 4 * beat : 2.5;
      e.segs.push(...got.map((c) => shot(c, len))); n = got.length; places = n ? 1 : 0;
    } else if (way === 'days' || way === 'places') {
      const day = (i) => { const t = tOf(e.byId[e.segs[i].clip_id]); return Number.isFinite(t) ? ymd(t) : ''; };
      const spot = (c) => (c && c.lat != null && c.lon != null ? c : null), named = (c) => (c?.place || '').trim();
      const sameSpot = (x, y) => (named(x) && named(y) ? named(x) === named(y) : spot(x) && spot(y) ? farKm(x, y) < NEW_PLACE_KM : null);   // null: not known
      const last = (i) => { for (let k = i - 1; k >= 0; k -= 1) { const c = e.byId[e.segs[k].clip_id]; if (named(c) || spot(c)) return c; } return null; };
      const turns = e.segs.map((x, i) => i).filter((i) => i > 0 && (way === 'days' ? day(i) && day(i - 1) && day(i) !== day(i - 1) : sameSpot(e.byId[e.segs[i].clip_id], last(i)) === false)).reverse();
      for (const i of turns) {
        const d = day(i), here = e.byId[e.segs[i].clip_id], got = take(i, 1, way === 'days' ? (c) => ymd(tOf(c)) === d : (c) => sameSpot(c, here) === true);
        if (!got.length) continue;
        const st = starts(), hold = 4 * beat;
        if (e.segs[i].length >= hold + 1 && !e.segs[i].pin) carve(st[i], st[i] + hold, [shot(got[0], hold)]); else e.segs.splice(i, 0, shot(got[0], hold));
        n += 1; places += 1;
      }
    } else if (way === 'walk') {
      // sets of photos taken in a row, kept only where a person is whole in the frame as they walk in or out
      const place = (t) => { const i = e.segs.findIndex((x) => tOf(e.byId[x.clip_id]) > t); return i < 0 ? e.segs.length : i; };
      const byTime = [...pool].sort((x, y) => tOf(x) - tOf(y)), runs = [];
      let run = [];
      for (const c of [...byTime, null]) {
        if (c && run.length && tOf(c) - tOf(run[run.length - 1]) <= 2500 && (c.camera || '') === (run[0].camera || '')) { run.push(c); continue; }
        if (run.length >= 3) runs.push(run);
        run = c ? [c] : [];
      }
      if (runs.length) {
        const tried = runs.sort((x, y) => y.length - x.length).slice(0, 12);
        const r = await api('/photos/walk', { method: 'POST', body: { sets: tried.map((x) => x.map((c) => c.id)) } });
        const walks = tried.map((x, k) => (r.sets[k] ? r.sets[k].walk.map((id) => x.find((c) => c.id === id)).filter(Boolean) : null)).filter((x) => x && x.length >= 2)
          .sort((x, y) => y.length - x.length).slice(0, 3).sort((x, y) => place(tOf(y[0])) - place(tOf(x[0])));
        for (const wk of walks) {
          const k = wk.length >= 8 ? 8 : wk.length >= 4 ? 4 : wk.length, got = Array.from({ length: k }, (_, j) => wk[Math.round((j * (wk.length - 1)) / Math.max(1, k - 1))]);
          for (const c of got) { e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c); }
          const bar = Math.ceil(k / 4) * 4;            // a whole bar in all: the last frame holds what is left
          e.segs.splice(place(tOf(wk[0])), 0, ...got.map((c, j) => shot(c, j === k - 1 ? beat * (bar - (k - 1)) : beat)));
          n += k; places += 1;
        }
      }
    } else if (way === 'sets') {
      // one moment played a frame to the beat: a set of photos taken in a row, or one clip in jump cuts
      const place = (t) => { const i = e.segs.findIndex((x) => tOf(e.byId[x.clip_id]) > t); return i < 0 ? e.segs.length : i; };
      const runs = [];
      if (kind === 'photo') {
        const byTime = [...pool].sort((x, y) => tOf(x) - tOf(y));
        let run = [];
        for (const c of [...byTime, null]) {
          if (c && run.length && tOf(c) - tOf(run[run.length - 1]) <= 2500 && (c.camera || '') === (run[0].camera || '')) { run.push(c); continue; }
          if (run.length >= 4) runs.push(run);
          run = c ? [c] : [];
        }
        runs.sort((x, y) => Math.min(8, y.length) - Math.min(8, x.length) || y.reduce((a, c) => a + (c.score || 0), 0) / y.length - x.reduce((a, c) => a + (c.score || 0), 0) / x.length);
        for (const r of runs.slice(0, 3).sort((x, y) => place(tOf(y[0])) - place(tOf(x[0])))) {
          const k = r.length >= 8 ? 8 : 4, got = Array.from({ length: k }, (_, j) => r[Math.round((j * (r.length - 1)) / (k - 1))]);     // spread through the set, in order
          for (const c of got) { e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c); }
          e.segs.splice(place(tOf(r[0])), 0, ...got.map((c) => shot(c, beat)));
          n += k; places += 1;
        }
      } else {
        const skip = 0.6, need = 4 * beat + 3 * skip;
        const got = pool.filter((c) => (c.duration || 0) >= need + 0.2).sort((x, y) => (y.score || 0) - (x.score || 0)).slice(0, 2).sort((x, y) => place(tOf(y)) - place(tOf(x)));
        for (const c of got) {
          e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c);
          const s0 = Math.max(0, Math.min(+(c.best_start || 0), c.duration - need));
          e.segs.splice(place(tOf(c)), 0, ...[0, 1, 2, 3].map((j) => ({ ...shot(c, beat), start: +(s0 + j * (beat + skip)).toFixed(2) })));
          n += 4; places += 1;
        }
      }
    } else if (way === 'between') {
      const gaps = [];
      for (let i = 1; i < e.segs.length; i += 1) {
        const lo = tOf(e.byId[e.segs[i - 1].clip_id]), hi = tOf(e.byId[e.segs[i].clip_id]);
        if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) continue;
        const inside = pool.filter((c) => tOf(c) > lo && tOf(c) < hi).sort((x, y) => (y.score || 0) - (x.score || 0)).slice(0, 2);
        if (inside.length) gaps.push({ i, inside, best: inside[0].score || 0 });
      }
      const keep = gaps.sort((x, y) => y.best - x.best).slice(0, Math.max(3, Math.ceil(e.segs.length / 4))).sort((x, y) => y.i - x.i);
      for (const g of keep) {
        const got = g.inside.sort((x, y) => tOf(x) - tOf(y));
        for (const c of got) { e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c); }
        e.segs.splice(g.i, 0, ...got.map((c) => shot(c, (4 * beat) / got.length)));     // a bar in all, so what follows stays on the beat
        n += got.length; places += 1;
      }
    }
    const total = e.segs.reduce((x, y) => x + y.length, 0);
    if (e.lane) e.lane = { ...e.lane, total };
    e.sel = Math.max(0, Math.min(e.sel, e.segs.length - 1)); drawEditor();
    if (way === 'sprinkle' && n) { e.photo_style = 'card'; e.shutter = true; }      // framed on white, each with the shutter
    const where = { sprinkle: 'in bursts of up to four, one a beat, into each drop and turn of the song, each burst taken at that point of the trip and in the order taken. Photos are framed on white with the shutter sound (both can be switched off under the preview)', steps: 'on the four beats before a drop, the shot there cut in steps', places: 'at the start of a new place', walk: 'a frame to the beat, the person whole in every one', drops: stepped && stepped === n ? 'on the four beats before a drop, the shot there cut in steps (too few fresh clips for quick cuts)' : 'in the four beats before a drop', breaks: 'held over a breakdown', outro: 'after the last shot', days: 'at the start of a new day', between: 'between the shots they were taken between', sets: kind === 'photo' ? 'a frame to the beat, each set where it was taken' : 'as four jump cuts a beat apart, each clip where it was filmed' }[way];
    toast(n ? `${plural(n, (way === 'sets' && kind === 'video') || stepped === n ? 'jump cut' : what)} put ${where}${places > 1 ? `, in ${places} places` : ''} (outlined on the strip). ${Math.abs(total - total0) > 0.05 ? `The video now runs ${fmtDur(total)}; each addition is a whole number of beats, so the cuts stay on the beat.` : 'They take the place of film there, so no cut moved.'}${quiet || stepped ? ' They play without the camera’s sound; right-click one to turn it back on.' : ''} Undo takes them back.`
      : { sprinkle: 'No place for a burst was found: the song under this video has no drop or turn far enough in, or fewer than two unused photos were taken around those moments (only 1 to 3 come from one cluster). Reach further on the time bar and try again.', drops: `This stretch of the song has no drop with four beats before it, or there are too few ${what}s.`, breaks: 'This stretch of the song has no breakdown long enough to hold one.', steps: 'No drop in this stretch of the song has a video shot before it with enough film left to cut in steps.', places: `The video does not move to a new place (by its name, or ${NEW_PLACE_KM} km or more), or there is no unused ${what} from there. Footage without a location is not counted.`, walk: 'No set of photos here shows a person whole in the frame walking in or out.', days: `The video does not cross into a new day, or there is no unused ${what} from those days.`, between: `No unused ${what} was taken between two shots of this video.`, sets: kind === 'photo' ? 'No set of four or more unused photos taken within a couple of seconds of each other was found in the chosen time.' : 'No unused clip here is long enough for four jump cuts.' }[way] || `There were no ${what}s to add.`);
  }
  const PH_SAY = {
    photo: { intro: 'photos alone; your first shot lands on the drop', drops: 'one on each of the 4 beats before a drop', breaks: 'up to 3, a bar each, where the song goes quiet', outro: '4, a bar each, after the last shot', days: 'a chapter marker', places: 'a chapter marker', between: 'taken between two shots, shown between them', sets: 'a set taken in a row, 4 or 8 frames', walk: 'only frames with the person head to feet' },
    video: { intro: 'quick cuts; your first shot lands on the drop', drops: 'several fresh clips, one per beat', steps: 'the shot there jumps forward on each beat', breaks: 'up to 3, a bar each, where the song goes quiet', outro: '4, a bar each, after the last shot', days: 'a chapter marker', places: 'a chapter marker', sets: 'one strong clip in 4 jump cuts' },
  };
  function addMenu(e, kind, x, y) {
    menuOff();
    if (kind === 'air') return droneReel(e) ? airMenu(e, x, y) : establishing(e);
    const m = document.createElement('div');
    m.id = 'edMenu'; m.className = 'ed-menu panel'; m.setAttribute('role', 'menu');
    const ways = PH_WAYS.filter(([k]) => k && PH_SAY[kind][k]);
    m.innerHTML = `<b>${kind === 'photo' ? 'Add photos' : 'Add video cuts'}${e.track_id ? '' : ' · choose a song for the ones on its drops'}</b>` + ways.map(([k, n]) => `<button role="menuitem" data-way="${k}"><span>${k === 'intro' && e.segs.some((q) => q.intro) ? 'Take the intro out' : n}</span><small class="dim">${PH_SAY[kind][k]}</small></button>`).join('');
    document.body.append(m);
    const r = m.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(x, innerWidth - r.width - 8))}px`; m.style.top = `${Math.max(8, Math.min(y, innerHeight - r.height - 8))}px`;
    $$('[data-way]', m).forEach((b) => (b.onclick = () => { menuOff(); addPhotos(e, b.dataset.way, kind).catch((err) => { toast(err.message); drawEditor(); }); }));
  }
  // ---- the B track: every file from the chosen time that is not in the video, in the order shot. Drag one up onto
  // the strip (the A track, the one that is rendered) to use it there; drag a shot down onto it to take it out.
  const bOn = () => localStorage.getItem('iss.edB') !== '0';
  const B_SHOW = [['camera', 'Camera'], ['video', 'Video'], ['photo', 'Photos'], ['drone', 'Drone'], ['phone', 'Phone'], ['', 'All']];
  const devOf = (c) => (!c.sort || c.sort === 'unknown' ? 'camera' : c.sort);
  // what the B track lists: a dedicated camera first, unless it has nothing from one
  const bShow = (e) => (e.bShow !== undefined ? e.bShow : winIn(e).some((c) => devOf(c) === 'camera') ? 'camera' : '');
  function bList(e, show = bShow(e)) {
    const used = new Set(e.segs.map((s) => s.clip_id));
    const all = winIn(e).filter((c) => c.usable && c.final !== 'reject' && !used.has(c.id) && Number.isFinite(tOf(c))
      && (!show || (show === 'drone' ? isAir(c) : show === 'camera' || show === 'phone' ? devOf(c) === show : c.kind === show)));
    return (e.bDup ? all : thinPhotos(e, all)).sort((x, y) => tOf(x) - tOf(y));
  }
  function bTrack(e) {
    const on = bOn(), list = on ? bList(e) : [];
    const day = (c) => new Date(tOf(c)).toDateString();
    const head = `<div class="ed-bhead"><button class="chip ${on ? 'on' : ''}" id="edBOn" aria-pressed="${on}" title="Show or hide the B track: the footage from the chosen time that is not in the video, to drag into it.">B track</button>${on ? `<span class="dim">${e.win?.loading ? 'Looking…' : `${plural(list.length, 'file')} from the chosen time, not in the video`}</span>${B_SHOW.map(([k, l]) => { const n = k === bShow(e) ? null : bList(e, k).length; return k && n === 0 ? '' : `<button class="chip ${bShow(e) === k ? 'on' : ''}" data-bshow="${k}" aria-pressed="${bShow(e) === k}">${l}</button>`; }).join('')}<button class="chip ${e.bDup ? 'on' : ''}" id="edBDup" aria-pressed="${!!e.bDup}" title="Off: only the best of each take (shots of one spot a minute or two apart, frames the library found alike). On: every file.">Near-duplicates</button><span class="dim ed-bhint">Drag onto the strip above to use it; double-click puts it where it was shot. Drag a shot down here to take it out.</span>` : '<span class="dim">Hidden: footage you could drag in</span>'}</div>`;
    if (!on) return `<div class="ed-btrack off">${head}</div>`;
    const items = list.slice(0, 400).map((c, k) => `${k && day(c) !== day(list[k - 1]) ? `<i class="ed-bday">${new Date(tOf(c)).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</i>` : ''}<button class="ed-bitem ${c.kind === 'photo' ? 'ph' : ''} ${isAir(c) ? 'air' : ''}" draggable="true" data-bclip="${c.id}" style="background-image:url(/api/clips/${c.id}/thumb)" title="${esc(c.src_name || '')} · ${new Date(tOf(c)).toLocaleString()}${c.kind === 'video' ? ` · ${fmtDur(c.duration || 0)}` : ''}${c.score != null ? ` · score ${c.score}` : ''}${isAir(c) ? ' · from the air' : ''}"><span>${c.kind === 'video' ? fmtDur(c.duration || 0) : '◻'}${isAir(c) ? ' ✈' : ''}</span></button>`).join('');
    return `<div class="ed-btrack" id="edBTrack">${head}<div class="ed-bitems" id="edBItems">${items || `<span class="dim" style="padding:10px">${e.win?.loading ? 'Looking for footage from this time…' : 'Everything from the chosen time is in the video. Drag an end of the time bar, or press Wider, to reach more.'}</span>`}${list.length > 400 ? `<span class="dim" style="padding:10px">and ${list.length - 400} more: narrow the time bar to see them</span>` : ''}</div></div>`;
  }
  function bInsert(e, id, at) {
    const c = (e.win?.clips || []).find((x) => x.id === id) || e.byId[id];
    if (!c) return;
    const beat = beatOf(e).sec;
    let len = (c.kind === 'video' ? 4 : 2) * beat;     // a bar of video, two counts of a photo: the cuts after move by whole counts
    if (c.kind === 'video' && c.duration > 0) while (len > beat + 1e-6 && len > c.duration) len -= beat;
    if (at == null) { const t = tOf(c); at = e.segs.findIndex((s) => tOf(e.byId[s.clip_id]) > t); if (at < 0) at = e.segs.length; }
    e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c);
    e.segs.splice(at, 0, { clip_id: c.id, start: clipIn(c, len), length: +len.toFixed(2), label: 'B track', added: 'b', fresh: true, ...(isAir(c) ? { mute: true } : {}) });
    e.sel = at; drawEditor();
    toast(`${c.kind === 'video' ? 'Clip' : 'Photo'} in as shot ${at + 1}, ${+(len / beat).toFixed(1)} counts long: drag its edge to make it longer or shorter. The cuts after it moved by whole counts.`);
  }
  function wireB(e, v) {
    if ($('#edBOn')) $('#edBOn').onclick = () => { localStorage.setItem('iss.edB', bOn() ? '0' : '1'); drawEditor(); };
    if (!bOn()) return;
    $$('[data-bshow]', v).forEach((b) => (b.onclick = () => { e.bShow = b.dataset.bshow; drawEditor(); }));
    if ($('#edBDup')) $('#edBDup').onclick = () => { e.bDup = !e.bDup; drawEditor(); };
    $$('[data-bclip]', v).forEach((b) => {
      b.ondragstart = (ev) => { e.dragB = +b.dataset.bclip; ev.dataTransfer.effectAllowed = 'copy'; ev.dataTransfer.setData('text/plain', 'b'); };
      b.ondragend = () => { e.dragB = null; };
      b.ondblclick = () => bInsert(e, +b.dataset.bclip);
    });
    const box = $('#edBTrack');
    if (box) {
      box.ondragover = (ev) => { if (e.dragBlk != null) { ev.preventDefault(); box.classList.add('over'); } };
      box.ondragleave = () => box.classList.remove('over');
      box.ondrop = (ev) => {
        ev.preventDefault(); box.classList.remove('over');
        const from = e.dragBlk; e.dragBlk = null; if (from == null) return;
        const grabbed = e.segs[from], p = pickOf(e);
        const out = p.has(grabbed) && p.size > 1 ? e.segs.filter((s) => p.has(s)) : [grabbed];
        if (out.some((s) => s.pin)) { toast('A pinned shot stays in the video: unpin it first.'); return; }
        e.segs = e.segs.filter((s) => !out.includes(s)); for (const s of out) p.delete(s);
        e.sel = Math.max(0, Math.min(from, e.segs.length - 1)); drawEditor();
        toast(`${plural(out.length, 'shot')} taken out of the video, back on the B track. Undo brings ${out.length === 1 ? 'it' : 'them'} back.`);
      };
    }
    const strip = $('#edStrip');
    if (strip) {        // dropped on the strip but not on a shot: at the end
      strip.ondragover = (ev) => { if (e.dragB != null) ev.preventDefault(); };
      strip.ondrop = (ev) => { if (e.dragB == null || ev.target.closest('[data-blk]')) return; ev.preventDefault(); const id = e.dragB; e.dragB = null; bInsert(e, id, e.segs.length); };
    }
  }
  // ---- establishing shots: unless the video is a drone reel, a view from the air goes only where it sets the
  // scene: the opening, the ending, and where the time or the place changes (a new day, hours apart, a new place).
  // A couple, not a sprinkle: at most one change per 45 seconds of video, three at most, the biggest changes first.
  const droneReel = (e) => e.segs.length > 0 && e.segs.filter((s) => isAir(e.byId[s.clip_id])).length >= e.segs.length / 2;
  const CHANGE_GAP = 3 * 36e5;     // hours apart: a change of time
  function establishing(e) {
    const had = e.segs.filter((s) => s.added === 'establish');
    if (had.length) { e.segs = e.segs.filter((s) => s.added !== 'establish'); e.sel = 0; drawEditor(); toast(`${plural(had.length, 'establishing shot')} taken out again.`); return; }
    if (!e.segs.length) return;
    const used = new Set(e.segs.map((s) => s.clip_id));
    let pool = thinPhotos(e, (e.win?.clips || []).filter((c) => isAir(c) && c.usable && c.final !== 'reject' && !used.has(c.id) && Number.isFinite(tOf(c))));
    if (!pool.length) { toast(e.win?.loading ? 'Still looking for footage from this time. Try again in a moment.' : 'No drone footage from around this time that is not already in the video. Press Wider on the time bar to reach further.'); return; }
    const total = e.segs.reduce((a, s) => a + s.length, 0), beat = beatOf(e).sec;
    const tAt = (i) => tOf(e.byId[e.segs[i]?.clip_id]);
    const changes = [];
    for (let i = 1; i < e.segs.length; i++) {
      const a = tAt(i - 1), b = tAt(i), ca = e.byId[e.segs[i - 1].clip_id], cb = e.byId[e.segs[i].clip_id];
      if (!Number.isFinite(a) || !Number.isFinite(b) || e.segs[i].pin) continue;
      const day = new Date(a).toDateString() !== new Date(b).toDateString();
      const km = ca?.lat != null && cb?.lat != null ? farKm(ca, cb) : 0;
      if (day || b - a > CHANGE_GAP || km > NEW_PLACE_KM) changes.push({ i, size: (day ? 2 : 0) + (b - a) / CHANGE_GAP + km / NEW_PLACE_KM, why: km > NEW_PLACE_KM ? 'a new place' : day ? 'a new day' : 'hours later', lo: a, hi: b });
    }
    const room = Math.min(3, Math.floor(total / 45));
    const keep = changes.sort((x, y) => y.size - x.size).slice(0, room);
    const spots = [{ i: 0, why: 'the opening', lo: tAt(0) - 6 * 36e5, hi: tAt(0) }, ...keep, { i: e.segs.length, why: 'the ending', lo: tAt(e.segs.length - 1), hi: tAt(e.segs.length - 1) + 6 * 36e5 }];
    const pick = (sp) => {      // drone video first, then a drone photo: shot in the change itself, else the nearest within six hours
      const mid = (sp.lo + sp.hi) / 2, near = (c) => (tOf(c) >= sp.lo && tOf(c) <= sp.hi ? 0 : Math.min(Math.abs(tOf(c) - sp.lo), Math.abs(tOf(c) - sp.hi)));
      for (const kind of ['video', 'photo']) {
        const cs = pool.filter((c) => c.kind === kind && near(c) <= 6 * 36e5);
        if (cs.length) return cs.sort((x, y) => (near(x) > 0) - (near(y) > 0) || (y.score || 0) - (x.score || 0) || Math.abs(tOf(x) - mid) - Math.abs(tOf(y) - mid))[0];
      }
      return null;
    };
    const got = [];
    for (const sp of spots) {
      const c = pick(sp);
      if (!c) continue;
      pool = pool.filter((x) => x !== c && !(x.kind === c.kind && Math.abs(tOf(x) - tOf(c)) < CLUSTER_GAP));     // its flight gives no second one
      got.push({ sp, c });
    }
    if (!got.length) { toast('No drone footage shot near the opening, the ending or the changes of time and place (within six hours). Press Wider on the time bar to reach further.'); return; }
    for (const { sp, c } of got.sort((x, y) => y.sp.i - x.sp.i)) {     // from the end, so the places before stay where they are
      let len = (c.kind === 'video' ? 8 : 4) * beat;              // whole bars, so every cut after stays on the beat
      if (c.kind === 'video' && c.duration > 0) while (len > 4 * beat + 1e-6 && len > c.duration) len -= 4 * beat;
      e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c);
      e.segs.splice(sp.i, 0, { clip_id: c.id, start: clipIn(c, len), length: +len.toFixed(2), label: 'Establishing', added: 'establish', fresh: true, mute: true });
    }
    e.sel = 0; drawEditor();
    const where = got.sort((x, y) => x.sp.i - y.sp.i).map(({ sp, c }) => `${sp.why} (${c.kind === 'video' ? 'drone clip' : 'drone photo'})`);
    toast(`${plural(got.length, 'establishing shot')} from the air: ${where.join(', ')}. Each lasts whole bars, so the cuts after stay on the beat; the best of each flight, never two from one. Press ✈ Establishing shots again to take them out, or Undo.`);
  }
  // Aerials: the same places to put footage, with drone video only, or drone photos. The best of each flight only:
  // takes of one view a minute apart, and frames the library found alike, come in once.
  function airMenu(e, x, y) {
    const used = new Set(e.segs.map((s) => s.clip_id));
    const free = (kind) => thinPhotos(e, (e.win?.clips || []).filter((c) => c.kind === kind && isAir(c) && c.usable && c.final !== 'reject' && !used.has(c.id) && Number.isFinite(tOf(c))));
    const nv = free('video').length, np = free('photo').length;
    const m = document.createElement('div');
    m.id = 'edMenu'; m.className = 'ed-menu panel'; m.setAttribute('role', 'menu');
    const AIR_WAYS = [['places', 'One opening each new place', 'a view from above sets the scene'], ['days', 'One opening each new day', ''], ['intro', 'Intro: the 16 counts before the first drop', 'quick cuts from the air'], ['drops', 'A burst into each drop', ''], ['breaks', 'Held over each breakdown', 'slow, wide views where the song goes quiet'], ['outro', 'Outro: after the last shot', 'pull away at the end']];
    const it = (k, kind, n, note, off) => `<button role="menuitem" data-airway="${k}" data-airkind="${kind}" ${off ? 'disabled' : ''}><span>${n}</span>${note ? `<small class="dim">${note}</small>` : ''}</button>`;
    m.innerHTML = `<b>Add aerials · ${plural(nv, 'drone clip')}, ${plural(np, 'drone photo')} to choose from</b>`
      + AIR_WAYS.map(([k, n, note]) => it(k, 'video', n, note, !nv)).join('')
      + `<hr>` + [['places', 'Drone photos: one opening each new place'], ['breaks', 'Drone photos: held over each breakdown'], ['between', 'Drone photos: between the shots, where they were taken']].map(([k, n]) => it(k, 'photo', n, '', !np)).join('')
      + `<hr><small class="dim" style="padding:4px 10px;display:block;max-width:340px">The best of each flight only: takes of one view a minute apart, and frames the library found alike, come in once. Switch on “From the air” beside Bring in to make More scenes, + Photos and + Video cuts bring in drone footage only.</small>`;
    document.body.append(m);
    const r = m.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(x, innerWidth - r.width - 8))}px`; m.style.top = `${Math.max(8, Math.min(y, innerHeight - r.height - 8))}px`;
    $$('[data-airway]', m).forEach((b) => (b.onclick = () => { menuOff(); addPhotos(e, b.dataset.airway, b.dataset.airkind, true).catch((err) => { toast(err.message); drawEditor(); }); }));
  }
  // Where the video starts in the song as the editor has it now.
  const songAt = (e) => (e.lane && e.lane.track_id === e.track_id ? e.lane.offset : e.track_id === e.track0 ? e.offset0 || 0 : 0);
  // ---- a big title in the middle of the picture, coming in 32 counts into the song as the video plays it
  const isBigTitle = (w) => w.role === 'title' && w.size === 'huge';
  async function titleAt32(e) {
    if (e.segs.some((s) => (s.words || []).some(isBigTitle))) {
      for (const s of e.segs) s.words = (s.words || []).filter((w) => !isBigTitle(w));
      drawEditor(); toast('The big title is off.'); return;
    }
    if (!e.track_id) { toast('Choose a song first: the title comes in on its beat.'); return; }
    if (!(e.title || '').trim()) { toast('Give the video a title first: that is what is shown.'); return; }
    const total = e.segs.reduce((a, s) => a + s.length, 0);
    const song = await api(`/stories/${e.id}/song-parts`, { method: 'POST', body: { track_id: e.track_id, offset: songAt(e), total } });
    const bt = song.beats || [];
    if (bt.length <= 34) { toast('The video is shorter than 32 counts of this song, so there is no count 32 to put a title on.'); return; }
    const a = bt[32], b = bt[Math.min(40, bt.length - 1)];
    let at = 0, n = 0;
    for (const s of e.segs) {
      const s0 = at, s1 = at + s.length; at = s1;
      const from = Math.max(a, s0), to = Math.min(b, s1);
      if (to - from < 0.15 || (s.words || []).length >= 4) continue;
      const first = s0 <= a + 1e-3, last = s1 >= b - 1e-3;
      s.words = [...(s.words || []), { text: e.title.trim(), role: 'title', place: 'center', size: 'huge', at: +(from - s0).toFixed(2), hold: last ? +(to - from).toFixed(2) : null, ...(first && last ? {} : { carry: first ? 'out' : last ? 'in' : 'both' }) }];
      n += 1;
    }
    drawEditor();
    toast(n ? `“${e.title.trim()}” comes in large in the middle of the picture after 32 counts${songAt(e) > 0.5 ? ' of the song as this video plays it' : ' of the song'}, and stays for 8${n > 1 ? `, across ${plural(n, 'shot')}` : ''}. Its font and colour are the ones in Settings. Press the button again to take it off.` : 'There was no room for the title on the shots there.');
  }
  // ---- cut finer: the chosen shots (or all of them) cut again on a tighter pattern of the song
  const FINER = [['peaks', 'At the song’s high points', 'only where it builds into a drop (half-beats) and at its top (every beat)'], ['peaks-photo', 'At the high points, with photos', 'the quick cuts there are photos from around that moment'], ['peaks-video', 'At the high points, with video', 'the quick cuts there are other video clips from around that moment, muted'],
    ['sync', 'Syncopated: off the beat', 'a cut after a beat and a half, another a beat and a half on, then the bar (3-3-2)'], ['beat', 'On every beat', 'a cut on each beat'], ['half', 'On every half-beat', 'two cuts a beat: very quick']];
  const FINER_MIN = 0.2;      // seconds: no piece shorter
  function finerMenu(e, x, y) {
    menuOff();
    const m = document.createElement('div');
    m.id = 'edMenu'; m.className = 'ed-menu panel'; m.setAttribute('role', 'menu');
    const n = pickOf(e).size;
    m.innerHTML = `<b>Cut finer · ${n ? `the ${plural(n, 'chosen shot')}` : 'every shot (choose some on the strip to cut only those)'}</b>` + FINER.map(([k, name, say]) => `${k === 'sync' ? '<hr>' : ''}<button role="menuitem" data-finer="${k}"><span>${name}</span><small class="dim">${say}</small></button>`).join('');
    document.body.append(m);
    const r = m.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(x, innerWidth - r.width - 8))}px`; m.style.top = `${Math.max(8, Math.min(y, innerHeight - r.height - 8))}px`;
    $$('[data-finer]', m).forEach((b) => (b.onclick = () => { menuOff(); cutFiner(e, b.dataset.finer).catch((err) => { toast(err.message); drawEditor(); }); }));
  }
  async function cutFiner(e, way) {
    if (!e.track_id) { toast('Choose a song first: the cuts are laid on its beat.'); return; }
    const total = e.segs.reduce((a, s) => a + s.length, 0);
    const song = await api(`/stories/${e.id}/song-parts`, { method: 'POST', body: { track_id: e.track_id, offset: songAt(e), total } });
    const bt = song.beats || [];
    if (bt.length < 4) { toast('This stretch of the song has too few beats to cut on.'); return; }
    const at = (p) => { const i = Math.min(Math.floor(p), bt.length - 1); return i + 1 < bt.length ? bt[i] + (bt[i + 1] - bt[i]) * (p - i) : bt[i] + (p - i) * song.period; };
    const [base, fill] = way.split('-');      // fill: the quick cuts are other photos, or other video clips
    let grid = [], peaks = null;
    if (base === 'peaks') {
      peaks = await api(`/stories/${e.id}/peaks`, { method: 'POST', body: { track_id: e.track_id, offset: songAt(e), total } });
      if (!peaks.spans.length) { toast('This stretch of the song has no build into a drop and no high point to cut finer at. Try On every beat, or take more of the song on the song bar.'); return; }
      for (const sp of peaks.spans) for (let p = 0; p <= bt.length - 1; p += sp.kind === 'build' ? 0.5 : 1) { const g = at(p); if (g >= sp.start - 0.02 && g < sp.end - 0.02) grid.push(g); }
      grid.sort((x, y) => x - y);
    } else if (way === 'sync') { for (let b = ((4 - (song.first % 4)) % 4) - 4; b < bt.length; b += 4) for (const o of [0, 1.5, 3]) if (b + o >= 0 && b + o <= bt.length - 1) grid.push(at(b + o)); }      // bars counted on the song itself
    else if (way === 'half') for (let p = 0; p <= bt.length - 1; p += 0.5) grid.push(at(p));
    else grid = bt.slice();
    grid = grid.filter((g, k) => !k || g - grid[k - 1] >= FINER_MIN);
    const picked = pickOf(e), all = !picked.size;
    const want = (s) => (all || picked.has(s)) && !s.pin;
    const r2 = (x) => Math.round(x * 100) / 100;
    const out = [], pick = new Set();
    const taken = new Set(e.segs.map((s) => s.clip_id));
    const nearPool = {};
    const photoNear = (c, kind = 'photo') => {      // the unused photo (or video clip) taken closest in time to this one; no more than 1 to 3 photos of a cluster
      const all = (e.win?.clips || []).filter((x) => x.kind === kind && x.usable && x.final !== 'reject' && !taken.has(x.id) && (kind !== 'video' || (x.duration || 0) >= 0.8));
      nearPool[kind] ||= kind === 'photo' ? thinPhotos(e, all) : all;
      const tc = tOf(c), d = (x) => (Number.isFinite(tc) && Number.isFinite(tOf(x)) ? Math.abs(tOf(x) - tc) : 1e15 - (x.score || 0));
      let best = null;
      for (const x of nearPool[kind]) if (!taken.has(x.id) && (!best || d(x) < d(best))) best = x;
      if (best) { taken.add(best.id); e.byId[best.id] = e.byId[best.id] || best; if (!e.clips.some((x) => x.id === best.id)) e.clips.push(best); }
      return best;
    };
    let t = 0, i = 0, moved = 0, added = 0, stuck = 0, photos = 0, noPhoto = 0;
    let fills = 0;
    while (i < e.segs.length) {
      if (!want(e.segs[i])) { t += e.segs[i].length; out.push(e.segs[i]); i += 1; continue; }
      let j = i; while (j + 1 < e.segs.length && want(e.segs[j + 1])) j += 1;
      const run = e.segs.slice(i, j + 1);
      const old = [t]; for (const s of run) old.push(old[old.length - 1] + s.length);
      const t0 = old[0], t1 = old[old.length - 1];
      const inside = grid.filter((g) => g > t0 + FINER_MIN && g < t1 - FINER_MIN);
      // 1. the cuts between the shots move onto the pattern, in order, none sharing a place
      let edges = old.slice(), ok = !peaks, last = -1;      // at the high points only the cuts there change: the others stay
      for (let k = 1; k < run.length && ok; k += 1) {
        const hi = inside.length - (run.length - 1 - k) - 1;
        let best = -1;
        for (let q = last + 1; q <= hi; q += 1) if (best < 0 || Math.abs(inside[q] - old[k]) < Math.abs(inside[best] - old[k])) best = q;
        if (best < 0) ok = false; else { edges[k] = inside[best]; last = best; }
      }
      const film = (s, len) => { const c = e.byId[s.clip_id]; return c?.kind !== 'video' || len * (s.speed || 1) <= (c.duration || 0) + 0.02; };
      if (!ok || run.some((s, k) => !film(s, edges[k + 1] - edges[k]))) edges = old.slice();
      moved += edges.filter((x, k) => k && k < run.length && Math.abs(x - old[k]) > 0.02).length;
      // 2. a video shot with film to spare is cut again at each place of the pattern inside it, jumping forward each time
      run.forEach((s, k) => {
        const c = e.byId[s.clip_id], sp = s.speed || 1, a = edges[k], b = edges[k + 1], len = b - a;
        let start = c?.kind === 'video' ? Math.max(0, Math.min(s.start || 0, (c.duration || 0) - len * sp)) : s.start || 0;
        if (c?.kind === 'photo' || fill) {      // a photo cannot be cut in two, and with photos or video asked for: the pieces after the first are other files from around then
          const kindOf = fill || 'photo';
          const pts = [a];
          const more = [];
          for (const g of inside.filter((q) => q > a + FINER_MIN && q < b - FINER_MIN)) { const x = photoNear(c, kindOf); if (!x) { noPhoto += 1; break; } more.push(x); pts.push(g); }
          pts.push(b);
          const shown = c?.kind === kindOf ? [c, ...more].sort((x, y) => tOf(x) - tOf(y)) : [c, ...more.sort((x, y) => tOf(x) - tOf(y))];
          for (let q = 0; q + 1 < pts.length; q += 1) {
            const f = shown[q], len2 = +(r2(pts[q + 1] - t0) - r2(pts[q] - t0)).toFixed(2);
            const x = f === c ? { ...s, start: c.kind === 'video' ? +start.toFixed(2) : 0, length: len2, words: q ? [] : s.words }
              : { clip_id: f.id, start: clipIn(f, len2), length: len2, speed: 1, label: s.label, fresh: true, ...(f.kind === 'video' ? { mute: true } : {}) };
            out.push(x); if (picked.has(s)) pick.add(x);
          }
          if (kindOf === 'photo') photos += more.length; else fills += more.length;
          return;
        }
        const cutsIn = c?.kind === 'video' ? inside.filter((g) => g > a + FINER_MIN && g < b - FINER_MIN) : [];
        let skip = 0;
        if (cutsIn.length) {
          let spare = (c.duration || 0) - (start + len * sp);
          if (spare < 0.3 * cutsIn.length) { start = Math.max(0, start - (0.3 * cutsIn.length - spare)); spare = (c.duration || 0) - (start + len * sp); }
          skip = Math.min(0.6, spare / cutsIn.length);
        }
        if (!cutsIn.length || skip < 0.15) {
          if (c?.kind === 'video' && cutsIn.length) stuck += 1;
          const x = { ...s, start: +start.toFixed(2), length: +(r2(b - t0) - r2(a - t0)).toFixed(2) };
          out.push(x); if (picked.has(s)) pick.add(x); return;
        }
        const pts = [a, ...cutsIn, b];
        for (let q = 0; q + 1 < pts.length; q += 1) {
          const x = { ...s, start: +(start + (pts[q] - a) * sp + q * skip).toFixed(2), length: +(r2(pts[q + 1] - t0) - r2(pts[q] - t0)).toFixed(2), words: q ? [] : s.words, fresh: true };
          out.push(x); if (picked.has(s)) pick.add(x);
        }
        added += cutsIn.length;
      });
      t = t1; i = j + 1;
    }
    if (!moved && !added && !photos && !fills) { toast(`Nothing to cut finer here${stuck ? ': the video shots have no film left to jump forward in' : noPhoto ? `: there is no unused ${fill === 'video' ? 'video clip' : 'photo'} from around this time to cut to. Drag an end of the time bar, or press Wider, to reach more` : ': the cuts are already on this pattern'}. Choose a longer stretch, or shots with more film.`); return; }
    const selWas = e.segs[e.sel];
    e.segs = out; e.pick = pick; e.sel = Math.max(0, out.findIndex((x) => x.clip_id === selWas?.clip_id));
    drawEditor();
    const nb = peaks ? peaks.spans.filter((x) => x.kind === 'build').length : 0, np = peaks ? peaks.spans.length - nb : 0;
    const name = peaks ? `the song’s high points (${[nb ? `${plural(nb, 'build')} into a drop, on the half-beat` : '', np ? `${plural(np, 'peak')}, on every beat` : ''].filter(Boolean).join('; ')})` : { sync: 'the syncopated pattern (a beat and a half, a beat and a half, a beat)', beat: 'every beat', half: 'every half-beat' }[way];
    toast(`${[added ? `${plural(added, 'new cut')} inside the video shots` : '', photos ? `${plural(photos, 'more photo')} from around the same time cut in` : '', fills ? `${plural(fills, 'more video clip')} from around the same time cut in (muted)` : '', moved ? `${plural(moved, 'cut')} moved` : ''].filter(Boolean).join(', ')} onto ${name} at ${Math.round(song.bpm)} BPM.${peaks ? ' Everywhere else the cuts are as they were.' : ''} The stretch is as long as it was.${stuck ? ` ${plural(stuck, 'shot')} had no film left to jump forward in and stayed whole.` : ''}${noPhoto ? ` There were not enough unused ${fill === 'video' ? 'video clips' : 'photos'} from around this time for every cut: reach further on the time bar for more.` : ''} Undo takes it back.`);
  }
  const winKinds = () => { let k = null; try { k = JSON.parse(localStorage.getItem('iss.edKinds') || 'null'); } catch (err) { k = null; } return k && (k.video || k.photo) ? { video: !!k.video, photo: !!k.photo } : { video: true, photo: false }; };
  // Where More scenes looks: inside the chosen time unless told otherwise. The first and last shot are those of the video as it stands.
  const WIN_FROM = [['in', 'Inside the chosen time'], ['after', 'From the first shot onwards'], ['before', 'Up to the last shot'], ['out', 'Outside the chosen time, nearest first'], ['all', 'Inside and outside']];
  const winFrom = (e) => (WIN_FROM.some(([k]) => k === e.win?.from) ? e.win.from : 'in');
  const winPool = (e) => {
    const w = e.win, how = winFrom(e), all = w?.clips || [];
    if (how === 'in') return winIn(e);
    const ts = e.segs.map((s) => tOf(e.byId[s.clip_id])).filter(Number.isFinite);
    const first = ts.length ? Math.min(...ts) : w.sel[0], last = ts.length ? Math.max(...ts) : w.sel[1];
    return all.filter((c) => { const t = tOf(c); return Number.isFinite(t) && (how === 'after' ? t >= first : how === 'before' ? t <= last : how === 'out' ? t < w.sel[0] || t > w.sel[1] : true); });
  };
  const winFree = (e) => { const used = new Set(e.segs.map((s) => s.clip_id)), k = winKinds(); return thinPhotos(e, winPool(e).filter((c) => c.usable && c.final !== 'reject' && !used.has(c.id) && (c.kind === 'video' ? k.video : k.photo) && airOk(c))); };
  function winHtml(e) {
    const w = e.win;
    if (!w || w.none) return '';
    const [va, vb] = w.view, pos = (t) => Math.max(0, Math.min(100, ((t - va) / (vb - va)) * 100));
    const N = 72, bins = Array(N).fill(0), mine = Array(N).fill(0), used = new Set(e.segs.map((s) => s.clip_id));
    for (const c of w.clips || []) { const t = tOf(c); if (!(t >= va && t <= vb)) continue; const k = Math.min(N - 1, Math.floor(((t - va) / (vb - va)) * N)); bins[k] += 1; if (used.has(c.id)) mine[k] += 1; }
    const top = Math.max(1, ...bins), inside = winIn(e), free = winFree(e).length, kinds = winKinds();
    const what = kinds.video && kinds.photo ? 'video clips and photos' : kinds.video ? 'video clips' : 'photos';
    return `<div class="panel ed-win" id="edWin">
      <div class="ed-win-head"><span><span class="eyebrow">Footage from</span> <b id="edWinSay">${winSay(w.sel[0], w.sel[1])}</b> <span class="dim" id="edWinCount">· ${w.loading ? 'looking…' : `${plural(inside.length, 'file')} shot then, ${inside.filter((c) => used.has(c.id)).length} in the video`}</span></span>
        <span style="display:flex;gap:6px;flex-wrap:wrap;align-items:center"><span class="ed-kinds" title="What More scenes brings in. Rejected files are never brought in."><span class="dim">Bring in</span><button class="chip ${kinds.video ? 'on' : ''}" data-kind="video" aria-pressed="${kinds.video}">Videos</button><button class="chip ${kinds.photo ? 'on' : ''}" data-kind="photo" aria-pressed="${kinds.photo}">Photos</button><button class="chip ${airOnly() ? 'on' : ''}" id="edAirOnly" aria-pressed="${airOnly()}" title="On: More scenes, + Photos and + Video cuts bring in drone footage only (video and photos from the air).">✈ From the air</button><select class="input sm" id="edFrom" style="width:auto" aria-label="Where More scenes looks" title="Where More scenes looks for footage. Outside the chosen time it reaches as far as the bar shows: press Wider to see further.">${WIN_FROM.map(([k, n]) => `<option value="${k}" ${winFrom(e) === k ? 'selected' : ''}>${n}</option>`).join('')}</select></span>
        <span class="ed-add"><span class="dim">Add where they fit</span><button class="btn sm key" data-addmenu="photo" title="Add photos where they fit: intro, drops, breakdowns, outro, a new day or place.">+ Photos ▾</button><button class="btn sm key" data-addmenu="video" title="Add quick video cuts where they fit: intro, drops, breakdowns, outro, a new day or place.">+ Video cuts ▾</button>${droneReel(e) ? `<button class="btn sm key" data-addmenu="air" title="Add the best drone shots: opening each place or day, intro, drops, breakdowns, outro.">✈ Aerials ▾</button>` : `<button class="btn sm key ${e.segs.some((s) => s.added === 'establish') ? 'on' : ''}" data-addmenu="air" title="Add a few drone views at the opening, the ending, and where the day or place changes.">✈ Establishing shots</button>`}<button class="chip ${phMoment() ? 'on' : ''}" id="edPhMoment" aria-pressed="${phMoment()}" title="On: photos come from that point of the trip. Off: the best photos of the chosen time.">From that moment</button></span>
        <button class="btn sm key" id="edFiner" title="Bring in more ${what} from this time, best first. ${free} not yet in the video.">+ More scenes${free ? ` (${free} left)` : ' (nearest outside)'}</button>
        <button class="btn sm" id="edCoarser" ${e.segs.length > 3 ? '' : 'disabled'} title="Takes out the weakest shots, a few at a time. Pinned shots, the first and the last stay.">− Fewer</button>
        <button class="btn sm" id="edWider" title="Shows twice as much time on the bar, to reach months further back or forward">Wider</button><button class="btn sm" id="edTighter" title="Shows the chosen time close up">Closer</button></span></div>
      <div class="ed-win-bar" id="edWinBar" title="Footage by when it was shot; bright where it is in the video. Drag an end of the box to take earlier or later footage.">
        ${bins.map((n, k) => (n ? `<i style="left:${(k / N) * 100}%;width:${100 / N}%;height:${Math.max(8, (n / top) * 100)}%" class="${mine[k] ? 'in' : ''}"></i>` : '')).join('')}
        <div class="ed-win-sel" id="edWinSel" style="left:${pos(w.sel[0])}%;width:${Math.max(0.6, pos(w.sel[1]) - pos(w.sel[0]))}%"><span class="h l" data-h="0" role="slider" aria-label="Footage from this time on" tabindex="0"></span><span class="h r" data-h="1" role="slider" aria-label="Footage up to this time" tabindex="0"></span></div></div>
      <div class="ed-scale mono dim"><span>${new Date(va).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}</span><span>${new Date(vb).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}</span></div>
    </div>`;
  }
  // More scenes: the best of what is left, spread through the time chosen, each placed by when it was filmed.
  function winFiner(e, want = 0, quiet = false) {
    let free = winFree(e).sort((x, y) => tOf(x) - tOf(y)), beyond = false;
    if (!free.length && winFrom(e) === 'in' && !e.win?.loading) {      // nothing left inside the chosen time: the nearest outside it
      const used = new Set(e.segs.map((s) => s.clip_id)), k = winKinds(), w0 = e.win, far0 = (c) => { const t = tOf(c); return t < w0.sel[0] ? w0.sel[0] - t : t - w0.sel[1]; };
      free = thinPhotos(e, (w0?.clips || []).filter((c) => Number.isFinite(tOf(c)) && c.usable && c.final !== 'reject' && !used.has(c.id) && (c.kind === 'video' ? k.video : k.photo) && airOk(c))).sort((x, y) => far0(x) - far0(y)).slice(0, Math.max(3, Math.ceil(e.segs.length * 0.25))).sort((x, y) => tOf(x) - tOf(y));
      beyond = free.length > 0;
    }
    if (quiet && !free.length) return 0;
    if (e.win?.loading && !free.length) { toast('Still looking for footage from this time. Try again in a moment.'); return; }
    if (!free.length) { const k = winKinds(); toast(`Every usable ${k.video && k.photo ? 'file' : k.video ? 'video clip' : 'photo'} ${winFrom(e) === 'in' ? 'from this time' : 'there'} is already in. ${winFrom(e) === 'in' ? 'Drag an end of the bar to reach further, or choose another place to look' : 'Press Wider to see further'}${k.video && k.photo ? '' : k.video ? ', or switch Photos on' : ', or switch Videos on'}.`); return; }
    const n = Math.min(free.length, want > 0 ? want : Math.max(3, Math.ceil(e.segs.length * 0.25)));
    const w = e.win, far = (c) => { const t = tOf(c); return t < w.sel[0] ? w.sel[0] - t : t - w.sel[1]; };
    const got = winFrom(e) === 'out'
      ? [...free].sort((x, y) => far(x) - far(y)).slice(0, Math.min(free.length, n * 3)).sort((x, y) => (y.score || 0) - (x.score || 0)).slice(0, n).sort((x, y) => tOf(x) - tOf(y))   // the best of the nearest
      : Array.from({ length: n }, (_, k) => free.slice(Math.floor((k * free.length) / n), Math.floor(((k + 1) * free.length) / n)).sort((x, y) => (y.score || 0) - (x.score || 0))[0]).filter(Boolean);
    const gt = got.map(tOf).filter(Number.isFinite);
    if (gt.length) w.sel = [Math.min(w.sel[0], ...gt.map((t) => t - 6e4)), Math.max(w.sel[1], ...gt.map((t) => t + 6e4))];     // the chosen time grows to hold what came in
    const lens = e.segs.map((s) => s.length).sort((x, y) => x - y), usual = lens.length ? lens[Math.floor(lens.length / 2)] : 3;
    for (const c of got) {
      e.byId[c.id] = e.byId[c.id] || c; if (!e.clips.some((x) => x.id === c.id)) e.clips.push(c);
      const start = c.kind === 'video' ? +(c.best_start || 0).toFixed(2) : 0;
      const room = c.kind === 'video' ? Math.max(0.5, (c.best_end || c.duration || usual) - start) : usual;
      let at = e.segs.findIndex((s) => tOf(e.byId[s.clip_id]) > tOf(c));
      if (at < 0) at = e.segs.length;
      const slow = c.kind === 'video' && (c.duration || 0) <= 4 && (c.fps || 0) >= 50 ? Math.max(0.25, slowTo(e, c)) : 1;      // very short, filmed fast: smooth slow motion
      e.segs.splice(at, 0, { clip_id: c.id, start, length: +Math.max(0.5, Math.min(usual, room / slow, 30)).toFixed(2), ...(slow < 1 ? { speed: slow } : {}), label: e.segs[Math.min(at, e.segs.length - 1)]?.label || '', fresh: true });
    }
    if (quiet) return got.length;
    drawEditor();
    const secs = e.segs.reduce((a, s) => a + s.length, 0);
    toast(`${plural(got.length, 'shot')} added where they were filmed (outlined on the timeline).${beyond ? ' Nothing was left inside the chosen time, so these are the nearest from just outside it, and the chosen time grew to hold them.' : ''} The video now runs ${fmtDur(secs)}. Press again for more, or Undo.`);
  }
  function winCoarser(e) {
    const can = e.segs.map((s, i) => [s, i]).filter(([s, i]) => !s.pin && i > 0 && i < e.segs.length - 1).sort((x, y) => (e.byId[x[0].clip_id]?.score || 0) - (e.byId[y[0].clip_id]?.score || 0));
    const out = new Set(can.slice(0, Math.max(1, Math.ceil(e.segs.length * 0.2))).map(([s]) => s));
    if (!out.size) { toast('Nothing left to take out: pinned shots, the first and the last stay'); return; }
    e.segs = e.segs.filter((s) => !out.has(s)); e.sel = Math.min(e.sel, e.segs.length - 1); drawEditor();
    toast(`${plural(out.size, 'shot')} taken out, the weakest first. Undo brings them back.`);
  }
  // Several shots at once: Ctrl-click to add or drop one, Shift-click for everything up to it.
  const pickOf = (e) => { e.pick = new Set([...(e.pick || [])].filter((s) => e.segs.includes(s))); return e.pick; };
  function pickClick(e, i, ev) {
    const p = pickOf(e), s = e.segs[i];
    if (ev.shiftKey) { if (!p.size && e.segs[e.sel]) p.add(e.segs[e.sel]); for (const x of e.segs.slice(Math.min(e.sel, i), Math.max(e.sel, i) + 1)) p.add(x); }
    else if (ev.ctrlKey || ev.metaKey) { p.has(s) ? p.delete(s) : p.add(s); }
    else { p.clear(); p.add(s); return false; }      // a plain click highlights that shot alone
    return true;
  }
  // Mute or unmute the chosen video shots (or the one you are on): all muted already means sound back on.
  function muteShots(e, list) {
    const vids = list.filter((q) => e.byId[q.clip_id]?.kind === 'video');
    if (!vids.length) { toast('Only video shots have a camera sound to mute.'); return; }
    const on = !vids.every((q) => q.mute);
    for (const q of vids) { if (on) q.mute = true; else delete q.mute; }
    drawEditor();
    toast(`${plural(vids.length, 'shot')} ${on ? 'muted: no camera sound, the music carries on' : 'with the camera’s sound again'}.`);
  }
  function pickRemove(e) {
    const p = pickOf(e);
    if (!p.size) return;
    const n = p.size;
    e.segs = e.segs.filter((s) => !p.has(s)); p.clear(); e.sel = Math.max(0, Math.min(e.sel, e.segs.length - 1)); drawEditor();
    toast(`${plural(n, 'shot')} taken out of the video. Undo brings them back.`);
  }
  addEventListener('keydown', (ev) => {
    const e = state.ed;
    if ((ev.key === 'z' || ev.key === 'Z') && (ev.ctrlKey || ev.metaKey) && !ev.shiftKey && e && location.hash.startsWith('#editor/') && !/^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) && !ev.target.isContentEditable) {
      const u = $('#edUndo'); if (u && !u.disabled) { ev.preventDefault(); u.click(); } return;
    }
    if ((ev.key === 'm' || ev.key === 'M') && !ev.ctrlKey && !ev.metaKey && !ev.altKey && e && location.hash.startsWith('#editor/') && $('#edStrip') && !/^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) && !ev.target.isContentEditable) {
      const p = pickOf(e); muteShots(e, p.size ? [...p] : e.segs[e.sel] ? [e.segs[e.sel]] : []); return;
    }
    if ((ev.key !== 'Delete' && ev.key !== 'Backspace' && ev.key !== 'Escape') || !e || !location.hash.startsWith('#editor/') || !$('#edStrip') || /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) || ev.target.isContentEditable) return;
    if (!pickOf(e).size) {
      if (ev.key === 'Escape' || !e.segs[e.sel] || $('#edMenu') || $('#ecBox')?.contains(ev.target) || ev.target.closest('.modal')) return;
      ev.preventDefault(); e.pick.add(e.segs[e.sel]); pickRemove(e); return;      // nothing chosen: the shot you are on
    }
    ev.preventDefault();
    if (ev.key === 'Escape') { e.pick.clear(); drawEditor(); } else pickRemove(e);
  });

  // ---- slow motion on the timeline: which shots can play slower smoothly, and by how much
  const outFps = (e) => +e.fps || +state.status?.config?.story_fps || 30;
  const slowTo = (e, c) => {      // the slowest speed that still shows a new picture every frame; 1 = cannot be slowed smoothly
    const f = +c?.fps || 0, o = outFps(e);
    if (c?.kind !== 'video' || !f) return 1;
    if (f / o >= 1.95) return +(o / f).toFixed(3);          // 60 in 30: 0.5; 120 in 30: 0.25; 60 in 24: 0.4
    if (o === 24 && f >= 29 && f <= 31) return 0.8;         // 30 in 24
    return 1;
  };
  // What a shot is, in one line: shown beside the directions while the mouse is over it on the strip.
  function shotFacts(e, i) {
    const s = e.segs[i], c = e.byId[s?.clip_id];
    if (!s) return '';
    const at = e.segs.slice(0, i).reduce((a, x) => a + x.length, 0), sp = s.speed || 1;
    const sec = (x) => `${(+x).toFixed(1)} s`;
    const d = c?.recorded_at ? new Date(c.recorded_at) : null;
    const when = d && !Number.isNaN(+d) ? `${d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })}, ${d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}` : 'date unknown';
    const bits = [
      `<b>${i + 1}. ${c?.kind === 'photo' ? 'Photo' : 'Video'}</b>`,
      when,
      c?.place ? esc(String(c.place).split(',').slice(0, 2).join(',')) : '',
      `in the video ${fmtDur(at)}–${fmtDur(at + s.length)} (${sec(s.length)})`,
      c?.kind === 'video' ? `of the clip ${sec(s.start || 0)}–${sec((s.start || 0) + s.length * sp)} of ${sec(c.duration || 0)}` : '',
      sp !== 1 ? speedSay(sp) : '',
      c?.kind === 'video' && c.fps ? `${Math.round(c.fps)} fps${slowTo(e, c) < 1 ? ' ◐' : ''}` : '',
      c?.width && c?.height ? `${c.width}×${c.height}` : '',
      c?.camera && !/^unknown/i.test(c.camera) ? esc(c.camera) : '',
      c?.score != null ? `score ${Math.round(c.score <= 1 ? c.score * 100 : c.score)} of 100` : '',
      s.mute ? 'muted' : '', s.pin ? 'pinned' : '', s.intro ? 'intro' : '',
      c?.src_name ? `<span class="mono">${esc(c.src_name)}</span>` : '',
    ];
    return bits.filter(Boolean).join(' · ');
  }
  const speedSay = (v) => (v === 1 ? 'as filmed' : v < 1 ? `${+(1 / v).toFixed(2)}× slower` : `${v}× faster`);
  function setSpeed(e, list, v) {       // v: a number, or 'slow' for each shot's own smoothest slow motion
    let n = 0;
    for (const s of list) {
      const c = e.byId[s.clip_id];
      if (c?.kind !== 'video') continue;
      const to = v === 'slow' ? slowTo(e, c) : v;
      if (v === 'slow' && to === 1) continue;
      if (to === 1) delete s.speed; else s.speed = to;
      n += 1;
    }
    drawEditor();
    toast(n ? `${plural(n, 'shot')} now ${v === 'slow' ? 'in smooth slow motion' : speedSay(v)}. Slowed shots play without the camera's sound.` : 'None of those can be slowed smoothly: they were filmed at the video’s own frame rate. Right-click for 2× slower with blended frames.');
  }
  // ---- the strip zoomed in, shots trimmed by their edges, and where a clip starts slipped by Alt-drag.
  // Trims close up behind them (nothing is left blank): the shots after move. Shift-drag an edge to roll it instead
  // (the shot beside it takes up the difference, so nothing after moves). Cuts snap to the song's beats; Alt for none.
  const ZOOMS = [1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32];
  const zoomOf = (e) => e.zoom || 1;
  function beatGrid(e, total) {
    if (!e.track_id) return null;
    const key = `${e.track_id}:${songAt(e).toFixed(2)}`;
    if (e.grid && e.grid.key === key) return e.grid.beats;
    if (!e.gridAsk || e.gridAsk !== key) {
      e.gridAsk = key;
      api(`/stories/${e.id}/song-parts`, { method: 'POST', body: { track_id: e.track_id, offset: songAt(e), total: Math.max(total * 2, total + 60) } })
        .then((r) => { const bt = r.beats || [], half = []; bt.forEach((t, k) => { half.push(t); if (k + 1 < bt.length) half.push((t + bt[k + 1]) / 2); }); e.grid = { key, beats: half, period: r.period }; })
        .catch(() => { e.gridAsk = null; });
    }
    return null;
  }
  const snapTo = (grid, t) => { if (!grid || !grid.length) return t; let best = grid[0]; for (const g of grid) { if (Math.abs(g - t) < Math.abs(best - t)) best = g; if (g > t + 1) break; } return Math.abs(best - t) < 0.6 ? best : t; };
  function zoomBar(e) {
    const z = zoomOf(e);
    return `<div class="ed-zoombar"><span class="dim">Zoom</span><button class="btn ghost sm" id="edZOut" ${z <= 1 ? 'disabled' : ''} aria-label="Zoom out">−</button><input type="range" id="edZoom" min="0" max="${ZOOMS.length - 1}" step="1" value="${Math.max(0, ZOOMS.indexOf(z))}" aria-label="Zoom into the strip"><button class="btn ghost sm" id="edZIn" ${z >= ZOOMS[ZOOMS.length - 1] ? 'disabled' : ''} aria-label="Zoom in">+</button><button class="btn ghost sm" id="edZFit" ${z === 1 ? 'disabled' : ''}>Fit</button><span class="dim mono" style="min-width:34px">${z}×</span>
      <span class="dim ed-zoomsay">Drag the edge of a shot to make it longer or shorter: the shots after close up, and the cut snaps to the beat (hold <kbd>Alt</kbd> for no snapping, <kbd>Shift</kbd> to roll the cut so nothing after moves). <kbd>Alt</kbd>-drag a video shot to change where in the clip it starts. <kbd>Ctrl</kbd>+scroll zooms.</span></div>`;
  }
  function wireTrim(e, v, total) {
    const wrap = $('#edZoomWrap', v), strip = $('#edStrip', v), hv = $('#edHover', v);
    if (!wrap || !strip) return;
    if (e.zoomLeft != null) wrap.scrollLeft = e.zoomLeft;
    wrap.onscroll = () => { e.zoomLeft = wrap.scrollLeft; };
    const setZoom = (z, at = wrap.clientWidth / 2) => {
      const old = zoomOf(e), frac = (wrap.scrollLeft + at) / (wrap.scrollWidth || 1);
      e.zoom = z; drawEditor();
      const w2 = $('#edZoomWrap'); if (w2) { w2.scrollLeft = Math.max(0, frac * w2.scrollWidth - at); e.zoomLeft = w2.scrollLeft; }
      return old;
    };
    const around = () => {     // the highlighted shot stays where it is, when it is in view; otherwise the middle
      const sb = $(`[data-blk="${e.sel}"]`, v), wr = wrap.getBoundingClientRect();
      if (!sb) return wrap.clientWidth / 2;
      const r = sb.getBoundingClientRect(), mid = r.left + r.width / 2 - wr.left;
      return mid >= 0 && mid <= wrap.clientWidth ? mid : wrap.clientWidth / 2;
    };
    const step = (d) => { const i = Math.max(0, ZOOMS.indexOf(zoomOf(e))); setZoom(ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, i + d))], around()); };
    $('#edZIn', v).onclick = () => step(1); $('#edZOut', v).onclick = () => step(-1);
    $('#edZFit', v).onclick = () => { e.zoomLeft = 0; setZoom(1); };
    $('#edZoom', v).oninput = (ev) => setZoom(ZOOMS[+ev.target.value], around());
    wrap.onwheel = (ev) => { if (!ev.ctrlKey && !ev.metaKey) return; ev.preventDefault(); const i = Math.max(0, ZOOMS.indexOf(zoomOf(e))), j = Math.max(0, Math.min(ZOOMS.length - 1, i + (ev.deltaY < 0 ? 1 : -1))); if (j !== i) setZoom(ZOOMS[j], ev.clientX - wrap.getBoundingClientRect().left); };
    const grid = beatGrid(e, total);
    const perSec = () => (strip.clientWidth - 12 - 2 * Math.max(0, e.segs.length - 1)) / Math.max(0.1, e.segs.reduce((a, s) => a + s.length, 0));
    const startOf = (i) => e.segs.slice(0, i).reduce((a, s) => a + s.length, 0);
    const room = (s) => { const c = e.byId[s.clip_id]; return c?.kind === 'video' && c.duration > 0 ? c.duration : Infinity; };
    const MIN = 0.25;
    const tell = (html) => { if (hv) { hv.innerHTML = html; hv.classList.add('on'); } };
    $$('[data-blk]', v).forEach((b) => {
      const i = +b.dataset.blk, s = e.segs[i];
      const begin = (ev, mode) => {
        ev.preventDefault(); ev.stopPropagation();
        b.draggable = false; b.setPointerCapture(ev.pointerId);
        const d = { mode, x: ev.clientX, per: perSec(), len: s.length, st: s.start || 0, sp: s.speed || 1, t0: startOf(i), moved: false,
          prev: e.segs[i - 1] && { len: e.segs[i - 1].length, st: e.segs[i - 1].start || 0 }, next: e.segs[i + 1] && { len: e.segs[i + 1].length, st: e.segs[i + 1].start || 0 } };
        b.onpointermove = (mv) => {
          const dt = (mv.clientX - d.x) / d.per;
          if (Math.abs(mv.clientX - d.x) > 2) d.moved = true;
          if (!d.moved) return;
          const free = mv.altKey, roll = mv.shiftKey, sp = d.sp;
          if (d.mode === 'slip') {       // the same place in the video, a different moment of the clip
            const st = Math.max(0, Math.min(room(s) - d.len * sp, d.st - dt * sp));
            s.start = +st.toFixed(2);
            tell(`Shot ${i + 1} now starts <b>${st.toFixed(1)} s</b> into its clip (it was ${d.st.toFixed(1)} s). Its place and length in the video stay.`);
          } else if (d.mode === 'r') {
            let end = d.t0 + d.len + dt;
            if (!free) end = snapTo(grid, end);
            let len = Math.max(MIN, end - d.t0);
            len = Math.min(len, (room(s) - d.st) / sp);
            const nx = e.segs[i + 1];
            if (roll && nx && d.next) {      // the next shot gives or takes the difference
              const diff = len - d.len, nlen = d.next.len - diff, nst = d.next.st + diff * (nx.speed || 1);
              if (nlen < MIN || nst < 0 || nst + nlen * (nx.speed || 1) > room(nx)) return;
              nx.length = +nlen.toFixed(3); nx.start = +nst.toFixed(2);
            }
            s.length = +len.toFixed(3);
            tell(`Shot ${i + 1}: <b>${s.length.toFixed(2)} s</b>${grid && !free ? ', the cut on the beat' : ''}${roll && nx ? `; shot ${i + 2} ${s.length > d.len ? 'starts later' : 'starts earlier'}, nothing after moves` : '; the shots after move with it'}.`);
          } else {            // the left edge: where the shot starts in its clip
            let cut = d.t0 + dt;
            if (!free) cut = snapTo(grid, cut);
            let move = cut - d.t0;
            move = Math.max(-d.st / sp, Math.min(d.len - MIN, move));
            if (e.byId[s.clip_id]?.kind !== 'video') move = Math.max(move, -Infinity);
            const pv = e.segs[i - 1];
            if (roll && pv && d.prev) {      // the shot before gives or takes the difference: the cut moves, nothing after does
              const plen = d.prev.len + move;
              if (plen < MIN || d.prev.st + plen * (pv.speed || 1) > room(pv)) return;
              pv.length = +plen.toFixed(3);
            }
            s.start = +Math.max(0, d.st + move * sp).toFixed(2);
            s.length = +(d.len - move).toFixed(3);
            tell(`Shot ${i + 1} now starts <b>${(s.start || 0).toFixed(1)} s</b> into its clip, <b>${s.length.toFixed(2)} s</b> long${roll && pv ? `; shot ${i} ${move > 0 ? 'runs longer' : 'ends sooner'}, nothing after moves` : '; the shots after close up'}.`);
          }
          b.style.flexGrow = Math.max(0.2, s.length); b.style.flexBasis = '0';
          if (d.mode !== 'slip') { const n = e.segs[i + 1], p = e.segs[i - 1]; const nb = $(`[data-blk="${i + 1}"]`, v), pb = $(`[data-blk="${i - 1}"]`, v); if (nb && n) nb.style.flexGrow = Math.max(0.2, n.length); if (pb && p) pb.style.flexGrow = Math.max(0.2, p.length); }
        };
        b.onpointerup = b.onpointercancel = () => {
          b.onpointermove = null; b.onpointerup = null; b.onpointercancel = null; b.draggable = true;
          if (d.moved) { e.sel = i; e.trimmed = true; drawEditor(); }
        };
      };
      $$('[data-eh]', b).forEach((h) => (h.onpointerdown = (ev) => { if (ev.button === 0) begin(ev, h.dataset.eh); }));
      const was = b.onpointerdown;
      b.onpointerdown = (ev) => {
        if (ev.altKey && ev.button === 0 && e.byId[s.clip_id]?.kind === 'video' && !ev.target.closest('[data-eh]')) { begin(ev, 'slip'); return; }
        if (was) was(ev);
      };
    });
  }
  // ---- the best part of each clip, for the chosen shots: their place and length stay, where they start in the clip moves
  async function bestParts(e, list) {
    const shots = e.segs.filter((s) => list.includes(s) && e.byId[s.clip_id]?.kind === 'video');
    if (!shots.length) { toast('Choose video shots: photos have no parts to pick.'); return; }
    const taken = e.segs.filter((s) => !shots.includes(s) && e.byId[s.clip_id]?.kind === 'video').map((s) => ({ clip_id: s.clip_id, start: s.start, length: s.length, speed: s.speed || 1 }));
    try {
      const r = await api('/clips/best-parts', { method: 'POST', body: { shots: shots.map((s) => ({ clip_id: s.clip_id, start: s.start, length: s.length, speed: s.speed || 1 })), taken } });
      const by = { mine: 0, best: 0, good: 0, quality: 0, whole: 0 };
      let moved = 0;
      shots.forEach((s, k) => { const p = r.parts[k]; if (!p || p.from === 'photo') return; by[p.from] += 1; if (Math.abs((s.start || 0) - p.start) > 0.05) moved += 1; s.start = p.start; });
      drawEditor();
      const say = [[by.mine, 'a moment you marked'], [by.best, 'the best moment the analysis found'], [by.good, 'another good moment'], [by.quality, 'the stretch with the best picture'], [by.whole, 'the whole clip (it is no longer than the shot)']].filter(([n]) => n).map(([n, w]) => `${n} ${w}`).join(', ');
      const photos = list.length - shots.length;
      toast(`${plural(shots.length, 'shot')} now ${shots.length === 1 ? 'plays' : 'play'} the best part of ${shots.length === 1 ? 'its' : 'their'} clip${moved < shots.length ? ` (${moved} moved; the others already did)` : ''}: ${say}. Places and lengths stay, so the cuts stay on the beat. A clip used twice shows two different parts.${photos ? ` ${plural(photos, 'photo')} left as ${photos === 1 ? 'it is' : 'they are'}.` : ''} Undo takes it back.`);
    } catch (err) { toast(err.message); }
  }
  // ---- steady starts: a shot that opens on a shaky camera starts a little earlier or later in its clip, where the
  // camera is steady. Place and length stay; shots that already start smoothly are not touched.
  async function steadyStarts(e, list) {
    const shots = e.segs.filter((s) => list.includes(s) && e.byId[s.clip_id]?.kind === 'video');
    if (!shots.length) { toast('Choose video shots: photos do not shake.'); return; }
    const taken = e.segs.filter((s) => !shots.includes(s) && e.byId[s.clip_id]?.kind === 'video').map((s) => ({ clip_id: s.clip_id, start: s.start, length: s.length, speed: s.speed || 1 }));
    try {
      const r = await api('/clips/steady-starts', { method: 'POST', body: { shots: shots.map((s) => ({ clip_id: s.clip_id, start: s.start, length: s.length, speed: s.speed || 1 })), taken } });
      const n = { moved: 0, smooth: 0, none: 0, unmeasured: 0 };
      shots.forEach((s, k) => { const p = r.parts[k]; if (!p) return; if (p.moved) { n.moved += 1; s.start = p.start; } else if (p.why in n) n[p.why] += 1; else n.smooth += 1; });
      drawEditor();
      const one = shots.length === 1;
      toast(one
        ? (n.moved ? `Shot ${e.segs.indexOf(shots[0]) + 1} now starts at ${shots[0].start.toFixed(1)} s, where the camera is steady. Its place and length stay. Undo takes it back.`
          : n.smooth ? 'This shot already starts steady, so it stays where it is.' : n.none ? 'The camera shakes wherever this shot could start nearby. Try another part of the clip on the strip, or another clip.' : 'This clip’s camera moves were not measured, so it stays. Analyze the shoot again to measure them.')
        : `${n.moved ? `${plural(n.moved, 'shot')} now start${n.moved === 1 ? 's' : ''} where the camera is steady` : 'No shot moved'}${n.smooth ? `; ${n.smooth} already started smoothly and stayed` : ''}${n.none ? `; ${n.none} shake${n.none === 1 ? 's' : ''} wherever ${n.none === 1 ? 'it' : 'they'} could start nearby` : ''}${n.unmeasured ? `; ${n.unmeasured} not measured` : ''}. Places and lengths stay, so the cuts stay on the beat.${n.moved ? ' Undo takes it back.' : ''}`);
    } catch (err) { toast(err.message); }
  }
  // the strip under the player: the whole clip, where its camera shakes, and the part this shot plays. Click to start there.
  function shakeOf(e, id) {
    e.shake ||= {};
    if (!(id in e.shake)) {
      e.shake[id] = null;
      api(`/clips/${id}/moments`).then((m) => { e.shake[id] = m.shake_curve || []; if (state.ed === e) drawEditor(); }).catch(() => { e.shake[id] = []; });
    }
    return e.shake[id];
  }
  function startHtml(e, s, c) {
    const dur = c.duration || 0, use = s.length * (s.speed || 1), at = s.start || 0;
    if (!(dur > 0)) return '';
    const curve = shakeOf(e, c.id);
    const i0 = curve && curve.length ? Math.floor((at / dur) * curve.length) : 0;
    const opening = curve && curve.length ? curve.slice(i0, Math.max(i0 + 1, Math.ceil((Math.min(dur, at + Math.min(1.5, use)) / dur) * curve.length))) : [];
    const say = curve === null ? 'Reading where the camera shakes…' : !curve.length ? 'Where the camera shakes was not measured for this clip.'
      : opening.some((x) => x >= 1) ? '<b class="bad-t">Opens on a shaky camera.</b> Try <b>Steadier start</b>, or click a calm part of the strip.' : 'Opens steady.';
    return `<div class="ed-start"><div class="ed-shake" id="edShake" role="slider" tabindex="0" aria-label="Where this shot starts in its clip" aria-valuemin="0" aria-valuemax="${dur.toFixed(1)}" aria-valuenow="${at.toFixed(1)}" title="The whole clip. Red is where the camera shakes, green where it is steady. The box is the part this shot plays: click anywhere to start there, or use the arrow keys.">${(curve || []).map((x) => `<i style="background:${x >= 1 ? 'var(--bad)' : x >= 0.6 ? 'rgba(232,176,74,.8)' : 'var(--good)'};opacity:${x >= 1 ? 0.85 : (0.35 + 0.3 * x).toFixed(2)}"></i>`).join('')}<span class="ed-part" style="left:${(at / dur) * 100}%;width:${(Math.min(use, dur - at) / dur) * 100}%"></span></div>
      <div class="ed-start-row"><span class="dim">Starts <b class="mono" style="color:var(--fg)">${at.toFixed(1)} s</b> into the clip · ${say}</span>
        <span style="display:flex;gap:4px;flex-wrap:wrap"><button class="btn ghost sm" data-nudge="-0.5" title="Start half a second earlier in the clip">◂ ½ s</button><button class="btn ghost sm" data-nudge="-0.1" title="Start a tenth of a second earlier">◂ 0.1</button><button class="btn ghost sm" data-nudge="0.1" title="Start a tenth of a second later">0.1 ▸</button><button class="btn ghost sm" data-nudge="0.5" title="Start half a second later in the clip">½ s ▸</button><button class="btn sm" id="edSteady" title="Moves the start to the nearest place in the clip where the camera is steady. A shot that already starts steady stays. Place and length in the video stay.">〰 Steadier start</button></span></div></div>`;
  }
  // move where a shot starts in its clip, keeping its length and place in the video
  function nudgeStart(e, s, to) {
    const c = e.byId[s.clip_id];
    if (c?.kind !== 'video' || !(c.duration > 0)) return;
    s.start = +Math.max(0, Math.min(to, c.duration - s.length * (s.speed || 1))).toFixed(2);
    drawEditor();
  }
  // ---- fewer cuts: pieces of one video side by side become one shot; runs of very quick cuts are thinned.
  // The total time stays, so every cut after them stays on the beat. Pinned shots are never joined or taken out.
  const QUICK = 1.0;
  async function fewerCuts(e, list) {
    const on = new Set(list.length ? list : e.segs);
    const room = (s, len) => { const c = e.byId[s.clip_id]; return c?.kind !== 'video' || !(c.duration > 0) || len * (s.speed || 1) <= c.duration + 0.01; };
    const vid = (s) => e.byId[s.clip_id]?.kind === 'video';
    const joined = new Set();
    let joins = 0, thinned = 0, long = 0;
    // 1. one video cut into pieces in a row (or with one quick shot of something else between them): one shot
    for (let i = 0; i < e.segs.length - 1; i++) {
      const a = e.segs[i];
      if (!on.has(a) || a.pin || !vid(a)) continue;
      for (const gap of [1, 2]) {
        const b = e.segs[i + gap], mid = gap === 2 ? e.segs[i + 1] : null;
        if (!b || !on.has(b) || b.pin || b.clip_id !== a.clip_id || (b.speed || 1) !== (a.speed || 1)) continue;
        if (mid && (!on.has(mid) || mid.pin || mid.length >= QUICK || a.length >= 2 * QUICK || b.length >= 2 * QUICK)) continue;
        const len = +(a.length + b.length + (mid ? mid.length : 0)).toFixed(3);
        if (!room(a, len)) { long += 1; continue; }
        a.length = len;
        if (!a.words && b.words) a.words = b.words;
        if (mid) e.pick?.delete(mid);
        e.pick?.delete(b);
        e.segs.splice(i + 1, gap);
        joined.add(a); joins += gap; i -= 1;
        break;
      }
    }
    // 2. runs of three or more very quick cuts: every second one goes, its time to the shot before it (or after it)
    const drop = [];
    for (let i = 0; i < e.segs.length; ) {
      let j = i;
      while (j < e.segs.length && on.has(e.segs[j]) && e.segs[j].length < QUICK) j++;
      if (j - i >= 3) for (let k = i + 1; k < j; k += 2) drop.push(k);
      i = Math.max(j, i + 1);
    }
    for (const k of drop.reverse()) {
      const s = e.segs[k], before = e.segs[k - 1], after = e.segs[k + 1];
      if (s.pin) continue;
      const to = !before.pin && room(before, before.length + s.length) ? before : after && on.has(after) && !after.pin && room(after, after.length + s.length) ? after : null;
      if (!to) continue;
      to.length = +(to.length + s.length).toFixed(3);
      e.pick?.delete(s);
      e.segs.splice(k, 1); thinned += 1;
      if (vid(to)) joined.add(to);
    }
    if (!joins && !thinned) { toast(long ? `${plural(long, 'pair')} of pieces of one video side by side, but together they run longer than the clip, so they cannot play as one shot. Shorten them first (♩ Counts), or remove one.` : `No cuts to take out${list.length ? ' among the chosen shots' : ''}: no video is cut into pieces side by side and there is no run of three or more quick cuts (under ${QUICK} s each). Pinned shots are left as they are.`); return; }
    for (const s of joined) {       // a longer shot may run past its clip from where it started: start earlier
      const c = e.byId[s.clip_id];
      if (c?.kind === 'video' && c.duration > 0) s.start = +Math.max(0, Math.min(s.start || 0, c.duration - s.length * (s.speed || 1))).toFixed(2);
    }
    e.sel = Math.max(0, Math.min(e.sel, e.segs.length - 1));
    drawEditor();
    const say = [joins && `${plural(joins, 'cut')} inside one video taken out (its pieces now play as one shot)`, thinned && `${plural(thinned, 'quick cut')} thinned out of fast runs (the time went to the shot beside each)`].filter(Boolean).join('; ');
    const vids = [...joined].filter((s) => e.segs.includes(s));
    if (vids.length) {
      try {
        const taken = e.segs.filter((s) => !vids.includes(s) && vid(s)).map((s) => ({ clip_id: s.clip_id, start: s.start, length: s.length, speed: s.speed || 1 }));
        const r = await api('/clips/best-parts', { method: 'POST', body: { shots: vids.map((s) => ({ clip_id: s.clip_id, start: s.start, length: s.length, speed: s.speed || 1 })), taken } });
        vids.forEach((s, k) => { const p = r.parts[k]; if (p && p.from !== 'photo') s.start = p.start; });
        drawEditor();
      } catch { /* the joined shots keep where they started */ }
    }
    toast(`${say}. The video is as long as before, so every cut after these stays on the beat.${vids.length ? ' The longer shots now play the best part of their clip at their new length.' : ''} Undo takes it back.`);
  }
  // ---- how many counts (beats of the song) a shot lasts
  const COUNTS = [1, 2, 4, 8, 16];
  const beatOf = (e) => { const t = state.tracks.find((x) => x.id === e.track_id); return t && t.bpm > 30 ? { sec: 60 / t.bpm, bpm: Math.round(t.bpm) } : { sec: 0.5, bpm: 0 }; };
  // Each chosen shot lasts `each` counts, or `together` counts are shared out over them (in whole counts where they can be).
  // The shots after move with them by whole counts, so cuts that were on the beat stay on it.
  function setCounts(e, list, each, together) {
    const b = beatOf(e), shots = e.segs.filter((q) => list.includes(q));
    if (!shots.length) return;
    let per = shots.map(() => each);
    if (together) {
      const base = Math.floor(together / shots.length), rest = together - base * shots.length;
      per = base >= 1 ? shots.map((_, k) => base + (k < rest ? 1 : 0)) : shots.map(() => together / shots.length);      // fewer counts than shots: half-counts
    }
    let slowed = 0, short = 0;
    shots.forEach((s, k) => {
      const len = +(per[k] * b.sec).toFixed(3), c = e.byId[s.clip_id];
      if (c?.kind === 'video' && c.duration > 0) {
        let sp = s.speed || 1;
        if (len * sp > c.duration) {            // the clip is too short at this speed: slowed to fill, never below a quarter
          const want = Math.max(0.25, +(c.duration / len).toFixed(3));
          if (want < sp) { sp = want; slowed += 1; }
        }
        if (len * sp > c.duration) short += 1;
        s.speed = sp;
        s.start = +Math.max(0, Math.min(s.start || 0, c.duration - len * sp)).toFixed(2);
        s.length = +Math.min(len, c.duration / sp).toFixed(3);
      } else s.length = len;
    });
    const say = together ? `${plural(shots.length, 'shot')} now share ${plural(together, 'count')} (${per.every((x) => x === per[0]) ? `${+per[0].toFixed(2)} each` : per.map((x) => +x.toFixed(2)).join(', ')})` : shots.length > 1 ? `${plural(shots.length, 'shot')} now last ${plural(each, 'count')} each` : `The shot now lasts ${plural(each, 'count')}`;
    drawEditor();
    toast(`${say}, ${fmtDur(shots.reduce((a, s) => a + s.length, 0))}${b.bpm ? ` at ${b.bpm} BPM` : ' (no song under the video, so a count is half a second)'}. The shots after them moved by whole counts, so they stay on the beat.${slowed ? ` ${plural(slowed, 'clip')} too short for that slowed to fill it.` : ''}${short ? ` ${plural(short, 'clip')} too short even slowed: ${short === 1 ? 'it ends' : 'they end'} early.` : ''} Undo takes it back.`);
  }
  function countsMenu(e, list, x, y) {
    menuOff();
    const b = beatOf(e), m = document.createElement('div');
    m.id = 'edMenu'; m.className = 'ed-menu panel'; m.setAttribute('role', 'menu');
    const it = (k, label, note = '') => `<button role="menuitem" data-c="${k}"><span>${label}</span>${note ? `<small class="dim">${note}</small>` : ''}</button>`;
    const n = list.length;
    m.innerHTML = `<b>${n > 1 ? `${plural(n, 'shot')}: how many counts` : 'How many counts'}</b>
      ${COUNTS.map((c) => it('e' + c, n > 1 ? `Each ${plural(c, 'count')}` : plural(c, 'count'), fmtDur(c * b.sec * n))).join('')}
      ${n > 1 ? `<hr>${[4, 8, 16, 32, 64, 128].filter((c) => c >= n / 2).slice(0, 4).map((c) => it('t' + c, `${c} counts between them`, `about ${+(c / n).toFixed(1)} each, ${fmtDur(c * b.sec)}`)).join('')}` : ''}
      <hr><label class="ed-menu-own"><span>Or</span><input class="input sm" type="number" min="0.5" max="64" step="0.5" id="edCountsOwn" value="${n > 1 ? 2 : 4}" aria-label="Counts"><span>counts ${n > 1 ? '<select class="input sm" id="edCountsHow" aria-label="Each or between them"><option value="e">each</option><option value="t">between them</option></select>' : ''}</span><button class="btn sm" id="edCountsGo">Set</button></label>
      <small class="dim" style="padding:2px 8px 4px">${b.bpm ? `${b.bpm} BPM: a count is ${b.sec.toFixed(2)} s` : 'No song yet: a count is half a second'}</small>`;
    document.body.append(m);
    const r = m.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(x, innerWidth - r.width - 8))}px`; m.style.top = `${Math.max(8, Math.min(y, innerHeight - r.height - 8))}px`;
    $$('[data-c]', m).forEach((btn) => (btn.onclick = () => { const k = btn.dataset.c; menuOff(); k[0] === 'e' ? setCounts(e, list, +k.slice(1)) : setCounts(e, list, 0, +k.slice(1)); }));
    const own = () => { const v = +$('#edCountsOwn').value, how = $('#edCountsHow')?.value || 'e'; if (!(v >= 0.5 && v <= 64)) { toast('Between half a count and 64 counts'); return; } menuOff(); how === 'e' ? setCounts(e, list, v) : setCounts(e, list, 0, v); };
    $('#edCountsGo').onclick = own;
    $('#edCountsOwn').onkeydown = (ev) => { if (ev.key === 'Enter') own(); };
    m.querySelector('button')?.focus();
  }
  // The shots around this one that were taken together: next to each other on the strip, of one set, or shot within two minutes of the one beside
  function clusterOf(e, i) {
    const t = (q) => tOf(e.byId[q.clip_id] || {}), same = (a, b) => { const x = e.byId[a.clip_id] || {}, y = e.byId[b.clip_id] || {}; return (x.set_id && x.set_id === y.set_id) || (Number.isFinite(t(a)) && Number.isFinite(t(b)) && Math.abs(t(a) - t(b)) <= CLUSTER_GAP); };
    let a = i, z = i;
    while (a > 0 && same(e.segs[a - 1], e.segs[a])) a -= 1;
    while (z < e.segs.length - 1 && same(e.segs[z], e.segs[z + 1])) z += 1;
    return e.segs.slice(a, z + 1);
  }
  // ---- shots by their quality rating: not rated yet, rejected, a close call, a keeper; or under a score
  const RATES = [['none', 'Not rated yet'], ['reject', 'Rated poorly (rejected)'], ['review', 'Just good (a close call)'], ['keep', 'Keepers']];
  const rateOf = (e, s) => { const c = e.byId[s.clip_id] || {}, f = c.final || c.user_verdict || c.verdict; return f === 'keep' || f === 'review' || f === 'reject' ? f : 'none'; };
  function rateMenu(e, x, y) {
    menuOff();
    const k = (state.edRate ||= { kind: 'all', want: new Set(['none', 'reject']), under: 0 });
    const m = document.createElement('div');
    m.id = 'edMenu'; m.className = 'ed-menu panel ed-rate'; m.setAttribute('role', 'dialog'); m.setAttribute('aria-label', 'Choose or remove shots by their rating');
    const kindOk = (s) => k.kind === 'all' || (e.byId[s.clip_id]?.kind === 'photo') === (k.kind === 'photo');
    const hits = () => e.segs.filter((s) => kindOk(s) && (k.want.has(rateOf(e, s)) || (k.under && (e.byId[s.clip_id]?.score ?? 101) < k.under)));
    const draw = () => {
      const n = (r) => e.segs.filter((s) => kindOk(s) && rateOf(e, s) === r).length, h = hits(), pinned = h.filter((s) => s.pin).length;
      m.innerHTML = `<b>Shots by their rating</b>
        <div class="seg" style="margin:4px 8px">${[['all', 'Photos and videos'], ['photo', 'Photos'], ['video', 'Videos']].map(([v, l]) => `<button data-rk="${v}" class="${k.kind === v ? 'on' : ''}">${l}</button>`).join('')}</div>
        ${RATES.map(([r, l]) => `<label class="ed-rate-row"><input type="checkbox" data-rr="${r}" ${k.want.has(r) ? 'checked' : ''}><span>${l}</span><small class="dim">${n(r)}</small></label>`).join('')}
        <label class="ed-rate-row"><span>and any with a score under</span><select class="input sm" id="edRateUnder" aria-label="Score under">${[0, 30, 40, 50, 60, 70].map((v) => `<option value="${v}" ${k.under === v ? 'selected' : ''}>${v ? v : 'no limit'}</option>`).join('')}</select></label>
        <div class="ed-rate-go"><span class="dim">${plural(h.length, 'shot')}${pinned ? `, ${pinned} pinned (kept)` : ''}</span><button class="btn sm" id="edRatePick" ${h.length ? '' : 'disabled'}>Choose them</button><button class="btn sm danger" id="edRateRm" ${h.length - pinned ? '' : 'disabled'}>Remove ${plural(h.length - pinned, 'shot')}</button></div>`;
      $$('[data-rk]', m).forEach((b) => (b.onclick = () => { k.kind = b.dataset.rk; draw(); }));
      $$('[data-rr]', m).forEach((b) => (b.onchange = () => { b.checked ? k.want.add(b.dataset.rr) : k.want.delete(b.dataset.rr); draw(); }));
      $('#edRateUnder', m).onchange = (ev) => { k.under = +ev.target.value; draw(); };
      $('#edRatePick', m).onclick = () => { e.pick = new Set(h); menuOff(); drawEditor(); toast(`${plural(h.length, 'shot')} chosen, outlined on the strip. Press Delete to take them out, or look them over first.`); };
      $('#edRateRm', m).onclick = () => {
        const go = h.filter((s) => !s.pin);
        if (go.length >= e.segs.length) { toast('That would take out every shot. Leave something in.'); return; }
        const secs = go.reduce((a, s) => a + s.length, 0);
        e.segs = e.segs.filter((s) => !go.includes(s)); e.pick = new Set(); e.sel = Math.min(e.sel, e.segs.length - 1);
        menuOff(); drawEditor();
        toast(`${plural(go.length, 'shot')} taken out (${fmtDur(secs)})${pinned ? `; ${pinned} pinned kept` : ''}. The video is now ${fmtDur(e.segs.reduce((a, s) => a + s.length, 0))}: press ♪ Vary the cuts to lay the rest on the song again, or + More scenes to fill. Undo takes it back.`);
      };
    };
    draw();
    document.body.append(m);
    const r = m.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(x, innerWidth - r.width - 8))}px`; m.style.top = `${Math.max(8, Math.min(y, innerHeight - r.height - 8))}px`;
  }
  const menuOff = () => { const m = $('#edMenu'); if (m) m.remove(); };
  addEventListener('pointerdown', (ev) => { if (!ev.target.closest?.('#edMenu')) menuOff(); });
  addEventListener('keydown', (ev) => { if (ev.key === 'Escape') menuOff(); });
  function shotMenu(e, i, x, y) {
    menuOff();
    const p = pickOf(e), s = e.segs[i];
    const list = p.has(s) && p.size > 1 ? [...p] : [s];
    const vids = list.filter((q) => e.byId[q.clip_id]?.kind === 'video');
    const smooth = vids.map((q) => slowTo(e, e.byId[q.clip_id])).filter((v) => v < 1);
    const m = document.createElement('div');
    m.id = 'edMenu'; m.className = 'ed-menu panel'; m.setAttribute('role', 'menu');
    const it = (k, label, note = '', off = false) => `<button role="menuitem" data-m="${k}" ${off ? 'disabled' : ''}><span>${label}</span>${note ? `<small class="dim">${note}</small>` : ''}</button>`;
    m.innerHTML = `<b>${list.length > 1 ? plural(list.length, 'shot') : `Shot ${i + 1}`}</b>
      ${vids.length ? `${it('slow', '◐ Smooth slow motion', smooth.length ? `${speedSay(Math.min(...smooth))}${smooth.length < vids.length ? `, ${smooth.length} of ${vids.length}` : ''}` : 'not at this frame rate', !smooth.length)}
      ${[[0.5, '2× slower'], [0.25, '4× slower'], [0.125, '8× slower'], [1, 'As filmed'], [2, '2× faster'], [4, '4× faster']].map(([v, l]) => it('sp' + v, l, v < 1 && !smooth.some((q) => q <= v + 0.001) ? 'frames blended' : '')).join('')}<hr>` : ''}
      ${vids.length ? it('mute', vids.every((q) => q.mute) ? 'Sound on: the camera’s own' : 'Mute: no camera sound', 'M') : ''}
      ${FINER.map(([k, name, say]) => it('fine-' + k, `✂ Cut finer: ${name.toLowerCase()}`, say)).join('')}<hr>
      ${it('vary', list.length > 1 ? '♪ Cut these by the instruments' : '♪ Cut its cluster by the instruments', e.track_id ? (list.length > 1 ? 'only these, on their stretch of the song' : clusterOf(e, i).length > 1 ? `the ${clusterOf(e, i).length} shots taken together` : 'none: taken on its own') : 'needs a song', !e.track_id || (list.length < 2 && clusterOf(e, i).length < 2))}
      ${vids.length ? it('best', list.length > 1 ? '★ Use their best parts' : '★ Use its best part', 'the clip’s best moment at this length') : ''}
      ${list.length > 1 ? it('fewer', '⇥ Fewer cuts', 'join pieces of one video, thin quick runs') : ''}
      ${it('counts', '♩ How many counts…', list.length > 1 ? 'each, or shared between them' : `now ${+(s.length / beatOf(e).sec).toFixed(1)}`)}
      ${it('cluster', '⊞ Choose its cluster', (() => { const c = clusterOf(e, i).length; return c > 1 ? `${c} shots taken together` : 'none: taken on its own'; })(), clusterOf(e, i).length < 2)}<hr>
      ${it('pin', list.every((q) => q.pin) ? 'Unpin' : 'Pin: keep when the cut is reworked')}
      ${it('dup', 'Use again right after', '', list.length > 1)}
      ${it('rm', list.length > 1 ? `Remove these ${list.length}` : 'Remove', 'Backspace')}`;
    document.body.append(m);
    const r = m.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(x, innerWidth - r.width - 8))}px`; m.style.top = `${Math.max(8, Math.min(y, innerHeight - r.height - 8))}px`;
    $$('[data-m]', m).forEach((b) => (b.onclick = () => {
      const k = b.dataset.m; menuOff();
      if (k === 'slow') setSpeed(e, list, 'slow');
      else if (k.startsWith('sp')) setSpeed(e, list, +k.slice(2));
      else if (k === 'mute') muteShots(e, list);
      else if (k.startsWith('fine-')) { e.pick = new Set(list); cutFiner(e, k.slice(5)).catch((err) => { toast(err.message); drawEditor(); }); }
      else if (k === 'pin') { const on = !list.every((q) => q.pin); for (const q of list) q.pin = on; drawEditor(); }
      else if (k === 'dup') { e.segs.splice(i + 1, 0, JSON.parse(JSON.stringify({ ...s, pin: false }))); e.sel = i + 1; drawEditor(); }
      else if (k === 'rm') { e.pick = new Set(list); pickRemove(e); }
      else if (k === 'counts') countsMenu(e, list, x, y);
      else if (k === 'best') bestParts(e, list);
      else if (k === 'fewer') fewerCuts(e, list);
      else if (k === 'vary') { e.pick = new Set(list.length > 1 ? list : clusterOf(e, i)); drawEditor(); $('#edVary')?.click(); }
      else if (k === 'cluster') { const c = clusterOf(e, i); e.pick = new Set(c); drawEditor(); toast(`${plural(c.length, 'shot')} taken together chosen (shots ${e.segs.indexOf(c[0]) + 1} to ${e.segs.indexOf(c[c.length - 1]) + 1}). Press ♪ Vary the cuts by the instruments to cut only these by the song, set how many counts they last with ♩ Counts, or drag, slow or remove them together.`); }
    }));
    m.querySelector('button:not([disabled])')?.focus();
  }

  function drawEditor() {
    const v = $('#v-editor');
    const e = state.ed;
    // every change to the cut is remembered, so Undo can take it back
    const key = JSON.stringify(e.segs.map((x) => [x.clip_id, x.start, x.length, x.speed || 1, x.words || [], !!x.pin]));
    e.hist ||= [];
    if (e.lastKey && key !== e.lastKey && !e.noHist) { e.hist.push(e.lastSegs); if (e.hist.length > 40) e.hist.shift(); }
    if (!e.noHist) { e.lastKey = key; e.lastSegs = JSON.parse(JSON.stringify(e.segs)); }
    if (!e.win) winStart(e);
    fxFollow(e);
    if (!e.noHist && e.savedKey !== undefined && workKey(e) !== e.savedKey) workSave(e);
    queueMicrotask(() => workSay(e));
    const picked = pickOf(e);
    const total = e.segs.reduce((a, s) => a + s.length, 0);
    const songs = state.tracks.filter((t) => (t.status === 'analyzed' && !t.dup_of && !t.missing) || t.id === state.ed?.track_id);
    const usable = e.clips.filter((c) => c.usable);
    const sel = e.segs[e.sel];
    const sc = sel && e.byId[sel.clip_id];
    const edTab = localStorage.getItem('iss.edTab') || 'look';
    const showList = localStorage.getItem('iss.edShowList') === '1';
    const liveFilt = LOOK_CSS[e.look || ''] || '';
    const selWords = (sel?.words || []).map((w) => w.text).filter(Boolean);
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow"><a href="#editor">Video editor</a> · ${plural(e.segs.length, 'clip')} · ${fmtDur(total)}</span><h1>${esc(e.title)}</h1></div>
        <span style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><span class="ed-saved" id="edSaved" aria-live="polite"></span><a class="btn ghost" href="#stories" title="Back to Videos. Your changes are saved as you make them and are here when you come back.">Close</a><button class="btn" id="edUndo" ${e.hist.length ? '' : 'disabled'} title="Take back the last change to the cut.">Undo${e.hist.length ? ` (${e.hist.length})` : ''} <kbd>Ctrl Z</kbd></button><button class="btn" id="edPreview" ${e.segs.length ? '' : 'disabled'} title="Renders ten seconds from the selected shot as the finished video would be, with the look, the words on the picture, the fades and the music. Nothing is saved.">Preview 10 seconds</button><span class="ed-eta dim" id="edEta" aria-live="polite"></span><button class="btn primary" id="edRender" ${e.segs.length ? '' : 'disabled'}>Render</button></span></div>
      <div class="ed-tools"><button class="btn sm primary" id="edPlayAll" ${e.segs.length ? '' : 'disabled'} title="Play every shot in order with the song. Fades appear only in the rendered video.">▶ Play the whole edit</button>
        <span class="ed-grp"><span class="ed-grp-n">Music</span>
        <select class="input sm" id="edSongTop" style="width:auto;max-width:210px" aria-label="Song" title="The song under the video."><option value="0">No music</option>${songs.map((t) => `<option value="${t.id}" ${e.track_id === t.id ? 'selected' : ''}>${esc(t.title)} · ${Math.round(t.bpm || 0)} BPM</option>`).join('')}</select>
        <button class="btn sm primary" data-recut ${e.track_id && e.segs.length ? '' : 'disabled'} title="Move every cut onto the beat of this song. Shot order stays.">♪ ${e.track_id && e.track_id !== (e.cutFor ?? e.track0) ? 'Cut everything to the new song' : 'Cut everything to the beat'}</button>
        <select class="input sm" id="edLevel" style="width:auto" aria-label="Musicality" title="How the cuts follow the song. Changing it cuts the same shots again.">${ED_LEVELS.map(([k, n]) => `<option value="${k}" ${edLevel() === k ? 'selected' : ''}>Musicality: ${n}</option>`).join('')}</select>
        <button class="btn sm" id="edVary" ${e.track_id && e.segs.length ? '' : 'disabled'} title="Lay the shots out again by the song’s instruments: slower under a voice, quicker with the drums. Press again for another version.">Vary by instruments</button></span>
        <span class="ed-grp"><span class="ed-grp-n">Shots</span>
        <button class="btn sm" id="edCutFiner" ${e.segs.length ? '' : 'disabled'} title="Cut the chosen shots, or all of them, on a tighter pattern of the song.">Cut finer ▾</button>
        <button class="btn sm" id="edSprinkle" ${e.segs.some((s) => s.sprinkle || slowTo(e, e.byId[s.clip_id]) < 1) ? '' : 'disabled'} title="${e.segs.some((s) => s.sprinkle) ? 'Back to the speed they were filmed at.' : 'Slow down a few of the shots marked ◐ (60 frames a second or more). Cuts stay where they are.'}">${e.segs.some((s) => s.sprinkle) ? 'Slow motion off' : 'Sprinkle slow motion'}</button>
        <button class="btn sm" id="edBursts" ${e.track_id && e.segs.length ? '' : 'disabled'} title="Add runs of up to four photos, one a beat, where the song turns.">Photo bursts</button>
        <button class="btn sm" id="edTitle32" ${e.segs.length ? '' : 'disabled'} aria-pressed="${e.segs.some((s) => (s.words || []).some(isBigTitle))}" title="The title, large and centred, 32 counts into the song for 8 counts.">${e.segs.some((s) => (s.words || []).some(isBigTitle)) ? 'Remove big title' : 'Big title'}</button></span>
        <span class="ed-grp"><span class="ed-grp-n">Whole video</span>
        <button class="btn sm" id="edTakes" ${e.segs.length ? '' : 'disabled'} title="Build three versions of this cut to compare. Nothing is rendered.">3 takes</button>
        <button class="btn sm" id="edTouch" title="Mood, matched clips, cinema bars. The cuts stay.">Touch up…</button>
        <button class="btn sm" id="edFresh" title="A new cut with the same song and look.">Regenerate…</button>
        <button class="btn sm" id="edLen" title="Make the video longer or shorter.">Change length…</button>
        <details class="ed-more-acts"><summary class="btn sm">More ▾</summary><div class="panel pad ed-more-pop">
          <button class="btn sm" id="edCutOpen" title="Play the song and tap where each cut goes.">Tap the cuts by hand</button>
          <a class="btn sm" href="#script/${e.id}" title="Narration, subtitles and voiceover.">Script and voiceover</a>
          <button class="btn sm" id="edResolve" title="A DaVinci Resolve project folder of the rendered video. Render your changes first.">Export to Resolve</button>
          <button class="btn sm" id="edTimeline" title="A timeline file for Resolve or Premiere.">Timeline file</button>
          <button class="btn sm" id="edFiles" title="Open the video and the folders of its clips.">Show files</button>
        </div></details></span></div>
      ${e.takes?.length ? `<div class="panel pad row-sw" id="edTakeBar" style="gap:8px;flex-wrap:wrap"><span style="display:flex;gap:6px;flex-wrap:wrap;align-items:center"><span class="eyebrow">Takes</span>${e.takes.map((tk) => `<button type="button" class="chip ${e.activeTake === tk.key ? 'amber' : ''}" data-take="${esc(tk.key)}" title="${esc(tk.summary)}"><b>${esc(tk.label)}</b> · ${fmtDur(tk.duration)} · ${plural(tk.shots, 'shot')}</button>`).join('')}${e.preTake ? '<button type="button" class="chip" id="edTakeMine" title="The video as it was before you loaded a take: its shots, look, format and song.">↩ Your cut</button>' : ''}</span><button type="button" class="btn ghost sm" id="edTakeClose">Hide</button></div>` : ''}
      ${winHtml(e)}
      ${zoomBar(e)}
      <div class="ed-zoomwrap" id="edZoomWrap"><div class="ed-zoomin" style="width:${zoomOf(e) * 100}%">
      <div class="panel ed-strip" id="edStrip" title="The whole video, to scale. Drag an edge to trim, Alt-drag to slide the shot in its clip, double-click to play, right-click for more.">${e.segs.map((s, i) => `<button class="ed-blk ${i === e.sel ? 'on' : ''} ${picked.has(s) ? 'pk' : ''} ${s.fresh ? 'fresh' : ''} ${e.byId[s.clip_id]?.kind === 'photo' ? 'ph' : ''}" data-blk="${i}" draggable="true" style="flex:${Math.max(0.2, s.length)} 1 0;background-image:url(/api/clips/${s.clip_id}/thumb)" aria-label="Shot ${i + 1}, ${s.length} seconds${s.pin ? ', pinned' : ''}"><span>${i + 1}${s.speed && s.speed !== 1 ? ` · ${s.speed}×` : ''}${s.pin ? ' · pinned' : ''}${s.mute ? ' · muted' : ''}</span>${slowTo(e, e.byId[s.clip_id]) < 1 ? `<i class="slo ${s.speed && s.speed < 1 ? 'on' : ''}" title="Filmed at ${Math.round(e.byId[s.clip_id].fps)} frames a second: plays smoothly up to ${speedSay(slowTo(e, e.byId[s.clip_id]))}. Right-click to slow it.">◐</i>` : ''}${e.byId[s.clip_id]?.kind === 'video' ? '<i class="ed-h l" data-eh="l" title="Drag: where this shot starts in its clip. The shots after close up. Shift: the shot before takes up the difference."></i>' : ''}<i class="ed-h r" data-eh="r" title="Drag: how long this shot lasts. The shots after close up. Shift: the next shot takes up the difference. Alt: no snapping to the beat."></i></button>`).join('')}</div>
      <div class="ed-rule"><div class="ed-scale mono dim"><span>0:00</span><span>${fmtDur(total / 2)}</span><span>${fmtDur(total)}</span></div>
      ${songRuler(e, total)}
      ${songLane(e, total)}</div></div></div>
      ${e.win && !e.win.none ? bTrack(e) : ''}
      <div class="ed-pickbar">${picked.size ? `<b>${plural(picked.size, 'shot')} chosen</b> · ${fmtDur([...picked].reduce((a, s) => a + s.length, 0))} <button class="btn sm danger" id="edPickRm" title="Takes every chosen shot out of the video. Also the Delete key.">Remove them <kbd>Del</kbd></button><button class="btn sm" id="edPickSlow" ${[...picked].some((s) => slowTo(e, e.byId[s.clip_id]) < 1) ? '' : 'disabled'} title="Every chosen shot marked ◐ plays as slowly as it can while staying smooth">◐ Slow motion</button><button class="btn ghost sm" id="edPickFast" title="Back to the speed they were filmed at">As filmed</button><button class="btn sm" id="edPickMute" ${[...picked].some((s) => e.byId[s.clip_id]?.kind === 'video') ? '' : 'disabled'} title="Plays the chosen video shots without the camera’s own sound; the music carries on. Press again for the sound back. Also the M key.">${[...picked].some((s) => e.byId[s.clip_id]?.kind === 'video') && [...picked].filter((s) => e.byId[s.clip_id]?.kind === 'video').every((s) => s.mute) ? 'Sound on' : 'Mute'} <kbd>M</kbd></button><button class="btn sm" id="edPickBest" ${[...picked].some((s) => e.byId[s.clip_id]?.kind === 'video') ? '' : 'disabled'} title="Each chosen shot plays the best part of its clip. Length and place stay.">★ Best parts</button><button class="btn sm" id="edPickSteady" ${[...picked].some((s) => e.byId[s.clip_id]?.kind === 'video') ? '' : 'disabled'} title="Chosen shots that open on a shaky camera start a little earlier or later, where it is steady. Shots that already start smoothly stay. Length and place stay.">〰 Steady starts</button><button class="btn sm" id="edPickFewer" ${picked.size > 1 ? '' : 'disabled'} title="Join pieces of one clip and thin out runs of quick cuts. Length stays; pinned shots stay.">⇥ Fewer cuts</button><button class="btn sm" id="edPickCounts" title="How many beats the chosen shots last. Later shots stay on the beat.">♩ Counts ▾</button><button class="btn sm" id="edPickFiner" title="Cut the chosen shots on a tighter pattern of the song.">✂ Cut finer ▾</button><button class="btn ghost sm" id="edPickNone">Choose none <kbd>Esc</kbd></button>` : '<span class="dim">Strip: click, <kbd>Ctrl</kbd>/<kbd>Shift</kbd>-drag to multi-select, double-click to play, drag edges to trim, right-click for actions. Player: <kbd>I</kbd> in, <kbd>O</kbd> out, <kbd>J</kbd>/<kbd>K</kbd>/<kbd>L</kbd> transport.</span>'}<span class="ed-hover dim" id="edHover" aria-live="polite">Hover a shot for details.</span><span class="ed-choose"><span class="dim">Choose</span><button class="btn ghost sm" id="edPickAll" ${e.segs.length ? '' : 'disabled'}>All</button><button class="btn ghost sm" id="edPickRate" ${e.segs.length ? '' : 'disabled'} title="Choose or remove shots by rating or score. Pinned shots stay.">By rating ▾</button>${[['photo', 'photos'], ['video', 'videos']].map(([k, nm]) => { const c = e.segs.filter((q) => (e.byId[q.clip_id]?.kind === 'photo') === (k === 'photo')).length; return `<button class="btn ghost sm" data-pickkind="${k}" ${c ? '' : 'disabled'} title="Chooses every ${k === 'photo' ? 'photo' : 'video clip'} in the video. Then press Delete to take them out, or drag, slow or pin them together.">All ${nm} (${c})</button>`; }).join('')}</span></div>
      <div class="ed">
        <div class="stack" style="min-width:0">
          <div class="panel ed-view ${e.bars ? 'has-bars' : ''} ${e.aspect === '9:16' ? 'asp-tall' : e.aspect === '1:1' ? 'asp-sq' : ''}">${sc ? (sc.kind === 'video' ? `<video id="edVid" playsinline controls preload="metadata" src="/api/clips/${sc.id}/video" style="filter:${liveFilt}"></video>` : `<img class="${e.photo_style !== 'full' ? 'as-card' : ''}" src="/api/clips/${sc.id}/thumb" alt="" style="filter:${liveFilt}">`) : '<div class="ph dim">Add a clip to start</div>'}${selWords.length ? `<div class="ed-live-words">${esc(selWords.join(' · '))}</div>` : ''}</div>
          ${sel ? `<div class="row-sw dim" style="font-size:12.5px"><span>Clip ${e.sel + 1}: <b style="color:var(--fg);font-weight:500">${esc(sc?.src_name || 'missing clip')}</b>${sc?.kind === 'video' ? ` · ${fmtDur(sc.duration)} long` : ' · photo'}</span>
            ${sc?.kind === 'video' ? '<span style="display:flex;gap:6px"><button class="btn sm" id="edIn" title="Shortcut: I">Set start here <kbd>I</kbd></button><button class="btn sm" id="edOut" title="Shortcut: O">Set end here <kbd>O</kbd></button><button class="btn sm" id="edPlay">Play this cut</button></span>' : ''}</div>
            ${sc?.kind === 'video' ? startHtml(e, sel, sc) : ''}` : ''}
          ${sel ? `<div class="panel pad ed-why"><span><span class="eyebrow">Why this shot</span> ${whyShot(e, sc, e.sel)}</span>
            <button class="btn sm ${sel.pin ? 'key' : ''}" id="edPin" aria-pressed="${!!sel.pin}" title="A pinned shot is never dropped, moved or retimed by Extend / shorten or Regenerate in this editor">${sel.pin ? 'Pinned · unpin' : 'Pin this shot'}</button></div>` : ''}
          ${sel ? `<div class="panel pad stack" id="edWords" style="gap:8px"><div class="row-sw"><span class="eyebrow">Words on this shot</span><button class="btn sm" id="edWordAdd" ${(sel.words || []).length >= 4 ? 'disabled' : ''}>+ Add words</button></div>
            ${(sel.words || []).map((w, k) => `<div class="row-in" data-w="${k}" style="flex-wrap:wrap"><input class="input" data-wk="text" maxlength="80" placeholder="Title, place or date" value="${esc(w.text || '')}" style="flex:2;min-width:160px">
              <select class="input" data-wk="role" style="width:auto" aria-label="Size"><option value="title" ${w.role !== 'stamp' ? 'selected' : ''}>Big title</option><option value="stamp" ${w.role === 'stamp' ? 'selected' : ''}>Small stamp</option></select>
              <select class="input" data-wk="place" style="width:auto" aria-label="Where">${[['center', 'Middle'], ['left', 'Left third'], ['right', 'Right third'], ['corner', 'Bottom corner'], ['bottom', 'Bottom middle']].map(([p, n]) => `<option value="${p}" ${w.place === p ? 'selected' : ''}>${n}</option>`).join('')}</select>
              <label class="ed-num" style="width:64px">In at<input class="input mono" type="number" min="0" step="0.1" data-wk="at" value="${w.at || 0}"></label>
              <label class="ed-num" style="width:64px">Stays<input class="input mono" type="number" min="0.3" step="0.1" data-wk="hold" value="${w.hold ?? ''}" placeholder="all"></label>
              <button class="btn ghost sm" data-wrm title="Take these words off">✕</button></div>`).join('') || '<span class="dim" style="font-size:12.5px">None. Add a title, a place or a date; it comes in when this shot starts and previews live above.</span>'}</div>` : ''}
          ${cutHtml(e)}
          <div class="row-sw"><span class="dim" style="font-size:12.5px">Shot table (${plural(e.segs.length, 'shot')})</span><button class="btn ghost sm" id="edListToggle">${showList ? 'Hide shot list' : 'Show shot list'}</button></div>
          <div class="panel" ${showList ? '' : 'hidden'}><div class="ed-list" id="edList">${e.segs.map((s, i) => {
            const c = e.byId[s.clip_id];
            return `<div class="ed-row ${i === e.sel ? 'on' : ''} ${picked.has(s) ? 'pk' : ''}" data-i="${i}" draggable="true">
              <span class="ed-grip" title="Drag to move this clip" aria-hidden="true">⠿</span><span class="mono dim">${i + 1}</span><img src="/api/clips/${s.clip_id}/thumb" alt="" loading="lazy">
              <span class="ed-name"><b>${esc(c?.src_name || 'Missing clip')}</b><small class="dim">${esc(s.label || '')}</small></span>
              ${c?.kind === 'video' ? `<label class="ed-num">Start<input class="input mono" type="number" step="0.1" min="0" data-k="start" value="${s.start}"></label>` : '<span class="ed-num dim">Photo</span>'}
              <label class="ed-num">Length<input class="input mono" type="number" step="0.05" min="0.2" max="30" data-k="length" value="${s.length}"></label>
              ${c?.kind === 'video' ? `<label class="ed-num">Speed<select class="input" data-sp title="Slower than filmed plays without sound. Smooth down to the video’s frame rate over the clip’s; below that, frames are blended.">${[[0.125, '8× slower'], [0.25, '4× slower'], [0.4, '40% (60 → 24 frames)'], [0.5, '2× slower'], [0.75, '¾×'], [0.8, '80% (30 → 24 frames)'], [1, 'As filmed'], [1.5, '1½× faster'], [2, '2× faster'], [4, '4× faster'], [8, '8× faster']].map(([k, n]) => `<option value="${k}" ${(s.speed || 1) === k ? 'selected' : ''}>${n}</option>`).join('')}${[0.125, 0.25, 0.4, 0.5, 0.75, 0.8, 1, 1.5, 2, 4, 8].includes(s.speed || 1) ? '' : `<option value="${s.speed}" selected>${s.speed}×</option>`}</select></label>` : ''}
              <span class="ed-btns"><button class="btn ghost sm" data-mv="-1" title="Move earlier" ${i ? '' : 'disabled'}>↑</button><button class="btn ghost sm" data-mv="1" title="Move later" ${i < e.segs.length - 1 ? '' : 'disabled'}>↓</button><button class="btn ghost sm" data-rm title="Take out of the video">✕</button></span>
            </div>`;
          }).join('') || '<div class="empty" style="margin:12px">No clips. Add one below.</div>'}</div></div>
          <div class="row-in"><select class="input" id="edAdd" aria-label="Clip to add">${usable.map((c) => `<option value="${c.id}">${esc(c.src_name)} · ${c.kind === 'video' ? fmtDur(c.duration) : 'photo'}${c.final === 'reject' ? ' · rejected' : ''}</option>`).join('')}</select><button class="btn" id="edAddBtn" ${usable.length ? '' : 'disabled'}>Add after clip ${e.segs.length ? e.sel + 1 : ''}</button><button class="btn ${e.more ? 'primary' : ''}" id="edMore" aria-expanded="${!!e.more}">${e.more ? 'Hide more footage' : 'Select more footage…'}</button></div>
          ${e.more ? `<div class="panel pad stack" id="edMoreBox">
            <div class="row-sw" style="flex-wrap:wrap;gap:8px"><span><b style="font-weight:600">More footage from around then</b><br><span class="dim" style="font-size:12.5px">Drag a picture into the list above, or click it to add it after clip ${e.segs.length ? e.sel + 1 : 1}. From any shoot.</span></span>
              <select class="input sm" id="edHours" style="width:auto" aria-label="How far around">${[[2, 'Within 2 hours'], [12, 'Within 12 hours'], [72, 'Within 3 days'], [336, 'Within 2 weeks']].map(([h, l]) => `<option value="${h}" ${e.more.hours === h ? 'selected' : ''}>${l}</option>`).join('')}</select>
              <span style="display:flex;gap:6px;align-items:center;font-size:12.5px" class="dim">or from <input class="input sm" type="date" id="edSince" value="${e.more.since || ''}" aria-label="First day" style="width:auto"> to <input class="input sm" type="date" id="edUntil" value="${e.more.until || ''}" aria-label="Last day" style="width:auto"></span></div>
            <div class="scenes">${[['', 'All'], ['video', 'Video'], ['photo', 'Photos'], ['camera', 'Camera'], ['phone', 'Phone'], ['drone', 'Drone'], ['action', 'Action camera']].map(([k, l]) => { const n = moreList(e, k).length; return k && !n ? '' : `<button class="chip ${(e.more.show || '') === k ? 'on' : ''}" data-mshow="${k}">${l} <b>${n}</b></button>`; }).join('')}
              <label class="fd-check" style="margin-left:auto"><input type="checkbox" id="edHideUsed" ${e.more.hideUsed ? 'checked' : ''}> Hide what is already in the video</label></div>
            ${e.more.loading ? '<p class="dim">Looking…</p>' : `<div class="clips ed-more">${moreList(e, e.more.show || '').map((c) => `<button class="clip fd ${c.final === 'reject' ? 'rejected' : ''}" data-more="${c.id}" draggable="true" title="${esc(c.src_name)} · ${esc(c.shoot || '')}">
              <div class="frame">${c.thumb ? `<img src="/api/clips/${c.id}/thumb" alt="" loading="lazy" draggable="false">` : '<div class="ph">No picture</div>'}<span class="badge b-tl">${c.kind === 'photo' ? 'Photo' : fmtDur(c.duration)}</span>${c.score != null ? `<span class="badge b-tr">${c.score}</span>` : ''}${e.segs.some((s) => s.clip_id === c.id) ? '<span class="badge b-br tick">In the video</span>' : ''}</div>
              <div class="ln"><b class="mono" style="font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(c.src_name)}</b></div>
              <div class="ln dim"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(c.camera || '')}</span><span style="white-space:nowrap">${new Date(c.recorded_at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</span></div></button>`).join('') || '<p class="dim">Nothing else was shot in that stretch. Try a wider one.</p>'}</div>`}
          </div>` : ''}
        </div>
        <div class="panel pad stack ed-side">
          <div class="ed-tabs" role="tablist">${[['look', 'Look & Format'], ['music', 'Music'], ['sfx', `SFX${e.sfx.length ? ` (${e.sfx.length})` : ''}`]].map(([k, l]) => `<button type="button" role="tab" class="ed-tab ${edTab === k ? 'on' : ''}" data-edtab="${k}" aria-selected="${edTab === k}">${l}</button>`).join('')}</div>
          <div class="stack ed-pane" data-edpane="look" ${edTab === 'look' ? '' : 'hidden'}>
            <div class="field"><label for="edTitle">Title</label><input class="input" id="edTitle" maxlength="100" value="${esc(e.title)}"></div>
            <div class="field"><label for="edAspect">Format</label><select class="input" id="edAspect">${Object.entries(ASPECT_NAMES).map(([k, n]) => `<option value="${k}" ${e.aspect === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
            <div class="field"><label for="edFps">Frames a second</label><select class="input" id="edFps" title="24 looks like cinema, 30 is usual, 60 is smoothest."><option value="">As set in Settings</option>${[[24, '24 · cinematic'], [30, '30 · standard'], [60, '60 · smooth']].map(([k, n]) => `<option value="${k}" ${e.fps === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
            <div class="field"><label for="edLook">Mood</label><select class="input" id="edLook">${Object.entries(LOOK_NAMES).map(([k, n]) => `<option value="${k}" ${e.look === k ? 'selected' : ''}>${n}</option>`).join('')}</select>
              <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center;margin-top:6px"><input type="checkbox" id="edEven" ${e.even ? 'checked' : ''}> Match the clips to each other</label>
              <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center"><input type="checkbox" id="edBars" ${e.bars ? 'checked' : ''}> Cinema bars (2.39:1)</label>
              <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center" title="Put the title on the shot where the song opens up. Skipped if a shot already has a title."><input type="checkbox" id="edTitleAuto" ${e.title_auto ? 'checked' : ''}> Add the title where the song opens up</label>
              <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center" title="When and where it was shot and the music credits, over the last shot"><input type="checkbox" id="edOutro" ${e.outro ? 'checked' : ''}> Outro: dates and music credits</label>
              <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center;flex-wrap:wrap" title="Colour and font of titles. Saved as your default.">Title look (your default) <input type="color" id="edTColor" value="${esc(state.status?.config?.title_color || '#ffffff')}" style="width:34px;height:24px;padding:0;border:0;background:none"> <input class="input sm" id="edTFont" placeholder="Font (empty is Arial)" value="${esc(state.status?.config?.title_font || '')}" style="width:150px"></label></div>
            <div class="row-sw"><span title="On: photos sit framed on white. Off: they fill the screen and move gently.">Photos as framed print</span><button class="switch" role="switch" id="edCard" aria-checked="${e.photo_style !== 'full'}" aria-label="Photos as a framed print on white"></button></div>
            <div class="row-sw"><span>Photo shutter click</span><button class="switch" role="switch" id="edShutter" aria-checked="${e.shutter}" aria-label="Shutter sound as each photo comes in"></button></div>
          </div>
          <div class="stack ed-pane" data-edpane="music" ${edTab === 'music' ? '' : 'hidden'}>
            <div class="field"><label for="edSong">Song</label><select class="input" id="edSong"><option value="0">No music</option>${songs.map((t) => `<option value="${t.id}" ${e.track_id === t.id ? 'selected' : ''}>${esc(t.title)} · ${Math.round(t.bpm || 0)} BPM</option>`).join('')}</select>
              ${e.track_id && e.segs.length ? `<button class="btn sm ${e.track_id !== (e.cutFor ?? e.track0) ? 'primary' : ''}" data-recut style="margin-top:6px" title="Move every cut onto the beat of this song. Shot order stays.">♪ ${e.track_id !== (e.cutFor ?? e.track0) ? 'Cut to the new song' : 'Cut to this song again'}</button>` : ''}</div>
            <div class="field"><label for="edSync">Cuts and the beat</label><select class="input" id="edSync" ${e.track_id ? '' : 'disabled'}>${Object.entries(SYNC_NAMES).map(([k, n]) => `<option value="${k}" ${e.sync === k ? 'selected' : ''}>${n}</option>`).join('')}</select>
            <span class="dim" style="font-size:11.5px">Anything but “Ignore the beat” moves your cut points onto the song’s beats, so lengths may shift a little.</span></div>
            <div class="field"><label for="edSongs">Songs</label><select class="input" id="edSongs" ${e.track_id ? '' : 'disabled'}>${SONGS.map(([k, n]) => `<option value="${k}" ${e.songs === k ? 'selected' : ''}>${n}</option>`).join('')}</select>
            <span class="dim" style="font-size:11.5px">With more than one, the song above plays first and the app picks what follows.</span></div>
            <div class="field"><label for="edIn2">The music comes in</label><select class="input" id="edIn2" ${e.track_id ? '' : 'disabled'}>${MUSIC_IN.map(([k, n]) => `<option value="${k}" ${e.music_in === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
            <div class="field"><label for="edOut2">The music goes out</label><select class="input" id="edOut2" ${e.track_id ? '' : 'disabled'}>${MUSIC_OUT.map(([k, n]) => `<option value="${k}" ${e.music_out === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
            <div class="row-sw"><span>Keep camera sound (music dips under talking)</span><button class="switch" role="switch" id="edCam" aria-checked="${e.camera_sound}" aria-label="Keep the camera sound"></button></div>
          </div>
          <div class="stack ed-pane" data-edpane="sfx" ${edTab === 'sfx' ? '' : 'hidden'}>
            <div class="stack" style="gap:8px"><b style="font-weight:500">Sound effects</b>
              ${e.sfx.some((x) => x.at >= total - 0.05) ? `<div class="ed-fx-late"><span>${plural(e.sfx.filter((x) => x.at >= total - 0.05).length, 'sound effect')} placed after the end of the video (${fmtDur(total)}), from before it was made shorter. ${e.sfx.filter((x) => x.at >= total - 0.05).length === 1 ? 'It is' : 'They are'} left out when you render.</span><button class="btn sm" id="edFxLateRm">Remove ${e.sfx.filter((x) => x.at >= total - 0.05).length === 1 ? 'it' : 'them'}</button></div>` : ''}
              ${e.sfx.map((x, i) => { const s = e.lib.find((l) => l.key === x.key); return `<div class="ed-fx ${x.at >= total - 0.05 ? 'late' : ''}" data-fx="${i}">
                <select class="input" data-k="key" aria-label="Sound">${e.lib.map((l) => `<option value="${esc(l.key)}" ${l.key === x.key ? 'selected' : ''}>${esc(l.name)}${l.own ? ' (yours)' : ''}</option>`).join('')}</select>
                <label class="ed-num">At<input class="input mono" type="number" step="0.1" min="0" max="${total.toFixed(1)}" data-k="at" value="${x.at}"></label>
                ${s?.kind === 'ambience' ? `<label class="ed-num">For<input class="input mono" type="number" step="0.5" min="1" data-k="length" value="${x.length ?? Math.max(1, +(total - x.at).toFixed(1))}"></label>` : '<span></span>'}
                <label class="ed-num">Vol<input class="input mono" type="number" step="0.05" min="0.05" max="1.5" data-k="volume" value="${x.volume ?? s?.volume ?? 0.4}"></label>
                <button class="btn ghost sm" data-hear title="Listen">▶</button><button class="btn ghost sm" data-fxrm title="Remove">✕</button></div>`; }).join('') || '<span class="dim" style="font-size:12px">None yet.</span>'}
              <div class="row-in"><select class="input" id="edFxAdd" aria-label="Sound to add">${e.lib.map((l) => `<option value="${esc(l.key)}">${esc(l.name)}${l.kind === 'ambience' ? ' · atmosphere' : ''}${l.own ? ' (yours)' : ''}</option>`).join('')}</select><button class="btn" id="edFxBtn" title="Placed at the start of the clip you selected">Add at clip ${e.segs.length ? e.sel + 1 : ''}</button></div>
              <label class="fd-check"><input type="checkbox" id="edFxAuto" ${e.sfx_auto ? 'checked' : ''}> Also add automatic ones where they fit</label>
              <span class="dim" style="font-size:11.5px">Clip ${e.sel + 1} starts at ${e.segs.slice(0, e.sel).reduce((a, s) => a + s.length, 0).toFixed(1)} s.</span>
            </div>
          </div>
          <div class="sep"></div>
          <span class="dim" style="font-size:12px">Total ${fmtDur(total)} · ${plural(e.segs.length, 'shot')}.</span>
        </div>
      </div>`;
    $$('[data-edtab]', v).forEach((b) => (b.onclick = () => {
      const k = b.dataset.edtab;
      localStorage.setItem('iss.edTab', k);
      $$('[data-edtab]', v).forEach((x) => { x.classList.toggle('on', x.dataset.edtab === k); x.setAttribute('aria-selected', String(x.dataset.edtab === k)); });
      $$('[data-edpane]', v).forEach((p) => (p.hidden = p.dataset.edpane !== k));
    }));
    if ($('#edListToggle')) $('#edListToggle').onclick = () => { localStorage.setItem('iss.edShowList', showList ? '0' : '1'); drawEditor(); };
    const vid = $('#edVid');
    if (vid && sel) {
      vid.addEventListener('loadedmetadata', () => { vid.currentTime = sel.start; }, { once: true });
      let stopAt = 0;
      vid.ontimeupdate = () => { if (stopAt && vid.currentTime >= stopAt) { vid.pause(); stopAt = 0; } };
      $('#edPlay').onclick = () => { vid.currentTime = sel.start; stopAt = sel.start + sel.length; vid.play().catch(() => {}); };
      $('#edIn').onclick = () => { const end = sel.start + sel.length; sel.start = +vid.currentTime.toFixed(1); sel.length = +Math.max(0.5, Math.min(30, end - sel.start)).toFixed(1); drawEditor(); };
      $('#edOut').onclick = () => { if (vid.currentTime <= sel.start + 0.4) return toast('Set the end after the start'); sel.length = +Math.min(30, vid.currentTime - sel.start).toFixed(1); drawEditor(); };
    }
    if ($('#edShake') && sel) {
      const strip = $('#edShake'), dur = e.byId[sel.clip_id].duration;
      strip.onclick = (ev) => { const r = strip.getBoundingClientRect(); nudgeStart(e, sel, ((ev.clientX - r.left) / r.width) * dur); };
      strip.onkeydown = (ev) => { const d = { ArrowLeft: -0.1, ArrowRight: 0.1, PageDown: -0.5, PageUp: 0.5 }[ev.key]; if (!d) return; ev.preventDefault(); ev.stopPropagation(); nudgeStart(e, sel, (sel.start || 0) + d); $('#edShake')?.focus(); };
      $$('[data-nudge]', v).forEach((b) => (b.onclick = () => nudgeStart(e, sel, (sel.start || 0) + +b.dataset.nudge)));
      $('#edSteady').onclick = () => steadyStarts(e, [sel]);
    }
    if ($('#edWordAdd')) $('#edWordAdd').onclick = () => { const x = e.segs[e.sel]; x.words = [...(x.words || []), { text: (x.words || []).length ? '' : e.title, role: 'title', place: 'center', at: 0, hold: Math.min(3, +(x.length - 0.2).toFixed(1)) }]; drawEditor(); };
    $$('#edWords [data-w]', v).forEach((row) => { const x = e.segs[e.sel], k = +row.dataset.w;
      $$('[data-wk]', row).forEach((inp) => (inp.onchange = () => { const key = inp.dataset.wk; x.words[k][key] = key === 'at' ? Math.max(0, +inp.value || 0) : key === 'hold' ? (inp.value === '' ? null : Math.max(0.3, +inp.value || 3)) : inp.value; if (key === 'role') x.words[k].place = inp.value === 'stamp' ? 'corner' : 'center'; drawEditor(); }));
      $('[data-wrm]', row).onclick = () => { x.words.splice(k, 1); drawEditor(); }; });
    queueMicrotask(() => wireTrim(e, v, total));
    $$('[data-blk]', v).forEach((b) => {
      b.ondragstart = (ev) => { if (ev.shiftKey || ev.ctrlKey || ev.metaKey || e.sweep != null) { ev.preventDefault(); return; } e.dragBlk = +b.dataset.blk; ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', 'shot'); };
      b.oncontextmenu = (ev) => { ev.preventDefault(); shotMenu(e, +b.dataset.blk, ev.clientX, ev.clientY); };
      b.onpointerdown = (ev) => { if ((ev.shiftKey || ev.ctrlKey || ev.metaKey) && ev.button === 0) { e.sweep = +b.dataset.blk; e.swept = false; e.sweepHad = ev.shiftKey ? new Set() : new Set(pickOf(e)); } };
      b.onpointerenter = () => {       // Shift held and dragged across: everything from where it began to here is chosen
        if (e.sweep == null || e.sweep === +b.dataset.blk && !e.swept) return;
        e.swept = true; const a = Math.min(e.sweep, +b.dataset.blk), z = Math.max(e.sweep, +b.dataset.blk);
        e.pick = new Set([...(e.sweepHad || []), ...e.segs.slice(a, z + 1)]);
        $$('[data-blk]', v).forEach((x) => x.classList.toggle('pk', e.pick.has(e.segs[+x.dataset.blk])));
      };
      b.ondragover = (ev) => { if (e.dragBlk != null || e.dragB != null) { ev.preventDefault(); const r = b.getBoundingClientRect(); b.classList.toggle('drop-l', ev.clientX < r.left + r.width / 2); b.classList.toggle('drop-r', ev.clientX >= r.left + r.width / 2); } };
      b.ondragleave = () => b.classList.remove('drop-l', 'drop-r');
      b.ondragend = () => { e.dragBlk = null; };
      b.ondrop = (ev) => {
        ev.preventDefault(); b.classList.remove('drop-l', 'drop-r');
        if (e.dragB != null) { const id = e.dragB, r0 = b.getBoundingClientRect(); e.dragB = null; bInsert(e, id, +b.dataset.blk + (ev.clientX >= r0.left + r0.width / 2 ? 1 : 0)); return; }
        const from = e.dragBlk; e.dragBlk = null; if (from == null) return;
        const r = b.getBoundingClientRect(), to = +b.dataset.blk + (ev.clientX >= r.left + r.width / 2 ? 1 : 0);
        const grabbed = e.segs[from], p = pickOf(e);
        const moving = p.has(grabbed) && p.size > 1 ? e.segs.filter((s) => p.has(s)) : [grabbed];      // all chosen go together, in their order
        const before = e.segs.slice(0, to).filter((s) => !moving.includes(s)).length;
        e.segs = e.segs.filter((s) => !moving.includes(s)); e.segs.splice(before, 0, ...moving); e.sel = before; drawEditor();
        if (moving.length > 1) toast(`${plural(moving.length, 'shot')} moved together.`);
      };
    });
    wireB(e, v);
    $('#edPlayAll').onclick = () => playAll(e);
    if (!e.sweepWired) { e.sweepWired = true; addEventListener('pointerup', () => { if (state.ed !== e || e.sweep == null) return; const did = e.swept; e.sweep = null; e.swept = false; if (did) { e.justSwept = true; setTimeout(() => { e.justSwept = false; }, 0); drawEditor(); } }); }
    $$('.ed-row', v).forEach((row) => (row.oncontextmenu = (ev) => { if (ev.target.closest('input,select')) return; ev.preventDefault(); shotMenu(e, +row.dataset.i, ev.clientX, ev.clientY); }));
    // several shots at once
    if ($('#edPickSlow')) { $('#edPickSlow').onclick = () => setSpeed(e, [...e.pick], 'slow'); $('#edPickFast').onclick = () => setSpeed(e, [...e.pick], 1); }
    if ($('#edPickRm')) { $('#edPickRm').onclick = () => pickRemove(e); $('#edPickNone').onclick = () => { e.pick.clear(); drawEditor(); }; }
    $('#edPickAll').onclick = () => { e.pick = new Set(e.segs); drawEditor(); };
    $('#edPickRate').onclick = (ev) => { const r = ev.currentTarget.getBoundingClientRect(); rateMenu(e, r.left, r.bottom + 4); };
    $$('[data-pickkind]', v).forEach((b) => (b.onclick = () => { e.pick = new Set(e.segs.filter((q) => (e.byId[q.clip_id]?.kind === 'photo') === (b.dataset.pickkind === 'photo'))); drawEditor(); toast(`${plural(e.pick.size, b.dataset.pickkind === 'photo' ? 'photo' : 'video clip')} chosen. Press Delete to take them out.`); }));
    // the time the footage comes from
    if ($('#edWin')) {
      const w = e.win, bar = $('#edWinBar'), box = $('#edWinSel');
      $('#edFiner').onclick = () => { winFiner(e); };
      $$('[data-addmenu]').forEach((b) => (b.onclick = () => { const r = b.getBoundingClientRect(); addMenu(e, b.dataset.addmenu, r.left, r.bottom + 4); }));
      $('#edPhMoment').onclick = () => { localStorage.setItem('iss.edPhMoment', phMoment() ? '0' : '1'); drawEditor(); };
      $('#edFrom').onchange = (ev) => { w.from = ev.target.value; drawEditor(); };
      if ($('#edAirOnly')) $('#edAirOnly').onclick = () => { localStorage.setItem('iss.edAir', airOnly() ? '0' : '1'); drawEditor(); toast(airOnly() ? 'From the air: More scenes, + Photos and + Video cuts now bring in drone footage only.' : 'Footage from the ground and the air again.'); };
      $$('.ed-kinds [data-kind]').forEach((b) => (b.onclick = () => {
        const k = winKinds(), other = b.dataset.kind === 'video' ? 'photo' : 'video';
        k[b.dataset.kind] = !k[b.dataset.kind];
        if (!k.video && !k.photo) k[other] = true;      // never neither: switching the last one off switches the other on
        localStorage.setItem('iss.edKinds', JSON.stringify(k)); drawEditor();
      }));
      $('#edCoarser').onclick = () => winCoarser(e);
      $('#edWider').onclick = () => { const mid = (w.view[0] + w.view[1]) / 2, half = Math.min(20 * 365 * DAY, w.view[1] - w.view[0]); w.view = [mid - half, mid + half]; drawEditor(); winLoad(e); };
      $('#edTighter').onclick = () => { w.view = winView(w.sel[0], w.sel[1]); drawEditor(); winLoad(e); };
      const settle = (was) => {       // an end was let go: past the edge reaches further; shots now outside the time go
        const [va, vb] = w.view, edge = (vb - va) * 0.02;
        const grew = w.sel[0] < was[0] || w.sel[1] > was[1];
        if (w.sel[0] <= va + edge || w.sel[1] >= vb - edge) { w.view = winView(Math.min(w.sel[0], va), Math.max(w.sel[1], vb)); if (w.sel[0] <= va + edge) w.sel[0] = va - (vb - va) * 0.25; if (w.sel[1] >= vb - edge) w.sel[1] = vb + (vb - va) * 0.25; winLoad(e); }
        const out = e.segs.filter((s) => { const t = tOf(e.byId[s.clip_id]); return !s.pin && Number.isFinite(t) && (t < w.sel[0] || t > w.sel[1]); });
        const drop = out.length > 0 && out.length < e.segs.length && confirm(`${plural(out.length, 'shot')} of the ${e.segs.length} in the video ${out.length === 1 ? 'was' : 'were'} filmed outside that time. Take ${out.length === 1 ? 'it' : 'them'} out? (Cancel keeps them; Undo brings them back.)`);
        if (drop) { e.segs = e.segs.filter((s) => !out.includes(s)); e.sel = Math.min(e.sel, e.segs.length - 1); }
        drawEditor();
        const free = winFree(e).length;
        toast(drop ? `${plural(out.length, 'shot')} from outside that time taken out. Undo brings them back.` : grew ? (w.loading ? 'Looking for footage from the time added…' : `${plural(free, 'file')} from this time not yet in the video. Press More scenes to bring some in.`) : `Footage now comes from ${winSay(w.sel[0], w.sel[1])}.`);
      };
      $$('.h', box).forEach((h) => {
        const k = +h.dataset.h;
        h.onpointerdown = (ev) => {
          ev.preventDefault(); h.setPointerCapture(ev.pointerId);
          const r = bar.getBoundingClientRect(), was = [...w.sel], [va, vb] = w.view;
          h.onpointermove = (mv) => {
            const t = va + Math.max(0, Math.min(1, (mv.clientX - r.left) / r.width)) * (vb - va);
            w.sel[k] = k ? Math.max(t, w.sel[0] + 36e5) : Math.min(t, w.sel[1] - 36e5);
            const a = ((w.sel[0] - va) / (vb - va)) * 100, b = ((w.sel[1] - va) / (vb - va)) * 100;
            box.style.left = `${a}%`; box.style.width = `${Math.max(0.6, b - a)}%`; $('#edWinSay').textContent = winSay(w.sel[0], w.sel[1]);
          };
          h.onpointerup = () => { h.onpointermove = h.onpointerup = null; settle(was); };
        };
        h.onkeydown = (ev) => {       // arrow keys move an end by a twentieth of the bar
          if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
          ev.preventDefault(); const was = [...w.sel], step = (w.view[1] - w.view[0]) / 20 * (ev.key === 'ArrowLeft' ? -1 : 1);
          w.sel[k] = k ? Math.max(w.sel[1] + step, w.sel[0] + 36e5) : Math.min(w.sel[0] + step, w.sel[1] - 36e5);
          settle(was); $(`#edWinSel .h.${k ? 'r' : 'l'}`)?.focus();
        };
      });
    }
    if ($('#edHover')) {
      const hv = $('#edHover');
      $$('[data-blk]', v).forEach((b) => (b.onmouseenter = () => { hv.innerHTML = shotFacts(e, +b.dataset.blk); hv.classList.add('on'); }));
      $('#edStrip').onmouseleave = () => { hv.textContent = 'Hold the mouse over a shot to see what it is: photo or video, when and where it was shot, its timing and more.'; hv.classList.remove('on'); };
    }
    $$('[data-blk]', v).forEach((b) => (b.onclick = (ev) => { if (e.justSwept) return; if (pickClick(e, +b.dataset.blk, ev)) { drawEditor(); return; } e.sel = +b.dataset.blk; drawEditor(); if (ev.detail >= 2) playAll(e, e.sel); }));      // a double click plays the video from that shot
    $('#edFresh').onclick = async () => { try { const s = (await api('/stories')).find((x) => x.id === e.id); if (!s) throw new Error('Render this video first: a fresh version is made from the saved one'); window.freshDialog(s.id, s.title, (d) => takeDraft(e, d)); } catch (err) { toast(err.message); } };
    $('#edLen').onclick = async () => { try { const s = (await api('/stories')).find((x) => x.id === e.id); if (!s) throw new Error('Render this video first: the new length is cut from the saved version'); window.lengthDialog(s.id, s.duration, s.title, (d) => takeDraft(e, d)); } catch (err) { toast(err.message); } };
    $('#edResolve').onclick = async () => {
      try {
        const r = await api(`/stories/${e.id}/export/resolve`, { method: 'POST' });
        toast(`${r.missing.length ? `Saved, but ${plural(r.missing.length, 'source file')} can’t be found right now: plug the drive in before opening it. ` : ''}Saved for Resolve, and the folder is open: ${plural(r.clips, 'shot')}${r.retimed ? `, ${r.retimed} in slow motion` : ''}, and ${plural(r.trip_files, 'file')} of the trip sorted into ${plural(r.places, 'bin')}. In Resolve, open Workspace → Console, choose Py3 and drag the “Import … into Resolve.py” file onto it. Or use File → Import → Timeline and choose the .fcpxml file.`);
      } catch (err) { toast(err.message.includes('No such') ? 'Render this video first: the export is made from the saved one' : err.message); }
    };
    $('#edCutOpen').onclick = () => { const o = $('#ecOpen'); if (o) { o.click(); } const box = $('#ecBox') || o; if (box) box.scrollIntoView({ behavior: 'smooth', block: 'center' }); };
    $('#edTimeline').onclick = () => api(`/stories/${e.id}/timeline`, { method: 'POST' }).then((r) => toast(`Saved the timeline${r.missing?.length ? `, but ${plural(r.missing.length, 'source file')} can’t be found right now` : ''}. In DaVinci Resolve: File → Import → Timeline, and choose the .xml file beside the video.`)).catch((err) => toast(err.message));
    $('#edFiles').onclick = () => api(`/stories/${e.id}/reveal?sources=1`, { method: 'POST' }).then((r) => toast(`Opened the video${r.opened ? ` and ${plural(r.opened, 'folder')} of source clips` : ''}.`)).catch((err) => toast(err.message));
    $$('.ed-row', v).forEach((row) => {
      const i = +row.dataset.i;
      row.onclick = (ev) => { if (ev.target.closest('input,button,select')) return; if (pickClick(e, i, ev)) { drawEditor(); return; } e.sel = i; drawEditor(); };
      if ($('[data-sp]', row)) $('[data-sp]', row).onchange = (ev) => { const sp = +ev.target.value; if (sp === 1) delete e.segs[i].speed; else e.segs[i].speed = sp; e.sel = i; drawEditor(); };
      $$('input', row).forEach((inp) => (inp.onchange = () => { const n = +inp.value; if (Number.isFinite(n)) e.segs[i][inp.dataset.k] = Math.max(inp.dataset.k === 'length' ? 0.5 : 0, Math.min(inp.dataset.k === 'length' ? 30 : 1e5, n)); e.sel = i; drawEditor(); }));
      $$('[data-mv]', row).forEach((b) => (b.onclick = () => { const j = i + +b.dataset.mv; [e.segs[i], e.segs[j]] = [e.segs[j], e.segs[i]]; e.sel = j; drawEditor(); }));
      $('[data-rm]', row).onclick = () => { e.segs.splice(i, 1); e.sel = Math.max(0, Math.min(e.sel, e.segs.length - 1)); drawEditor(); };
    });
    const addClip = (c, at = e.segs.length ? e.sel + 1 : 0) => {
      if (!c) return;
      e.byId[c.id] = e.byId[c.id] || c;
      const start = c.kind === 'video' ? +(c.best_start || 0).toFixed(1) : 0;
      const length = c.kind === 'video' ? +Math.max(0.5, Math.min(5, (c.best_end || c.duration || 4) - start)).toFixed(1) : 3;
      at = Math.max(0, Math.min(e.segs.length, at));
      e.segs.splice(at, 0, { clip_id: c.id, start, length, label: e.segs[Math.min(at, e.segs.length - 1)]?.label || e.segs[e.sel]?.label || '' });
      e.sel = at; drawEditor();
    };
    $('#edAddBtn').onclick = () => addClip(e.byId[+$('#edAdd').value]);
    // drag a row to move it; drag a picture from "more footage" into the list to add it there
    const list = $('#edList');
    const where = (ev) => { const row = ev.target.closest('.ed-row'); if (!row) return e.segs.length; const b = row.getBoundingClientRect(); return +row.dataset.i + (ev.clientY > b.top + b.height / 2 ? 1 : 0); };
    const hint = (at) => { $$('.ed-row', list).forEach((r) => r.classList.remove('drop-before', 'drop-after')); if (at == null) return; const rows = $$('.ed-row', list); if (at < rows.length) rows[at].classList.add('drop-before'); else rows[rows.length - 1]?.classList.add('drop-after'); };
    $$('.ed-row', list).forEach((row) => {
      row.ondragstart = (ev) => { if (ev.target.closest('input')) { ev.preventDefault(); return; } e.drag = { seg: +row.dataset.i }; ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', 'clip'); row.classList.add('dragging'); };
      row.ondragend = () => { e.drag = null; row.classList.remove('dragging'); hint(null); };
    });
    list.ondragover = (ev) => { if (!e.drag) return; ev.preventDefault(); ev.dataTransfer.dropEffect = e.drag.seg != null ? 'move' : 'copy'; hint(where(ev)); };
    list.ondragleave = (ev) => { if (!list.contains(ev.relatedTarget)) hint(null); };
    list.ondrop = (ev) => {
      if (!e.drag) return;
      ev.preventDefault();
      const d = e.drag; let at = where(ev); e.drag = null;
      if (d.seg != null) { const [s] = e.segs.splice(d.seg, 1); if (d.seg < at) at--; e.segs.splice(at, 0, s); e.sel = at; drawEditor(); } else addClip(d.clip, at);
    };
    const loadMore = async () => {
      e.more.loading = true; drawEditor();
      try { const r = await api(`/stories/${e.id}/nearby?hours=${e.more.hours}${e.more.since ? '&since=' + e.more.since : ''}${e.more.until ? '&until=' + e.more.until : ''}`); e.more.clips = r.clips; } catch (err) { toast(err.message); e.more.clips = []; }
      if (e.more) { e.more.loading = false; drawEditor(); }
    };
    $('#edMore').onclick = () => { if (e.more) { e.more = null; drawEditor(); } else { e.more = { hours: 12, clips: [], show: 'camera', hideUsed: true }; loadMore(); } };
    if ($('#edMoreBox')) {
      $('#edHours').onchange = (ev) => { e.more.hours = +ev.target.value; loadMore(); };
      for (const [id, key] of [['edSince', 'since'], ['edUntil', 'until']]) if ($('#' + id)) $('#' + id).onchange = (ev) => { e.more[key] = ev.target.value; loadMore(); };
      $('#edHideUsed').onchange = (ev) => { e.more.hideUsed = ev.target.checked; drawEditor(); };
      $$('[data-mshow]', v).forEach((b) => (b.onclick = () => { e.more.show = b.dataset.mshow; drawEditor(); }));
      $$('[data-more]', v).forEach((b) => {
        const c = e.more.clips.find((x) => x.id === +b.dataset.more);
        b.onclick = () => addClip(c);
        b.ondragstart = (ev) => { e.drag = { clip: c }; ev.dataTransfer.effectAllowed = 'copy'; ev.dataTransfer.setData('text/plain', 'clip'); };
        b.ondragend = () => { e.drag = null; hint(null); };
      });
    }
    $('#edTitle').oninput = (ev) => (e.title = ev.target.value);
    $('#edAspect').onchange = (ev) => { e.aspect = ev.target.value; drawEditor(); };
    $('#edFps').onchange = (ev) => (e.fps = +ev.target.value || null);
    $('#edLook').onchange = (ev) => { e.look = ev.target.value; drawEditor(); };
    $('#edEven').onchange = (ev) => (e.even = ev.target.checked);
    $('#edBars').onchange = (ev) => { e.bars = ev.target.checked; drawEditor(); };
    $('#edTitleAuto').onchange = (ev) => (e.title_auto = ev.target.checked);
    $('#edOutro').onchange = (ev) => (e.outro = ev.target.checked);
    const saveLook = async () => { const body = { title_color: $('#edTColor').value.toLowerCase() === '#ffffff' ? '' : $('#edTColor').value, title_font: $('#edTFont').value.trim() }; try { await api('/config', { method: 'PUT', body }); if (state.status?.config) Object.assign(state.status.config, body); toast('Saved as your title look. Every new title uses it.'); } catch (err) { toast(err.message); } };
    $('#edTColor').onchange = saveLook; $('#edTFont').onchange = saveLook;
    $('#edUndo').onclick = () => { const last = e.hist.pop(); if (!last) return; e.segs = last; if (e.preTake && e.hist.length <= e.preTake.depth) e.takeBack?.(false); e.sel = Math.min(e.sel, e.segs.length - 1); e.lastKey = null; drawEditor(); toast('Undone.'); };
    if ($('#edPin')) $('#edPin').onclick = () => { e.segs[e.sel].pin = !e.segs[e.sel].pin; drawEditor(); };
    $('#edPreview').onclick = async (ev) => {
      const at = Math.max(0, e.segs.slice(0, e.sel).reduce((a, x) => a + x.length, 0) - 2);
      ev.target.disabled = true; ev.target.textContent = 'Rendering the preview…';
      try {
        const r = await api(`/stories/${e.id}/preview`, { method: 'POST', body: { ...editBody(e), at } });
        const bg = document.createElement('div'); bg.className = 'modal-bg';
        bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="Preview" style="max-width:880px"><div class="head"><div class="t"><h2>Preview</h2><span class="dim" style="font-size:12.5px">Ten seconds from ${fmtDur(at)}, as the finished video would look and sound. Nothing was saved.</span></div><button class="btn" data-x>Close</button></div><video controls autoplay playsinline src="${r.url}" style="width:100%;max-height:70vh;background:#000;border-radius:8px"></video></div>`;
        document.body.append(bg);
        const close = () => bg.remove();
        $('[data-x]', bg).onclick = close; bg.onclick = (x) => { if (x.target === bg) close(); };
      } catch (err) { toast(err.message); }
      ev.target.disabled = false; ev.target.textContent = 'Preview 10 seconds';
    };
    $('#edTouch').onclick = async () => { try { const s = (await api('/stories')).find((x) => x.id === e.id); if (!s) throw new Error('Render this video first: a touch-up is made from the saved one'); window.touchDialog(s.id, s.title, { look: e.look, bars: e.bars, even: e.even }); } catch (err) { toast(err.message); } };
    window.songFinder($('#edSong'));
    $('#edSongTop').onchange = (ev) => { $('#edSong').value = ev.target.value; $('#edSong').onchange({ target: $('#edSong') }); };
    $('#edSong').onchange = (ev) => { e.track_id = +ev.target.value; e.lane = null; cutStop(); const nt = state.tracks.find((x) => x.id === e.track_id); e.songUse = nt && nt.duration > 10 && e.track_id !== (e.cutFor ?? e.track0) ? { track_id: e.track_id, a: 0, b: nt.duration } : null; drawEditor(); if (e.track_id && e.track_id !== (e.cutFor ?? e.track0)) toast(e.songUse ? `New song chosen: all of it, ${fmtDur(nt.duration)}. Press “Cut to the new song” to fit the video to the whole song (more scenes are brought in to fill it), or first drag the box on the song bar under the timeline to take only part.` : 'New song chosen. Press “Cut to the new song” to move the cuts onto its beat.'); };
    if ($('#edPickMute')) $('#edPickMute').onclick = () => muteShots(e, [...e.pick]);
    if ($('#edBursts')) $('#edBursts').onclick = (ev) => { ev.currentTarget.disabled = true; addPhotos(e, 'sprinkle', 'photo').catch((err) => toast(err.message)).finally(() => drawEditor()); };
    if ($('#edPickBest')) $('#edPickBest').onclick = () => bestParts(e, [...pickOf(e)]);
    if ($('#edPickSteady')) $('#edPickSteady').onclick = () => steadyStarts(e, [...pickOf(e)]);
    if ($('#edPickFewer')) $('#edPickFewer').onclick = () => fewerCuts(e, [...pickOf(e)]);
    if ($('#edPickCounts')) $('#edPickCounts').onclick = (ev) => { const r = ev.currentTarget.getBoundingClientRect(); countsMenu(e, [...pickOf(e)], r.left, r.bottom + 4); };
    if ($('#edPickFiner')) $('#edPickFiner').onclick = (ev) => { const r = ev.currentTarget.getBoundingClientRect(); finerMenu(e, r.left, r.bottom + 4); };
    if ($('#edCutFiner')) $('#edCutFiner').onclick = (ev) => { const r = ev.currentTarget.getBoundingClientRect(); finerMenu(e, r.left, r.bottom + 4); };
    if ($('#edTitle32')) $('#edTitle32').onclick = () => titleAt32(e).catch((err) => { toast(err.message); drawEditor(); });
    if ($('#edSprinkle')) $('#edSprinkle').onclick = async (ev) => {
      const had = e.segs.filter((s) => s.sprinkle);
      if (had.length) { had.forEach((s) => { delete s.sprinkle; delete s.speed; }); drawEditor(); toast(`${plural(had.length, 'shot')} back to the speed they were filmed at.`); return; }
      ev.target.disabled = true;
      try {
        const r = await api(`/stories/${e.id}/slowmo`, { method: 'POST', body: { segments: editBody(e).segments, fps: outFps(e) } });
        for (const x of r.slow) if (e.segs[x.i]) { e.segs[x.i].speed = x.speed; e.segs[x.i].sprinkle = true; }
        drawEditor();
        toast(r.slow.length ? `${plural(r.slow.length, 'shot')} of the ${r.can} filmed fast now in smooth slow motion, the ones with most movement first. The cuts have not moved. Press again to undo, or right-click any shot to change its speed.` : 'No shot here can be slowed smoothly: none is long enough on screen and filmed at twice the video’s frame rate.');
      } catch (err) { toast(err.message); drawEditor(); }
    };
    if ($('#edTakes')) $('#edTakes').onclick = async (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true; btn.textContent = 'Building…';
      try {
        const q = e.track_id ? `?track_id=${e.track_id}` : '';
        const r = await api(`/stories/${e.id}/takes${q}`, { method: 'POST' });
        for (const c of r.clips || []) if (!e.byId[c.id]) { e.byId[c.id] = c; e.clips.push(c); }
        e.takes = r.takes || [];
        toast('Three takes are ready. Click one to load it.');
        drawEditor();
      } catch (err) { toast(err.message); drawEditor(); }
    };
    $$('[data-take]', v).forEach((b) => (b.onclick = () => {
      const tk = (e.takes || []).find((x) => x.key === b.dataset.take);
      if (!tk) return;
      stopAll();
      // what the video was before the first take went in, so Undo (or Your cut) brings all of it back, not only the shots
      e.preTake ||= { depth: e.hist.length, segs: JSON.parse(JSON.stringify(e.segs)), aspect: e.aspect, fps: e.fps, look: e.look, bars: e.bars, photo_style: e.photo_style, sync: e.sync, track_id: e.track_id, lane: e.lane };
      e.activeTake = tk.key;
      e.segs = tk.segments.map((s) => ({ ...s }));
      e.aspect = tk.aspect || e.aspect;
      e.fps = tk.fps || e.fps;
      e.look = tk.look ?? '';
      e.bars = !!tk.bars;
      if (tk.photo_style) e.photo_style = tk.photo_style;
      e.sync = tk.sync || e.sync;
      if (tk.track_id) { e.track_id = tk.track_id; e.lane = { track_id: tk.track_id, offset: tk.offset || 0, total: tk.duration }; }
      e.sel = 0;
      drawEditor();
      toast(`Loaded “${tk.label}” (${fmtDur(tk.duration)}, ${plural(tk.shots, 'shot')}). Undo or Your cut brings yours back.`);
    }));
    const takeBack = (segs) => { const b = e.preTake; if (!b) return; e.preTake = null; e.activeTake = null; if (segs) e.segs = b.segs; for (const k of ['aspect', 'fps', 'look', 'bars', 'photo_style', 'sync', 'track_id', 'lane']) e[k] = b[k]; };
    e.takeBack = takeBack;
    if ($('#edTakeMine')) $('#edTakeMine').onclick = () => { stopAll(); takeBack(true); e.sel = 0; drawEditor(); toast('Back to your cut, with its look, format and song.'); };
    if ($('#edTakeClose')) $('#edTakeClose').onclick = () => { e.takes = null; e.activeTake = null; e.preTake = null; drawEditor(); };
    if ($('#edVary')) $('#edVary').onclick = async (ev) => {
      e.vary = edLevel() === 'layers' && e.cutFor === e.track_id && e.varied ? (e.vary || 0) + 1 : e.vary || 0;      // pressed again: another take
      e.varied = true;
      localStorage.setItem('iss.edLevel', 'layers');
      ev.currentTarget.disabled = true; ev.currentTarget.textContent = 'Listening to the instruments…';
      const picked = [...pickOf(e)].map((q) => e.segs.indexOf(q)).sort((x, y) => x - y);
      if (picked.length >= 2 && !(e.songUse && e.songUse.track_id === e.track_id)) {      // only the chosen stretch, first chosen shot to last
        try {
          const i0 = picked[0], i1 = picked[picked.length - 1], part = e.segs.slice(i0, i1 + 1);
          const t0 = e.segs.slice(0, i0).reduce((x, q) => x + q.length, 0), len = part.reduce((x, q) => x + q.length, 0);
          const r = await api(`/stories/${e.id}/refit`, { method: 'POST', body: { segments: editBody({ ...e, segs: part }).segments, track_id: e.track_id, level: 'layers', fps: outFps(e), variation: e.vary || 0, offset: songAt(e) + t0, total: len } });
          const labels = Object.fromEntries(part.map((q) => [q.clip_id, q.label]));
          const fresh = r.segments.map((q) => ({ clip_id: q.clip_id, start: +(+q.start).toFixed(2), length: +(+q.length).toFixed(2), speed: q.speed || 1, label: labels[q.clip_id] || '', words: q.words || [], pin: !!q.pin, ...(q.mute ? { mute: true } : {}), dip: q.dip || 0, rise: q.rise || 0, tone: q.tone || null }));
          const drift = len - fresh.reduce((x, q) => x + q.length, 0);
          if (Math.abs(drift) > 0.005 && fresh.length && fresh[fresh.length - 1].length + drift > 0.3) fresh[fresh.length - 1].length = +(fresh[fresh.length - 1].length + drift).toFixed(2);      // the shots after it stay where they were
          e.segs.splice(i0, part.length, ...fresh); e.pick = new Set(fresh); e.sel = i0; e.draft = r.notes;
          drawEditor();
          toast(`Shots ${i0 + 1} to ${i1 + 1} laid out again on their stretch of the song (${plural(fresh.length, 'shot')} now, still chosen); the rest did not move. ${r.notes.slice(1, 4).join('. ')}. Press again for another take, or choose nothing to do the whole video. Undo takes it back.`);
        } catch (err) { toast(err.message); drawEditor(); }
        return;
      }
      await recut(e, e.songUse && e.songUse.track_id === e.track_id ? e.songUse : null);
    };
    if ($('#edLevel')) $('#edLevel').onchange = (ev) => {       // a new musicality: the same shots are cut again straight away
      localStorage.setItem('iss.edLevel', ev.target.value);
      const b = $('[data-recut]', v);
      if (b && !b.disabled && e.cutFor === e.track_id) b.click();
    };
    $$('[data-recut]', v).forEach((b) => (b.onclick = async () => {
      b.disabled = true; b.textContent = 'Listening to the song…';
      await recut(e, e.songUse && e.songUse.track_id === e.track_id ? e.songUse : null);
    }));
    const lane = $('#edLane'), laneSel = $('#edLaneSel');
    if (lane && laneSel) {
      const dur = +lane.dataset.dur;
      let drag = null;
      laneSel.onpointerdown = (ev) => { ev.preventDefault(); drag = { x: ev.clientX, w: lane.getBoundingClientRect().width, a0: +laneSel.dataset.a, b0: +laneSel.dataset.b, mode: ev.target.dataset.lh ?? 'move' }; drag.a = drag.a0; drag.b = drag.b0; laneSel.setPointerCapture(ev.pointerId); };
      laneSel.onpointermove = (ev) => {
        if (!drag) return;
        const d = ((ev.clientX - drag.x) / drag.w) * dur, len = drag.b0 - drag.a0;
        if (drag.mode === '0') drag.a = Math.max(0, Math.min(drag.a0 + d, drag.b0 - 5));
        else if (drag.mode === '1') drag.b = Math.min(dur, Math.max(drag.b0 + d, drag.a0 + 5));
        else { drag.a = Math.max(0, Math.min(drag.a0 + d, dur - len)); drag.b = drag.a + len; }
        laneSel.style.left = `${(drag.a / dur) * 100}%`; laneSel.style.width = `${((drag.b - drag.a) / dur) * 100}%`;
        $('#edLaneSay').textContent = `${fmtDur(drag.a)} to ${fmtDur(drag.b)} (${fmtDur(drag.b - drag.a)})`;
      };
      laneSel.onpointerup = laneSel.onpointercancel = () => {
        const g = drag; drag = null;
        if (!g || (Math.abs(g.a - g.a0) < 0.3 && Math.abs(g.b - g.b0) < 0.3)) return;
        e.songUse = { track_id: e.track_id, a: g.a, b: g.b };
        recut(e, e.songUse);
      };
      if ($('#edLaneAll')) $('#edLaneAll').onclick = () => { e.songUse = { track_id: e.track_id, a: 0, b: dur }; recut(e, e.songUse); };
    }
    cutWire(e);
    $('#edSync').onchange = (ev) => (e.sync = ev.target.value);
    $('#edSongs').onchange = (ev) => (e.songs = ev.target.value);
    $('#edIn2').onchange = (ev) => (e.music_in = ev.target.value);
    $('#edOut2').onchange = (ev) => (e.music_out = ev.target.value);
    $('#edFxAuto').onchange = (ev) => (e.sfx_auto = ev.target.checked);
    if ($('#edFxLateRm')) $('#edFxLateRm').onclick = () => { const end = e.segs.reduce((a, s) => a + s.length, 0) - 0.05, n = e.sfx.length; e.sfx = e.sfx.filter((x) => x.at < end); drawEditor(); toast(`${plural(n - e.sfx.length, 'sound effect')} after the end taken out.`); };
    $('#edFxBtn').onclick = () => {
      const l = e.lib.find((x) => x.key === $('#edFxAdd').value);
      if (!l) return;
      const at = +e.segs.slice(0, e.sel).reduce((a, s) => a + s.length, 0).toFixed(1);
      e.sfx.push({ key: l.key, at: l.kind === 'oneshot' && l.key !== 'impact' && l.key !== 'shutter' && l.key !== 'chime' ? Math.max(0, +(at - 0.4).toFixed(1)) : at, volume: l.volume, ...(l.kind === 'ambience' ? { length: +(e.segs[e.sel]?.length || 4).toFixed(1) } : {}) });
      drawEditor();
    };
    $$('.ed-fx', v).forEach((row) => {
      const x = e.sfx[+row.dataset.fx];
      $$('[data-k]', row).forEach((inp) => (inp.onchange = () => { x[inp.dataset.k] = inp.dataset.k === 'key' ? inp.value : Math.max(0, +inp.value || 0); if (inp.dataset.k === 'key') { delete x.length; x.volume = e.lib.find((l) => l.key === x.key)?.volume; } drawEditor(); }));
      $('[data-fxrm]', row).onclick = () => { e.sfx.splice(+row.dataset.fx, 1); drawEditor(); };
      $('[data-hear]', row).onclick = () => { const a = new Audio(`/api/sfx/audio?key=${encodeURIComponent(x.key)}`); a.volume = Math.min(1, x.volume || 0.5); a.play().catch(() => {}); };
    });
    $('#edCam').onclick = (ev) => { e.camera_sound = !e.camera_sound; ev.target.setAttribute('aria-checked', e.camera_sound); };
    $('#edCard').onclick = (ev) => { e.photo_style = e.photo_style === 'full' ? 'card' : 'full'; ev.target.setAttribute('aria-checked', e.photo_style !== 'full'); };
    $('#edShutter').onclick = (ev) => { e.shutter = !e.shutter; ev.target.setAttribute('aria-checked', e.shutter); };
    etaFill(e);
    $('#edRender').onclick = async (ev) => {
      ev.target.disabled = true;
      try {
        await api(`/stories/${e.id}/edit`, { method: 'POST', body: editBody(e) });
        toast('Rendering the new version. It appears on the Videos screen when it is done.');
        pollJobs(true); location.hash = '#stories';
      } catch (err) { toast(err.message); ev.target.disabled = false; }
    };
  }

  // ---- about how long Render takes on this computer, beside the button: scaled from the renders made here before
  const etaSay = (s) => (s < 55 ? `${Math.max(5, Math.round(s / 5) * 5)} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
  async function etaFill(e) {
    const el = $('#edEta');
    if (!el || !e.segs.length) return;
    const total = e.segs.reduce((a, s) => a + s.length, 0), key = `${total.toFixed(1)}|${e.segs.length}|${e.aspect || ''}|${e.fps || ''}`;
    if (e.etaKey !== key) {
      e.etaKey = key;
      try { e.eta = await api('/render/estimate', { method: 'POST', body: { seconds: total, shots: e.segs.length, ...(e.aspect ? { aspect: e.aspect } : {}), ...(+e.fps ? { fps: +e.fps } : {}) } }); }
      catch { e.eta = null; }
    }
    const r = e.eta, now = $('#edEta');
    if (!now || !r) return;
    now.textContent = `≈ ${etaSay(r.seconds)} to render`;
    now.title = `About ${etaSay(r.seconds)} (between ${etaSay(r.low)} and ${etaSay(r.high)}) for ${fmtDur(total)} of video in ${plural(e.segs.length, 'shot')}: ${r.basis}. Each shot adds set-up time, so many quick cuts take longer than a few long shots.`;
  }
  // ---------------------------------------------------------------- script, subtitles, voiceover
  const TONE_NAMES = { documentary: 'Documentary: calm and observational', vlog: 'Vlog: warm and first person', poetic: 'Poetic: spare and reflective', informative: 'Informative: clear and factual' };
  const clock = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;
  render.script = async (arg) => {
    const v = $('#v-script');
    if (!arg) { location.hash = '#stories'; return; }
    v.innerHTML = '<div class="empty">Loading…</div>';
    let d;
    try { d = await api(`/stories/${arg}/script`); } catch (e) { v.innerHTML = `<div class="empty"><b>${esc(e.message)}</b><a class="btn" href="#stories">Back</a></div>`; return; }
    const have = d.script?.lines?.length;
    state.sc = { id: +arg, d, lines: have ? d.script.lines.map((l) => ({ ...l })) : d.slots.map((s) => ({ start: s.start, end: s.end, text: '' })),
      tone: d.script?.tone || 'documentary', brief: d.script?.brief || '', captions: state.sc?.captions ?? true, fonts: await ctx.fontList().catch(() => []), font: state.sc?.font || '', place: d.script?.place || state.sc?.place || 'bottom', size: d.script?.size || state.sc?.size || 'normal', voice: state.sc?.voice ?? false, own: Object.keys(d.takes || {}).length > 0, takes: { ...(d.takes || {}) }, dirty: false };
    drawScript();
  };

  // Recording your own voice for one line: the microphone is asked for once, the video plays silently from the
  // line's start so you can speak to the picture, and the take is sent to the app on this PC when you stop.
  let rec = null, mic = null;
  async function record(i) {
    const s = state.sc, l = s.lines[i];
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return toast('This browser cannot record sound. Use a current Chrome, Edge or Firefox.');
    try { mic = mic && mic.active ? mic : await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch (e) { return toast(e.name === 'NotAllowedError' ? 'The microphone was blocked. Allow it for this page in the address bar, then try again.' : `No microphone could be used: ${e.message}`); }
    const mr = new MediaRecorder(mic), chunks = [], began = Date.now();
    const limit = Math.max(4, l.end - l.start + 4);  // a little past the line's slot, then it stops by itself
    mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    mr.onstop = async () => {
      clearInterval(rec.tick); rec = null;
      const vid = $('#scVid'); if (vid) { vid.pause(); vid.muted = false; }
      try {
        const res = await fetch(`/api/stories/${s.id}/script/takes/${Math.round(l.start * 1000)}`, { method: 'PUT', body: new Blob(chunks, { type: mr.mimeType }) });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || 'The recording could not be saved');
        s.takes[data.key] = data.seconds; s.own = true;
        toast(data.seconds > l.end - l.start + 0.3 ? `Saved, but it runs ${(data.seconds - (l.end - l.start)).toFixed(1)}s past this line's time. Shorten the line or record it a little faster.` : 'Recording saved');
      } catch (e) { toast(e.message); }
      if (state.sc === s) drawScript();
    };
    rec = { i, stop: () => mr.state !== 'inactive' && mr.stop(), tick: setInterval(() => {
      const left = limit - (Date.now() - began) / 1000, el = document.querySelector('[data-left]');
      if (el) el.textContent = `${Math.max(0, left).toFixed(0)}s`;
      if (left <= 0 || state.sc !== s || !document.querySelector('#scVid, .sc-row')) rec?.stop();
    }, 200) };
    drawScript();
    const vid = $('#scVid'); if (vid) { vid.muted = true; vid.currentTime = l.start; vid.play().catch(() => {}); }
    mr.start();
  }

  const PLACES = ['top-left', 'top', 'top-right', 'left', 'middle', 'right', 'bottom-left', 'bottom', 'bottom-right'];
  const placeName = (p) => p.replace('-', ' ');

  function drawScript() {
    const v = $('#v-script');
    const s = state.sc, d = s.d;
    const budget = (l) => Math.max(3, Math.floor((l.end - l.start - 0.6) * d.words_per_second));
    const count = (t) => (t.trim() ? t.trim().split(/\s+/).length : 0);
    const written = s.lines.some((l) => l.text.trim());
    const vs = d.voice;
    const key = (l) => Math.round(l.start * 1000);
    const recorded = s.lines.filter((l) => s.takes[key(l)]).length;
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow"><a href="#stories">Videos</a> · script, subtitles and voiceover</span><h1>${esc(d.story.title)}</h1></div>
        <span style="display:flex;gap:8px"><a class="btn ghost" href="#stories">Back</a><button class="btn" id="scSave" ${written ? '' : 'disabled'}>Save script</button><button class="btn primary" id="scRender" ${written ? '' : 'disabled'}>Make narrated version</button></span></div>
      <div class="ed">
        <div class="stack" style="min-width:0">
          <div class="panel ed-view r${d.story.aspect.replace(':', 'x')}">${d.story.exists ? `<video id="scVid" playsinline controls preload="metadata" src="/api/stories/${s.id}/video"></video>` : '<div class="ph dim">The video file was moved or deleted</div>'}<div class="sc-cap" id="scCap"></div></div>
          <div class="panel"><div class="ed-list">${s.lines.map((l, i) => `
            <div class="sc-row" data-i="${i}">
              <button class="btn ghost sm mono" data-seek title="Play from here">${clock(l.start)}–${clock(l.end)}</button>
              <textarea class="input" rows="2" maxlength="320" placeholder="${esc(d.slots.find((x) => Math.abs(x.start - l.start) < 0.05)?.label || 'What is said here')}">${esc(l.text)}</textarea>
              <select class="input sc-pos" data-pos title="Where this line sits in the picture" aria-label="Where this line sits in the picture"><option value="">Usual place</option>${PLACES.map((p) => `<option value="${p}" ${l.pos === p ? 'selected' : ''}>${placeName(p)}</option>`).join('')}</select>
              <span class="mono dim sc-count" data-n>${count(l.text)}/${budget(l)}</span>
              <span class="sc-rec">${rec?.i === i ? `<button class="btn sm rec-on" data-stop>■ Stop <span class="mono" data-left></span></button>`
                : `<button class="btn sm" data-rec title="Record yourself saying this line. The video plays silently from here so you can speak to the picture." ${rec ? 'disabled' : ''}>● ${s.takes[key(l)] ? 'Again' : 'Record'}</button>${s.takes[key(l)] ? `<button class="btn ghost sm" data-play title="Listen to your recording">▶ ${s.takes[key(l)].toFixed(1)}s</button><button class="btn ghost sm" data-drop title="Delete this recording" aria-label="Delete this recording">×</button>` : ''}`}</span>
            </div>`).join('')}</div></div>
          <span class="dim" style="font-size:12px">The number beside each line is words written / words that fit its time at an unhurried reading pace. A line left empty is skipped. Saving also writes <span class="mono">${esc(d.story.srt.split(/[\\/]/).pop())}</span> beside the video, which YouTube accepts as a subtitle file.</span>
        </div>
        <div class="panel pad stack ed-side">
          <div class="field"><label for="scBrief">What is this video about? (optional)</label><textarea class="input" id="scBrief" rows="3" maxlength="600" placeholder="e.g. Our first sunrise hike in Zion, and why we nearly turned back">${esc(s.brief)}</textarea></div>
          <div class="field"><label for="scTone">Tone</label><select class="input" id="scTone">${d.tones.map((t) => `<option value="${t}" ${s.tone === t ? 'selected' : ''}>${TONE_NAMES[t] || t}</option>`).join('')}</select></div>
          <button class="btn" id="scDraft">${written ? 'Write a new draft' : 'Write a draft'}</button>
          ${d.spoken ? `<button class="btn" id="scSpoken" title="Subtitles from what is said on camera in this video's clips">Use the spoken words (${plural(d.spoken, 'line')})</button>` : ''}
          <span class="dim" style="font-size:11.5px">${d.model ? `Written by ${esc(d.model)} on this PC, from the facts of the shoot: date, place, time of day and what the pictures show.` : 'Written from a simple template. With <a href="https://ollama.com" target="_blank" rel="noopener">Ollama</a> running, a local model writes it from the facts of the shoot and your note above.'} It cannot know what happened or how it felt: that part is yours to add.</span>
          <div class="sep"></div>
          <div class="row-sw"><span><b style="font-weight:500">Captions in the picture</b><br><span class="dim" style="font-size:12px">Burned in, for Reels and Shorts</span></span><button class="switch" role="switch" id="scCaptions" aria-checked="${s.captions}" aria-label="Captions in the picture"></button></div>
          <div class="row-sw sc-where"><span><b style="font-weight:500">Where captions sit</b><br><span class="dim" style="font-size:12px">Click a spot. A line can have its own place, set beside the line.</span></span>
            <span class="sc-grid" id="scPlace" role="radiogroup" aria-label="Where captions sit">${PLACES.map((p) => `<button role="radio" aria-checked="${s.place === p}" data-p="${p}" title="${placeName(p)}" aria-label="${placeName(p)}"></button>`).join('')}</span></div>
          <div class="field"><label for="scFont">Caption font</label><select class="input" id="scFont">${ctx.fontOptions(s.fonts, s.font, 'Usual font (Arial)')}</select></div>
          <div class="field"><label for="scSize">Caption size</label><select class="input" id="scSize">${[['small', 'Small'], ['normal', 'Normal'], ['large', 'Large']].map(([k, n]) => `<option value="${k}" ${s.size === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div class="row-sw"><span><b style="font-weight:500">Spoken voiceover</b><br><span class="dim" style="font-size:12px">${vs.engine ? `${esc(vs.name)}. Music and camera sound dip under each line.` : esc(vs.why)}</span></span><button class="switch" role="switch" id="scVoice" aria-checked="${s.voice && !!vs.engine}" aria-label="Spoken voiceover" ${vs.engine ? '' : 'disabled'}></button></div>
          <div class="row-sw"><span><b style="font-weight:500">My own voice</b><br><span class="dim" style="font-size:12px">${recorded ? `Recorded for ${recorded} of ${plural(s.lines.length, 'line')}. ${recorded < s.lines.length ? 'The other lines use the voiceover above if it is on, or stay silent.' : ''}` : 'Press ● Record beside a line and read it aloud. Recordings stay on this PC.'}</span></span><button class="switch" role="switch" id="scOwn" aria-checked="${s.own && recorded > 0}" aria-label="Use my own voice" ${recorded ? '' : 'disabled'}></button></div>
          ${vs.piper && !vs.voice ? `<button class="btn sm" id="scVoiceGet">${vs.engine ? 'Get the better offline voice' : 'Set up the voice'} (one ${vs.download_mb} MB download)</button>` : ''}
          <div data-jobs="voice story" hidden></div>
          <span class="dim" style="font-size:11.5px">The narrated version is saved as a new video with its own post pack. This one is kept as it is.</span>
        </div>
      </div>`;
    const vid = $('#scVid');
    const showCap = (l) => { const c = $('#scCap'); if (!c) return; c.textContent = l?.text || ''; c.className = `sc-cap p-${l?.pos || s.place} z-${s.size}`; c.style.fontFamily = s.font ? `'${s.font}', sans-serif` : ''; c.style.fontWeight = s.font ? 400 : ''; };
    const capNow = () => showCap(vid ? s.lines.find((x) => vid.currentTime >= x.start && vid.currentTime < x.end) : null);
    if (vid) vid.ontimeupdate = capNow;
    showCap(null);
    $$('#scPlace button', v).forEach((b) => (b.onclick = () => { s.place = b.dataset.p; $$('#scPlace button', v).forEach((x) => x.setAttribute('aria-checked', x === b)); capNow(); if (!$('#scCap').textContent) { showCap({ text: 'Captions go here' }); } }));
    $('#scSize').onchange = (ev) => { s.size = ev.target.value; capNow(); };
    $('#scFont').onchange = async (ev) => { const r = await ctx.fontPicked(ev.target, s.font); s.font = r.family; if (r.redraw) { s.fonts = await ctx.fontList(); drawScript(); } else capNow(); };
    $$('.sc-row', v).forEach((row) => {
      const l = s.lines[+row.dataset.i];
      $('textarea', row).oninput = (ev) => { l.text = ev.target.value; s.dirty = true; const n = count(l.text), b = budget(l); const el = $('[data-n]', row); el.textContent = `${n}/${b}`; el.classList.toggle('over', n > b); $('#scSave').disabled = $('#scRender').disabled = !s.lines.some((x) => x.text.trim()); };
      $('[data-n]', row).classList.toggle('over', count(l.text) > budget(l));
      $('[data-seek]', row).onclick = () => { if (vid) { vid.currentTime = l.start; vid.play().catch(() => {}); } };
      $('[data-pos]', row).onchange = (ev) => { l.pos = ev.target.value || null; s.dirty = true; showCap(l); };
    });
    $$('.sc-row', v).forEach((row) => {
      const i = +row.dataset.i, l = s.lines[i], k = key(l), url = `/api/stories/${s.id}/script/takes/${k}`;
      if ($('[data-rec]', row)) $('[data-rec]', row).onclick = () => record(i);
      if ($('[data-stop]', row)) $('[data-stop]', row).onclick = () => rec?.stop();
      if ($('[data-play]', row)) $('[data-play]', row).onclick = () => { if (vid) { vid.pause(); } const a = new Audio(url + '?t=' + Date.now()); a.play().catch((e) => toast(e.message)); };
      if ($('[data-drop]', row)) $('[data-drop]', row).onclick = async () => { await fetch(url, { method: 'DELETE' }); delete s.takes[k]; drawScript(); };
    });
    if ($('#scOwn')) $('#scOwn').onclick = (ev) => { s.own = !s.own; ev.target.setAttribute('aria-checked', s.own); };
    $('#scBrief').oninput = (ev) => (s.brief = ev.target.value);
    $('#scTone').onchange = (ev) => (s.tone = ev.target.value);
    $('#scCaptions').onclick = (ev) => { s.captions = !s.captions; ev.target.setAttribute('aria-checked', s.captions); };
    $('#scVoice').onclick = (ev) => { s.voice = !s.voice; ev.target.setAttribute('aria-checked', s.voice); };
    const save = async () => { const sc = await api(`/stories/${s.id}/script`, { method: 'PUT', body: { lines: s.lines.filter((l) => l.text.trim()).map((l) => ({ start: l.start, end: l.end, text: l.text, pos: l.pos || null })) } }); s.dirty = false; return sc; };
    $('#scSave').onclick = () => save().then(() => toast('Script saved. The .srt file beside the video was updated.')).catch((e) => toast(e.message));
    $('#scDraft').onclick = async (ev) => {
      if (written && !confirm('Replace the lines here with a new draft?')) return;
      ev.target.disabled = true; ev.target.textContent = 'Writing…';
      try { const sc = await api(`/stories/${s.id}/script/draft`, { method: 'POST', body: { tone: s.tone, brief: s.brief } }); s.lines = sc.lines.map((l) => ({ ...l })); s.d.script = sc; toast(`Draft written by ${sc.writer === 'template' ? 'the template' : sc.writer}. Edit it freely.`); } catch (e) { toast(e.message); }
      drawScript();
    };
    if ($('#scSpoken')) $('#scSpoken').onclick = async () => {
      if (written && !confirm('Replace the lines here with what is said in the clips?')) return;
      try { const sc = await api(`/stories/${s.id}/script/speech`, { method: 'POST' }); s.lines = sc.lines.map((l) => ({ ...l })); s.d.script = sc; toast('Subtitles written from the spoken words. Check them: speech recognition makes mistakes.'); } catch (e) { toast(e.message); }
      drawScript();
    };
    $('#scRender').onclick = async (ev) => {
      if (!s.captions && !(s.voice && vs.engine) && !(s.own && recorded)) return toast('Turn on captions, a voiceover or both');
      ev.target.disabled = true;
      try { await save(); await api(`/stories/${s.id}/script/render`, { method: 'POST', body: { captions: s.captions, voice: s.voice && !!vs.engine, own: s.own && recorded > 0, place: s.place, size: s.size, font: s.font || null } }); toast('Making the narrated version. It appears on the Videos screen when it is done.'); pollJobs(true); location.hash = '#stories'; }
      catch (e) { toast(e.message); ev.target.disabled = false; }
    };
    if ($('#scVoiceGet')) $('#scVoiceGet').onclick = async (ev) => { ev.target.disabled = true; try { await api('/voice/install', { method: 'POST' }); toast('Downloading the voice. This happens once. Come back to this screen when it is done.'); pollJobs(true); } catch (e) { toast(e.message); } };
  }

  // ---------------------------------------------------------------- A-roll & B-roll
  render.roll = async () => {
    const v = $('#v-roll');
    const r = (state.roll ||= { topic: '', shoot: '' });
    if (!v.innerHTML) v.innerHTML = '<div class="empty">Loading…</div>';
    let d;
    try { d = await api(`/roll?topic=${encodeURIComponent(r.topic)}${r.shoot ? `&shoot=${r.shoot}` : ''}`); } catch (e) { v.innerHTML = `<div class="empty"><b>${esc(e.message)}</b></div>`; return; }
    const sp = d.speech, c = d.counts, todo = c.clips - c.heard;
    const clock = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
    const swap = (x) => `<button class="btn ghost sm" data-roll="${x.id}" data-to="${x.roll === 'a' ? 'b' : 'a'}" title="The app's call was ${x.auto === 'a' ? 'A-roll' : 'B-roll'}. Your choice is remembered.">Make it ${x.roll === 'a' ? 'B' : 'A'}-roll</button>`;
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">${c.heard ? `${c.a} A-roll · ${c.b} B-roll` : 'For video essays and documentaries'}${todo && c.heard ? ` · ${todo} not listened to yet` : ''}</span><h1>A-roll &amp; B-roll</h1></div>
        <span style="display:flex;gap:8px">${sp.ready && todo ? `<button class="btn" id="rlListen">Listen to ${plural(todo, 'clip')}</button>` : ''}<button class="btn primary" id="rlCut" ${d.a.length ? '' : 'disabled'} title="A timeline file for DaVinci Resolve: the talking on one track, B-roll cutaways above it">Rough cut for Resolve</button></span></div>
      <div data-jobs="listen speech" hidden></div>
      <div class="ai-note">${ICON.spark}<span>A-roll is footage where someone is talking: it carries the story. B-roll is what you show over it. The app listens to each clip on this PC, writes down what is said, and sorts the clips. Type a topic to find where it is talked about, and which B-roll shows it. Speech recognition makes mistakes, so treat the words as a guide.</span></div>
      ${sp.ready ? '' : `<div class="panel pad stack"><b style="font-weight:500">Listening is not set up yet</b><span class="dim">${esc(sp.why)}</span>${sp.packages ? `<button class="btn primary" id="rlInstall" style="align-self:flex-start">Set up listening (one ${sp.download_mb} MB download)</button>` : ''}</div>`}
      <form class="rl-bar" id="rlForm"><input class="input" id="rlTopic" maxlength="200" placeholder="A topic, e.g. the glacier, wildfire season, how we built the cabin" value="${esc(r.topic)}">
        <select class="input" id="rlShoot"><option value="">All shoots</option>${(state.shoots || []).map((s) => `<option value="${s.id}" ${String(r.shoot) === String(s.id) ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</select>
        <button class="btn" type="submit">Find</button></form>
      ${d.notes.map((n) => `<div class="dim" style="font-size:12.5px">${esc(n)}</div>`).join('')}
      <div class="rl-cols">
        <div class="stack"><span class="eyebrow">A-roll${d.topic ? ` about “${esc(d.topic)}”` : ''} · ${plural(d.a.length, 'passage')}</span>
          ${d.a.length ? `<div class="panel">${d.a.map((p) => `<div class="rl-row"><img loading="lazy" src="/api/clips/${p.id}/thumb" alt=""><div class="stack" style="gap:4px;min-width:0"><span class="mono dim" style="font-size:11.5px">${esc(p.name)} · ${clock(p.start)}–${clock(p.end)}</span><span class="rl-text">${esc(p.text)}</span><span style="display:flex;gap:6px"><button class="btn ghost sm" data-play="${p.id}" data-at="${p.start}" data-end="${p.end}">▶ Play</button>${swap(p)}</span></div></div>`).join('')}</div>` : `<div class="empty"><b>${c.heard ? (d.topic ? 'Nothing said about this' : 'No talking found') : 'Nothing listened to yet'}</b><span>${c.heard ? 'Try another word for it, or check the B-roll list for clips the app got wrong.' : 'Once your clips are listened to, the ones with someone talking are listed here with their words.'}</span></div>`}</div>
        <div class="stack"><span class="eyebrow">B-roll${d.topic && d.b[0]?.match != null ? ` that looks like “${esc(d.topic)}”` : ''} · ${plural(d.b.length, 'clip')}</span>
          ${d.b.length ? `<div class="rl-grid">${d.b.slice(0, 60).map((b) => `<div class="rl-b"><button class="rl-thumb" data-play="${b.id}" data-at="${b.start}" data-end="${b.end}" title="Play the best moment"><img loading="lazy" src="/api/clips/${b.id}/thumb" alt=""></button><span class="mono dim" style="font-size:11.5px">${esc(b.name)} · ${fmtDur(b.duration)}</span>${swap(b)}</div>`).join('')}</div>` : '<div class="empty"><b>No B-roll here</b><span>Clips without talking are listed here once they have been listened to.</span></div>'}</div>
      </div>
      <dialog class="rl-player" id="rlPlayer"><video controls playsinline></video><button class="btn sm" id="rlClose">Close</button></dialog>`;
    $('#rlForm').onsubmit = (ev) => { ev.preventDefault(); r.topic = $('#rlTopic').value.trim(); r.shoot = $('#rlShoot').value; render.roll(); };
    $('#rlShoot').onchange = () => { r.shoot = $('#rlShoot').value; r.topic = $('#rlTopic').value.trim(); render.roll(); };
    if ($('#rlInstall')) $('#rlInstall').onclick = async (ev) => { ev.target.disabled = true; try { await api('/speech/install', { method: 'POST' }); state.listenAfterSpeech = true; toast('Downloading the speech model. This happens once; your clips are listened to as soon as it is ready.'); pollJobs(true); } catch (e) { toast(e.message); } };
    if ($('#rlListen')) $('#rlListen').onclick = async (ev) => { ev.target.disabled = true; try { await api('/speech/listen', { method: 'POST', body: r.shoot ? { shoot: +r.shoot } : {} }); toast('Listening to your clips. This screen fills in when it is done.'); pollJobs(true); } catch (e) { toast(e.message); } };
    $('#rlCut').onclick = async (ev) => {
      ev.target.disabled = true;
      try { const x = await api('/roll/rough-cut', { method: 'POST', body: { topic: r.topic, shoot: r.shoot ? +r.shoot : null } }); toast(x.missing.length ? `Rough cut saved, but ${plural(x.missing.length, 'source file')} can’t be found right now. Plug the drive in before opening it in Resolve.` : `Rough cut saved: ${plural(x.passages, 'passage')}, ${plural(x.cutaways, 'cutaway')}. In Resolve: File → Import → Timeline, and choose the .xml file.`); } catch (e) { toast(e.message); }
      ev.target.disabled = false;
    };
    $$('[data-roll]', v).forEach((b) => (b.onclick = async () => { try { await api(`/clips/${b.dataset.roll}/roll`, { method: 'PUT', body: { roll: b.dataset.to } }); render.roll(); } catch (e) { toast(e.message); } }));
    const dlg = $('#rlPlayer'), vid = $('video', dlg);
    $$('[data-play]', v).forEach((b) => (b.onclick = () => { const end = +b.dataset.end; vid.src = `/api/clips/${b.dataset.play}/video#t=${b.dataset.at}`; vid.ontimeupdate = () => { if (end && vid.currentTime >= end + 0.3) { vid.pause(); vid.ontimeupdate = null; } }; dlg.showModal(); vid.play().catch(() => {}); }));
    $('#rlClose').onclick = () => dlg.close();
    dlg.onclose = () => { vid.pause(); vid.removeAttribute('src'); vid.load(); };
  };

  // ---------------------------------------------------------------- approve posts
  const TABS = [['draft', 'To review'], ['approved', 'Approved'], ['posted', 'Posted'], ['skipped', 'Skipped']];
  render.approve = async () => {
    const v = $('#v-approve');
    await loadPosts().catch((e) => toast(e.message));
    const ps = state.posts || [];
    const neu = document.body.classList.contains('lay-new');     // posting lives here; making and editing live on Videos
    const focus = state.postFocus ? ps.find((p) => p.kind === 'story' && p.ref_id === state.postFocus) : null;
    if (state.postFocus && !focus) toast('That video has no post yet. It appears here once its words are written.');
    if (focus) state.postTab = focus.status;
    state.postFocus = null;
    const tab = state.postTab || 'draft';
    const shown = ps.filter((p) => p.status === tab);
    const platformOpts = (cur) => Object.entries(state.platforms || {}).map(([k, n]) => `<option value="${k}" ${cur === k ? 'selected' : ''}>${esc(n)}</option>`).join('');
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">${plural(ps.filter((p) => p.status === 'draft').length, 'post')} to review</span><h1>Approve posts</h1></div>
        <div class="seg" id="postTabs">${TABS.map(([k, n]) => `<button data-t="${k}" class="${tab === k ? 'on' : ''}">${n} <span class="mono dim">${ps.filter((p) => p.status === k).length}</span></button>`).join('')}</div></div>
      <div class="ai-note">${ICON.spark}<span>Every finished video and exported photo lands here with its words. Check them, pick where it goes and approve it. Approved posts move to the Schedule. When you post, the caption is copied, the file’s folder opens and the platform’s upload page opens: you upload it yourself, then mark it posted.</span></div>
      ${shown.length ? `<div class="posts">${shown.map((p) => `
        <div class="panel post ${focus && focus.id === p.id ? 'focus' : ''}" data-p="${p.id}">
          <div class="post-media">${p.exists ? `<img src="${thumbOf(p)}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'ph dim',textContent:'No thumbnail'}))">${p.kind === 'story' ? `<button class="post-play" data-play="${p.id}" aria-label="Play this video">▶</button>` : ''}` : '<div class="ph dim">The file was moved or deleted</div>'}
            <span class="chip">${p.kind === 'story' ? 'Video' : 'Photo'}</span></div>
          <div class="stack" style="gap:8px;padding:12px 14px 14px">
            <div class="field"><label>Post to</label><select class="input" data-f="platform">${platformOpts(p.platform)}</select></div>
            <div class="field"><label>Title <span class="dim mono" data-count="title">${(p.title || '').length}/100</span></label><input class="input" data-f="title" maxlength="100" value="${esc(p.title)}"></div>
            <div class="field"><label>Caption <span class="dim mono" data-count="caption">${(p.caption || '').length}/2200</span></label><textarea class="input" data-f="caption" rows="3" maxlength="2200">${esc(p.caption)}</textarea></div>
            <div class="field"><label>Hashtags</label><input class="input mono" data-f="hashtags" style="font-size:12px" value="${esc((p.hashtags || []).join(' '))}"></div>
            ${p.status === 'posted' ? `<div class="field"><label>Link to the post (shown on your site)</label><input class="input mono" data-f="link" placeholder="https://" value="${esc(p.link || '')}"></div>
              <span class="dim" style="font-size:12px">Posted ${fmtDate(p.posted_at)}</span>` : ''}
            ${p.scheduled_at && p.status === 'approved' ? `<span class="dim" style="font-size:12px">Scheduled for ${new Date(p.scheduled_at).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</span>` : ''}
            ${neu && p.kind === 'story' && p.exists ? `<div class="post-acts"><button class="btn sm" data-a="thumb" title="Choose the frame and the words for the thumbnail">Title thumbnail…</button><button class="btn sm" data-a="kit" title="Put the video, thumbnail, description and subtitles in one folder. Nothing is uploaded.">Export for upload</button></div><div class="th-make" data-thbox hidden></div><div class="pack-kit dim" data-kitsay hidden></div>` : ''}
            <div class="post-acts">
              <button class="btn sm" data-a="save">Save</button><button class="btn sm" data-a="copy">Copy caption</button>${p.kind === 'story' && p.exists && neu ? `<a class="btn sm ghost" href="#editor/${p.ref_id}" title="Change the video itself on the Videos side">Open in the editor</a>` : p.kind === 'story' && p.exists ? `<a class="btn sm" href="#editor/${p.ref_id}" title="Open this video in the editor: change the clips, their order, the song. Rendering makes a new version.">Edit video</a><button class="btn sm" data-len="${p.ref_id}" title="Make the video longer with more footage from around that time, or shorter. The new version appears on the Videos screen.">Extend / shorten</button>` : ''}
              ${p.status === 'draft' ? '<button class="btn sm ghost" data-a="skip">Skip</button><button class="btn sm primary" data-a="approve">Approve</button>' : ''}
              ${p.status === 'approved' ? '<button class="btn sm ghost" data-a="draft">Back to review</button><button class="btn sm" data-a="post" ' + (p.exists ? '' : 'disabled') + '>Post now</button><button class="btn sm primary" data-a="posted">Mark posted</button>' : ''}
              ${p.status === 'posted' ? '<button class="btn sm ghost" data-a="approved">Not posted yet</button>' : ''}
              ${p.status === 'skipped' ? '<button class="btn sm" data-a="draft">Put back</button>' : ''}
            </div>
          </div>
        </div>`).join('')}</div>`
        : `<div class="empty"><b>${tab === 'draft' ? 'Nothing to review' : 'Nothing here'}</b><span>${tab === 'draft' ? 'Finished videos with a post pack and exported photos show up here.' : ''}</span></div>`}`;
    $('.post.focus', v)?.scrollIntoView({ block: 'center' });
    $$('#postTabs button', v).forEach((b) => (b.onclick = () => { state.postTab = b.dataset.t; render.approve(); }));
    $$('[data-play]', v).forEach((b) => (b.onclick = () => {
      $$('.post-media video', v).forEach((x) => x.pause());   // one at a time
      const box = b.parentElement, vid = document.createElement('video');
      Object.assign(vid, { controls: true, autoplay: true, playsInline: true, src: `/api/posts/${b.dataset.play}/media` });
      vid.onerror = () => toast('That video could not be played. Is its drive connected?');
      box.querySelector('img, .ph')?.remove(); b.remove(); box.prepend(vid);
    }));
    $$('[data-p]', v).forEach((el) => {
      const id = +el.dataset.p;
      const val = (f) => $(`[data-f="${f}"]`, el)?.value;
      const words = () => { const b = { title: val('title'), caption: val('caption'), hashtags: tagsIn(val('hashtags')), platform: val('platform') }; if (val('link') !== undefined) b.link = val('link'); return b; };
      const save = (extra = {}) => api(`/posts/${id}`, { method: 'PATCH', body: { ...words(), ...extra } });
      $$('[data-f="title"],[data-f="caption"]', el).forEach((i) => (i.oninput = () => ($(`[data-count="${i.dataset.f}"]`, el).textContent = `${i.value.length}/${i.dataset.f === 'title' ? 100 : 2200}`)));
      $$('[data-len]', el).forEach((b) => (b.onclick = async () => { try { const s = (await api('/stories')).find((x) => x.id === +b.dataset.len); if (!s) throw new Error('That video is no longer on the Videos screen'); window.lengthDialog(s.id, s.duration, s.title); } catch (e) { toast(e.message); } }));
      $$('[data-a]', el).forEach((b) => (b.onclick = async () => {
        const a = b.dataset.a;
        try {
          if (a === 'save') { await save(); toast('Saved'); return; }
          if (a === 'thumb') { const p = state.posts.find((x) => x.id === id); el.addEventListener('thumb', () => { p.thumb = String(Date.now()); const img = $('.post-media img', el); if (img) img.src = thumbOf(p); }, { once: true }); ctx.thumbMaker(el, p.ref_id, val('title')); return; }
          if (a === 'kit') {
            const p = state.posts.find((x) => x.id === id); const w = words(); await save();
            await api(`/stories/${p.ref_id}/pack`, { method: 'PATCH', body: { title: w.title, caption: w.caption, hashtags: w.hashtags } });   // the export carries the words as they read here
            const k = await api(`/stories/${p.ref_id}/upload-kit`, { method: 'POST' });
            const say = $('[data-kitsay]', el); say.hidden = false;
            say.innerHTML = `Exported to <span class="mono">${esc(k.folder)}</span>, and the folder is open: the video named “${esc(k.title)}”, ${k.files.thumbnail ? 'the thumbnail, ' : ''}Description.txt to paste${k.subtitles ? ' and the subtitles as an .srt file' : ''}.`;
            toast('Exported. Drag the video from the open folder onto the upload page.'); return;
          }
          if (a === 'copy') { const p = await save(); toast((await copyWords(p)) ? 'Caption and hashtags copied' : 'Could not copy. Select the text and copy it by hand.'); return; }
          if (a === 'post') { const p = await save(); await postNow({ ...p, upload_url: (state.posts.find((x) => x.id === id) || {}).upload_url }); return; }
          if (a === 'skip') { await api(`/posts/${id}`, { method: 'DELETE' }); toast('Skipped. The file is not touched.'); }
          else { await save({ status: a === 'approve' ? 'approved' : a }); toast({ approve: 'Approved. Give it a time on the Schedule.', approved: 'Moved back to approved', posted: 'Marked as posted. Add the link so your site can point to it.', draft: 'Back in the review list' }[a] || 'Saved'); }
          render.approve();
        } catch (err) { toast(err.message); }
      }));
    });
  };

  // ---------------------------------------------------------------- schedule
  render.schedule = async () => {
    const v = $('#v-schedule');
    await loadPosts().catch((e) => toast(e.message));
    const ps = (state.posts || []).filter((p) => p.status === 'approved');
    const when = ps.filter((p) => p.scheduled_at).sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at));
    const unset = ps.filter((p) => !p.scheduled_at);
    const days = new Map();
    when.forEach((p) => { const k = new Date(p.scheduled_at).toDateString(); if (!days.has(k)) days.set(k, []); days.get(k).push(p); });
    const row = (p) => `<div class="sched-row ${p.due ? 'due' : ''}" data-p="${p.id}">
        ${p.exists ? `<img src="${thumbOf(p)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">` : '<span class="ph dim">Missing</span>'}
        <span class="ed-name"><b>${esc(p.title || 'Untitled')}</b><small class="dim">${esc(p.platform_name)}${p.due ? ' · <span style="color:var(--accent)">time to post</span>' : ''}</small></span>
        <input class="input mono" type="datetime-local" data-when value="${localInput(p.scheduled_at)}" aria-label="When to post">
        <span class="ed-btns">${p.scheduled_at ? '<button class="btn ghost sm" data-clear title="Take the time off">Clear</button>' : ''}<button class="btn sm" data-post ${p.exists ? '' : 'disabled'}>Post now</button><button class="btn sm primary" data-done>Mark posted</button></span>
      </div>`;
    const notifyOk = 'Notification' in window && Notification.permission === 'granted';
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">${plural(when.length, 'post')} scheduled${unset.length ? ` · ${unset.length} without a time` : ''}</span><h1>Schedule</h1></div>
        <span style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="suggest" ${unset.length ? '' : 'disabled'}>Suggest times</button><a class="btn" href="/api/schedule.ics" download="posting-schedule.ics">Download calendar file</a></span></div>
      <div class="ai-note">${ICON.spark}<span>Nothing is posted automatically. While this app is open it reminds you when a post is due${notifyOk ? '' : ' (<button class="btn sm" id="notifyOn">turn on desktop reminders</button>)'}. For reminders on your phone, download the calendar file and open it in Google Calendar, Outlook or Apple Calendar: each post becomes an event with its caption and a 10-minute alarm. Suggested times are general rules of thumb, at most one post per platform a day; change any of them.</span></div>
      ${unset.length ? `<div class="stack"><h2>Needs a time</h2><div class="panel">${unset.map(row).join('')}</div></div>` : ''}
      ${[...days].map(([k, list]) => `<div class="stack"><h2>${new Date(list[0].scheduled_at).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })}</h2><div class="panel">${list.map(row).join('')}</div></div>`).join('')}
      ${ps.length ? '' : '<div class="empty"><b>Nothing approved yet</b><span>Approve posts first; they show up here to be given a time.</span><a class="btn" href="#approve">Approve posts</a></div>'}`;
    if ($('#notifyOn')) $('#notifyOn').onclick = async () => { await Notification.requestPermission(); render.schedule(); };
    $('#suggest').onclick = async () => { const r = await api('/schedule/suggest', { method: 'POST' }); toast(`${plural(r.scheduled.length, 'post')} given a time`); render.schedule(); };
    $$('[data-p]', v).forEach((el) => {
      const id = +el.dataset.p;
      const p = ps.find((x) => x.id === id);
      $('[data-when]', el).onchange = async (ev) => { try { if (!ev.target.value) return; await api(`/posts/${id}`, { method: 'PATCH', body: { scheduled_at: new Date(ev.target.value).toISOString() } }); render.schedule(); } catch (err) { toast(err.message); } };
      if ($('[data-clear]', el)) $('[data-clear]', el).onclick = async () => { await api(`/posts/${id}`, { method: 'PATCH', body: { clear_schedule: true } }); render.schedule(); };
      $('[data-post]', el).onclick = () => postNow(p);
      $('[data-done]', el).onclick = async () => { await api(`/posts/${id}`, { method: 'PATCH', body: { status: 'posted' } }); toast('Marked as posted. Add its link under Approve posts → Posted for your site.'); render.schedule(); };
    });
  };

  // reminders while the app is open
  const told = new Set(JSON.parse(localStorage.getItem('iss-reminded') || '[]'));
  async function remind() {
    try {
      await loadPosts();
      for (const p of state.posts.filter((x) => x.due && !told.has(`${x.id}@${x.scheduled_at}`))) {
        told.add(`${p.id}@${p.scheduled_at}`);
        toast(`Time to post: ${p.title || 'a post'} on ${p.platform_name}`);
        if ('Notification' in window && Notification.permission === 'granted') {
          const n = new Notification('Time to post', { body: `${p.title || ''} · ${p.platform_name}`, tag: `post-${p.id}` });
          n.onclick = () => { focus(); location.hash = '#schedule'; };
        }
      }
      localStorage.setItem('iss-reminded', JSON.stringify([...told].slice(-200)));
    } catch { /* engine restarting */ }
  }
  setInterval(remind, 60000);
  setTimeout(remind, 3000);

  // ---------------------------------------------------------------- blog & portfolio
  render.blog = async () => {
    const v = $('#v-blog');
    await loadPosts().catch((e) => toast(e.message));
    const c = state.status?.config || {};
    const ps = (state.posts || []).filter((p) => p.status !== 'skipped' && p.exists);
    const inSite = ps.filter((p) => p.in_site).length;
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">${plural(inSite, 'post')} on the site</span><h1>Blog &amp; portfolio</h1></div>
        <span style="display:flex;gap:8px;flex-wrap:wrap"><a class="btn" href="/site/" target="_blank" rel="noopener">Preview</a><button class="btn" id="siteFolder">Show folder</button><button class="btn primary" id="siteBuild">Build site</button></span></div>
      <div class="ai-note">${ICON.spark}<span>Builds a plain website on this PC: a home page with your chosen posts and a page for each, with its video or photo, your write-up and a link to where you posted it. Open it in a browser, or upload the folder to any static web host. No account or server is needed, and the app only ever changes files it made inside that folder.</span></div>
      <div class="panel pad stack" style="max-width:900px">
        <div style="display:flex;gap:12px;flex-wrap:wrap"><div class="field" style="flex:1;min-width:200px"><label for="siteTitle">Site title</label><input class="input" id="siteTitle" maxlength="80" value="${esc(c.site_title || 'Portfolio')}"></div>
        <div class="field" style="flex:2;min-width:260px"><label for="siteIntro">One line about you</label><input class="input" id="siteIntro" maxlength="300" value="${esc(c.site_intro || '')}" placeholder="e.g. Landscape and drone films from the Pacific Northwest"></div></div>
        <div class="field"><label for="siteRoot">Site folder (an empty folder on this PC)</label><div class="row-in"><input class="input mono" id="siteRoot" value="${esc(c.site_root || '')}"><button class="btn" id="siteBrowse">Browse…</button><button class="btn" id="siteSave">Save</button></div></div>
      </div>
      ${ps.length ? `<div class="stack">${ps.map((p) => `
        <div class="panel blog-row" data-p="${p.id}">
          <img src="${thumbOf(p)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">
          <div class="stack" style="gap:8px;min-width:0;flex:1">
            <div class="row-sw"><span><b>${esc(p.title || 'Untitled')}</b> <span class="dim" style="font-size:12px">${esc(p.platform_name)} · ${esc(p.status)}${p.link ? ' · linked' : ''}</span></span>
              <span class="row-sw" style="gap:8px"><span class="dim" style="font-size:12.5px">On the site</span><button class="switch" role="switch" data-site aria-checked="${!!p.in_site}" aria-label="Show on the site"></button></span></div>
            <details ${p.in_site ? 'open' : ''}><summary class="dim" style="font-size:12.5px;cursor:pointer">Write-up${p.blog ? '' : ' (empty: the caption is used)'}</summary>
              <div class="stack" style="gap:8px;margin-top:8px">
                <textarea class="input" data-blog rows="5" placeholder="A few paragraphs about this. Leave a blank line between paragraphs.">${esc(p.blog || '')}</textarea>
                <div class="field"><label>Link to the post</label><input class="input mono" data-link placeholder="https://" value="${esc(p.link || '')}"></div>
                <div class="row-sw"><span class="dim" style="font-size:11.5px" data-writer>${state.promptStatus?.model ? `Drafts are written by ${esc(state.promptStatus.model)} on this PC, from the facts of the shoot.` : 'Drafts use a simple template. With Ollama running, a local model writes them.'}</span>
                  <span style="display:flex;gap:6px"><button class="btn sm" data-draft>Write a draft</button><button class="btn sm primary" data-save>Save</button></span></div>
              </div></details>
          </div>
        </div>`).join('')}</div>` : '<div class="empty"><b>No posts yet</b><span>Finished videos and exported photos appear here once they are in the post queue.</span></div>'}`;
    $('#siteBrowse').onclick = async () => { const p = await pickFolder('Choose the site folder', 'An empty folder on this PC. The app only changes files it made there.'); if (p) $('#siteRoot').value = p; };
    const saveSite = async () => { await api('/config', { method: 'PUT', body: { site_root: $('#siteRoot').value.trim(), site_title: $('#siteTitle').value.trim() || 'Portfolio', site_intro: $('#siteIntro').value.trim() } }); state.status = await api('/status'); };
    $('#siteSave').onclick = () => saveSite().then(() => toast('Saved')).catch((e) => toast(e.message));
    $('#siteBuild').onclick = async () => { try { await saveSite(); await api('/site/build', { method: 'POST' }); toast('Building your site'); pollJobs(true); } catch (e) { toast(e.message); } };
    $('#siteFolder').onclick = () => api('/site/reveal', { method: 'POST' }).catch((e) => toast(e.message));
    $$('[data-p]', v).forEach((el) => {
      const id = +el.dataset.p;
      $('[data-site]', el).onclick = async (ev) => { const on = ev.target.getAttribute('aria-checked') !== 'true'; try { await api(`/posts/${id}`, { method: 'PATCH', body: { in_site: on } }); ev.target.setAttribute('aria-checked', on); const p = state.posts.find((x) => x.id === id); if (p) p.in_site = on ? 1 : 0; $('.eyebrow', v).textContent = plural(state.posts.filter((x) => x.in_site && x.status !== 'skipped' && x.exists).length, 'post') + ' on the site'; } catch (e) { toast(e.message); } };
      $('[data-save]', el).onclick = async () => { try { await api(`/posts/${id}`, { method: 'PATCH', body: { blog: $('[data-blog]', el).value, link: $('[data-link]', el).value } }); toast('Saved. Build the site to update it.'); } catch (e) { toast(e.message); } };
      $('[data-draft]', el).onclick = async (ev) => {
        const ta = $('[data-blog]', el);
        if (ta.value.trim() && !confirm('Replace what is written with a new draft?')) return;
        ev.target.disabled = true; ev.target.textContent = 'Writing…';
        try { const d = await api(`/posts/${id}/draft`, { method: 'POST' }); ta.value = d.body; $('[data-writer]', el).textContent = `Draft by ${d.writer === 'template' ? 'a simple template' : d.writer}. Edit it freely.`; } catch (e) { toast(e.message); }
        ev.target.disabled = false; ev.target.textContent = 'Write a draft';
      };
    });
  };

  return { loadPosts, badges };
}
