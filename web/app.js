// intelscraperstudio UI: talks to the local engine at /api.
import { install as installPosting } from './posting.js';
import { install as installFind } from './find.js';
import { install as installPlan } from './plan.js';
import { install as installTribute } from './tribute.js';
import { install as installToday } from './today.js';
import { install as installCleanup } from './cleanup.js';
import { install as installAutopilot } from './autopilot.js';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const VIBES = { cinematic: 'Cinematic', energetic: 'Energetic', chill: 'Chill', dreamy: 'Dreamy', nostalgic: 'Nostalgic', adventure: 'Adventure' };
const ICON = {
  card: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M6 2h9l4 4v16H6z"/><path d="M9 6v3M12 6v3M15 6v3"/></svg>',
  drone: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="5" cy="5" r="2.5"/><circle cx="19" cy="5" r="2.5"/><circle cx="5" cy="19" r="2.5"/><circle cx="19" cy="19" r="2.5"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M7 7l2 2M17 7l-2 2M7 17l2-2M17 17l-2-2"/></svg>',
  folder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
  music: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/></svg>',
  drive: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="6" width="18" height="12" rx="2.5"/><path d="M7 14h4M16.5 14h.01"/></svg>',
  film: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/></svg>',
  spark: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l2.2 6.6L21 11l-6.8 2.4L12 20l-2.2-6.6L3 11l6.8-2.4z"/></svg>',
};

const state = { status: null, shoots: [], tracks: [], stories: [], jobs: [], sources: [], shootId: null, clips: [], sel: 0, filter: 'all', vibe: 'all', playing: null };

// ------------------------------------------------------------ helpers
// A thin bar along the top while the app waits for an answer you asked for (not for its own background checks).
const loading = { n: 0, t: 0 };
const QUIET = ['/jobs', '/status', '/usage', '/sources', '/autopilot'];
function waitBar(d) {
  loading.n = Math.max(0, loading.n + d);
  const bar = $('#loadbar');
  if (!bar) return;
  clearTimeout(loading.t);
  if (loading.n) loading.t = setTimeout(() => bar.classList.add('on'), 120);   // quick answers never flash it
  else { bar.classList.remove('on'); $$('.pressed').forEach((x) => x.classList.remove('pressed')); }
}
async function api(path, opts = {}) {
  const shown = !QUIET.some((q) => path.startsWith(q));
  if (shown) waitBar(1);
  try {
    const res = await fetch('/api' + path, { headers: { 'Content-Type': 'application/json' }, ...opts, body: opts.body ? JSON.stringify(opts.body) : undefined });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
    return data;
  } finally { if (shown) waitBar(-1); }
}
// What you click lights up at once, before its answer arrives.
document.addEventListener('click', (e) => {
  const b = e.target.closest?.('button.chip, .seg button, .nav a');
  if (b && !b.disabled) { b.classList.add('pressed'); setTimeout(() => b.classList.remove('pressed'), 4000); }
}, true);
function toast(msg) { const t = $('#toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove('show'), 2800); }
const fmtBytes = (b) => { if (!b) return '0 GB'; const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return `${b.toFixed(b < 10 && i > 2 ? 1 : 0)} ${u[i]}`; };
const fmtDur = (s) => { if (s == null) return '–'; s = Math.round(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const fmtDate = (iso, opts = { month: 'short', day: 'numeric', year: 'numeric' }) => iso ? new Date(iso).toLocaleDateString(undefined, opts) : '';
const fmtTime = (iso) => iso ? new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '–';
const coord = (lat, lon) => lat == null ? '' : `${Math.abs(lat).toFixed(3)}°${lat >= 0 ? 'N' : 'S'} ${Math.abs(lon).toFixed(3)}°${lon >= 0 ? 'E' : 'W'}`;
const scoreCls = (n) => n >= 70 ? 'hi' : n > 42 ? 'mid' : 'lo';
const camIcon = (c) => /dji|drone|mavic/i.test(c || '') ? ICON.drone : ICON.card;
const pct = (v) => `${Math.max(0, Math.min(100, v))}%`;
const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;

// The numbers in the menu: how many there are, and beside it, highlighted, how many are new since you last
// opened that screen. Opening the screen clears the highlighted number.
const navTotals = {};
function navCount(view, total, what = 'item') {
  const el = $('#nav' + view[0].toUpperCase() + view.slice(1));
  if (!el) return;
  navTotals[view] = { total, what };
  const key = 'iss.seen.' + view;
  let seen = +(localStorage.getItem(key) || 0);
  const here = (location.hash.slice(1) || 'studio').split('/')[0] === view;
  if (here || seen > total) { seen = total; localStorage.setItem(key, total); }
  const fresh = total - seen;
  el.className = 'counts'; el.hidden = !total;
  el.innerHTML = `<span class="tot" title="${plural(total, what, what === 'video' ? 'videos' : what === 'post to approve' ? 'posts to approve' : what + 's')} in all">${total}</span>${fresh ? `<span class="count" title="${fresh} new since you last opened this screen">${fresh}</span>` : ''}`;
}
window.navCount = navCount;

// ------------------------------------------------------------ router
const VIEWS = ['studio', 'today', 'plan', 'find', 'tribute', 'review', 'photos', 'touchups', 'intervals', 'photoedit', 'cleanup', 'stories', 'recommended', 'editor', 'script', 'roll', 'approve', 'schedule', 'blog', 'music', 'settings'];
// The new menu: five sections, each holding the screens it replaced as tabs. The classic menu lists every screen.
const GROUPS = [
  { name: 'Library', views: [['studio', 'Overview'], ['today', 'Today'], ['review', 'Review clips']] },
  { name: 'Music', views: [['music', 'Songs & playlists']] },
  { name: 'Make', views: [['find', 'Find & build'], ['plan', 'Plan with Claude'], ['tribute', 'A person'], ['roll', 'A-roll & B-roll']] },
  { name: 'Videos', views: [['stories', 'All videos'], ['recommended', 'Recommended'], ['editor', 'Editor']], also: ['script'] },
  { name: 'Photos', views: [['photos', 'All photos'], ['touchups', 'Touch-ups'], ['intervals', 'Interval shoots'], ['photoedit', 'Editor']], also: ['cleanup'] },
  { name: 'Publish', views: [['approve', 'Approve posts'], ['blog', 'Blog & portfolio'], ['schedule', 'Schedule']] },
];
function drawLayout(view) {
  const neu = (state.status?.config?.layout || 'new') !== 'classic';
  document.body.classList.toggle('lay-new', neu);
  const mine = (g, v) => g.views.some(([x]) => x === v) || (g.also || []).includes(v);
  const g = GROUPS.find((x) => mine(x, view));
  $$('#nav a').forEach((a) => {
    const head = GROUPS.find((x) => x.views[0][0] === a.dataset.v), grouped = GROUPS.some((x) => mine(x, a.dataset.v));
    const lbl = $('.lbl', a);
    if (lbl) { a.dataset.old ||= lbl.textContent; lbl.textContent = neu && head ? head.name : a.dataset.old; }
    a.hidden = neu && grouped && !head;
    a.classList.toggle('on', neu ? (head ? head === g : a.dataset.v === view) : a.dataset.v === (view === 'script' ? 'stories' : view === 'cleanup' ? 'photos' : view));
  });
  const tabs = $('#grpTabs');
  tabs.hidden = !(neu && g && g.views.length > 1);
  if (!tabs.hidden) tabs.innerHTML = `<b>${g.name}</b>` + g.views.map(([v, n]) => `<a class="${v === view || (g.also || []).includes(view) && v === (view === 'cleanup' ? 'photos' : 'stories') ? 'on' : ''}" href="#${v}">${n}</a>`).join('');
  const sw = $('#layoutSwitch');
  if (sw) {
    sw.textContent = neu ? 'Classic menu' : 'New menu';
    sw.onclick = async () => {
      const layout = neu ? 'classic' : 'new';
      try { await api('/config', { method: 'PUT', body: { layout } }); if (state.status?.config) state.status.config.layout = layout; drawLayout(current()); toast(layout === 'new' ? 'The new menu: five sections, each with tabs.' : 'Back to the classic menu, with every screen listed.'); } catch (e) { toast(e.message); }
    };
  }
}
window.drawLayout = drawLayout;
function route() {
  const [v, arg] = (location.hash.slice(1) || 'studio').split('/');
  const view = VIEWS.includes(v) ? v : 'studio';
  if (view === 'review' && arg) { state.shootId = arg === 'all' ? 'all' : +arg; state.shown = PAGE; }
  if (view === 'photos' && arg) state.photoShoot = arg === 'all' ? 'all' : +arg;
  if (view === 'photos') state.pshown = PAGE;
  if (view === 'music') { state.vibe = VIBES[arg] ? arg : 'all'; state.tshown = SONGS_PAGE; }   // the plain Music link lists everything
  VIEWS.forEach((n) => ($('#v-' + n).hidden = n !== view));
  setTimeout(drawJobs, 0);  // the tray and inline bars follow you to the new screen
  $$('#nav a').forEach((a) => a.classList.toggle('on', a.dataset.v === (view === 'script' ? 'stories' : view === 'cleanup' ? 'photos' : view)));
  drawLayout(view);
  render[view](arg);
  if (navTotals[view]) navCount(view, navTotals[view].total, navTotals[view].what);   // you are looking at it now
  $('#main').scrollTop = 0;
}
addEventListener('hashchange', route);
const current = () => VIEWS.find((n) => !$('#v-' + n).hidden);

// ------------------------------------------------------------ folder picker
function pickFolder(title, hint = '', start = '') {
  return new Promise((resolve) => {
    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="head"><div class="t"><h2>${esc(title)}</h2><span class="dim" style="font-size:12.5px">${esc(hint)}</span></div></div>
      <div class="row-in"><button class="btn sm" data-up>↑ Up</button><input class="input mono" data-path style="font-size:12.5px" placeholder="Type or paste a folder path" aria-label="Folder path"><button class="btn sm" data-go>Go</button></div>
      <div class="dirs" data-dirs></div>
      <div class="row-sw"><span class="dim" data-info style="font-size:12.5px"></span><span style="display:flex;gap:8px"><button class="btn" data-cancel>Cancel</button><button class="btn primary" data-ok>Choose this folder</button></span></div></div>`;
    document.body.append(bg);
    let cur = '';
    const close = (v) => { bg.remove(); removeEventListener('keydown', onKey); state.pickerGo = null; resolve(v); };
    const onKey = (e) => { if (e.key === 'Escape') close(null); };
    addEventListener('keydown', onKey);
    async function load(p) {
      try {
        const d = await api('/fs' + (p ? '?path=' + encodeURIComponent(p) : ''));
        cur = d.path; $('[data-path]', bg).value = d.path;
        $('[data-up]', bg).disabled = !d.path; $('[data-up]', bg).dataset.to = d.parent ?? '';
        $('[data-ok]', bg).disabled = !d.path;
        const bits = [];
        if (d.video_files) bits.push(`${d.video_files} videos here`);
        if (d.audio_files) bits.push(`${d.audio_files} songs here`);
        $('[data-info]', bg).textContent = d.path ? (bits.join(' · ') || 'Subfolders are included') : 'Pick a drive or folder';
        $('[data-dirs]', bg).innerHTML = d.dirs.map((x) => `<button data-p="${esc(x.path)}">${ICON.folder}<span>${esc(x.name)}</span></button>`).join('') || '<p class="dim" style="padding:14px">No subfolders</p>';
        $$('[data-dirs] button', bg).forEach((b) => (b.onclick = () => load(b.dataset.p)));
      } catch (e) { toast(e.message); }
    }
    $('[data-up]', bg).onclick = (e) => load(e.currentTarget.dataset.to);
    $('[data-go]', bg).onclick = () => load($('[data-path]', bg).value.trim());
    $('[data-path]', bg).onkeydown = (e) => { if (e.key === 'Enter') load(e.target.value.trim()); };
    $('[data-cancel]', bg).onclick = () => close(null);
    $('[data-ok]', bg).onclick = () => close(cur || null);
    bg.onclick = (e) => { if (e.target === bg) close(null); };
    state.pickerGo = load;  // a folder dropped on the page while this is open jumps here
    load(start);
  });
}

// ---------------------------------------------------------------- drag and drop
// A browser tells a page a dropped folder's name and contents, never its path. So the app looks the folder up on
// this PC by name and confirms it by a few of its files; a dropped folder is never copied by dropping.
function entryList(dir) {
  return new Promise((resolve) => dir.createReader().readEntries((es) => resolve(es), () => resolve([])));
}
async function describeDrop(entry) {
  const kids = await entryList(entry);
  const files = await Promise.all(kids.filter((k) => k.isFile).slice(0, 8).map((k) => new Promise((res) => k.file((f) => res({ name: k.name, size: f.size }), () => res(null)))));
  return { name: entry.name, files: files.filter(Boolean), dirs: kids.filter((k) => k.isDirectory).slice(0, 8).map((k) => k.name) };
}
async function whereIs(dt, only) {
  const uris = (dt.getData('text/uri-list') || '').split(/\r?\n/).filter((u) => u.startsWith('file://'));
  const entries = only ? [only] : [...(dt.items || [])].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  const dir = entries.find((e) => e.isDirectory);
  if (uris.length && !dir && !only) {  // some Linux file managers do hand over the path
    const p = decodeURIComponent(new URL(uris[0]).pathname.replace(/^\/([A-Za-z]:)/, '$1'));
    try { return { path: (await api('/fs?path=' + encodeURIComponent(p))).path }; } catch { /* a file, or not reachable */ }
  }
  if (!dir) return { why: 'That could not be read as a folder' };
  const d = await describeDrop(dir);
  const r = await api('/fs/locate', { method: 'POST', body: d });
  if (r.paths.length === 1 && r.checked) return { path: r.paths[0], name: d.name };
  return { name: d.name, guess: r.paths[0] || '', why: r.paths.length ? `There is more than one folder called “${d.name}” on this PC` : `“${d.name}” was not found in your home folder or on a connected drive` };
}
function dropChoice(path, info) {
  return new Promise((resolve) => {
    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    const songs = info.audio_files && !info.video_files;
    bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="What to do with this folder" style="max-width:560px">
      <div class="head"><div class="t"><h2>What should happen with this folder?</h2><span class="mono dim" style="font-size:12.5px;word-break:break-all">${esc(path)}</span></div></div>
      <div class="stack" style="gap:8px">
        <button class="btn ${songs ? '' : 'primary'}" data-do="index">${ICON.drive}Index in place and build videos</button><span class="dim" style="font-size:12px;margin-top:-4px">Nothing is copied or changed. Best for an SSD that stays plugged in.</span>
        <button class="btn" data-do="import">${ICON.folder}Import a copy into the library</button><span class="dim" style="font-size:12px;margin-top:-4px">Copies the footage to your library folder. Best for camera cards.</span>
        <button class="btn ${songs ? 'primary' : ''}" data-do="music">${ICON.folder}Add as a music folder</button>
      </div>
      <div class="row-sw"><span class="dim" style="font-size:12.5px">${[info.video_files && `${info.video_files} videos here`, info.audio_files && `${info.audio_files} songs here`].filter(Boolean).join(' · ') || 'Subfolders are included'}</span><button class="btn" data-do="">Cancel</button></div></div>`;
    document.body.append(bg);
    const close = (v) => { bg.remove(); resolve(v); };
    $$('[data-do]', bg).forEach((b) => (b.onclick = () => close(b.dataset.do)));
    bg.onclick = (e) => { if (e.target === bg) close(''); };
  });
}
// Single files dropped on the page: songs go to the music library, videos and photos are imported. A browser
// gives a page a dropped file's contents but not where it is, so these are copied on this PC; the files you
// dropped are only read.
const DROP_SONG = /\.(mp3|wav|m4a|aac|flac|ogg|aif|aiff|opus|wma)$/i, DROP_FILM = /\.(mp4|mov|mxf|m4v|arw|dng|jpe?g|heic|hif|tiff?)$/i;
async function takeFiles(files) {
  const songs = files.filter((f) => DROP_SONG.test(f.name)), film = files.filter((f) => DROP_FILM.test(f.name));
  const other = files.length - songs.length - film.length;
  if (!songs.length && !film.length) { toast(files.length === 1 ? `${files[0].name} is not a song, video or photo the app can use` : 'None of those are songs, videos or photos the app can use'); return; }
  const gb = film.reduce((a, f) => a + f.size, 0) / 1e9;
  const say = [songs.length ? `${plural(songs.length, 'song')} added to the music library` : '', film.length ? `${plural(film.length, 'video or photo', 'videos and photos')} imported into your library${gb >= 1 ? ` (${gb.toFixed(1)} GB to copy)` : ''}` : ''].filter(Boolean).join('\n');
  if (!confirm(`${say}\n\nThey are copied on this PC; the files you dropped are not changed.${other ? `\n${plural(other, 'other file')} left out.` : ''}${film.length > 20 ? '\n\nFor a whole card or folder, drop the folder instead: it is read where it is, with nothing sent through the browser.' : ''}\n\nGo ahead?`)) return;
  const batch = Math.random().toString(36).slice(2, 12).padEnd(8, '0');
  const all = [...songs, ...film];
  let ok = { music: 0, footage: 0 }, bad = [];
  const note = document.createElement('div'); note.className = 'toast'; note.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:95'; document.body.append(note);
  for (const [i, f] of all.entries()) {
    note.textContent = `Taking ${f.name} (${i + 1} of ${all.length})…`;
    try {
      const res = await fetch(`/api/drop/${batch}?name=${encodeURIComponent(f.name)}`, { method: 'PUT', body: f });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.detail || `Request failed (${res.status})`);
      ok[d.kind] += 1;
    } catch (e) { bad.push(`${f.name}: ${e.message}`); }
  }
  note.remove();
  if (ok.music || ok.footage) {
    try { await api(`/drop/${batch}/finish`, { method: 'POST', body: ok }); } catch (e) { toast(e.message); return; }
    toast([ok.music ? `Listening to ${plural(ok.music, 'song')}` : '', ok.footage ? `Importing ${plural(ok.footage, 'file')}` : ''].filter(Boolean).join(' · ') + (bad.length ? ` · ${bad.length} could not be taken` : ''));
    pollJobs(true);
  }
  if (bad.length && !(ok.music || ok.footage)) toast(bad[0]);
}
async function handleDrop(dt) {
  // read everything off the drop before the first await: the browser clears it afterwards
  const entries = [...(dt.items || [])].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  const loose = entries.length ? [...(dt.files || [])].filter((f) => entries.some((e) => e.isFile && e.name === f.name))
    : [...(dt.files || [])].filter((f) => DROP_SONG.test(f.name) || DROP_FILM.test(f.name));   // a browser that names no entries still hands over files
  const dirs = entries.filter((e) => e.isDirectory);
  if (loose.length && !state.pickerGo) { await takeFiles(loose); if (!dirs.length) return; }
  if (dirs.length > 1 && !state.pickerGo) { for (const d of dirs) await dropFolder(dt, d); return; }
  return dropFolder(dt, dirs[0]);
}
async function dropFolder(dt, only) {
  let w;
  try { w = await whereIs(dt, only); } catch (e) { toast(e.message); return; }
  if (state.pickerGo) {  // a folder picker is open: take it there
    if (w.path || w.guess) state.pickerGo(w.path || w.guess); else toast(w.why);
    return;
  }
  let path = w.path;
  if (!path) {
    if (!w.name) { toast(w.why); return; }
    path = await pickFolder('Where is this folder?', `${w.why}. Choose it here.`, w.guess || '');
    if (!path) return;
  }
  let info = {};
  try { info = await api('/fs?path=' + encodeURIComponent(path)); } catch { /* the choice still works */ }
  const what = await dropChoice(path, info);
  if (what === 'index') startIndex(path); else if (what === 'import') startImport(path); else if (what === 'music') startMusic(path);
}
function installDrop() {
  const veil = document.createElement('div');
  veil.className = 'drop-veil';
  veil.hidden = true;
  veil.innerHTML = `<div>${ICON.folder}<b>Drop a folder, a drive, songs, videos or photos</b><span>A folder or drive is used where it is, and you choose what happens next. Single files are copied into the app on this PC. Nothing leaves this computer.</span></div>`;
  document.body.append(veil);
  let depth = 0;
  const files = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
  addEventListener('dragenter', (e) => { if (!files(e)) return; e.preventDefault(); depth++; veil.hidden = false; });
  addEventListener('dragover', (e) => { if (!files(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'link'; });
  addEventListener('dragleave', (e) => { if (!files(e)) return; depth = e.relatedTarget ? Math.max(0, depth - 1) : 0; if (!depth) veil.hidden = true; });  // leaving the window ends it
  addEventListener('drop', (e) => { if (!files(e)) return; e.preventDefault(); depth = 0; veil.hidden = true; handleDrop(e.dataTransfer); });
}

async function startImport(path) {
  const ask = await askWhatToTake(path, 'import');
  if (ask === false) return;
  try { await api('/import', { method: 'POST', body: { path, stories: ask.stories, ...(ask.auto || {}), ...(ask.range ? { since: ask.range.a, until: ask.range.b } : {}) } }); toast('Import started. Your card is only read, never changed.'); pollJobs(true); }
  catch (e) { toast(e.message); }
}
// Which devices a story draws its film from: a menu, and sliders for your own mix.
const MIX_MODES = [['auto', 'Mostly camera, a few drone establishing shots'], ['asis', 'Everything, as it was shot'], ['camera', 'Camera only'], ['phone', 'Phone only'], ['drone', 'Drone only'], ['action', 'Action camera only'], ['custom', 'My own mix…']];
const MIX_KINDS = [['camera', 'Camera'], ['phone', 'Phone'], ['drone', 'Drone'], ['action', 'Action camera']];
const MIX0 = { camera: 70, phone: 10, drone: 15, action: 5 };
function mixHtml(id, mix, first = null) {
  const mode = mix ? mix.mode || 'auto' : '', w = { ...MIX0, ...(mix?.weights || {}) };
  const sum = MIX_KINDS.reduce((a, [k]) => a + (+w[k] || 0), 0) || 1;
  return `<select class="input" id="${id}" style="max-width:420px">${first ? `<option value="">${first}</option>` : ''}${MIX_MODES.map(([k, l]) => `<option value="${k}" ${mode === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
    <div class="mix" id="${id}W" ${mode === 'custom' ? '' : 'hidden'}>${MIX_KINDS.map(([k, l]) => `<label><span>${l}</span><input type="range" min="0" max="100" step="5" value="${+w[k] || 0}" data-mix="${k}" aria-label="${l} share"><b class="mono" data-mixp="${k}">${Math.round((100 * (+w[k] || 0)) / sum)}%</b></label>`).join('')}
      <small class="dim">The best clips of each kind are kept in these proportions. A kind the footage does not have is passed over.</small></div>`;
}
function mixRead(id) {
  const mode = $('#' + id)?.value;
  if (!mode) return null;
  return { mode, weights: Object.fromEntries($$(`#${id}W [data-mix]`).map((x) => [x.dataset.mix, +x.value])) };
}
function mixWire(id, onChange = () => {}) {
  const box = $(`#${id}W`);
  if (!box) return;
  const shares = () => { const xs = $$('[data-mix]', box), sum = xs.reduce((a, x) => a + +x.value, 0) || 1; xs.forEach((x) => { $(`[data-mixp="${x.dataset.mix}"]`, box).textContent = Math.round((100 * +x.value) / sum) + '%'; }); };
  $('#' + id).onchange = () => { box.hidden = $('#' + id).value !== 'custom'; onChange(); };
  $$('[data-mix]', box).forEach((x) => (x.oninput = () => { shares(); onChange(); }));
}
// What one automatic video is made from, and how long it is. Kept in Settings; every automatic video goes by it.
const SPAN_OPTS = [[0, 'each shoot on its own'], [1, 'footage within a day'], [3, 'footage within 3 days'], [7, 'footage within a week'], [14, 'footage within 2 weeks'], [30, 'footage within a month']];
const USE_OPTS = [['video', 'video clips only'], ['both', 'video with photos between the clips'], ['photos', 'photos only'], ['asis', 'film and photos in the order shot']];
// A search box over a song menu: type part of a name, and the songs that match are listed to pick from.
function songFinder(sel) {
  if (!sel || sel.dataset.finder) return;
  sel.dataset.finder = '1';
  const box = document.createElement('div');
  box.className = 'song-find';
  box.innerHTML = '<input class="input sm" type="search" placeholder="Search your songs by name…" aria-label="Search your songs by name"><div class="song-hits" hidden></div>';
  sel.parentNode.insertBefore(box, sel);
  const q = box.firstChild, hits = box.lastChild;
  const draw = () => {
    const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) { hits.hidden = true; hits.innerHTML = ''; return; }
    const seen = new Set();
    const found = [...sel.options].filter((o) => o.value && o.value !== '0' && !seen.has(o.value) && words.every((w) => o.textContent.toLowerCase().includes(w)) && seen.add(o.value));
    hits.hidden = false;
    hits.innerHTML = found.length ? found.slice(0, 12).map((o) => `<button type="button" class="chip" data-v="${esc(o.value)}">${esc(o.textContent)}</button>`).join('') + (found.length > 12 ? `<span class="dim" style="font-size:12px">and ${found.length - 12} more: keep typing</span>` : '')
      : '<span class="dim" style="font-size:12.5px">No song in your library has that in its name.</span>';
    $$('[data-v]', hits).forEach((b) => (b.onclick = () => { sel.value = b.dataset.v; sel.dispatchEvent(new Event('change', { bubbles: true })); q.value = ''; draw(); }));
  };
  q.oninput = draw;
  q.onkeydown = (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); $('[data-v]', hits)?.click(); } };
}
window.songFinder = songFinder;
// A microphone button for a text box: press, talk, press again. The recording is turned into text by the app
// itself on this computer and added to the box; it is not sent anywhere.
function dictation(btn, box) {
  if (!btn || !box) return;
  let rec = null, parts = [];
  const idle = () => { btn.textContent = '🎙 Dictate'; btn.classList.remove('key'); btn.disabled = false; };
  idle();
  btn.onclick = async () => {
    if (rec) { rec.stop(); return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { toast('This browser cannot record from the microphone.'); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch { toast('The microphone was not allowed. Allow it for this page in the browser, then press Dictate again.'); return; }
    parts = [];
    rec = new MediaRecorder(stream);
    rec.ondataavailable = (ev) => { if (ev.data.size) parts.push(ev.data); };
    rec.onstop = async () => {
      stream.getTracks().forEach((x) => x.stop());
      const blob = new Blob(parts, { type: rec.mimeType || 'audio/webm' });
      rec = null; btn.textContent = 'Writing it down…'; btn.disabled = true;
      try {
        const r = await fetch('/api/dictate', { method: 'POST', body: blob });
        const j = await r.json();
        if (r.status === 409) {     // the speech model is not on this computer yet
          if (confirm(`${j.detail}\n\nDownload it now? It is fetched once and kept on this computer.`)) { await api('/speech/install', { method: 'POST' }); toast('Downloading the speech model. Press Dictate again when that task is done.'); pollJobs(true); }
          idle(); return;
        }
        if (!r.ok) throw new Error(j.detail || 'That could not be written down');
        if (j.text) { box.value = (box.value.trim() ? box.value.trim() + ' ' : '') + j.text; box.dispatchEvent(new Event('input', { bubbles: true })); box.focus(); }
        else toast('No words were heard. Try again a little closer to the microphone.');
      } catch (e) { toast(e.message); }
      idle();
    };
    rec.start();
    btn.textContent = '■ Stop and write it down'; btn.classList.add('key');
  };
}
window.dictation = dictation;
const SHAPE_OPTS = [['both', 'horizontal, and vertical reels too'], ['wide', 'horizontal only'], ['tall', 'vertical reels only']];
const STYLE_OPTS = [['trip', 'trip vlog (the best of every place, cut to one song)'], ['cinematic', 'cinematic music video'], ['vlog', 'vlog (music and camera sound take turns)'], ['raw', 'raw (no music)']];
const LEN_OPTS = [[0, 'as long as the footage makes it'], [15, '15 seconds'], [30, '30 seconds'], [60, '1 minute'], [90, '1½ minutes'], [120, '2 minutes'], [180, '3 minutes'], [300, '5 minutes'], [600, '10 minutes']];
function autoHtml(c, id) {
  const span = +(c.story_span_days || 0), secs = +(c.story_seconds || 0);
  const use = c.index_story_use || 'video';
  return `<span class="auto-opts" id="${id}"><label>Made from <select class="input sm" data-use style="width:auto">${USE_OPTS.map(([v, l]) => `<option value="${v}" ${v === use ? 'selected' : ''}>${l}</option>`).join('')}</select></label><label>One video from <select class="input sm" data-span style="width:auto">${SPAN_OPTS.map(([v, l]) => `<option value="${v}" ${v === span ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label>Length <select class="input sm" data-secs style="width:auto">${LEN_OPTS.map(([v, l]) => `<option value="${v}" ${v === secs ? 'selected' : ''}>${l}</option>`).join('')}${LEN_OPTS.some(([v]) => v === secs) ? '' : `<option value="${secs}" selected>${fmtDur(secs)}</option>`}</select></label>
    <label title="Horizontal film makes a widescreen video. Vertical film makes its own 9:16 reel.">Shape <select class="input sm" data-shapes style="width:auto">${SHAPE_OPTS.map(([v, l]) => `<option value="${v}" ${v === (c.story_shapes || 'both') ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label title="Trip vlog: the best shot of every place, in the order it happened, cut to the sections and beats of one song, with a title, captions and credits. Cinematic: the song carries the video. Vlog: the camera’s own sound carries it, with music at the opening and the close. Raw: only what the camera heard.">Style <select class="input sm" data-style style="width:auto">${STYLE_OPTS.map(([v, l]) => `<option value="${v}" ${v === (c.story_style || 'trip') ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label style="display:inline-flex;gap:5px;align-items:center" title="Atmosphere under silent shots, a whoosh between scenes"><input type="checkbox" data-sfx ${c.story_sfx ? 'checked' : ''}> sound effects where they fit</label>
    <label style="display:inline-flex;gap:5px;align-items:center" title="The video’s title on the picture, landing where the song opens up, beside the subject or in the middle of a wide shot. The thumbnail is taken from that frame."><input type="checkbox" data-title ${['title', 'both'].includes(c.story_words) ? 'checked' : ''}> title</label>
    <label style="display:inline-flex;gap:5px;align-items:center" title="Closes the video with when and where it was shot and the music credits, over the last shot"><input type="checkbox" data-outro ${c.story_outro ? 'checked' : ''}> outro with dates and music credits</label>
    <label style="display:inline-flex;gap:5px;align-items:center" title="Black bars above and below, for a 2.39:1 cinema picture"><input type="checkbox" data-bars ${c.story_bars ? 'checked' : ''}> cinema bars</label>
    <label style="display:inline-flex;gap:5px;align-items:center" title="The colour of titles on the picture">title colour <input type="color" data-tcolor value="${esc(c.title_color || '#ffffff')}" style="width:34px;height:24px;padding:0;border:0;background:none"></label>
    <label style="display:inline-flex;gap:5px;align-items:center" title="The font of words on the picture: a font you imported under Settings, or the name of one installed on this computer. Empty is Arial.">font <input class="input sm" data-tfont list="${id}Fonts" value="${esc(c.title_font || '')}" placeholder="Arial" style="width:130px"><datalist id="${id}Fonts"></datalist></label></span>`;
}
function autoRead(id) { const el = $('#' + id); return el ? { story_span_days: +$('[data-span]', el).value, story_seconds: +$('[data-secs]', el).value, index_story_use: $('[data-use]', el).value, story_shapes: $('[data-shapes]', el).value, story_style: $('[data-style]', el).value, story_sfx: $('[data-sfx]', el).checked, story_outro: $('[data-outro]', el).checked, story_bars: $('[data-bars]', el).checked,
  story_words: (() => { const had = state.status?.config?.story_words || 'none', stamps = ['stamps', 'both'].includes(had); return $('[data-title]', el).checked ? (stamps ? 'both' : 'title') : (stamps ? 'stamps' : 'none'); })(),
  title_color: $('[data-tcolor]', el).value.toLowerCase() === '#ffffff' ? '' : $('[data-tcolor]', el).value, title_font: $('[data-tfont]', el).value.trim() } : {}; }
function autoWire(id) {
  const el = $('#' + id);
  if (el) api('/fonts').then((r) => { const dl = $('datalist', el); if (dl) dl.innerHTML = r.fonts.map((f) => `<option value="${esc(f.family)}">`).join(''); }).catch(() => {});
  if (el) $$('select, input', el).forEach((x) => (x.onchange = async () => { try { await api('/config', { method: 'PUT', body: autoRead(id) }); if (state.status?.config) Object.assign(state.status.config, autoRead(id)); toast('Automatic videos will go by that from now on.'); } catch (e) { toast(e.message); } }));
}
const DEVICE_KINDS = [['camera', 'Cameras', 'Sony, Canon, Fujifilm and other cameras'], ['phone', 'Phones and tablets', 'iPhone, Pixel, Galaxy and other phones'], ['drone', 'Drones', 'Mavic, Mini, Air and other drones'], ['action', 'Action cameras', 'GoPro, Osmo Action, Insta360'], ['unknown', 'Unknown devices', 'files that do not say what made them']];
// Before indexing: which sorts of device to take in. Resolves to a list, null for everything, or false if cancelled.
// Before an import or an index: which stretch of time to take in, and (for an index) which kinds of device.
function askWhatToTake(path, mode) {
  const index = mode === 'index';
  return new Promise((resolve) => {
    let range = null, times = null;
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem('iss.indexKinds') || 'null'); } catch { /* start with everything */ }
    const on = new Set(Array.isArray(saved) && saved.length ? saved : DEVICE_KINDS.map((k) => k[0]));
    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="${index ? 'What to index' : 'What to import'}" data-take>
      <div class="head"><div class="t"><h2>${index ? 'What to index' : 'What to import'}</h2><span class="dim mono" style="font-size:12px;overflow-wrap:anywhere">${esc(path)}</span></div></div>
      <div class="stack" style="gap:8px"><b>From when</b>
        <div style="display:flex;gap:6px;flex-wrap:wrap" data-quick><button class="chip on" data-days="0">Everything</button><button class="chip" data-days="1">Latest day</button><button class="chip" data-days="7">Latest week</button><button class="chip" data-days="31">Latest month</button><button class="chip" data-days="366">Latest year</button></div>
        <div class="loading" data-scan style="font-size:12.5px"><span class="dim">Looking at the dates of the files…</span></div>
        <div class="tl" id="takeTime" hidden></div>
        <span class="dim" data-timenote style="font-size:12px" hidden>The bars go by each file’s date. Drag a bracket, click a start and an end, or type dates. What is taken in is decided by the time recorded inside each file; the rest stays for another time.</span></div>
      ${index ? `<div class="stack" style="gap:8px"><b>From which devices</b>${DEVICE_KINDS.map(([k, l, h]) => `<label class="kind-row"><input type="checkbox" data-kind="${k}" ${on.has(k) ? 'checked' : ''}><span><b>${l}</b><small>${h}</small></span></label>`).join('')}</div>
      <span class="dim" style="font-size:12px">Each file says which device made it. Files from the sorts you leave out are skipped for now; index the same drive again to take them in later. Nothing on the drive is changed.</span>` : ''}
      ${index ? `<div class="stack" style="gap:6px"><b>What to do</b>
        <span class="dim" style="font-size:12.5px"><b>Index</b> lists the files chosen above in the app, without reading through them. <b>Analyze</b> scores what is indexed from here and not yet analyzed, and finds the best moments. <b>Make videos</b> cuts a video for each shoot from here that is analyzed and has none yet. <b>All three</b> does them one after another, which takes the longest. Any of them can be paused or cancelled from the progress bar once it is running.</span></div>` : ''}
      <div class="stack" style="gap:6px"><b>Videos made here</b><div data-auto></div>
        <span class="dim" style="font-size:12px">“Footage within a week” puts every shoot that began within a week of the first into one video, earliest first. Used when a video is made${index ? ' (Make videos, All three)' : ''}; also kept as the setting for every automatic video.</span></div>
      <div class="stack" style="gap:8px" ${index ? 'hidden' : ''}><b>Then</b>
        <label class="kind-row"><input type="checkbox" data-make ${localStorage.getItem('iss.takeStories') === '1' ? 'checked' : ''}><span><b>Also make a video of each shoot</b><small>Off: the files are ${index ? 'indexed' : 'imported'} and scored so they are in the app, and you make videos when you want them, in Find &amp; build or Stories. On: a video is cut for every shoot that gets new footage, which takes much longer.</small></span></label></div>
      <div class="row-sw take-foot"><span class="dim" data-none style="font-size:12.5px"></span><span style="display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end"><button class="btn" data-cancel>Cancel</button>${index ? `<button class="btn key" data-ok data-steps="index" title="List the files in the app. Nothing is scored and no video is made.">Index</button><button class="btn key" data-steps="analyze" title="Score what is already indexed from here and waiting. Nothing new is indexed.">Analyze</button><button class="btn key" data-steps="stories" title="Make a video for each shoot from here that is analyzed and has no video yet.">Make videos</button><button class="btn primary" data-steps="index,analyze,stories">All three</button>` : '<button class="btn primary" data-ok>Start importing</button>'}</span></div></div>`;
    document.body.append(bg);
    $('[data-auto]', bg).innerHTML = autoHtml(state.status?.config || {}, 'takeAuto'); autoWire('takeAuto');
    const auto = () => { const a = autoRead('takeAuto'); return a.story_span_days == null ? {} : { span_days: a.story_span_days, seconds: a.story_seconds, use: a.index_story_use }; };
    const picked = () => $$('[data-kind]:checked', bg).map((x) => x.dataset.kind);
    const check = () => { const n = index ? picked().length : 1; $('[data-ok]', bg).disabled = !n; const all = $('[data-steps="index,analyze,stories"]', bg); if (all) all.disabled = !n; $('[data-none]', bg).textContent = n ? '' : 'Choose at least one sort of device to index'; };
    const strip = (days) => {
      $$('[data-days]', bg).forEach((b) => b.classList.toggle('on', +b.dataset.days === days));
      if (times) timeStrip($('#takeTime', bg), times, range, (r) => { range = r; strip(r ? -1 : 0); }, 'file');
    };
    $$('[data-days]', bg).forEach((b) => (b.onclick = () => {
      const d = +b.dataset.days, last = times?.[times.length - 1];
      range = d && last ? { a: Math.max(times[0], last - d * 86400), b: last } : null;
      if (range && range.a <= times[0]) range = null;
      strip(d);
    }));
    api('/source/times?path=' + encodeURIComponent(path)).then((r) => {
      if (!bg.isConnected) return;
      times = r.times; const scan = $('[data-scan]', bg); scan.classList.remove('loading');
      scan.innerHTML = `<span class="dim">${r.files ? plural(r.files, 'media file') + ' here.' : 'No media files were found here.'}</span>`;
      $('[data-timenote]', bg).hidden = times.length < 2; strip(0);
    }).catch((err) => { const scan = $('[data-scan]', bg); if (scan) { scan.classList.remove('loading'); scan.textContent = err.message; } });
    const close = (v) => { bg.remove(); removeEventListener('keydown', onKey); resolve(v); };
    const onKey = (e) => { if (e.key === 'Escape') close(false); };
    addEventListener('keydown', onKey);
    $$('[data-kind]', bg).forEach((x) => (x.onchange = check));
    $('[data-cancel]', bg).onclick = () => close(false);
    bg.onclick = (e) => { if (e.target === bg) close(false); };
    const go = (steps) => {
      const p = picked();
      localStorage.setItem('iss.indexKinds', JSON.stringify(p));
      close({ kinds: p.length === DEVICE_KINDS.length || !p.length ? null : p, range, stories: steps.includes('stories'), steps, auto: auto() });
    };
    if (index) $$('[data-steps]', bg).forEach((b) => (b.onclick = () => go(b.dataset.steps.split(','))));
    else $('[data-ok]', bg).onclick = () => {
      const p = picked();
      if (index) localStorage.setItem('iss.indexKinds', JSON.stringify(p));
      const make = $('[data-make]', bg).checked;
      localStorage.setItem('iss.takeStories', make ? '1' : '0');
      close({ kinds: !index || p.length === DEVICE_KINDS.length ? null : p, range, stories: make, auto: auto() });
    };
    check(); $(index ? '[data-steps="index,analyze,stories"]' : '[data-ok]', bg).focus();
  });
}
async function startIndex(path) {
  const ask = await askWhatToTake(path, 'index');
  if (ask === false) return;
  try { await api('/index', { method: 'POST', body: { path, stories: ask.stories, steps: ask.steps, ...(ask.auto || {}), ...(ask.kinds ? { kinds: ask.kinds } : {}), ...(ask.range ? { since: ask.range.a, until: ask.range.b } : {}) } }); toast(ask.steps.length === 1 && ask.steps[0] === 'analyze' ? 'Analyzing what is indexed from here.' : ask.steps.length === 1 && ask.steps[0] === 'stories' ? 'Making videos from what is analyzed. They appear on the Videos screen.' : 'Indexing in place. The drive is only read, never changed.'); pollJobs(true); }
  catch (e) { toast(e.message); }
}
// Where a new video's footage comes from: a shoot, one day, the days around one, or between two dates. Remembered.
const ASK_WHEN = [['shoot', 'A shoot'], ['day', 'One day'], ['around', 'Around a day'], ['range', 'Between two dates']];
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
function askWhen() {
  const w = (state.askWhen ||= JSON.parse(localStorage.getItem('iss.askWhen') || 'null') || {});
  const last = state.shoots[0]?.started_at ? isoDay(new Date(state.shoots[0].started_at)) : isoDay(new Date());
  w.how ||= 'shoot'; w.day ||= last; w.around ||= last; w.pm ||= 3; w.from ||= last; w.to ||= last;
  if (!state.shoots.some((s) => s.id === w.shoot)) w.shoot = state.shoots[0]?.id;
  return w;
}
function askWhenHtml() {
  const w = askWhen();
  const box = { shoot: `<select class="input sm" data-aw="shoot" aria-label="Shoot" style="width:auto;max-width:320px">${state.shoots.map((s) => `<option value="${s.id}" ${s.id === w.shoot ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</select>`,
    day: `<input class="input sm" type="date" data-aw="day" value="${esc(w.day)}" aria-label="The day" style="width:auto">`,
    around: `<input class="input sm" type="date" data-aw="around" value="${esc(w.around)}" aria-label="Around this day" style="width:auto"><select class="input sm" data-aw="pm" aria-label="Days either side" style="width:auto">${[1, 2, 3, 5, 7, 14, 30].map((n) => `<option value="${n}" ${+w.pm === n ? 'selected' : ''}>± ${plural(n, 'day')}</option>`).join('')}</select>`,
    range: `<label class="dim" style="font-size:12.5px;display:inline-flex;gap:5px;align-items:center">From <input class="input sm" type="date" data-aw="from" value="${esc(w.from)}" aria-label="First day" style="width:auto"></label><label class="dim" style="font-size:12.5px;display:inline-flex;gap:5px;align-items:center">to <input class="input sm" type="date" data-aw="to" value="${esc(w.to)}" aria-label="Last day" style="width:auto"></label>` }[w.how];
  return `<div class="row-sw" style="gap:8px;flex-wrap:wrap;justify-content:flex-start"><span class="dim" style="font-size:12.5px">Footage from</span><div class="seg" id="askHow">${ASK_WHEN.map(([k, n]) => `<button data-how="${k}" class="${w.how === k ? 'on' : ''}">${n}</button>`).join('')}</div>${box}<label class="dim" style="font-size:12.5px;display:inline-flex;gap:5px;align-items:center" title="Photos as well as video clips"><input type="checkbox" data-aw="photos" ${w.photos ? 'checked' : ''}> photos too</label><span class="dim" id="askSpan" style="font-size:12.5px">${askWhenSay()}</span></div>`;
}
function askWhenSpan() {
  const w = askWhen();
  if (w.how === 'day') return [w.day, w.day];
  if (w.how === 'around') { const d = new Date(`${w.around}T12:00`), a = new Date(d), b = new Date(d); a.setDate(d.getDate() - +w.pm); b.setDate(d.getDate() + +w.pm); return [isoDay(a), isoDay(b)]; }
  if (w.how === 'range') return [w.from, w.to].sort();
  return null;
}
function askWhenSay() {
  const sp = askWhenSpan();
  if (!sp || !sp[0]) return '';
  const f = (x) => new Date(`${x}T12:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
  return sp[0] === sp[1] ? f(sp[0]) : `${f(sp[0])} to ${f(sp[1])}`;
}
function askWhenBody() {
  const w = askWhen(), sp = askWhenSpan();
  if (w.how === 'shoot') return w.shoot ? { shoot_id: w.shoot, photos: !!w.photos } : (toast('Choose a shoot'), null);
  if (!sp || !sp[0] || !sp[1]) { toast('Choose the day or days first'); return null; }
  return { since: sp[0], until: sp[1], photos: !!w.photos };
}
function askWhenWire(v) {
  const w = askWhen(), keep = () => localStorage.setItem('iss.askWhen', JSON.stringify(w));
  const redraw = () => { const old = $('#askHow', v)?.parentElement; if (old) { old.outerHTML = askWhenHtml(); askWhenWire(v); } };
  $$('#askHow button', v).forEach((b) => (b.onclick = () => { w.how = b.dataset.how; keep(); redraw(); drawFoot(v); }));
  $$('[data-aw]', v).forEach((el) => (el.onchange = () => { const k = el.dataset.aw; w[k] = k === 'photos' ? el.checked : k === 'shoot' || k === 'pm' ? +el.value : el.value; keep(); const s = $('#askSpan', v); if (s) s.textContent = askWhenSay(); drawFoot(v); }));
}
// Where the footage is: a column a month (videos and photos), and a heat map of where the chosen time was shot.
// Positions come from the files themselves and the map ships with the app: nothing is looked up online.
const FOOT_SORT = [['time', 'By date'], ['videos', 'Most videos'], ['photos', 'Most photos']];
const footMonthName = (m, long) => new Date(`${m}-15T12:00`).toLocaleDateString(undefined, long ? { month: 'long', year: 'numeric' } : { month: 'short' });
function footSpan() {
  const w = askWhen(), sp = askWhenSpan();
  if (sp && sp[0] && sp[1]) return { a: sp[0], b: sp[1], q: `start=${sp[0]}&end=${sp[1]}` };
  return w.shoot ? { shoot: w.shoot, q: `shoot_id=${w.shoot}` } : null;
}
const askSong = () => localStorage.getItem('iss.askSong') || '';
async function drawFoot(v) {
  const box = $('#askFoot', v);
  if (!box) return;
  const f = (state.foot ||= { sort: localStorage.getItem('iss.footSort') || 'time' });
  if (!f.months || Date.now() - f.at > 30000) { try { f.months = (await api('/footage/months')).months; f.at = Date.now(); } catch { return; } }
  if (!f.months.length || !$('#askFoot', v)) { box.hidden = true; return; }
  const span = footSpan(), w = askWhen();
  // every month from the first to the last, the empty ones too, so the columns read as a timeline
  const by = Object.fromEntries(f.months.map((m) => [m.month, m]));
  let cols = [];
  const [y0, m0] = f.months[0].month.split('-').map(Number), [y1, m1] = f.months[f.months.length - 1].month.split('-').map(Number);
  for (let y = y0, m = m0; y < y1 || (y === y1 && m <= m1); m === 12 ? (y++, (m = 1)) : m++) { const k = `${y}-${String(m).padStart(2, '0')}`; cols.push(by[k] || { month: k, videos: 0, photos: 0, seconds: 0 }); }
  if (f.sort !== 'time') cols = cols.filter((c) => c.videos + c.photos).sort((a, b) => b[f.sort] - a[f.sort] || b.videos + b.photos - (a.videos + a.photos) || (a.month < b.month ? -1 : 1));
  const top = Math.max(1, ...cols.map((c) => c.videos + c.photos));
  const inSpan = (c) => span && span.a && c.month >= span.a.slice(0, 7) && c.month <= span.b.slice(0, 7);
  const H = 96;
  const col = (c, i) => {
    const hv = c.videos ? Math.max(3, Math.round((c.videos / top) * H)) : 0, hp = c.photos ? Math.max(3, Math.round((c.photos / top) * H)) : 0;
    const yr = f.sort !== 'time' || c.month.endsWith('-01') || i === 0;
    return `<button class="foot-col ${inSpan(c) ? 'on' : ''}" data-fm="${c.month}" ${c.videos + c.photos ? '' : 'tabindex="-1"'} aria-label="${esc(footMonthName(c.month, true))}: ${plural(c.videos, 'video')}, ${plural(c.photos, 'photo')}">
      <span class="foot-bar" style="height:${H}px">${hp ? `<i class="p" style="height:${hp}px"></i>` : ''}${hv ? `<i class="v" style="height:${hv}px"></i>` : ''}</span>
      <span class="foot-x">${footMonthName(c.month)}${yr ? `<b>${c.month.slice(0, 4)}</b>` : ''}</span></button>`;
  };
  const busiest = [...f.months].sort((a, b) => b.videos + b.photos - (a.videos + a.photos))[0];
  box.hidden = false;
  box.innerHTML = `<div class="row-sw" style="gap:8px;flex-wrap:wrap"><span><b style="font-size:13px">Footage by month</b> <span class="dim" style="font-size:12px">· most in ${esc(footMonthName(busiest.month, true))} · click a month to choose it</span></span>
      <span style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><span class="foot-key"><i class="v"></i>Videos <i class="p"></i>Photos</span><div class="seg" id="footSort">${FOOT_SORT.map(([k, n]) => `<button data-fs="${k}" class="${f.sort === k ? 'on' : ''}">${n}</button>`).join('')}</div></span></div>
    <div class="foot-cols" id="footCols">${cols.map(col).join('')}</div>
    <div class="dim foot-say" id="footSay">Hover a month for what it holds.</div>
    <div class="foot-where"><div class="foot-map"><canvas id="footMap" aria-label="Heat map of where the chosen footage was shot"></canvas><div class="dim foot-say" id="footMapSay">Finding where this was shot…</div></div>
    <div class="foot-peek" id="footPeek"></div></div>`;
  const say = $('#footSay', box), idle = say.textContent;
  $$('.foot-col', box).forEach((b) => {
    const c = cols.find((x) => x.month === b.dataset.fm);
    const tell = () => { say.innerHTML = `<b>${esc(footMonthName(c.month, true))}</b> · ${plural(c.videos, 'video')}${c.seconds ? ` (${fmtDur(c.seconds)} of film)` : ''} · ${plural(c.photos, 'photo')}`; };
    b.onmouseenter = tell; b.onfocus = tell; b.onmouseleave = () => { say.textContent = idle; };
    b.onclick = () => {
      if (!(c.videos + c.photos)) return;
      const [y, m] = c.month.split('-').map(Number);
      w.how = 'range'; w.from = `${c.month}-01`; w.to = isoDay(new Date(y, m, 0));
      localStorage.setItem('iss.askWhen', JSON.stringify(w));
      const old = $('#askHow', v)?.parentElement; if (old) { old.outerHTML = askWhenHtml(); askWhenWire(v); }
      drawFoot(v);
    };
  });
  $$('[data-fs]', box).forEach((b) => (b.onclick = () => { f.sort = b.dataset.fs; localStorage.setItem('iss.footSort', f.sort); drawFoot(v); }));
  const on = $('.foot-col.on', box); if (on && f.sort === 'time') on.scrollIntoView({ block: 'nearest', inline: 'center' });
  footMap(v, span);
  footPeek(v, span, 'video');
}

// A few examples of what was shot in the chosen time, spread across it: the best of each stretch. Videos on the
// Videos page and photos on the Photos page by default; the switch shows the other.
const PEEK_N = 12;
async function footPeek(v, span, dflt, now = footSpan) {
  const box = $('#footPeek', v);
  if (!box) return;
  if (!span) { box.innerHTML = ''; return; }
  const key = `iss.peek.${dflt}`, kind = localStorage.getItem(key) || dflt;
  const q = span.a ? `start=${span.a}&end=${span.b}` : '';
  let items;
  try { items = (await api(`/find?${q}&kind=${kind}&limit=${span.a ? 1500 : 5000}`)).items; } catch { box.innerHTML = ''; return; }
  if ($('#footPeek', v) !== box || now()?.q !== span.q) return;      // the time changed while it loaded
  if (span.shoot) items = items.filter((c) => c.shoot_id === span.shoot);
  items = items.filter((c) => c.thumb).sort((a, b) => (a.at < b.at ? -1 : 1));
  const per = Math.max(1, Math.ceil(items.length / PEEK_N)), picks = [];
  for (let i = 0; i < items.length; i += per) picks.push(items.slice(i, i + per).reduce((a, b) => ((b.score ?? 0) > (a.score ?? 0) ? b : a)));
  const day = (s) => new Date(s).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
  box.innerHTML = `<div class="row-sw" style="gap:8px"><b style="font-size:12.5px;font-weight:500">What it looks like</b>
      <div class="seg sm" role="group" aria-label="Show">${[['video', 'Videos'], ['photo', 'Photos']].map(([k, n]) => `<button data-pk="${k}" class="${kind === k ? 'on' : ''}" aria-pressed="${kind === k}">${n}</button>`).join('')}</div></div>
    ${picks.length ? `<div class="peek-grid">${picks.map((c) => `<figure class="peek" title="${esc(c.name)} · ${esc(day(c.at))}${c.camera ? ' · ' + esc(c.camera) : ''}"><img src="/api/clips/${c.id}/thumb" alt="" loading="lazy">${c.kind === 'video' && c.duration ? `<span>${fmtDur(c.duration)}</span>` : ''}</figure>`).join('')}</div>
      <div class="dim foot-say">${picks.length < items.length ? `The best of each stretch: ${picks.length} of ${plural(items.length, kind === 'video' ? 'video' : 'photo')}` : plural(items.length, kind === 'video' ? 'video' : 'photo')} from this time, oldest first.</div>`
    : `<div class="dim foot-say">No ${kind === 'video' ? 'videos' : 'photos'} from this time.</div>`}`;
  $$('[data-pk]', box).forEach((b) => (b.onclick = () => { localStorage.setItem(key, b.dataset.pk); footPeek(v, span, dflt, now); }));
}

async function footMap(v, span, now = footSpan) {
  const el = $('#footMap', v), say = $('#footMapSay', v);
  if (!el || !say) return;
  if (!span) { el.hidden = true; say.textContent = 'Choose a time above to see where it was shot.'; return; }
  let pts, geo;
  try {
    geo = state.geo ||= await (await fetch('/map.json')).json();
    pts = await api(`/find/map?${span.q}`);
  } catch { el.hidden = true; say.textContent = 'The map could not be loaded.'; return; }
  if ($('#footMap', v) !== el || now()?.q !== span.q) return;      // the time changed while it loaded
  const when = span.label || (span.a ? askWhenSay() : 'this shoot');
  if (!pts.placed) {
    el.hidden = true;
    say.textContent = pts.unplaced ? `None of the ${plural(pts.unplaced, 'file')} from ${when} has a position. Drone, phone and GPS-enabled camera files carry one; others borrow it from a file shot within the hour.` : `Nothing was shot in ${when}.`;
    return;
  }
  el.hidden = false;
  const RAD = Math.PI / 180, my = (lat) => Math.log(Math.tan(Math.PI / 4 + (Math.max(-84, Math.min(84, lat)) * RAD) / 2)) / RAD;
  const W = el.clientWidth, H = el.clientHeight, dpr = window.devicePixelRatio || 1;
  el.width = Math.round(W * dpr); el.height = Math.round(H * dpr);
  const g = el.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0);
  const P = pts.points, lats = P.map((p) => p[0]), lons = P.map((p) => p[1]);
  const s = Math.min(...lats), n = Math.max(...lats), wst = Math.min(...lons), est = Math.max(...lons);
  const clon = (wst + est) / 2, cmy = (my(s) + my(n)) / 2;
  const z = Math.min(2500, (W * 0.7) / Math.max(est - wst, 0.6), (H * 0.7) / Math.max(my(n) - my(s), 0.6));
  const X = (lon) => (lon - clon) * z + W / 2, Y = (lat) => (cmy - my(lat)) * z + H / 2;
  const css = getComputedStyle(document.documentElement), cv = (k, d) => css.getPropertyValue(k).trim() || d;
  g.fillStyle = cv('--bg', '#111214'); g.fillRect(0, 0, W, H);
  const k = geo.scale, ring = (r) => { g.moveTo(X(r[0] / k), Y(r[1] / k)); for (let i = 2; i < r.length; i += 2) g.lineTo(X(r[i] / k), Y(r[i + 1] / k)); g.closePath(); };
  g.beginPath(); geo.lands.forEach((c) => c.r.forEach(ring));
  g.fillStyle = cv('--raise', '#212226'); g.fill(); g.strokeStyle = cv('--line', '#2d2e33'); g.lineWidth = 1; g.stroke();
  if (z > 7) { g.beginPath(); geo.states.forEach((c) => c.r.forEach(ring)); g.globalAlpha = 0.6; g.stroke(); g.globalAlpha = 1; }
  g.beginPath(); geo.lakes.forEach(ring); g.fillStyle = cv('--bg', '#111214'); g.fill();
  // the heat: one hue, stronger and wider where more was shot; blobs add up where they overlap
  const most = Math.max(...P.map((p) => p[2]));
  g.globalCompositeOperation = 'lighter';
  for (const [lat, lon, cnt] of P) {
    const x = X(lon), y = Y(lat), t = Math.sqrt(cnt / most), r = 14 + 22 * t;
    const gr = g.createRadialGradient(x, y, 0, x, y, r);
    gr.addColorStop(0, `rgba(232,160,50,${0.3 + 0.5 * t})`); gr.addColorStop(0.5, `rgba(232,140,40,${0.12 + 0.2 * t})`); gr.addColorStop(1, 'rgba(232,140,40,0)');
    g.fillStyle = gr; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
  }
  g.globalCompositeOperation = 'source-over';
  // place names near the footage
  const floor = z < 5 ? 6e6 : z < 12 ? 2e6 : z < 30 ? 6e5 : z < 80 ? 1.5e5 : 0;
  g.font = '11px ' + (css.getPropertyValue('--sans').trim() || 'system-ui, sans-serif'); g.textBaseline = 'middle';
  let shown = 0; const taken = [];
  for (const c of geo.cities) {
    if (c[5] < floor || shown > 24) break;
    const x = X(c[4]), y = Y(c[3]);
    if (x < 4 || y < 8 || x > W - 60 || y > H - 8 || taken.some((q) => Math.abs(q[0] - x) < 80 && Math.abs(q[1] - y) < 14)) continue;
    taken.push([x, y]); shown++;
    g.fillStyle = cv('--mute', '#a09e98'); g.fillRect(x - 1.5, y - 1.5, 3, 3); g.fillText(c[0], x + 5, y);
  }
  const peak = P.reduce((a, b) => (b[2] > a[2] ? b : a));
  const near = geo.cities.map((c) => [Math.hypot(c[3] - peak[0], (c[4] - peak[1]) * Math.cos(peak[0] * RAD)), c]).sort((a, b) => a[0] - b[0])[0];
  say.innerHTML = `<b>Where ${esc(when)} was shot</b> · ${plural(pts.placed, 'file')} placed${near && near[0] < 1.5 ? `, most near ${esc(near[1][0])}` : ''}${pts.estimated ? ` · ${pts.estimated} without GPS, placed by a drone or phone file shot around the same time, or by their shoot` : ''}${pts.unplaced ? ` · ${plural(pts.unplaced, 'file')} with no position left off` : ''}. Brighter means more was shot there.`;
}
async function startStory(shootId, prompt = '', use = '') {
  try { await api(`/shoots/${shootId}/story`, { method: 'POST', body: { ...(prompt.trim() ? { prompt } : {}), ...(use ? { use } : {}) } }); toast('Cutting the story. It appears here when it is done.'); pollJobs(true); }
  catch (e) { toast(e.message); }
}
async function startMusic(path) {
  try { await api('/music/import', { method: 'POST', body: { path } }); toast('Listening to your music: tempo, sections and mood'); pollJobs(true); }
  catch (e) { toast(e.message); }
}

// ------------------------------------------------------------ studio
const render = {};
// The year at a glance: one square a day, brighter the more was shot. Hover a day for what it holds and from which
// camera; click it to open that day in Find & build.
async function drawHeat() {
  const box = $('#heatBox');
  if (!box) return;
  if (!state.heat || Date.now() - state.heat.at > 30000) { try { state.heat = { ...(await api('/calendar')), at: Date.now(), year: state.heat?.year }; } catch { return; } }
  const h = state.heat, by = Object.fromEntries(h.days.map((d) => [d.day, d]));
  if (!h.days.length || !$('#heatBox')) return;
  const years = [...new Set(h.days.map((d) => +d.day.slice(0, 4)))].sort();
  if (!years.includes(h.year)) h.year = years[years.length - 1];
  const y = h.year, inYear = h.days.filter((d) => +d.day.slice(0, 4) === y);
  const top = Math.max(1, ...inYear.map((d) => d.videos + d.photos));
  const iso = (dt) => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
  const first = new Date(y, 0, 1), lead = (first.getDay() + 6) % 7;    // weeks start on Monday
  let cells = '', months = '', lastM = -1;
  for (let i = -lead; ; i++) {
    const dt = new Date(y, 0, 1 + i);
    if (dt.getFullYear() > y && (i + lead) % 7 === 0) break;
    const col = Math.floor((i + lead) / 7) + 1, row = ((i + lead) % 7) + 1;
    if (dt.getFullYear() !== y) continue;
    if (dt.getMonth() !== lastM && dt.getDate() <= 7) { lastM = dt.getMonth(); months += `<span style="grid-column:${col}">${dt.toLocaleDateString(undefined, { month: 'short' })}</span>`; }
    const d = by[iso(dt)], n = d ? d.videos + d.photos : 0;
    const lvl = !n ? 0 : Math.min(4, 1 + Math.floor(3.999 * Math.sqrt(n / top)));
    cells += `<i class="hm-c l${lvl}" style="grid-column:${col};grid-row:${row}" ${d ? `data-day="${d.day}" tabindex="0"` : ''}></i>`;
  }
  const sum = (k) => inYear.reduce((a, d) => a + d[k], 0);
  box.hidden = false;
  box.innerHTML = `<div class="head"><div class="t"><span class="eyebrow">When you filmed</span><h2>${y}</h2></div>
      <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap"><span class="dim" style="font-size:12.5px">${plural(inYear.length, 'day')} · ${plural(sum('videos'), 'video')} · ${plural(sum('photos'), 'photo')} · ${fmtDur(sum('seconds'))} of film</span>
      ${years.length > 1 ? years.map((yr) => `<button class="chip ${yr === y ? 'on' : ''}" data-hy="${yr}">${yr}</button>`).join('') : ''}</span></div>
    <div class="hm-wrap"><div class="hm-months">${months}</div><div class="hm">${cells}</div></div>
    <div class="dim" style="font-size:12px;display:flex;gap:6px;align-items:center">Less <i class="hm-c l0"></i><i class="hm-c l1"></i><i class="hm-c l2"></i><i class="hm-c l3"></i><i class="hm-c l4"></i> More · hover a day for what it holds, click it to open that day in Find &amp; build</div>
    <div class="hm-tip" id="hmTip" hidden></div>`;
  const tip = $('#hmTip');
  const say = (el) => {
    const d = by[el.dataset.day];
    const src = Object.entries(d.sources).sort((a, b) => (b[1].videos + b[1].photos) - (a[1].videos + a[1].photos));
    tip.innerHTML = `<b>${new Date(d.day + 'T12:00').toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })}</b>
      <span>${plural(d.videos, 'video')}${d.seconds ? ` (${fmtDur(d.seconds)})` : ''} · ${plural(d.photos, 'photo')}</span>
      ${src.map(([name, s]) => `<span class="dim">${esc(name)}: ${[s.videos ? plural(s.videos, 'video') : '', s.photos ? plural(s.photos, 'photo') : ''].filter(Boolean).join(', ')}</span>`).join('')}`;
    tip.hidden = false;
    const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(b.width - tip.offsetWidth - 8, r.left - b.left - tip.offsetWidth / 2 + 6)) + 'px';
    tip.style.top = (r.top - b.top - tip.offsetHeight - 8) + 'px';
  };
  $$('[data-day]', box).forEach((el) => {
    el.onmouseenter = el.onfocus = () => say(el);
    el.onmouseleave = el.onblur = () => (tip.hidden = true);
    el.onclick = el.onkeydown = (ev) => {
      if (ev.type === 'keydown' && ev.key !== 'Enter') return;
      const next = new Date(el.dataset.day + 'T12:00'); next.setDate(next.getDate() + 1);
      if (state.find) Object.assign(state.find, { start: el.dataset.day, end: iso(next), cal: el.dataset.day.slice(0, 7), res: null });
      location.hash = 'find';
    };
  });
  $$('[data-hy]', box).forEach((b) => (b.onclick = () => { h.year = +b.dataset.hy; drawHeat(); }));
}

render.studio = () => {
  const v = $('#v-studio');
  const s = state.status;
  const analyzed = state.tracks.filter((t) => t.status === 'analyzed');
  const folders = s?.config?.music_folders || [];
  const auto = s?.config?.auto_drive_stories;
  const sources = state.sources.map((src) => src.kind === 'drive' ? `
    <div class="card-detect">
      <div class="ico">${ICON.drive}</div>
      <div class="txt"><b>External drive · ${esc(src.label)}</b><small>${src.indexed ? `${src.indexed} files indexed · ${fmtBytes(src.indexed_bytes)}` : 'Not indexed yet'} · read in place, nothing is copied or changed · <span class="mono">${esc(src.path)}</span></small></div>
      <button class="btn ${src.indexed ? '' : 'primary'}" data-index="${esc(src.path)}">${src.indexed ? 'Check for new files' : 'Index &amp; build videos'}</button>
    </div>` : `
    <div class="card-detect">
      <div class="ico">${camIcon(src.camera)}</div>
      <div class="txt"><b>${esc(src.camera)} · ${esc(src.label)}</b><small>${src.new_files ? `${src.new_files} new files · ${fmtBytes(src.new_bytes)}` : 'Everything on this card is already imported'} · <span class="mono">${esc(src.path)}</span></small></div>
      ${src.new_files ? `<button class="btn primary" data-import="${esc(src.path)}">Import &amp; analyze</button>` : '<span class="chip">Up to date</span>'}
    </div>`).join('') || `
    <div class="card-detect"><div class="ico">${ICON.card}</div><div class="txt"><b>No camera card detected</b><small>Insert your A7C or Mavic 3 card and it shows up here. You can also import any folder of clips.</small></div></div>`;
  const vibeCounts = Object.entries(VIBES).map(([k, n]) => `<a class="chip" href="#music/${k}" title="See the ${n} songs">${n} <b>${analyzed.filter((t) => inCat(t, k)).length}</b></a>`).join('');
  v.innerHTML = `
    <div class="head"><div class="t"><span class="eyebrow">${new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })}</span><h1>Studio</h1></div>
      <span class="muted" style="font-size:13px">Import footage and music. Nothing is posted anywhere without your approval.</span></div>
    <div class="studio-top">
      <div class="panel pad stack">
        <div class="head"><h2>Import</h2><span class="chip good"><span class="dot" style="margin-right:0"></span>Watching for cards and drives</span></div>
        ${sources}
        <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" data-pick-footage>${ICON.folder}Import a folder of clips…</button><button class="btn" data-pick-index>${ICON.drive}Index a drive in place…</button></div>
        <details class="types" id="typesBox" ${state.typesOpen ? 'open' : ''}><summary><span>File types to bring in</span><span class="chip" id="typesSum">…</span></summary><div id="typesList" class="types-list"></div></details>
        <span class="dim" style="font-size:12.5px">Or drag a folder or drive from File Explorer onto this window.</span>
        <span class="dim" style="font-size:12.5px">${auto ? 'Drives you plug in are indexed and turned into videos automatically.' : 'Want this to happen the moment a drive is plugged in? Turn it on in <a href="#settings">Settings</a>.'}</span>
        <div class="sep"></div>
        <div class="card-detect">
          <div class="ico">${ICON.music}</div>
          <div class="txt"><b>Music library</b><small>${analyzed.length ? `${analyzed.length} songs analyzed · tempo, sections and mood` : 'Add the folder with songs you like to edit to'}${folders.length ? ` · <span class="mono">${esc(folders.map((f) => f.split(/[\\/]/).pop()).join(', '))}</span>` : ''}</small></div>
          <button class="btn" data-pick-music>${ICON.folder}Import music folder…</button>
        </div>
        ${analyzed.length ? `<div class="vibe-counts">${vibeCounts}</div>` : ''}
      </div>
      <div class="panel pad stack"><div class="t"><span class="eyebrow">Processing</span><h2>Jobs</h2></div><div id="jobList"></div></div>
    </div>
    <div class="stack">
      <div class="auto-bar" style="margin-bottom:10px"><b style="font-weight:500">Automatic videos</b><span id="stuAutoBox"></span><span class="dim" style="font-size:12px">Used by “Check for new files”, indexing and importing whenever they make videos.</span></div>
      <div class="panel pad stack" id="heatBox" style="margin-bottom:12px" hidden></div>
      <div class="head"><h2>Your shoots</h2>${state.shoots.length ? `<a class="btn ghost sm" href="#review">Review clips</a>` : ''}</div>
      ${state.shoots.length ? `<div class="shoots">${state.shoots.map(shootCard).join('')}</div>` : `<div class="empty"><b>No shoots yet</b><span>Import a card or a folder of clips. intelscraperstudio copies and backs them up, then scores every clip.</span></div>`}
    </div>`;
  $$('[data-import]', v).forEach((b) => (b.onclick = () => startImport(b.dataset.import)));
  $$('[data-index]', v).forEach((b) => (b.onclick = () => startIndex(b.dataset.index)));
  $('[data-pick-index]', v).onclick = async () => { const p = await pickFolder('Index a drive in place', 'Choose a drive or folder. Files stay where they are; nothing on it is changed.'); if (p) startIndex(p); };
  $('[data-pick-footage]', v).onclick = async () => { const p = await pickFolder('Import a folder of clips', 'Choose a card, or any folder. Subfolders are included.'); if (p) startImport(p); };
  $('[data-pick-music]', v).onclick = async () => { const p = await pickFolder('Import a music folder', 'Choose the folder with songs you want to edit to.'); if (p) startMusic(p); };
  if ($('#stuAutoBox')) { $('#stuAutoBox').innerHTML = autoHtml(state.status?.config || {}, 'stuAuto'); autoWire('stuAuto'); }
  drawHeat();
  $$('[data-shoot]', v).forEach((b) => (b.onclick = () => {   // straight to that shoot: its clips, or its photos when it has no video
    const s = state.shoots.find((x) => x.id === +b.dataset.shoot);
    state.sel = 0; state.psel = 0; state.filter = 'all'; state.pfilter = 'all';
    location.hash = (s && !s.clips && s.photos ? 'photos/' : 'review/') + b.dataset.shoot;
  }));
  drawTypes();
  drawJobs();
};

function shootCard(s) {
  return `<button class="panel shoot" data-shoot="${s.id}">
    <div class="frame">${s.cover ? `<img src="/api/clips/${s.cover}/thumb" alt="" loading="lazy">` : '<div class="ph">Analyzing…</div>'}${s.linked ? '<span class="badge b-tl">On drive</span>' : ''}<span class="badge b-br">${plural(s.clips, 'clip')}${s.photos ? ` · ${plural(s.photos, 'photo')}` : ''}</span></div>
    <div class="body">
      <b>${esc(s.name)}</b>
      <div class="dim" style="font-size:12px">${fmtDate(s.started_at)} · ${esc(s.cameras.join(' · '))} · ${s.minutes} min</div>
      ${s.lat != null ? `<span class="coord">${coord(s.lat, s.lon)}</span>` : ''}
      <div class="meta">${s.pending ? `<span class="chip amber">${s.pending} analyzing</span>` : ''}<span class="chip good">${plural(s.keep, 'keeper')}</span>${s.review ? `<span class="chip amber">${plural(s.review, 'close call')}</span>` : ''}<span class="chip">${s.reject} rejected</span></div>
    </div></button>`;
}

// ---------------------------------------------------------------- progress
// Every long task is a job with a count of steps done. It is shown in three places: the Jobs panel on the Studio
// screen, a tray in the corner of every other screen, and a bar beside the button that started it.
const pace = new Map();       // job id -> where and when this stretch of progress began, for the time left
const dismissed = new Set();
// The video a finished job made, if it made one: watched from the job's own box.
const jobStory = (j) => { const r = j.result || {}; return j.status === 'done' && (j.kind === 'story' || j.kind === 'index') ? (r.id && r.path ? r.id : (Array.isArray(r.stories) && r.stories.length && r.stories[r.stories.length - 1]?.id) || null) : null; };
function watchStory(id, title) {
  $('#jobWatch')?.remove();
  const o = document.createElement('div');
  o.id = 'jobWatch'; o.className = 'job-watch'; o.setAttribute('role', 'dialog'); o.setAttribute('aria-label', `Watching ${title}`);
  o.innerHTML = `<div class="panel job-watch-box"><div class="row-sw" style="gap:10px"><b style="font-weight:500;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(title)}</b><span style="display:flex;gap:6px;flex:none"><a class="btn sm" href="#editor/${id}" data-wclose>Open in the editor</a><button class="btn sm primary" data-wclose aria-label="Close the video">Close ✕</button></span></div><video controls autoplay playsinline src="/api/stories/${id}/video"></video></div>`;
  document.body.append(o);
  o.onclick = (ev) => { if (ev.target === o || ev.target.closest('[data-wclose]')) o.remove(); };
  $('button[data-wclose]', o).focus();
}
addEventListener('keydown', (ev) => { if (ev.key === 'Escape') $('#jobWatch')?.remove(); });
function timeLeft(j) {
  if (j.status !== 'running' || !j.total || j.paused) { pace.delete(j.id); return ''; }   // after a pause the estimate starts again
  const f = j.done / j.total, now = Date.now(), p = pace.get(j.id);
  if (!p || f < p.f) { pace.set(j.id, { f, t: now }); return 'estimating the time left'; }   // a new stage starts counting again
  if (f - p.f < 0.015 || now - p.t < 3000) return p.said || 'estimating the time left';
  const s = ((now - p.t) / 1000) * (1 - f) / (f - p.f);
  p.said = s < 50 ? 'under a minute left' : s < 5400 ? `about ${Math.max(1, Math.round(s / 60))} min left` : `about ${(s / 3600).toFixed(1)} h left`;
  return p.said;
}
// time spent working: pauses are left out, and a finished job says how long it took
const elapsed = (j) => { if (!j.run_started) return ''; const end = j.finished || (j.held && j.paused_at) || Date.now() / 1000; const s = Math.max(0, end - j.run_started - (j.paused_for || 0)); return j.finished ? (s < 1 ? '' : `took ${fmtDur(s)}`) : `${fmtDur(s)} so far`; };
function jobRow(j, slim = false) {
  const pct = j.total ? Math.min(100, Math.round((j.done / j.total) * 100)) : j.status === 'done' ? 100 : 0;
  const busy = j.status === 'running' && !j.total;   // working, but there is nothing to count yet
  const left = timeLeft(j);
  const over = !['running', 'queued'].includes(j.status);
  const right = j.paused && !over && !j.stopping ? (j.held ? 'paused' : 'pausing') : j.status === 'running' ? (j.stopping ? 'stopping' : busy ? 'working' : pct + '%') : j.status === 'queued' ? 'waiting' : j.status === 'error' ? 'problem' : j.status === 'lost' ? 'cut short' : j.status === 'cancelled' ? 'cancelled' : 'done';
  const act = over ? (slim ? '' : `<button class="jx" data-jdel="${j.id}" title="Remove from this list. Nothing it made is deleted." aria-label="Remove ${esc(j.title)} from the list">×</button>`)
    : j.stopping ? '' : `<button class="jx word" data-jpause="${j.id}" data-on="${j.paused ? 0 : 1}" title="${j.paused ? 'Carry on from where it stopped' : 'Waits at the next step. Tasks queued behind it run meanwhile; it takes its turn back when resumed.'}">${j.paused ? 'Resume' : 'Pause'}</button><button class="jx word" data-jcancel="${j.id}" title="${j.status === 'queued' ? 'Take it out of the queue' : 'Stops at the next step. What is already finished is kept.'}">${j.status === 'queued' ? 'Cancel' : 'Stop'}</button>`;
  const text = j.status === 'done' ? summary(j) : j.paused && !over && !j.stopping ? (j.held ? `Paused${j.total ? ` at ${j.done} of ${j.total}` : ''}. Press Resume to carry on.` : j.status === 'queued' ? 'Will wait when its turn comes' : 'Pausing after the current step') : j.status === 'queued' ? (j.stopping ? 'Cancelling' : 'Waiting for the task before it to finish') : j.stopping ? 'Stopping after the current step' : j.message;
  return `<div class="job ${j.status}" role="status">${slim ? '' : `<div class="row"><b style="font-weight:500">${esc(j.title)}</b><span class="jr"><span class="mono dim" style="font-size:11.5px">${right}</span>${act}</span></div>`}
    <span class="dim" style="font-size:12px">${esc(text)}${slim && j.status === 'running' && !busy ? ` · ${pct}%` : ''}${left && !j.stopping ? ` · ${left}` : ''}${elapsed(j) && !j.stopping ? ` · ${elapsed(j)}` : ''}${slim ? ' ' + act : ''}</span>
    <div class="meter ${busy ? 'busy' : ''}" role="progressbar" aria-valuemin="0" aria-valuemax="100" ${busy ? '' : `aria-valuenow="${pct}"`} aria-label="${esc(j.title)}"><i style="width:${j.status === 'done' ? 100 : busy ? 35 : pct}%"></i></div></div>`;
}
async function jobAct(path, method, said) {
  try { await api(path, { method }); if (said) toast(said); } catch (e) { toast(e.message); }
  pollJobs(true);
}
function wireJobs(root) {
  $$('[data-jcancel]', root).forEach((b) => (b.onclick = (ev) => { ev.preventDefault(); if (!confirm('Cancel this task?\n\nWhat it already finished is kept. The rest has to be started again.')) return; b.disabled = true; jobAct(`/jobs/${b.dataset.jcancel}/cancel`, 'POST'); }));
  $$('[data-jpause]', root).forEach((b) => (b.onclick = (ev) => { ev.preventDefault(); b.disabled = true; jobAct(`/jobs/${b.dataset.jpause}/${b.dataset.on === '1' ? 'pause' : 'resume'}`, 'POST'); }));
  $$('[data-jdel]', root).forEach((b) => (b.onclick = () => jobAct(`/jobs/${b.dataset.jdel}`, 'DELETE')));
}
function drawJobs() {
  const active = state.jobs.filter((j) => j.status === 'running' || j.status === 'queued');
  // the tray: what is running now, what finished in the last few seconds, and problems until you close them
  let tray = $('#jobTray');
  if (!tray) { tray = document.createElement('div'); tray.id = 'jobTray'; tray.className = 'job-tray panel'; tray.setAttribute('aria-live', 'polite'); document.body.append(tray); }
  const recent = state.jobs.filter((j) => !dismissed.has(j.id) && ((j.status === 'done' && Date.now() / 1000 - j.finished < (jobStory(j) ? 900 : 8)) || (['error', 'lost'].includes(j.status) && Date.now() / 1000 - j.finished < 600)));
  const shown = current() === 'studio' ? [] : [...active, ...recent].slice(0, 4);
  tray.hidden = !shown.length;
  tray.innerHTML = shown.map((j) => jobRow(j) + (jobStory(j) ? `<span style="display:flex;gap:6px;align-self:flex-end;margin:2px 0 6px"><button class="btn sm primary" data-watch="${jobStory(j)}" data-title="${esc(j.title.replace(/^Video · /, ''))}" title="Plays the finished video here. Close it whenever you like.">▶ Watch it</button><a class="btn sm" href="#editor/${jobStory(j)}">Edit</a><button class="btn ghost sm" data-dismiss="${j.id}">Close</button></span>` : ['error', 'lost'].includes(j.status) ? `<button class="btn ghost sm" data-dismiss="${j.id}" style="align-self:flex-end">Close</button>` : '')).join('');
  $$('[data-watch]', tray).forEach((b) => (b.onclick = () => watchStory(+b.dataset.watch, b.dataset.title)));
  $$('[data-dismiss]', tray).forEach((b) => (b.onclick = () => { dismissed.add(b.dataset.dismiss); drawJobs(); }));
  wireJobs(tray);
  // beside the button that started it
  $$('[data-jobs]').forEach((el) => {
    const kinds = el.dataset.jobs.split(' ');
    const j = active.find((x) => kinds.includes(x.kind));
    el.innerHTML = j ? jobRow(j, true) : '';
    el.hidden = !j;
    wireJobs(el);
  });
  const el = $('#jobList');
  if (!el) return;
  const old = state.jobs.filter((j) => !['running', 'queued'].includes(j.status)).length;
  el.innerHTML = (state.jobs.slice(0, 12).map((j) => jobRow(j)).join('') || '<p class="dim" style="font-size:13px">Nothing running. Plug in a card or pick a folder to start.</p>')
    + (old ? `<div class="row-sw" style="padding-top:8px"><span class="dim" style="font-size:12px">Removing a job from this list deletes nothing it made.</span><button class="btn ghost sm" id="jobClear">Clear ${plural(old, 'finished job')}</button></div>` : '');
  wireJobs(el);
  if ($('#jobClear')) $('#jobClear').onclick = () => jobAct('/jobs', 'DELETE', 'Finished jobs cleared');
}
function summary(j) {
  const r = j.result || {};
  if (j.kind === 'music') return `${r.analyzed} songs analyzed${r.unchanged ? `, ${r.unchanged} unchanged` : ''}${r.errors ? `, ${r.errors} could not be read` : ''}`;
  if (j.kind === 'index' && r.steps && !r.steps.includes('index')) return `${r.steps.includes('analyze') ? plural((r.analysis || []).length, 'file') + ' analyzed' : ''}${r.steps.length > 1 ? ' · ' : ''}${r.steps.includes('stories') ? `${plural(r.stories.length, 'video')} made${r.waiting ? `, ${plural(r.waiting, 'file')} still waiting to be analyzed` : ''}${!r.stories.length && (r.story_notes || []).length ? ` · ${r.story_notes[0]}` : ''}` : ''}`;
  if (j.kind === 'index' && r.steps && !r.steps.includes('analyze')) return `${r.indexed} files indexed in place${r.skipped ? `, ${r.skipped} already known` : ''} · ${plural(r.waiting || 0, 'file')} waiting to be analyzed`;
  if (j.kind === 'index') return `${r.indexed} files indexed in place${r.skipped ? `, ${r.skipped} already known` : ''}${r.outside ? `, ${r.outside} outside the time you chose` : ''}${r.stories ? ` · ${plural(r.stories.length, 'video', 'videos')} made` : ''}`;
  if (j.kind === 'cleanup') return r.deleted != null ? `${plural(r.deleted, 'photo')} deleted for good` : `${plural(r.moved || 0, 'photo')} moved to the To delete folder`;
  if (j.kind === 'resolve') return `Saved for Resolve: ${plural(r.selects, 'good moment')} (${fmtDur(r.select_seconds)}) on the lower track, ${plural(r.clips, 'shot')} (${fmtDur(r.cut_seconds)}) cut to the song over them${r.missing?.length ? ` · ${plural(r.missing.length, 'file')} not reachable now` : ''}. In Resolve: File → Import → Timeline, and choose the .fcpxml file in the folder that opened.`;
  if (j.kind === 'zip') return `${plural(r.files, 'file')} ${r.how === 'files' ? 'copied into the folder' : 'saved in'} ${String(r.path || '').split(/[\\/]/).pop()} (${r.bytes >= 1e9 ? (r.bytes / 1e9).toFixed(1) + ' GB' : Math.max(1, Math.round(r.bytes / 1e6)) + ' MB'})${r.missing ? ` · ${plural(r.missing, 'file')} could not be reached` : ''}`;
  if (j.kind === 'vision') return 'Content search is ready';
  if (j.kind === 'speech') return 'Speech is ready';
  if (j.kind === 'listen') return `Listened to ${plural(r.listened, 'clip')} · ${r.a} A-roll · ${r.b} B-roll${r.missing?.length ? ` · ${r.missing.length} not found` : ''}`;
  if (j.kind === 'voice') return 'The voice is ready';
  if (j.kind === 'sort') return `${plural(r.photos, 'photo')} sorted · ${plural(r.sets, 'set')} of similar shots${r.in_parks ? ` · ${r.in_parks} files in national parks or NPS sites` : ''}`;
  if (j.kind === 'clip') return `Saved ${r.seconds} s to ${r.path}`;
  if (j.kind === 'photos') return `${plural(r.exported, 'photo')} exported${r.errors?.length ? `, ${r.errors.length} could not be written` : ''}${r.folder ? ` to ${r.folder}` : ''}`;
  if (j.kind === 'style') return `${plural(r.studied, 'video')} studied${r.unchanged ? `, ${r.unchanged} already known` : ''}${r.errors ? `, ${r.errors} could not be read` : ''}. Your style is updated`;
  if (j.kind === 'story') return `Video saved · ${fmtDur(r.duration)} · ${plural(r.clips, 'clip')}${r.skipped?.length ? ` · ${r.skipped.length} unreadable` : ''}`;
  if (j.kind === 'site') return `Site built with ${plural(r.posts, 'post')}${r.removed ? `, ${r.removed} old files removed` : ''}. Open Preview to see it`;
  if (j.kind === 'touchup') return `${plural(r.touched, 'photo')} touched up · ${r.ready} pass the stock checklist${r.left_alone ? ` · ${r.left_alone} with your own edits left alone` : ''}`;
  if (j.kind === 'compose') return `“${r.title}” is in your music library · ${fmtDur(r.duration)} · ${r.bpm} BPM · ${r.key}`;
  if (j.kind === 'lookover') return `Content search has looked at ${plural(r.indexed, 'more item')}`;
  if (j.kind === 'import') return `${r.imported} new files imported and analyzed${r.skipped ? `, ${r.skipped} already in the library` : ''}${r.outside ? `, ${r.outside} outside the time you chose` : ''}`;
  return j.message;
}

// ------------------------------------------------------------ review
async function loadClips() {
  const withClips = state.shoots.filter((s) => s.clips > 0);
  if (state.shootId !== 'all' && !withClips.some((s) => s.id === state.shootId)) state.shootId = withClips[0]?.id || null;
  if (!state.shootId) { state.clips = []; return; }
  state.clips = state.shootId === 'all' ? await api('/clips/videos') : (await api(`/shoots/${state.shootId}/clips`)).filter((c) => c.kind === 'video');
}
const inRange = (c, r) => { if (!r) return true; const t = Date.parse(c.recorded_at) / 1000; return t >= r.a && t <= r.b; };
const visible = () => state.clips.filter((c) => (state.filter === 'all' || c.final === state.filter) && inRange(c, state.rrange));

// A strip of bars, one per stretch of time, that you drag across to keep only what was shot in that stretch.
// times: seconds since 1970. range: {a, b} in seconds or null. onPick(range or null) is called when a drag ends.
const tlStart = {};   // a start that was clicked and is waiting for its end, per strip
function timeStrip(el, times, range, onPick, what = 'photo') {
  if (!el) return;
  const ts = times.filter(Number.isFinite).sort((x, y) => x - y);
  if (ts.length < 2 || ts[ts.length - 1] - ts[0] < 60) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  const t0 = ts[0], t1 = ts[ts.length - 1], span = t1 - t0, N = 72, fine = span < 3 * 86400;
  const bars = new Array(N).fill(0);
  ts.forEach((t) => bars[Math.min(N - 1, Math.floor(((t - t0) / span) * N))]++);
  const top = Math.max(...bars);
  const when = (t) => { const d = new Date(t * 1000); const day = d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }); return fine ? `${day}, ${d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}` : day; };
  const inside = (r) => ts.filter((t) => t >= r.a && t <= r.b).length;
  // the date boxes: whole days for a long stretch, day and time for a short one
  const pad = (n) => String(n).padStart(2, '0');
  const box = (t) => { const d = new Date(t * 1000); const day = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; return fine ? `${day}T${pad(d.getHours())}:${pad(d.getMinutes())}` : day; };
  const unbox = (v, end) => { if (!v) return null; const d = new Date(fine ? v : `${v}T${end ? '23:59:59' : '00:00:00'}`); return Number.isNaN(+d) ? null : Math.floor(d / 1000) + (fine && end ? 59 : 0); };
  const kind = fine ? 'datetime-local' : 'date';
  el.innerHTML = `<div class="tl-top"><span class="dim">When</span><span class="tl-say" aria-live="polite"></span>
      <label class="tl-date">From<input class="input sm" type="${kind}" data-tl="a" min="${box(t0)}" max="${box(t1)}"></label>
      <label class="tl-date">To<input class="input sm" type="${kind}" data-tl="b" min="${box(t0)}" max="${box(t1)}"></label>
      <button class="btn ghost sm tl-clear">Whole range</button></div>
    <div class="tl-track" tabindex="0" role="group" aria-label="Time range. Drag either bracket, drag across the bars, or click where it should start and then where it should end. Arrow keys move the end, Shift and arrow keys the start, Escape shows everything."><div class="tl-bars">${bars.map((b) => `<i style="height:${b ? Math.max(8, Math.round((b / top) * 100)) : 0}%"></i>`).join('')}</div><div class="tl-sel"></div><div class="tl-mark" hidden></div><button class="tl-h l" data-edge="a" aria-label="Start of the range" tabindex="-1"></button><button class="tl-h r" data-edge="b" aria-label="End of the range" tabindex="-1"></button></div>
    <div class="tl-ends"><span>${when(t0)}</span><span>${when(t1)}</span></div>`;
  const track = $('.tl-track', el), sel = $('.tl-sel', el), say = $('.tl-say', el), clear = $('.tl-clear', el), mark = $('.tl-mark', el);
  const hA = $('.tl-h.l', el), hB = $('.tl-h.r', el), inA = $('[data-tl="a"]', el), inB = $('[data-tl="b"]', el);
  const x = (t) => `${((Math.min(t1, Math.max(t0, t)) - t0) / span) * 100}%`;
  const show = (r, hint) => {
    const s = r || { a: t0, b: t1 };
    sel.style.left = hA.style.left = x(s.a); sel.style.width = `${((Math.min(t1, s.b) - Math.max(t0, s.a)) / span) * 100}%`; hB.style.left = x(s.b);
    sel.classList.toggle('all', !r); clear.disabled = !r;
    if (document.activeElement !== inA) inA.value = box(Math.max(t0, s.a));
    if (document.activeElement !== inB) inB.value = box(Math.min(t1, s.b));
    say.textContent = hint || (r ? `${when(s.a)} to ${when(s.b)} · ${plural(inside(r), what)}` : `Everything · ${plural(ts.length, what)}. Drag a bracket in, or click a start and then an end.`);
  };
  // a choice that reaches both ends is "everything"; an empty one is refused
  const pick = (r) => {
    delete tlStart[el.id];
    if (!r) return onPick(null);
    r = { a: Math.floor(Math.max(t0, Math.min(r.a, r.b))), b: Math.ceil(Math.min(t1, Math.max(r.a, r.b))) };
    if (r.a <= t0 && r.b >= t1) return onPick(null);
    if (!inside(r)) { toast(`No ${what}s in that stretch`); show(range); return; }
    onPick(r);
  };
  const pending = () => { const s = tlStart[el.id]; mark.hidden = s == null; if (s != null) { mark.style.left = x(s); show(range, `Starts ${when(s)}. Now click where it should end (Escape to cancel).`); } };
  show(range); pending();
  const at = (e) => { const b = track.getBoundingClientRect(); return t0 + Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)) * span; };
  let drag = null;   // {edge} while a bracket moves, {from, x0, moved} while dragging across the bars
  track.onpointerdown = (e) => {
    if (e.button) return;
    const edge = e.target.dataset?.edge;
    drag = edge ? { edge, cur: range ? { ...range } : { a: t0, b: t1 } } : { from: at(e), x0: e.clientX, moved: false };
    track.setPointerCapture(e.pointerId); e.preventDefault(); track.focus();
  };
  track.onpointermove = (e) => {
    if (!drag) return;
    const t = at(e);
    if (drag.edge) { const min = span / 200; if (drag.edge === 'a') drag.cur.a = Math.min(t, drag.cur.b - min); else drag.cur.b = Math.max(t, drag.cur.a + min); show(drag.cur); return; }
    if (Math.abs(e.clientX - drag.x0) > 4) drag.moved = true;
    if (drag.moved) { mark.hidden = true; show({ a: Math.min(drag.from, t), b: Math.max(drag.from, t) }); }
  };
  track.onpointerup = (e) => {
    if (!drag) return;
    const d = drag, t = at(e); drag = null;
    if (d.edge) return pick(d.cur);
    if (d.moved) return pick({ a: d.from, b: t });
    if (tlStart[el.id] == null) { tlStart[el.id] = t; pending(); return; }   // first click: the start
    pick({ a: tlStart[el.id], b: t });                                          // second click: the end
  };
  track.onpointercancel = () => { drag = null; show(range); pending(); };
  track.onkeydown = (e) => {
    const step = span / N;
    if (e.key === 'Escape') { if (tlStart[el.id] != null) { e.stopPropagation(); delete tlStart[el.id]; show(range); pending(); } else if (range) { e.stopPropagation(); pick(null); } return; }
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    e.preventDefault(); e.stopPropagation();
    const r = range ? { ...range } : { a: t0, b: t1 }, dlt = e.key === 'ArrowLeft' ? -step : step;
    if (e.shiftKey) r.a = Math.min(r.b - step, Math.max(t0, r.a + dlt)); else r.b = Math.max(r.a + step, Math.min(t1, r.b + dlt));
    tlStart['focus:' + el.id] = true; pick(r);
  };
  const typed = () => { const a = unbox(inA.value, false), b = unbox(inB.value, true); if (a == null || b == null) return; if (a > b) { toast('The start is after the end'); show(range); return; } pick({ a, b }); };
  inA.onchange = typed; inB.onchange = typed;
  clear.onclick = () => pick(null);
  if (tlStart['focus:' + el.id]) { delete tlStart['focus:' + el.id]; track.focus(); }
}

// The shoot menu: years and their months; a month opens its weeks and days. Pick a month, a week, or one shoot.
// onPick({ shoot: id }) or onPick({ all: true, range: {a, b} | null, label })
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const monthSpan = (y, m) => ({ a: Math.floor(new Date(y, m, 1) / 1000), b: Math.floor(new Date(y, m + 1, 1) / 1000) - 1 });
const monthName = (y, m) => new Date(y, m, 1).toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
function latestMonth(shoots) {
  const d = shoots.map((s) => new Date(s.started_at)).filter((x) => !Number.isNaN(+x)).sort((x, y) => y - x)[0];
  return d ? { all: true, range: monthSpan(d.getFullYear(), d.getMonth()), label: monthName(d.getFullYear(), d.getMonth()) } : null;
}
function shootMenu(el, shoots, key, cur, onPick, words = ['All shoots', 'clip']) {
  if (!el) return;
  const items = shoots.map((s) => ({ s, d: new Date(s.started_at) })).filter((x) => !Number.isNaN(+x.d)).sort((x, y) => y.d - x.d);
  const years = new Map();
  for (const it of items) { const y = it.d.getFullYear(); if (!years.has(y)) years.set(y, new Map()); const ms = years.get(y); if (!ms.has(it.d.getMonth())) ms.set(it.d.getMonth(), []); ms.get(it.d.getMonth()).push(it); }
  const total = shoots.reduce((a, s) => a + (s[key] || 0), 0);
  const latest = latestMonth(shoots);
  el.classList.add('sp');
  el.innerHTML = `<button class="input sp-btn" aria-haspopup="true" aria-expanded="false"><span>${esc(cur.label)}</span><span aria-hidden="true">▾</span></button>
    <div class="sp-pop panel" hidden><div class="sp-main">
      <div style="display:flex;gap:6px;flex-wrap:wrap"><button class="chip ${cur.id === 'all' && !cur.ranged ? 'on' : ''}" data-all>${words[0]} <b>${total}</b></button>${latest ? `<button class="chip" data-latest>Latest month · ${esc(latest.label)}</button>` : ''}</div>
      ${[...years].map(([y, ms]) => `<div class="sp-year"><b class="mono">${y}</b><div class="sp-months">${MONTHS.map((n, m) => { const list = ms.get(m); return `<button class="chip" data-ym="${y}-${m}" ${list ? '' : 'disabled'} title="${list ? `${plural(list.length, 'shoot')}, ${plural(list.reduce((a, x) => a + (x.s[key] || 0), 0), words[1])}` : 'Nothing shot'}">${n}${list ? ` <b>${list.length}</b>` : ''}</button>`; }).join('')}</div></div>`).join('')}
      <span class="dim" style="font-size:12px">Click a month for everything shot in it. Point at a month to choose a week or one day’s shoot.</span>
    </div><div class="sp-side" hidden></div></div>`;
  const btn = $('.sp-btn', el), pop = $('.sp-pop', el), side = $('.sp-side', el);
  const close = () => { pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); removeEventListener('pointerdown', away, true); removeEventListener('keydown', esc2, true); };
  const away = (e) => { if (!el.contains(e.target)) close(); };
  const esc2 = (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); btn.focus(); } };
  const pick = (v) => { close(); onPick(v); };
  // keep the menu inside the page: it opens under the button and is pushed back in from either edge
  const place = () => {
    pop.style.left = '0px'; pop.style.right = 'auto';
    const m = $('#main').getBoundingClientRect(), r = pop.getBoundingClientRect();
    const over = r.right - (m.right - 12);
    if (over > 0) pop.style.left = `${-Math.min(over, r.left - m.left - 12)}px`;
  };
  btn.onclick = () => { if (!pop.hidden) return close(); pop.hidden = false; place(); btn.setAttribute('aria-expanded', 'true'); addEventListener('pointerdown', away, true); addEventListener('keydown', esc2, true); };
  $('[data-all]', el).onclick = () => pick({ all: true, range: null, label: words[0] });
  if (latest) $('[data-latest]', el).onclick = () => pick(latest);
  const day = (d) => d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  const open = (y, m) => {
    const list = [...years.get(y).get(m)].sort((a, b) => a.d - b.d);
    const weeks = new Map();   // weeks start on Monday
    for (const it of list) { const w = new Date(it.d.getFullYear(), it.d.getMonth(), it.d.getDate() - ((it.d.getDay() + 6) % 7)); if (!weeks.has(+w)) weeks.set(+w, []); weeks.get(+w).push(it); }
    $$('[data-ym]', el).forEach((b) => b.classList.toggle('on', b.dataset.ym === `${y}-${m}`));
    side.hidden = false;
    side.innerHTML = `<button class="sp-head" data-month><b>${esc(monthName(y, m))}</b><span class="dim">all ${plural(list.length, 'shoot')} ›</span></button>
      ${[...weeks].map(([w, its]) => `<div class="sp-week"><button class="sp-wk" data-week="${w}"><span>Week of ${new Date(w).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</span><span class="dim">${plural(its.length, 'shoot')} ›</span></button>
        ${its.map((it) => `<button class="sp-day ${cur.id === it.s.id ? 'on' : ''}" data-sid="${it.s.id}"><span class="mono dim">${esc(day(it.d))}</span><span class="sp-nm">${esc(it.s.name)}</span><span class="mono dim">${it.s[key] || 0}</span></button>`).join('')}</div>`).join('')}`;
    $('[data-month]', side).onclick = () => pick({ all: true, range: monthSpan(y, m), label: monthName(y, m) });
    $$('[data-week]', side).forEach((b) => (b.onclick = () => { const w = new Date(+b.dataset.week); const a = Math.floor(w / 1000); pick({ all: true, range: { a, b: a + 7 * 86400 - 1 }, label: `Week of ${w.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}` }); }));
    $$('[data-sid]', side).forEach((b) => (b.onclick = () => pick({ shoot: +b.dataset.sid })));
    if (!pop.hidden) place();
  };
  $$('[data-ym]:not([disabled])', el).forEach((b) => {
    const [y, m] = b.dataset.ym.split('-').map(Number);
    b.onmouseenter = () => open(y, m); b.onfocus = () => open(y, m);
    b.onclick = () => pick({ all: true, range: monthSpan(y, m), label: monthName(y, m) });
  });
  if (typeof cur.id === 'number') { const it = items.find((x) => x.s.id === cur.id); if (it) open(it.d.getFullYear(), it.d.getMonth()); }
}
const sameRange = (r, l) => !!(r && l && r.a === l.a && r.b === l.b);

render.review = async () => {
  const v = $('#v-review');
  if (!state.rFirst && state.shoots.length) {   // first visit with no shoot chosen: the latest month that has clips
    state.rFirst = true;
    const m = state.shootId == null && latestMonth(state.shoots.filter((s) => s.clips > 0));
    if (m) { state.shootId = 'all'; state.rrangeFor = 'all'; state.rrange = m.range; state.rlabel = { ...m.range, text: m.label }; }
  }
  if (!state.shoots.length) {
    v.innerHTML = `<div class="head"><div class="t"><h1>Review clips</h1></div></div><div class="empty"><b>Nothing to review yet</b><span>Import a card or folder from the Studio screen first.</span><a class="btn primary" href="#studio">Go to Studio</a></div>`;
    return;
  }
  await loadClips();
  const every = state.shootId === 'all';
  const withClips = state.shoots.filter((s) => s.clips > 0);
  if (!withClips.length) {
    v.innerHTML = `<div class="head"><div class="t"><h1>Review clips</h1></div></div><div class="empty"><b>No video clips yet</b><span>Your shoots so far hold photos only. They are on the Photos screen.</span><a class="btn primary" href="#photos">Go to Photos</a></div>`;
    return;
  }
  const shoot = every ? { id: 'all', name: 'All shoots', started_at: null, lat: null, cameras: [...new Set(withClips.flatMap((s) => s.cameras))].slice(0, 4) }
    : state.shoots.find((s) => s.id === state.shootId) || withClips[0];
  if (state.rrangeFor !== state.shootId) { state.rrange = null; state.rrangeFor = state.shootId; }
  const inTime = state.clips.filter((c) => inRange(c, state.rrange));
  const n = (f) => inTime.filter((c) => c.final === f).length;
  const list = visible();
  state.sel = Math.min(state.sel, Math.max(0, list.length - 1));
  v.innerHTML = `
    <div class="head">
      <div class="t"><span class="eyebrow">${every ? plural(withClips.length, 'shoot') : fmtDate(shoot.started_at)} · ${esc(shoot.cameras.join(' + '))}${shoot.lat != null ? ' · ' + coord(shoot.lat, shoot.lon) : ''}</span>
        <h1 id="shootName" ${every ? '' : 'title="Click to rename" style="cursor:text"'}>${esc(shoot.name)}</h1></div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <div id="shootSel"></div>
        <div class="seg" id="filters">
          <button data-f="all" class="${state.filter === 'all' ? 'on' : ''}">All <span class="mono dim">${inTime.length}</span></button>
          <button data-f="keep" class="${state.filter === 'keep' ? 'on' : ''}">Keepers <span class="mono dim">${n('keep')}</span></button>
          <button data-f="review" class="${state.filter === 'review' ? 'on' : ''}">Close calls <span class="mono dim">${n('review')}</span></button>
          <button data-f="reject" class="${state.filter === 'reject' ? 'on' : ''}">Rejected <span class="mono dim">${n('reject')}</span></button>
        </div>
      </div>
    </div>
    <div class="ai-note">${ICON.spark}<span>Every clip was scored on focus, steadiness and light, and its framing was read for composition. ${n('keep') === 1 ? '1 looks like a keeper' : n('keep') + ' look like keepers'} and ${n('reject')} ${n('reject') === 1 ? 'was' : 'were'} rejected (shaky, soft, accidental or a weaker duplicate). ${n('review') ? `Check the ${plural(n('review'), 'close call')} and override` : 'Override'} anything you disagree with.
      <span class="keys" style="margin-left:6px"><span><kbd>K</kbd> keep</span><span><kbd>X</kbd> reject</span><span><kbd>U</kbd> undo</span><span><kbd>←</kbd><kbd>→</kbd> move</span><span><kbd>Space</kbd> play best moment</span></span></span></div>
    <div class="tl" id="rTime" hidden></div>
    <div class="split"><div class="clips" id="clipGrid"></div><aside class="panel pad detail" id="clipDetail"></aside></div>`;
  timeStrip($('#rTime'), state.clips.map((c) => Date.parse(c.recorded_at) / 1000), state.rrange, (r) => { state.rrange = r; state.sel = 0; render.review(); }, 'clip');
  shootMenu($('#shootSel'), withClips, 'clips', { id: shoot.id, ranged: !!state.rrange, label: !every ? shoot.name : sameRange(state.rrange, state.rlabel) ? state.rlabel.text : state.rrange ? 'All shoots · chosen time' : 'All shoots' }, (p) => {
    state.sel = 0;
    if (p.shoot) { location.hash = 'review/' + p.shoot; return; }
    state.shootId = 'all'; state.rrangeFor = 'all'; state.rrange = p.range; state.rlabel = p.range && { ...p.range, text: p.label }; state.shown = PAGE;
    if (location.hash === '#review/all') render.review(); else location.hash = 'review/all';
  });
  $$('#filters button').forEach((b) => (b.onclick = () => { state.filter = b.dataset.f; state.sel = 0; render.review(); }));
  if (!every) $('#shootName').onclick = () => renameShoot(shoot);
  drawClips();
};

function renameShoot(shoot) {
  const h = $('#shootName');
  const input = document.createElement('input');
  input.className = 'input'; input.value = shoot.name; input.style.fontSize = '22px'; input.setAttribute('aria-label', 'Shoot name');
  h.replaceWith(input); input.focus(); input.select();
  const save = async () => { const name = input.value.trim(); if (name && name !== shoot.name) { await api(`/shoots/${shoot.id}`, { method: 'PATCH', body: { name } }); await refreshShoots(); toast('Shoot renamed'); } render.review(); };
  input.onkeydown = (e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') render.review(); };
  input.onblur = save;
}

// ---- a clip's good moments: the app's, and the ones you drag in yourself
async function momentEditor(host, id, vid) {
  let d;
  try { d = await api(`/clips/${id}/moments`); } catch { host.innerHTML = ''; return; }
  if (!host.isConnected) return;
  const dur = d.duration || 1, f = (t) => fmtDur(t);
  let playTo = null;
  const draw = () => {
    const win = (m, cls, i) => `<div class="win ${cls}" data-win="${m[0]},${m[1]}" style="left:${pct((m[0] / dur) * 100)};width:${pct(((m[1] - m[0]) / dur) * 100)}" title="${cls === 'mine' ? 'Your moment' : cls === 'auto' ? 'Another good moment' : 'Best moment'} · ${f(m[0])}–${f(m[1])} · click to play">${cls === 'mine' ? `<button class="mom-x" data-unmom="${i}" title="Remove this moment" aria-label="Remove this moment">×</button>` : ''}</div>`;
    host.innerHTML = `<div class="stack" style="gap:6px"><div class="row-sw"><span class="eyebrow">Good moments${d.best ? ` · best ${f(d.best[0])}–${f(d.best[1])}` : ''}</span>${d.best ? '<button class="btn sm" data-playbest>▶ Play the best</button>' : ''}</div>
      <div class="moment mom" data-strip title="Drag across to mark a moment of your own. Click to jump."><div class="q">${(d.quality_curve || []).map((x) => `<i style="height:${Math.max(4, x * 100)}%"></i>`).join('')}</div>
        ${d.auto.map((m) => win(m, 'auto')).join('')}${d.best ? win(d.best, 'best') : ''}${d.mine.map((m, i) => win(m, 'mine', i)).join('')}<div class="win new" data-new hidden></div><div class="head-pos" data-head style="left:0"></div></div>
      ${d.mine.map((m, i) => `<div class="mom-row"><span class="mono">${f(m[0])}–${f(m[1])}</span><label class="dim">Speed <select class="input sm" data-momspeed="${i}" style="width:auto">${[[0.25, 'Slow motion, quarter speed'], [0.5, 'Slow motion, half speed'], [1, 'As filmed'], [2, 'Double speed'], [4, 'Four times']].map(([v, l]) => `<option value="${v}" ${(m[2] || 1) === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>${(m[2] || 1) < 1 && d.fps && d.fps * (m[2] || 1) < 24 ? `<span class="dim">Filmed at ${Math.round(d.fps)} frames a second, so this will look stepped; half speed needs 50 or more.</span>` : ''}<button class="btn ghost sm" data-unmom="${i}">Remove</button></div>`).join('')}
      <span class="dim" style="font-size:12px">${d.mine.length ? `${plural(d.mine.length, 'moment')} of your own: videos take ${d.mine.length === 1 ? 'it' : 'these'} first.` : 'Drag across the strip to mark a moment of your own. Videos take yours first.'}${d.auto.length ? ` ${plural(d.auto.length, 'other good stretch', 'other good stretches')} found (lighter): used when a video needs more from this clip.` : ''}${d.slow ? ` ${esc(d.slow)}.` : ''}</span></div>`;
    const strip = $('[data-strip]', host), at = (e) => { const r = strip.getBoundingClientRect(); return Math.max(0, Math.min(dur, ((e.clientX - r.left) / r.width) * dur)); };
    const save = async (ms) => { try { d = await api(`/clips/${id}/moments`, { method: 'PUT', body: { moments: ms } }); draw(); } catch (e) { toast(e.message); } };
    let drag = null;
    strip.onpointerdown = (e) => { if (e.button || e.target.closest('[data-unmom]')) return; drag = { a: at(e), b: at(e), on: e.target.closest('[data-win]') }; strip.setPointerCapture(e.pointerId); };
    strip.onpointermove = (e) => { if (!drag) return; drag.b = at(e); const a = Math.min(drag.a, drag.b), b = Math.max(drag.a, drag.b), n = $('[data-new]', host); if (b - a >= 0.3) { n.hidden = false; n.style.left = pct((a / dur) * 100); n.style.width = pct(((b - a) / dur) * 100); } };
    strip.onpointerup = (e) => {
      if (!drag) return;
      const a = Math.min(drag.a, drag.b), b = Math.max(drag.a, drag.b), on = drag.on; drag = null;
      if (b - a >= 0.5) { save([...d.mine, [a, b, 1]]); return; }
      if (!vid) return;
      if (on) { const [x, y] = on.dataset.win.split(',').map(Number); vid.currentTime = x; playTo = y; } else { vid.currentTime = at(e); playTo = null; }
      vid.play().catch(() => {});
    };
    $$('[data-momspeed]', host).forEach((x) => (x.onchange = () => save(d.mine.map((m, i) => (i === +x.dataset.momspeed ? [m[0], m[1], +x.value] : m)))));
    $$('[data-unmom]', host).forEach((x) => (x.onclick = (e) => { e.stopPropagation(); save(d.mine.filter((_, i) => i !== +x.dataset.unmom)); }));
    if ($('[data-playbest]', host)) $('[data-playbest]', host).onclick = () => { if (!vid) return; vid.currentTime = d.best[0]; playTo = d.best[1]; vid.play().catch(() => {}); };
  };
  draw();
  if (vid) vid.addEventListener('timeupdate', () => { const h = $('[data-head]', host); if (h) h.style.left = pct((vid.currentTime / dur) * 100); if (playTo != null && vid.currentTime >= playTo) { vid.pause(); playTo = null; } });
}
function momentDialog(id) {
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="Good moments of this clip" style="max-width:760px">
    <div class="frame vf"><video preload="metadata" playsinline controls src="/api/clips/${id}/video" poster="/api/clips/${id}/thumb"></video></div>
    <div data-mom><span class="dim">Loading…</span></div>
    <div style="display:flex;justify-content:flex-end"><button class="btn" data-no>Done</button></div></div>`;
  document.body.append(bg);
  const close = () => bg.remove();
  $('[data-no]', bg).onclick = close;
  bg.onclick = (e) => { if (e.target === bg) close(); };
  momentEditor($('[data-mom]', bg), id, $('video', bg));
}
window.momentDialog = momentDialog;

// ---- selecting many cards: Shift-click takes everything in between, Ctrl-click adds or removes one, dragging paints
function cardSelect(grid, list, marks, getSel, setSel, redraw) {
  const tiles = $$('.clip', grid);
  let paint = null, skip = false;
  const end = () => { removeEventListener('pointerup', end); const p = paint; paint = null; if (p?.moved) { skip = true; setTimeout(() => (skip = false), 0); redraw(); } };
  tiles.forEach((b) => {
    const i = +b.dataset.i;
    b.classList.toggle('marked', marks.has(list[i]?.id));
    b.onpointerdown = (ev) => { if (ev.button || ev.pointerType === 'touch' || ev.shiftKey || ev.ctrlKey || ev.metaKey) return; paint = { from: i, moved: false }; addEventListener('pointerup', end); };
    b.onpointerenter = (ev) => {
      if (!paint || !(ev.buttons & 1) || i === paint.from) return;
      if (!paint.moved) { paint.moved = true; marks.clear(); }
      marks.clear();
      for (let k = Math.min(paint.from, i); k <= Math.max(paint.from, i); k++) marks.add(list[k].id);
      tiles.forEach((t) => t.classList.toggle('marked', marks.has(list[+t.dataset.i]?.id)));
    };
    b.ondragstart = (ev) => ev.preventDefault();
    b.onclick = (ev) => {
      if (skip) return;
      const sel = getSel();
      if (ev.shiftKey) {
        if (!ev.ctrlKey && !ev.metaKey) marks.clear();
        for (let k = Math.min(sel, i); k <= Math.max(sel, i); k++) marks.add(list[k].id);
      } else if (ev.ctrlKey || ev.metaKey) {
        if (!marks.size && list[sel] && sel !== i) marks.add(list[sel].id);
        marks.has(list[i].id) ? marks.delete(list[i].id) : marks.add(list[i].id);
        setSel(i);
      } else { marks.clear(); setSel(i); }
      redraw();
    };
  });
}
function bulkBar(grid, marks, what, acts) {
  if (marks.size < 2) return;
  const bar = document.createElement('div');
  bar.className = 'bulk';
  bar.innerHTML = `<b>${marks.size} ${what} selected</b>${acts.map(([l, , cls], k) => `<button class="btn sm ${cls || ''}" data-k="${k}">${l}</button>`).join('')}<span class="dim" style="font-size:12px">Shift-click takes everything in between · Ctrl-click adds or removes one · drag across to select</span>`;
  grid.prepend(bar);
  $$('[data-k]', bar).forEach((b) => (b.onclick = () => acts[+b.dataset.k][1]()));
}
// Copies of the chosen files, as they are, in one zip. The originals are only read.
async function bulkZip(marks, what, how = 'zip') {
  const ids = [...marks];
  const zip = how !== 'files';
  const name = prompt(`A name for the ${zip ? 'zip' : 'new folder'} of these ${plural(ids.length, what)} (leave empty for today’s date):`, '');
  if (name === null) return;
  const folder = await pickFolder(zip ? 'Where should the zip be saved?' : 'Where should the folder of copies go?', 'Any folder except the ones your footage was indexed from. Cancel saves it in the Exports folder inside your Stories folder.', localStorage.getItem('iss.zipFolder') || '');
  if (folder) localStorage.setItem('iss.zipFolder', folder);
  try { await api('/clips/zip', { method: 'POST', body: { ids, name, folder: folder || null, how: zip ? 'zip' : 'files' } }); toast(`Copying ${plural(ids.length, what)} into ${zip ? 'a zip' : 'a new folder'} in ${folder || 'the Exports folder of your Stories folder'}. The folder opens when it is done; the originals are not touched.`); pollJobs(true); }
  catch (e) { toast(e.message); }
}
async function bulkVerdict(marks, list, verdict, redraw) {
  const ids = [...marks];
  try { await api('/clips/verdicts', { method: 'POST', body: { ids, verdict } }); } catch (e) { toast(e.message); return; }
  for (const c of list) if (marks.has(c.id)) { c.user_verdict = verdict; c.final = verdict || c.verdict; }
  toast(`${ids.length} ${verdict === 'keep' ? 'kept' : verdict === 'reject' ? 'rejected' : 'back to the engine’s call'}`);
  redraw(); refreshShoots();
}
async function bulkVideo(marks, title) {
  try { await api('/find/story', { method: 'POST', body: { ids: [...marks], title } }); toast('Making a video from the selected ones. It appears on the Videos screen when it is done.'); pollJobs(true); } catch (e) { toast(e.message); }
}

const PAGE = 240;  // clips drawn at a time, so a big library stays quick
const SONGS_PAGE = 100;  // songs drawn at a time: each row carries its sections, marks and menus
function drawClips() {
  const all = visible();
  state.shown = Math.max(state.shown || PAGE, Math.ceil((state.sel + 1) / PAGE) * PAGE);
  const list = all.slice(0, state.shown);
  $('#clipGrid').innerHTML = list.map((c, i) => {
    const mark = c.final === 'keep' ? '✓' : c.final === 'reject' ? '✕' : '?';
    return `<button class="clip ${i === state.sel ? 'sel' : ''} ${c.final === 'reject' ? 'rejected' : ''}" data-i="${i}">
      ${c.status === 'analyzed' ? `<span class="verdict ${c.final} ${c.user_verdict ? 'mine' : ''}" title="${c.user_verdict ? 'Your call' : 'Engine call'}">${mark}</span>` : ''}
      <div class="frame">${c.thumb ? `<img src="/api/clips/${c.id}/thumb" alt="" loading="lazy">` : `<div class="ph">${c.status === 'error' ? 'Could not analyze' : 'Analyzing…'}</div>`}
        <span class="badge b-bl">${fmtDur(c.duration)}</span><span class="badge b-tl">${esc((c.camera || '').replace('Sony ', '').replace('DJI ', ''))}</span>${tierBadge(c)}</div>
      <div class="ln"><span class="mono" style="font-size:11.5px">${esc(c.src_name)}</span>${c.score != null ? `<span class="score ${scoreCls(c.score)}">${c.score}</span>` : ''}</div>
      <div class="why">${state.shootId === 'all' && c.shoot_name ? `<span class="dim">${esc(c.shoot_name)} · </span>` : ''}${esc((c.reasons || [])[0] || c.error || '')}</div></button>`;
  }).join('') + (all.length > list.length ? `<button class="btn" id="moreClips" style="grid-column:1/-1">Show ${Math.min(PAGE, all.length - list.length)} more (${all.length - list.length} not shown)</button>` : '') || '<p class="muted">No clips in this group.</p>';
  state.marked ||= new Set();
  cardSelect($('#clipGrid'), list, state.marked, () => state.sel, (i) => { state.sel = i; }, drawClips);
  bulkBar($('#clipGrid'), state.marked, 'clips', [
    ['✓ Keep all', () => bulkVerdict(state.marked, all, 'keep', drawClips), 'primary'], ['✕ Reject all', () => bulkVerdict(state.marked, all, 'reject', drawClips)],
    ['Engine’s call', () => bulkVerdict(state.marked, all, null, drawClips), 'ghost'], ['Make a video from these', () => bulkVideo(state.marked, 'Selected clips')], ['Export as a zip', () => bulkZip(state.marked, 'clip', 'zip')], ['Export the files', () => bulkZip(state.marked, 'clip', 'files')],
    ...tierBulk(state.marked, all, drawClips), ['Clear', () => { state.marked.clear(); drawClips(); }, 'ghost']]);
  if ($('#moreClips')) $('#moreClips').onclick = () => { state.shown += PAGE; drawClips(); };
  drawDetail();
}

function drawDetail() {
  const el = $('#clipDetail');
  const c = visible()[state.sel];
  if (!c) { el.innerHTML = '<p class="muted">Select a clip.</p>'; return; }
  const m = c.metrics || {};
  const meta = c.meta || {};
  const bar = (label, val, warn = 75) => val == null ? '' : `<div class="bar-row ${val < 50 ? 'badv' : val < warn ? 'warn' : ''}"><span class="muted">${label}</span><div class="meter"><i style="width:${val}%"></i></div><span class="mono dim">${val}</span></div>`;
  const q = (m.quality_curve || []).map((x) => `<i style="height:${Math.max(4, x * 100)}%"></i>`).join('');
  const dur = c.duration || 1;
  const exposure = [meta.iso && `ISO ${meta.iso}`, meta.shutter, meta.aperture].filter(Boolean).join(' · ');
  el.innerHTML = `
    <div class="frame vf"><video id="vid" preload="metadata" playsinline controls poster="${c.thumb ? `/api/clips/${c.id}/thumb` : ''}" src="/api/clips/${c.id}/video"></video><span class="badge b-tl">${esc(c.color_profile || '')}</span></div>
    <div class="head"><div class="t"><b class="mono">${esc(c.src_name)}</b><span class="dim" style="font-size:12px"><button class="linkish" data-camfix="${c.id}" data-cam="${esc(c.camera)}" title="Wrong camera? Click to correct it">${esc(c.camera)}</button> · ${fmtTime(c.recorded_at)}</span>${c.lat != null ? `<span class="coord">${coord(c.lat, c.lon)}${meta.altitude_m ? ` · ${Math.round(meta.altitude_m)} m up` : ''}</span>` : ''}</div>
      ${c.score != null ? `<span class="score ${scoreCls(c.score)}" style="font-size:13px">${c.score}</span>` : ''}</div>
    ${(c.reasons || []).length ? `<p class="muted" style="font-size:13px">${esc(c.reasons.join('. '))}.</p>` : ''}
    ${c.status === 'analyzed' ? '<div id="momBox"></div>' : ''}
    <div class="bars">${bar('Steadiness', m.steady)}${bar('Focus', m.focus)}${bar('Light', m.light)}${bar('Composition', m.composition, 65)}</div>
    <dl class="kv">
      <dt>Format</dt><dd>${c.width ? `${c.width}×${c.height}` : '–'}${c.fps ? ` · ${c.fps}p` : ''}</dd>
      <dt>Codec</dt><dd>${esc(c.codec || '–')}${c.bit_depth ? ` · ${c.bit_depth}-bit` : ''}</dd>
      <dt>Color</dt><dd>${esc(c.color_profile || '–')}${meta.gamut ? ` · ${esc(meta.gamut)}` : ''}</dd>
      ${meta.lens ? `<dt>Lens</dt><dd>${esc(meta.lens)}</dd>` : ''}
      ${exposure ? `<dt>Exposure</dt><dd>${esc(exposure)}</dd>` : ''}
      <dt>Length</dt><dd>${fmtDur(c.duration)}</dd>
      ${c.similar_to ? `<dt>Duplicate of</dt><dd>${esc(state.clips.find((x) => x.id === c.similar_to)?.src_name || '#' + c.similar_to)}</dd>` : ''}
    </dl>
    ${tierBlock(c)}
    <div style="display:flex;gap:8px"><button class="btn" style="flex:1;justify-content:center" id="dX">✕ Reject <kbd>X</kbd></button><button class="btn primary" style="flex:1;justify-content:center" id="dK">✓ Keep <kbd>K</kbd></button></div>
    <div class="row-sw"><button class="btn ghost sm" id="dU" ${c.user_verdict ? '' : 'disabled'}>Use the engine's call</button><button class="btn ghost sm" id="reveal">Show file</button></div>
    <div class="stack" style="gap:6px;border-top:1px solid var(--line);padding-top:10px"><span class="eyebrow">Export this clip</span>
      <div style="display:flex;gap:6px;flex-wrap:wrap"><select class="input sm" id="cxPart" aria-label="Which part" style="width:auto">${c.best_end ? '<option value="best">Best moment</option>' : ''}<option value="whole">Whole clip</option></select>
        <select class="input sm" id="cxShape" aria-label="Shape" style="width:auto">${[['16:9', 'Wide 16:9'], ['9:16', 'Vertical 9:16'], ['1:1', 'Square']].map(([k, l]) => `<option value="${k}" ${(state.cxShape || '16:9') === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <button class="btn sm primary" id="cxGo" ${c.status === 'analyzed' ? '' : 'disabled'}>Export</button></div>
      <span class="dim" id="cxOut" style="font-size:12px;overflow-wrap:anywhere">${state.cxBusy?.[c.id] ? 'Exporting…' : 'A new 1080p video file in Clips inside the folder your videos are saved to. The original is not changed.'}</span></div>`;
  state.cxDone ||= {}; state.cxBusy ||= {};
  const cxShown = (r) => { const o = $('#cxOut'); if (!o) return; o.innerHTML = `Saved ${r.seconds} s to <span class="mono">${esc(r.path)}</span> <button class="btn ghost sm" id="cxShow">Show file</button>`; $('#cxShow').onclick = () => api('/exports/reveal', { method: 'POST', body: { path: r.path } }).catch((err) => toast(err.message)); };
  if (state.cxDone[c.id]) cxShown(state.cxDone[c.id]);
  if (state.cxBusy[c.id]) $('#cxGo').disabled = true;
  $('#cxShape').onchange = (e) => { state.cxShape = e.target.value; };
  $('#cxGo').onclick = async (e) => {
    const btn = e.target, out = $('#cxOut'); btn.disabled = true; state.cxBusy[c.id] = true;
    const here = () => state.clips[0] && visible()[state.sel]?.id === c.id && $('#cxOut');   // still looking at this clip
    try {
      let j = await api(`/clips/${c.id}/export`, { method: 'POST', body: { part: $('#cxPart').value, aspect: $('#cxShape').value } });
      out.textContent = 'Exporting…'; pollJobs(true);
      while (!['done', 'error', 'cancelled', 'lost'].includes(j.status)) { await new Promise((r) => setTimeout(r, 700)); j = await api('/jobs/' + j.id); }
      delete state.cxBusy[c.id];
      if (j.status !== 'done') { toast(j.error || 'The export stopped before it finished.'); if (here()) { $('#cxOut').textContent = j.error || 'Stopped before it finished.'; $('#cxGo').disabled = false; } return; }
      state.cxDone[c.id] = j.result; toast('Clip exported');
      if (here()) { cxShown(j.result); $('#cxGo').disabled = false; }
    } catch (err) { delete state.cxBusy[c.id]; toast(err.message); if (btn.isConnected) btn.disabled = false; }
  };
  $$('#clipDetail [data-tier]').forEach((b) => (b.onclick = () => setTier(state.clips, [c.id], b.dataset.tier, drawClips)));
  $('#dK').onclick = () => setVerdict('keep');
  $('#dX').onclick = () => setVerdict('reject');
  $('#dU').onclick = () => setVerdict(null);
  $('#reveal').onclick = () => api(`/clips/${c.id}/reveal`, { method: 'POST' }).catch((e) => toast(e.message));
  const vid = $('#vid');
  vid.onerror = () => toast('This clip can’t play in the browser yet. Turn on preview files in Settings.');
  if ($('#momBox')) momentEditor($('#momBox'), c.id, vid);
  vid.addEventListener('timeupdate', () => { if (state.playing === c.id && vid.currentTime >= c.best_end) { vid.pause(); state.playing = null; } });
  if ($('#playBest')) {
    $('#playBest').onclick = () => playBest(c);
    $('#moment').onclick = (e) => { const r = e.currentTarget.getBoundingClientRect(); vid.currentTime = ((e.clientX - r.left) / r.width) * dur; vid.play().catch(() => {}); };
    vid.ontimeupdate = () => { $('#headPos').style.left = pct((vid.currentTime / dur) * 100); if (state.playing === c.id && vid.currentTime >= c.best_end) { vid.pause(); state.playing = null; } };
  }
}
function playBest(c) { const vid = $('#vid'); if (!vid) return; vid.currentTime = c.best_start || 0; state.playing = c.id; vid.play().catch(() => {}); }

async function setVerdict(verdict) {
  const list = visible();
  const c = list[state.sel];
  if (!c) return;
  if (state.marked?.size > 1) return bulkVerdict(state.marked, list, verdict, state.filter !== 'all' ? render.review : drawClips);
  await api(`/clips/${c.id}/verdict`, { method: 'POST', body: { verdict } });
  c.user_verdict = verdict; c.final = verdict || c.verdict;
  const next = list.findIndex((x, i) => i > state.sel && x.final === 'review');
  if (verdict && next > -1 && state.filter === 'all') state.sel = next;
  if (state.filter !== 'all') render.review(); else drawClips();
  refreshShoots();
}
addEventListener('keydown', (e) => {
  if (current() !== 'review' || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || $('.modal-bg')) return;
  const k = e.key.toLowerCase();
  if (tierKey(e, state.clips, visible()[state.sel], drawClips)) return;
  if (k === 'k') setVerdict('keep');
  else if (k === 'x') setVerdict('reject');
  else if (k === 'u') setVerdict(null);
  else if (e.key === 'ArrowRight') { state.sel = Math.min(visible().length - 1, state.sel + 1); drawClips(); }
  else if (e.key === 'ArrowLeft') { state.sel = Math.max(0, state.sel - 1); drawClips(); }
  else if (e.code === 'Space' && e.target.tagName !== 'VIDEO') { e.preventDefault(); const c = visible()[state.sel]; if (c) playBest(c); }
});

// ------------------------------------------------------------ tiers: portfolio, stock, social
// The app suggests a tier from its scores; your call (a solid badge) wins over the suggestion (a dashed one).
const TIERS = [['portfolio', 'Portfolio', 'Your best work. Kept off microstock and added to your portfolio site.'],
  ['stock', 'Stock', 'Good and generic. Exported with a title, keywords and an Adobe Stock CSV, ready to upload.'],
  ['social', 'Social', 'For posting, or a one-off: near-duplicates, shots with people, the rest.']];
const TIER_NAME = Object.fromEntries(TIERS.map(([k, l]) => [k, l]));
const tierBadge = (c) => c.tier ? `<span class="badge b-tier t-${c.tier} ${c.user_tier ? 'mine' : ''}" title="${c.user_tier ? 'Your call' : esc('Suggested. ' + ((c.tier_why || [])[0] || ''))}">${TIER_NAME[c.tier]}</span>` : '';
function tierBlock(c) {
  if (c.status !== 'analyzed') return '';
  const sug = c.tier_suggested;
  return `<div class="tier-box"><div class="row-sw"><span class="eyebrow">Tier</span><span class="dim" style="font-size:12px">${c.user_tier ? 'Your call' : sug ? 'Suggested, not confirmed' : ''}</span></div>
    <div class="seg tier-seg">${TIERS.map(([k, l, t], i) => `<button data-tier="${k}" class="${c.tier === k ? 'on' : ''}" title="${esc(t)}">${l} <kbd>${i + 1}</kbd></button>`).join('')}</div>
    <span class="dim" style="font-size:12px">${sug ? `Suggested: <b style="font-weight:500">${TIER_NAME[sug]}</b>. ${esc((c.tier_why || []).join(' '))}` : esc((c.tier_why || [])[0] || '')}</span>
    ${c.user_tier ? `<button class="btn ghost sm" data-tier="">Back to the suggestion <kbd>0</kbd></button>` : sug ? `<button class="btn ghost sm" data-tier="${sug}">Confirm ${TIER_NAME[sug]}</button>` : ''}
    ${c.tier_out?.stock ? `<span class="dim" style="font-size:12px">Exported to stock ${esc(fmtTime(c.tier_out.stock.at))}</span>` : ''}${c.tier_out?.portfolio ? `<span class="dim" style="font-size:12px">Exported to Portfolio ${esc(fmtTime(c.tier_out.portfolio.at))}${c.tier_out.portfolio.image ? ' and added to the site' : ''}</span>` : ''}</div>`;
}
async function setTier(list, ids, tier, redraw) {
  try { await api('/tiers/set', { method: 'POST', body: { ids, tier: tier || null } }); } catch (e) { toast(e.message); return; }
  for (const c of list) if (ids.includes(c.id)) { c.user_tier = tier || null; c.tier = tier || c.tier_suggested; }
  if (ids.length > 1) toast(`${ids.length} ${tier ? `set to ${TIER_NAME[tier]}` : 'back to the suggested tier'}`);
  redraw();
}
async function confirmTiers(list, ids, redraw) {
  try { const r = await api('/tiers/confirm', { method: 'POST', body: { ids } }); toast(`${r.confirmed} suggested ${r.confirmed === 1 ? 'tier' : 'tiers'} confirmed`); } catch (e) { toast(e.message); return; }
  for (const c of list) if (ids.includes(c.id) && !c.user_tier && c.tier_suggested) c.user_tier = c.tier_suggested;
  redraw();
}
async function tierExport(kind, ids, extra = {}) {
  try { await api(`/tiers/export-${kind}`, { method: 'POST', body: { ids, ...extra } }); toast(kind === 'stock' ? 'Exporting for stock. The folder is named in Activity when it is done. Nothing is uploaded.' : 'Exporting to Portfolio. Nothing is committed or published.'); pollJobs(true); return true; }
  catch (e) { toast(e.message); return false; }
}
const tierBulk = (marks, list, redraw) => [
  ...TIERS.map(([k, l]) => [l, () => setTier(list, [...marks], k, redraw)]), ['Confirm suggested tiers', () => confirmTiers(list, [...marks], redraw), 'ghost'],
  ['Export the Stock ones', () => tierExport('stock', [...marks])], ['Export the Portfolio ones', () => tierExport('portfolio', [...marks], { site: null })]];
function tierKey(e, list, c, redraw) {
  if (!c || !/^[0-3]$/.test(e.key) || c.status !== 'analyzed') return false;
  const tier = e.key === '0' ? null : TIERS[+e.key - 1][0];
  setTier(list, [c.id], tier, redraw);
  return true;
}

// ------------------------------------------------------------ photos
const EDIT0 = { auto: true, exposure: 0, contrast: 0, saturation: 0, warmth: 0, bw: false, crop: 'original', straighten: 0, denoise: 0, grade: 'none', grade_amount: 0.8 };
const CROPS = [['original', 'Original'], ['4:5', '4:5 Instagram portrait'], ['1:1', '1:1 square'], ['3:2', '3:2'], ['16:9', '16:9 wide'], ['9:16', '9:16 story']];
// RAW + JPEG: a camera set to both writes two files for each press. They are one photo (an edit, a Keep or a delete
// reaches both), shown once by its JPEG unless you ask for every file.
const RAW_EXT = new Set(['arw', 'dng', 'cr2', 'cr3', 'nef', 'raf', 'rw2', 'orf', 'srw', 'pef']);
const isRaw = (c) => RAW_EXT.has(c.ext);
const PFMT = [['', 'RAW and JPEG'], ['pair', 'Shot as RAW + JPEG'], ['raw-only', 'RAW only (no JPEG)'], ['jpeg-only', 'JPEG only (no RAW)'], ['raw', 'Every RAW file'], ['jpeg', 'Every JPEG file']];
const fmtOk = (c) => {
  const f = state.pfmt || '';
  if (!f) return !(c.fmt === 'pair' && isRaw(c));                 // each pair once, by its JPEG
  if (f === 'pair') return c.fmt === 'pair' && !isRaw(c);
  if (f === 'raw-only') return c.fmt === 'raw';
  if (f === 'jpeg-only') return c.fmt === 'jpeg';
  if (f === 'raw') return isRaw(c);
  if (f === 'jpeg') return c.fmt === 'jpeg' || (c.fmt === 'pair' && !isRaw(c));
  return true;
};
const devOk = (c, dev) => !dev || (dev.startsWith('kind:') ? c.device === dev.slice(5) : c.camera === dev);
// a dedicated camera first: until you choose, photos from one are shown when there are others too
function pDevDefault(list) {
  if (state.pdev !== undefined) return;
  const kinds = new Set(list.map((c) => c.device));
  state.pdev = kinds.has('camera') && kinds.size > 1 ? 'kind:camera' : null;
}
const pVisible = () => state.photos.filter((c) => (state.pfilter === 'all' || c.final === state.pfilter) && (!state.pset || c.set_id === state.pset)
  && devOk(c, state.pdev) && (!state.pext || c.ext === state.pext) && (!state.pnear || c.near === state.pnear) && fmtOk(c));
const tally = (list, key) => [...list.reduce((m, c) => (c[key] ? m.set(c[key], (m.get(c[key]) || 0) + 1) : m), new Map())].sort((a, b) => b[1] - a[1]);
let previewTimer = 0;

render.photos = async () => {
  const v = $('#v-photos');
  const shoots = state.shoots.filter((s) => s.photos);
  if (!shoots.length) {
    v.innerHTML = `<div class="head"><div class="t"><h1>Photos</h1></div></div><div class="empty"><b>No photos yet</b><span>Index a drive or import a card from the Studio screen. Photos are scored, sorted by genre and place, similar shots are grouped, and you can edit and export the keepers here.</span><a class="btn primary" href="#studio">Go to Studio</a></div>`;
    return;
  }
  if (!state.pFirst) {   // first visit with no shoot chosen: the latest month that has photos
    state.pFirst = true;
    const m = state.photoShoot == null && latestMonth(shoots);
    if (m) { state.photoShoot = 'all'; state.prangeFor = 'all'; state.prange = m.range; state.plabel = { ...m.range, text: m.label }; }
  }
  const all = state.photoShoot === 'all';
  const shoot = all ? null : shoots.find((s) => s.id === state.photoShoot) || shoots[0];
  state.photoShoot = all ? 'all' : shoot.id;
  state.pfilter ||= 'all';
  if (state.prangeFor !== state.photoShoot) { state.prange = null; state.prangeFor = state.photoShoot; }
  const iso = (t) => new Date(t * 1000).toISOString();
  const q = new URLSearchParams();
  if (!all) q.set('shoot', shoot.id);
  const timesQ = q.toString();
  if (state.prange) { q.set('since', iso(state.prange.a)); q.set('until', iso(state.prange.b)); }
  const sumQ = q.toString();
  if (state.pgenre) q.set('genre', state.pgenre);
  if (state.pplace) q.set('place', state.pplace);
  if (state.ppeople) q.set('people', 'true');
  const picked = Object.fromEntries(q);   // what an export of "the photos in view" covers
  if (state.ppicks) q.set('picks', 'true');
  if (state.ptier) q.set('tier', state.ptier);
  if (state.psort && state.psort !== 'date') q.set('sort', state.psort);
  const [lib, sum, tl] = await Promise.all([api('/photos?' + q), api('/photos/summary?' + sumQ), api('/photos/times?' + timesQ)]);
  state.photos = lib.photos; state.psum = sum;
  pDevDefault(state.photos);
  if (state.pset && !state.photos.some((c) => c.set_id === state.pset)) state.pset = null;
  const n = (f) => state.photos.filter((c) => c.final === f).length;
  state.psel = Math.min(state.psel || 0, Math.max(0, pVisible().length - 1));
  const gn = sum.genre_names;
  const genreChips = Object.keys(gn).filter((g) => sum.genres[g]).map((g) => [g, gn[g], sum.genres[g]]);
  if (sum.genres.unsorted) genreChips.push(['unsorted', 'Not sorted yet', sum.genres.unsorted]);
  const parks = sum.places.filter((p) => p.kind === 'park');
  const placeChip = (k, label, count, title = '') => `<button class="chip ${state.pplace === k ? 'on' : ''}" data-place="${esc(k)}" title="${esc(title)}">${esc(label)} <b>${count}</b></button>`;
  const sorterNote = !sum.sorter.genres
    ? `<span>Sorting by genre and picking the most pleasing shot of each set use content search, which is off. ${sum.sorter.content_search.packages ? `<button class="btn sm" id="pVision">Turn on (one ${sum.sorter.content_search.download_mb} MB download)</button>` : esc(sum.sorter.content_search.why || '')} Until then, sets are bursts picked on sharpness and light.</span>`
    : sum.genres.unsorted ? `<span>${plural(sum.genres.unsorted, 'photo')} ${sum.genres.unsorted === 1 ? 'is' : 'are'} not sorted yet. <button class="btn sm" id="pSort">Sort now</button></span>` : '';
  v.innerHTML = `
    <div class="head">
      <div class="t"><span class="eyebrow">${all ? 'Whole library' : fmtDate(shoot.started_at)} · ${plural(lib.total, 'photo')}${lib.total > state.photos.length ? ` (showing ${state.photos.length})` : ''}</span><h1>Photos</h1></div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <div id="pShoot"></div>
        <button class="btn key" id="pAlbums" title="Your photos gathered by where and when you took them, with the best of each picked. Make a video of any album with a song, or silent with a shutter sound.">Albums by place and time</button>
        <div class="seg" id="pFilters">${[['all', 'All', state.photos.length], ['keep', 'Keepers', n('keep')], ['review', 'Close calls', n('review')], ['reject', 'Rejected', n('reject')]].map(([k, l, c]) => `<button data-f="${k}" class="${state.pfilter === k ? 'on' : ''}">${l} <span class="mono dim">${c}</span></button>`).join('')}</div>
        <button class="btn" id="pTouchAll" ${n('keep') ? '' : 'disabled'} title="Automatic touch-up for every kept photo you have not edited yourself. Originals are not changed.">Touch up ${plural(n('keep'), 'keeper')}</button>
        <a class="btn" href="#cleanup/${all ? 'all' : shoot.id}" title="Review the rejected photos and the weaker frames of each set, move them to a To delete folder, and delete them when you are sure">Clean up weak photos…</a>
        <button class="btn" id="pTiers" aria-expanded="${!!state.ptiers}" title="Portfolio, stock or social: confirm the suggested tiers, export stock with titles and keywords, add portfolio work to your site">Portfolio and stock…</button>
        <button class="btn" id="pExport" aria-expanded="${!!state.pexport}" title="Copy the photos in view, the keepers, the best of each set or the standouts into one new folder, with a list of what the app knows about each">Export…</button>
      </div>
    </div>
    ${state.pexport ? `<div class="panel pad ex-box" id="pExportBox">
      <div><b>Export from ${lib.total === sum.total && all && !state.prange ? 'the whole library' : 'what is in view'}</b><p class="muted" style="font-size:12.5px;margin:4px 0 0">Copies go into one new folder inside <span class="mono">${esc(state.status?.config?.photos_root || 'your Photos folder')}</span>, in <span class="mono">Sets</span>, with their edits, next to <span class="mono">manifest.csv</span> and <span class="mono">manifest.json</span>: date, camera, genre, place, people, every score, the set each photo belongs to and where the original is. That folder is ready to hand to another tool or a stronger AI model. Your originals are only read.</p></div>
      <div class="ex-row">
        <label>Which photos<select class="input" id="exWhich">${[['all', 'All of them, rejected ones too'], ['keepers', 'Keepers'], ['picks', 'Best of each set (no near-duplicates, no rejects)'], ['top', 'Standouts: best composition, looks and subject']].map(([k, l]) => `<option value="${k}" ${(state.pexWhich || 'picks') === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
        <label id="exTopWrap" ${(state.pexWhich || 'picks') === 'top' ? '' : 'hidden'}>How many<input class="input" id="exTop" type="number" min="1" max="5000" value="${state.pexTop || 50}" style="width:90px"></label>
        <label>Size<select class="input" id="exSize">${[['small', 'Small, 1280 px long edge (quick to upload to an AI)'], ['web', '2048 px wide'], ['full', 'Full size'], ['instagram', '1080 px wide']].map(([k, l]) => `<option value="${k}" ${(state.pexSize || 'small') === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
        <button class="btn primary" id="exGo">Export</button><button class="btn ghost" id="exClose">Close</button>
      </div></div>` : ''}
    ${state.ptiers ? tierPanel(lib.tiers) : ''}
    <div class="stack" style="gap:8px">
      <div class="scenes" id="pTierRow"><span class="dim" style="font-size:12px;min-width:64px">Tier</span><button class="chip ${state.ptier ? '' : 'on'}" data-ptier="">All</button>${TIERS.map(([k, l, t]) => `<button class="chip ${state.ptier === k ? 'on' : ''}" data-ptier="${k}" title="${esc(t)}">${l} <b>${lib.tiers[k].count}</b>${lib.tiers[k].count ? `<span class="dim" style="font-weight:400"> · ${lib.tiers[k].confirmed} confirmed</span>` : ''}</button>`).join('')}<button class="chip ${state.ptier === 'none' ? 'on' : ''}" data-ptier="none" title="Rejected photos, and photos not analyzed yet">Not tiered</button></div>
      <div class="scenes" id="pGenres"><span class="dim" style="font-size:12px;min-width:64px">Genre</span><button class="chip ${state.pgenre ? '' : 'on'}" data-genre="">All</button>${genreChips.map(([k, l, c]) => `<button class="chip ${state.pgenre === k ? 'on' : ''}" data-genre="${k}">${esc(l)} <b>${c}</b></button>`).join('')}
        ${sum.people ? `<button class="chip ${state.ppeople ? 'on' : ''}" id="pPeople" aria-pressed="${!!state.ppeople}" title="Photos with people in them, whatever their genre: portraits, street scenes, a friend in front of a view">With people <b>${sum.people}</b></button>` : ''}
        <span class="row-sw" style="gap:8px;margin-left:auto"><label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center">Order<select class="input sm" id="pSortBy" style="width:auto">${[['date', 'When taken'], ['standout', 'Standouts first'], ['composition', 'Best composition'], ['interest', 'Most interesting subject'], ['looks', 'Best looking'], ['score', 'Sharpest and best lit']].map(([k, l]) => `<option value="${k}" ${(state.psort || 'date') === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label><span class="dim" style="font-size:12.5px">Best of each set only</span><button class="switch" role="switch" id="pPicks" aria-checked="${!!state.ppicks}" aria-label="Best of each set only"></button></span></div>
      <div class="scenes" id="pMore"><span class="dim" style="font-size:12px;min-width:64px">Show only</span>
        <select class="input sm" id="pDev" aria-label="Device" style="width:auto"><option value="">Every device</option><optgroup label="Kind of device">${tally(state.photos, 'device').map(([k, n]) => `<option value="kind:${k}" ${state.pdev === 'kind:' + k ? 'selected' : ''}>${{ camera: 'Cameras', phone: 'Phones', drone: 'Drones', action: 'Action cameras' }[k] || k} (${n})</option>`).join('')}</optgroup><optgroup label="One device">${tally(state.photos, 'camera').map(([k, n]) => `<option value="${esc(k)}" ${state.pdev === k ? 'selected' : ''}>${esc(k)} (${n})</option>`).join('')}</optgroup></select>
        ${state.photos.some((c) => c.fmt === 'pair' || isRaw(c)) ? `<select class="input sm" id="pFmt" aria-label="RAW or JPEG" style="width:auto" title="A camera set to RAW + JPEG writes two files for each photo. They are one photo here: an edit, a Keep or a delete reaches both.">${PFMT.map(([k, l]) => `<option value="${k}" ${(state.pfmt || '') === k ? 'selected' : ''}>${l} (${state.photos.filter((c) => { const o = state.pfmt; state.pfmt = k; const ok = fmtOk(c); state.pfmt = o; return ok; }).length})</option>`).join('')}</select>` : ''}
        <select class="input sm" id="pExt" aria-label="File type" style="width:auto"><option value="">Every file type</option>${tally(state.photos, 'ext').map(([k, n]) => `<option value="${esc(k)}" ${state.pext === k ? 'selected' : ''}>${esc(k.toUpperCase())} (${n})</option>`).join('')}</select>
        <select class="input sm" id="pNear" aria-label="Near" style="width:auto" title="The nearest town or city to where each photo was taken. A photo without GPS takes the position of a drone or phone file shot within the hour, as on the Find map."><option value="">Taken anywhere</option>${tally(state.photos, 'near').map(([k, n]) => `<option value="${esc(k)}" ${state.pnear === k ? 'selected' : ''}>Near ${esc(k)} (${n})</option>`).join('')}</select>
        ${state.pdev || state.pext || state.pnear || state.pfmt ? '<button class="btn ghost sm" id="pMoreOff">Clear</button>' : ''}</div>
      <div class="scenes" id="pPlaces"><span class="dim" style="font-size:12px;min-width:64px">Place</span>${placeChip('', 'Anywhere', sum.total)}
        ${parks.length ? placeChip('any-park', 'Any national park', parks.reduce((a, p) => a + p.count, 0)) : ''}
        ${sum.places.map((p) => placeChip(p.name, p.name.replace(/ National Park$/, ''), p.count, `${sum.kind_names[p.kind] || ''}${p.estimated ? ` · ${p.estimated} placed from nearby shots` : ''}`)).join('')}
        ${sum.places.length ? '' : `<span class="dim" style="font-size:12px">No photos in a national park or other National Park Service site${sum.with_gps ? '' : ' (none of these photos have GPS)'}.</span>`}</div>
      ${state.pset ? `<div class="scenes"><span class="chip amber">Showing one set of similar shots</span><button class="btn ghost sm" id="pSetOff">Show all</button></div>` : ''}
      <div class="tl" id="pTime" hidden></div>
      <div class="foot-where" id="pWhere" hidden><div class="foot-map"><canvas id="footMap" aria-label="Heat map of where the chosen photos were taken"></canvas><div class="dim foot-say" id="footMapSay">Finding where these were taken…</div></div><div class="foot-peek" id="footPeek"></div></div>
    </div>
    <div data-jobs="sort vision photos analyze" hidden></div>
    <div class="ai-note">${ICON.spark}<span>Each photo is scored on focus and light, and sorted by genre and by the national park it was taken in, using its GPS or, without GPS, a drone or phone shot from the same shoot taken within an hour. Similar shots (bursts, and the same view recomposed) form a set, and the most pleasing sharp frame is picked. Edits are saved as settings and your original files are never changed: exporting writes a new JPEG to <span class="mono">${esc(state.status?.config?.photos_root || '')}</span>.
      <span class="keys" style="margin-left:6px"><span><kbd>K</kbd> keep</span><span><kbd>X</kbd> reject</span><span><kbd>U</kbd> undo</span><span><kbd>1</kbd><kbd>2</kbd><kbd>3</kbd> portfolio, stock, social</span><span><kbd>←</kbd><kbd>→</kbd> move</span></span>${sorterNote ? `<br>${sorterNote}` : ''}</span></div>
    <div class="split photo-split"><div class="clips" id="photoGrid"></div><aside class="panel pad detail" id="photoDetail"></aside></div>`;
  shootMenu($('#pShoot'), shoots, 'photos', { id: all ? 'all' : shoot.id, ranged: !!state.prange, label: !all ? shoot.name : sameRange(state.prange, state.plabel) ? state.plabel.text : state.prange ? 'All photos · chosen time' : 'All photos' }, (p) => {
    state.psel = 0; state.pset = null;
    if (p.shoot) { location.hash = 'photos/' + p.shoot; return; }
    state.photoShoot = 'all'; state.prangeFor = 'all'; state.prange = p.range; state.plabel = p.range && { ...p.range, text: p.label };
    if (location.hash === '#photos/all') render.photos(); else location.hash = 'photos/all';
  }, ['All photos', 'photo']);
  $$('#pFilters button').forEach((b) => (b.onclick = () => { state.pfilter = b.dataset.f; state.psel = 0; render.photos(); }));
  if ($('#pAlbums')) $('#pAlbums').onclick = albumsDialog;
  for (const [id, key] of [['pDev', 'pdev'], ['pExt', 'pext'], ['pNear', 'pnear'], ['pFmt', 'pfmt']]) if ($('#' + id)) $('#' + id).onchange = (e) => { state[key] = e.target.value || null; state.psel = 0; state.pmarked?.clear(); render.photos(); };
  if ($('#pMoreOff')) $('#pMoreOff').onclick = () => { state.pdev = state.pext = state.pnear = state.pfmt = null; state.psel = 0; render.photos(); };
  $$('[data-genre]', v).forEach((b) => (b.onclick = () => { state.pgenre = b.dataset.genre || null; state.psel = 0; render.photos(); }));
  $$('[data-place]', v).forEach((b) => (b.onclick = () => { state.pplace = b.dataset.place || null; state.psel = 0; render.photos(); }));
  $('#pPicks').onclick = () => { state.ppicks = !state.ppicks; state.psel = 0; render.photos(); };
  timeStrip($('#pTime'), tl.times, state.prange, (r) => { state.prange = r; state.psel = 0; render.photos(); });
  {   // a time picked on the strip: where it was taken, and a few examples of it
    const pspan = () => { const r = state.prange; if (!r) return null; const d = (t) => isoDay(new Date(t * 1000)); const say = (t) => new Date(t * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }); return { a: d(r.a), b: d(r.b), q: `start=${d(r.a)}&end=${d(r.b)}`, label: d(r.a) === d(r.b) ? say(r.a) : `${say(r.a)} to ${say(r.b)}` }; };
    const sp = pspan();
    $('#pWhere').hidden = !sp;
    if (sp) { footMap(v, sp, pspan); footPeek(v, sp, 'photo', pspan); }
  }
  if ($('#pPeople')) $('#pPeople').onclick = () => { state.ppeople = !state.ppeople; state.psel = 0; render.photos(); };
  $('#pSortBy').onchange = (e) => { state.psort = e.target.value; state.psel = 0; render.photos(); };
  $('#pExport').onclick = () => { state.pexport = !state.pexport; render.photos(); };
  $('#pTiers').onclick = () => { state.ptiers = !state.ptiers; render.photos(); };
  $$('[data-ptier]', v).forEach((b) => (b.onclick = () => { state.ptier = b.dataset.ptier || null; state.psel = 0; render.photos(); }));
  if ($('#tierBox')) wireTierPanel();
  if ($('#pExportBox')) {
    $('#exWhich').onchange = (e) => { state.pexWhich = e.target.value; $('#exTopWrap').hidden = e.target.value !== 'top'; };
    $('#exSize').onchange = (e) => { state.pexSize = e.target.value; };
    $('#exTop').onchange = (e) => { state.pexTop = Math.max(1, +e.target.value || 50); };
    $('#exClose').onclick = () => { state.pexport = false; render.photos(); };
    $('#exGo').onclick = async (e) => {
      e.target.disabled = true;
      const body = { ...picked, shoot: picked.shoot ? +picked.shoot : null, people: !!state.ppeople, which: $('#exWhich').value, size: $('#exSize').value, top: Math.max(1, +$('#exTop').value || 50) };
      try { await api('/photos/export-set', { method: 'POST', body }); state.pexport = false; toast('Exporting. The folder is named in Activity when it is done.'); pollJobs(true); render.photos(); } catch (err) { toast(err.message); e.target.disabled = false; }
    };
  }
  if ($('#pSetOff')) $('#pSetOff').onclick = () => { state.pset = null; state.psel = 0; render.photos(); };
  if ($('#pVision')) $('#pVision').onclick = async (e) => { e.target.disabled = true; try { await api('/vision/install', { method: 'POST' }); state.sortAfterVision = true; toast('Downloading the image model. Your photos are sorted as soon as it is ready.'); pollJobs(true); } catch (err) { toast(err.message); } };
  if ($('#pSort')) $('#pSort').onclick = async (e) => { e.target.disabled = true; await api('/photos/sort', { method: 'POST' }).catch((err) => toast(err.message)); toast('Sorting your photos'); pollJobs(true); };
  if ($('#pTouchAll')) $('#pTouchAll').onclick = async (e) => { e.target.disabled = true; try { await api('/photos/touchup', { method: 'POST', body: all ? {} : { shoot: shoot.id } }); state.reloadPhotosAfterTouch = true; toast('Touching up your keepers. Photos you edited yourself are left alone.'); pollJobs(true); } catch (err) { toast(err.message); } };
  drawPhotos();
};

// Portfolio and stock: what is in view, by tier, and the two exports. Nothing is uploaded, posted or committed.
function tierPanel(counts) {
  const inView = pVisible();
  const by = (k) => inView.filter((c) => c.tier === k);
  const unconfirmed = inView.filter((c) => c.tier_suggested && !c.user_tier).length;
  const site = state.ptierSite ?? state.status?.config?.portfolio_site ?? '';
  return `<div class="panel pad ex-box" id="tierBox">
    <div><b>Portfolio and stock</b><p class="muted" style="font-size:12.5px;margin:4px 0 0">Each photo gets a suggested tier from its sharpness and light, Standout, Looks and composition scores. Confirm it or press <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> to choose. Nothing here uploads, posts or logs in anywhere: the exports are folders on this PC that you send yourself.</p></div>
    <div class="ex-row"><span>${plural(inView.length, 'photo')} in view: ${TIERS.map(([k, l]) => `${l} <b>${by(k).length}</b>`).join(' · ')}</span>
      <button class="btn" id="tcConfirm" ${unconfirmed ? '' : 'disabled'}>Confirm ${plural(unconfirmed, 'suggested tier')}</button></div>
    <div class="ex-row"><span style="min-width:120px"><b style="font-weight:500">Stock</b></span><span class="dim" style="font-size:12.5px;flex:1">Full-size JPEGs with your edits in <span class="mono">Stock</span> inside your Photos folder, with <span class="mono">adobe_stock.csv</span> (file name, title, keywords, category) for the Adobe Stock contributor portal. Portfolio photos are never included.</span>
      <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center"><input type="checkbox" id="tcAgain"> Include ones exported before</label>
      <button class="btn primary" id="tcStock" ${by('stock').length ? '' : 'disabled'}>Export ${plural(by('stock').length, 'stock photo')}</button></div>
    <div class="ex-row"><span style="min-width:120px"></span><label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center" title="White balance, tone, a level horizon and grain reduction, worked out per photo and saved as its edit. Photos you edited yourself are left as you made them."><input type="checkbox" id="tcTouch" ${state.ptierTouch === false ? '' : 'checked'}> Touch up photos I have not edited, so they are ready for review</label></div>
    <div class="ex-row"><span style="min-width:120px"><b style="font-weight:500">Whole library</b></span><span class="dim" style="font-size:12.5px;flex:1" id="tcLib">Counting the stock photos and clips across every shoot and drive…</span>
      <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center" title="Off: only the ones you confirmed as Stock. On: also the ones the app suggests as Stock that you have not ruled on."><input type="checkbox" id="tcSug" ${state.ptierSug ? 'checked' : ''}> Include suggested ones I have not confirmed</label>
      <button class="btn" id="tcLibGo" disabled>Export all new stock</button></div>
    <div class="ex-row"><span style="min-width:120px"><b style="font-weight:500">Stock accounts</b></span><span class="dim" style="font-size:12.5px;flex:1" id="tcAcc">Every export has a metadata file for Adobe Stock, Shutterstock and Pond5. Uploading is off until you switch an agency on.</span>
      <button class="btn" id="tcAccGo">Stock accounts…</button></div>
    <div class="ex-row"><span style="min-width:120px"><b style="font-weight:500">Portfolio</b></span><span class="dim" style="font-size:12.5px;flex:1">A full-size master of each in <span class="mono">Portfolio</span> inside your Photos folder. With a site folder (your copy of the RoninRecon site), each photo is also saved about 2000 px and under 1 MB into <span class="mono">media/images</span> and added to <span class="mono">content/work.json</span>. Review it and push it yourself.</span></div>
    <div class="ex-row"><label style="flex:1">Site folder<input class="input mono" id="tcSite" value="${esc(site)}" placeholder="Leave empty for masters only"></label><button class="btn" id="tcPick">Choose…</button>
      <button class="btn primary" id="tcPortfolio" ${by('portfolio').length ? '' : 'disabled'}>Export ${plural(by('portfolio').length, 'portfolio photo')}</button><button class="btn ghost" id="tcClose">Close</button></div>
  </div>`;
}
function wireTierPanel() {
  const ids = (k) => pVisible().filter((c) => !k || c.tier === k).map((c) => c.id);
  $('#tcClose').onclick = () => { state.ptiers = false; render.photos(); };
  $('#tcConfirm').onclick = () => confirmTiers(state.photos, ids(), () => render.photos());
  $('#tcSite').onchange = (e) => { state.ptierSite = e.target.value.trim(); };
  $('#tcPick').onclick = async () => { const f = await pickFolder('Your copy of the portfolio site', 'The folder you cloned the roninrecon repository into: it holds content/work.json.', $('#tcSite').value); if (f) { state.ptierSite = f; $('#tcSite').value = f; } };
  $('#tcStock').onclick = async (e) => { e.target.disabled = true; if (!await tierExport('stock', ids('stock'), { again: $('#tcAgain').checked, touch: $('#tcTouch').checked })) e.target.disabled = false; };
  $('#tcTouch').onchange = (e) => { state.ptierTouch = e.target.checked; };
  $('#tcAccGo').onclick = stockAccountsDialog;
  let libStock = null;
  const libSay = () => {
    if (!libStock || !$('#tcLib')) return;
    const n = $('#tcSug').checked ? libStock.confirmed + libStock.suggested : libStock.confirmed;
    $('#tcLib').textContent = `${plural(libStock.photos, 'photo')} and ${plural(libStock.clips, 'clip')} in Stock are not exported yet: ${libStock.confirmed} confirmed, ${libStock.suggested} suggested.${libStock.offline ? ` ${libStock.offline} are on a drive that is not connected and will be skipped.` : ''}${libStock.exported_before ? ` ${libStock.exported_before} went out before.` : ''}`;
    $('#tcLibGo').disabled = !n; $('#tcLibGo').textContent = `Export all ${n} new stock ${n === 1 ? 'file' : 'files'}`;
  };
  api('/tiers/library-stock').then((r) => { libStock = r; libSay(); }).catch(() => {});
  api('/stock-accounts').then((r) => { const on = r.accounts.filter((a) => a.ready); if ($('#tcAcc') && on.length) $('#tcAcc').innerHTML = `Uploading is <b style="font-weight:500">on</b> for ${esc(on.map((a) => a.name).join(', '))}: each stock export is sent there when it finishes. You still apply the CSV and press Submit in each portal.`; }).catch(() => {});
  $('#tcSug').onchange = (e) => { state.ptierSug = e.target.checked; libSay(); };
  $('#tcLibGo').onclick = async (e) => { e.target.disabled = true; if (!await tierExport('stock', [], { library: true, suggested: $('#tcSug').checked, touch: $('#tcTouch').checked })) e.target.disabled = false; };
  $('#tcPortfolio').onclick = async (e) => {
    e.target.disabled = true;
    const site = $('#tcSite').value.trim();
    if (await tierExport('portfolio', ids('portfolio'), { site })) { if (state.status?.config && site) state.status.config.portfolio_site = site; } else e.target.disabled = false;
  };
}

// Stock accounts: each agency's sign-up link and steps, its connection (off until switched on), and what has been sent.
async function stockAccountsDialog() {
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  bg.innerHTML = '<div class="panel modal" role="dialog" aria-modal="true" aria-label="Stock accounts" style="max-width:1100px;width:94vw;max-height:90vh;overflow:auto"><div class="head"><div class="t"><h2>Stock accounts</h2><span class="dim" style="font-size:12.5px">Creating an account, tax forms and pressing Submit are yours to do on each agency’s site: none of them offers an interface for that, and sales figures are on their own pages. This app prepares the files and metadata, and uploads them where you switch that on. All four are non-exclusive, so one file can go to each.</span></div><button class="btn ghost" data-x>Close</button></div><div data-body class="acc-grid"><span class="dim">Loading…</span></div></div>';
  document.body.append(bg);
  $('[data-x]', bg).onclick = () => bg.remove();
  bg.onclick = (e) => { if (e.target === bg) bg.remove(); };
  const takes = { all: 'Photos and clips', video: 'Clips only', drone: 'Drone photos and clips' };
  const draw = async () => {
    const { accounts } = await api('/stock-accounts');
    $('[data-body]', bg).innerHTML = accounts.map((a) => `<section class="panel pad acc" data-acc="${a.key}">
      <div class="row-sw"><b>${esc(a.name)}</b><span class="chip ${a.ready ? 'amber' : ''}">${a.ready ? 'Uploading on' : a.can_upload ? 'Uploading off' : 'Upload on their site'}</span></div>
      <span class="dim" style="font-size:12.5px">${takes[a.takes]} · ${esc(a.pays)}</span>
      <ol class="acc-steps">${a.steps.map((t) => `<li>${esc(t)}</li>`).join('')}</ol>
      <div style="display:flex;gap:6px;flex-wrap:wrap"><a class="btn sm" href="${a.signup}" target="_blank" rel="noopener">${a.joined ? 'Sign in ↗' : 'Create an account ↗'}</a><a class="btn sm ghost" href="${a.portal}" target="_blank" rel="noopener">Uploads ↗</a><a class="btn sm ghost" href="${a.stats}" target="_blank" rel="noopener">Sales and stats ↗</a>
        <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center"><input type="checkbox" data-joined ${a.joined ? 'checked' : ''}> I have an account</label></div>
      <span style="font-size:12.5px">${a.exported ? `${a.exported} exported for it · <b style="font-weight:500">${a.uploaded} sent</b> · ${a.waiting} waiting` : 'Nothing exported for it yet'}${a.csv ? ` · metadata file <span class="mono">${a.csv}</span>` : ''}</span>
      ${a.can_upload ? `<div class="sep"></div><span class="dim" style="font-size:12.5px">${esc(a.login)}</span>
      ${a.available ? '' : '<span class="chip amber">Needs the optional paramiko package: run the launcher again, or pip install paramiko</span>'}
      <div class="acc-form"><label>Server<input class="input mono" data-f="host" value="${esc(a.host)}" placeholder="from the portal"></label><label>${a.protocol === 'sftp' ? 'ID' : 'Username'}<input class="input mono" data-f="user" value="${esc(a.user)}" autocomplete="off"></label>
        <label>Password<input class="input" type="password" data-f="password" placeholder="${a.has_password ? 'Saved. Type to replace it' : 'Not saved yet'}" autocomplete="new-password"></label></div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center"><button class="btn sm primary" data-save>Save</button><button class="btn sm" data-test ${a.set_up ? '' : 'disabled'}>Test the connection</button><button class="btn sm" data-send ${a.set_up && a.waiting ? '' : 'disabled'} title="Send the newest stock export to ${esc(a.name)} now">Upload the newest export</button>${a.has_password ? '<button class="btn sm ghost" data-forget>Forget the password</button>' : ''}
        <span class="row-sw" style="gap:8px;margin-left:auto"><span class="dim" style="font-size:12.5px">Upload each export automatically</span><button class="switch" role="switch" data-auto aria-checked="${a.enabled}" aria-label="Upload each stock export to ${esc(a.name)} automatically"></button></span></div>` : `<div class="sep"></div><span class="dim" style="font-size:12.5px">${esc(a.login)}</span>`}
    </section>`).join('');
    $$('[data-acc]', bg).forEach((el) => {
      const key = el.dataset.acc;
      const put = async (body, ok) => { try { await api('/stock-accounts/' + key, { method: 'PUT', body }); if (ok) toast(ok); await draw(); } catch (e) { toast(e.message); } };
      $('[data-joined]', el).onchange = (e) => put({ joined: e.target.checked });
      if (!$('[data-save]', el)) return;
      $('[data-save]', el).onclick = () => { const pw = $('[data-f="password"]', el).value; put({ host: $('[data-f="host"]', el).value, user: $('[data-f="user"]', el).value, ...(pw ? { password: pw } : {}) }, 'Saved on this PC'); };
      $('[data-test]', el).onclick = async (e) => { e.target.disabled = true; try { const r = await api(`/stock-accounts/${key}/test`, { method: 'POST' }); toast(`Signed in to ${r.agency}${r.encrypted ? '' : ' (this server has no encryption)'}. Nothing was sent.`); } catch (err) { toast(err.message); } e.target.disabled = false; };
      $('[data-send]', el).onclick = async (e) => { e.target.disabled = true; try { await api(`/stock-accounts/${key}/send`, { method: 'POST', body: {} }); toast('Uploading. Activity shows it when it is done.'); pollJobs(true); } catch (err) { toast(err.message); e.target.disabled = false; } };
      if ($('[data-forget]', el)) $('[data-forget]', el).onclick = () => put({ password: '', enabled: false }, 'Password forgotten');
      $('[data-auto]', el).onclick = (e) => {
        const on = e.currentTarget.getAttribute('aria-checked') !== 'true';
        if (on && !confirm(`Turn on automatic uploads to ${$('b', el).textContent}?\n\nFrom now on every stock export is sent there as soon as it is made. Portfolio files are never included. You still submit them for review yourself.`)) return;
        put({ enabled: on }, on ? 'Automatic uploads are on' : 'Automatic uploads are off');
      };
    });
  };
  draw().catch((e) => { $('[data-body]', bg).innerHTML = `<p class="muted">${esc(e.message)}</p>`; });
}

function drawPhotos() {
  const list = pVisible();
  state.pshown = Math.max(state.pshown || PAGE, Math.ceil(((state.psel || 0) + 1) / PAGE) * PAGE);
  const left = Math.max(0, list.length - state.pshown);
  $('#photoGrid').innerHTML = list.slice(0, state.pshown).map((c, i) => {
    const mark = c.final === 'keep' ? '✓' : c.final === 'reject' ? '✕' : '?';
    return `<button class="clip ${i === state.psel ? 'sel' : ''} ${c.final === 'reject' ? 'rejected' : ''}" data-i="${i}">
      ${c.status === 'analyzed' ? `<span class="verdict ${c.final} ${c.user_verdict ? 'mine' : ''}">${mark}</span>` : ''}
      <div class="frame">${c.thumb ? `<img src="/api/clips/${c.id}/thumb" alt="" loading="lazy">` : `<div class="ph">${c.status === 'error' ? 'Cannot be read' : 'Analyzing…'}</div>`}${c.metrics?.damaged ? '<span class="badge b-tr b-bad" title="The file is cut short: part of the picture is missing. Copy it again from the card if you still have it.">Damaged file</span>' : ''}${c.exported ? '<span class="badge b-bl2">Exported</span>' : ''}${tierBadge(c)}${c.set_size > 1 ? `<span class="badge b-tl">${c.pick ? `★ Best of ${c.set_size}` : `Set of ${c.set_size}`}</span>` : ''}${c.genre_final && c.genre_final !== 'other' ? `<span class="badge b-bl">${esc(state.psum?.genre_names?.[c.genre_final] || c.genre_final)}</span>` : ''}${c.place ? `<span class="badge b-br" title="${esc(c.place)}">⛰ ${esc(c.place.replace(/ National (Park|Monument|Preserve|Seashore|Lakeshore|Recreation Area|Reserve)$/, ''))}</span>` : ''}</div>
      <div class="ln"><span class="mono" style="font-size:11.5px">${esc(c.src_name)}</span>${c.score != null ? `<span class="score ${scoreCls(c.score)}">${c.score}</span>` : ''}</div>
      <div class="why">${esc((c.reasons || [])[0] || c.error || '')}</div></button>`;
  }).join('') + (left ? `<button class="btn" id="morePhotos" style="grid-column:1/-1">Show ${Math.min(PAGE, left)} more (${left} not shown)</button>` : '') || '<p class="muted">No photos in this group.</p>';
  if ($('#morePhotos')) $('#morePhotos').onclick = () => { state.pshown += PAGE; drawPhotos(); };
  state.pmarked ||= new Set();
  cardSelect($('#photoGrid'), list, state.pmarked, () => state.psel, (i) => { state.psel = i; }, drawPhotos);
  bulkBar($('#photoGrid'), state.pmarked, 'photos', [
    ['✓ Keep all', () => bulkVerdict(state.pmarked, list, 'keep', drawPhotos), 'primary'], ['✕ Reject all', () => bulkVerdict(state.pmarked, list, 'reject', drawPhotos)],
    ['Engine’s call', () => bulkVerdict(state.pmarked, list, null, drawPhotos), 'ghost'], ['Make a photo video from these', () => bulkVideo(state.pmarked, 'Selected photos')], ['Export as a zip', () => bulkZip(state.pmarked, 'photo', 'zip')], ['Export the files', () => bulkZip(state.pmarked, 'photo', 'files')],
    ...tierBulk(state.pmarked, list, drawPhotos), ['Clear', () => { state.pmarked.clear(); drawPhotos(); }, 'ghost']]);
  drawPhotoDetail();
}

function drawPhotoDetail() {
  const el = $('#photoDetail');
  const c = pVisible()[state.psel];
  if (!c) { el.innerHTML = '<p class="muted">Select a photo.</p>'; return; }
  if (c.status !== 'analyzed') { el.innerHTML = `<b class="mono">${esc(c.src_name)}</b><p class="muted" style="font-size:13px">${esc(c.error || 'Still being analyzed.')}</p>`; return; }
  const e = { ...EDIT0, ...(c.edit || {}) };
  const m = c.metrics || {};
  const slider = (k, label, min = -1, max = 1, step = 0.05) => `<div class="bar-row"><span class="muted">${label}</span><input type="range" min="${min}" max="${max}" step="${step}" value="${e[k]}" data-k="${k}" aria-label="${label}"><span class="mono dim" data-o="${k}">${(+e[k]).toFixed(2)}</span></div>`;
  const x = c.exported;
  el.innerHTML = `
    <div class="photo-view"><img id="pImg" alt="${esc(c.src_name)}" src="/api/photos/${c.id}/preview?t=${Date.now()}"><button class="btn sm" id="pCompare" title="Hold to see the original">Hold for original</button></div>
    <div style="display:flex;gap:8px"><button class="btn primary" style="flex:1;justify-content:center" id="pTouch" title="Works out white balance, tone, a level horizon, grain reduction and sharpening for this photo">${ICON.spark} Auto touch-up</button><a class="btn" href="#photoedit/${c.id}" title="Before and after, where it changed, colour grades by mood or setting">Open in the editor</a><button class="btn" style="flex:1;justify-content:center" id="pSide">Before and after</button></div>
    <div id="pDid"></div>
    <div class="head"><div class="t"><b class="mono">${esc(c.src_name)}</b><span class="dim" style="font-size:12px"><button class="linkish" data-camfix="${c.id}" data-cam="${esc(c.camera)}" title="Wrong camera? Click to correct it">${esc(c.camera)}</button> · ${fmtTime(c.recorded_at)}${c.width ? ` · ${c.width}×${c.height}` : ''}</span></div>${c.score != null ? `<span class="score ${scoreCls(c.score)}" style="font-size:13px">${c.score}</span>` : ''}</div>
    ${(c.reasons || []).length ? `<p class="muted" style="font-size:13px">${esc(c.reasons.join('. '))}. Focus ${m.focus} · Light ${m.light}${m.composition != null ? ` · Composition ${m.composition}` : ''}${c.aesthetic != null ? ` · Looks ${Math.round(c.aesthetic)}` : ''}${m.interest != null ? ` · Subject ${Math.round(m.interest)}` : ''}${c.standout != null && m.interest != null ? ` · Standout ${Math.round(c.standout)}` : ''}${m.people >= 0.65 ? ' · People in it' : ''}</p>` : ''}
    <div class="photo-facts">
      <label>Genre<select class="input" id="pGenre">${Object.entries(state.psum?.genre_names || {}).map(([k, l]) => `<option value="${k}" ${c.genre_final === k ? 'selected' : ''}>${esc(l)}${!c.user_genre && c.genre === k && c.genre_score != null ? ` (auto, ${Math.round(c.genre_score * 100)}%)` : ''}</option>`).join('')}${c.genre_final ? '' : '<option selected disabled>Not sorted yet</option>'}</select>${c.user_genre ? '<button class="btn ghost sm" id="pGenreAuto" title="Go back to the automatic genre">Auto</button>' : ''}</label>
      ${c.near ? `<span>📍 Near <b style="font-weight:500">${esc(c.near)}</b> <span class="dim">${c.near_estimated ? 'estimated from a drone or phone file shot around the same time, or from its shoot' : 'from this photo’s GPS'}</span></span>` : ''}
      <span>${c.place ? `⛰ <b style="font-weight:500">${esc(c.place)}</b> <span class="dim">${c.place_from === 'gps' ? 'from this photo’s GPS' : `estimated from ${esc((c.place_from || '').slice(5))}, shot nearby in time`}</span>` : `<span class="dim">${c.lat != null ? 'Not in a national park or NPS site' : 'No GPS, and no GPS-tagged shot within an hour of it'}</span>`}</span>
      ${c.set_size > 1 ? `<span>${c.pick ? `★ Picked as the best of ${c.set_size} similar shots` : `One of ${c.set_size} similar shots`} <button class="btn ghost sm" id="pShowSet">${state.pset ? 'Show all photos' : 'Show the set'}</button></span>` : ''}
    </div>
    ${tierBlock(c)}
    <div style="display:flex;gap:8px"><button class="btn" style="flex:1;justify-content:center" id="pX">✕ Reject <kbd>X</kbd></button><button class="btn primary" style="flex:1;justify-content:center" id="pK">✓ Keep <kbd>K</kbd></button></div>
    <button class="btn" id="pQuick" style="justify-content:center" ${c.status === 'analyzed' ? '' : 'disabled'} title="Save this photo, with its edits, as a new full-size JPEG in your Photos folder. More sizes are further down.">Export this photo</button>
    <div class="sep"></div>
    <div class="row-sw"><span class="eyebrow">Edit</span><button class="btn ghost sm" id="pReset">Reset</button></div>
    <div class="row-sw"><span><b style="font-weight:500">Auto enhance</b><br><span class="dim" style="font-size:12px">Gentle white balance, tonal range and clarity</span></span><button class="switch" role="switch" id="pAuto" aria-checked="${e.auto}" aria-label="Auto enhance"></button></div>
    <div class="bars">${slider('exposure', 'Exposure')}${slider('contrast', 'Contrast')}${slider('saturation', 'Colour')}${slider('warmth', 'Warmth')}${slider('straighten', 'Straighten °', -10, 10, 0.1)}${slider('denoise', 'Reduce grain', 0, 1, 0.05)}</div>
    <div class="row-sw"><b style="font-weight:500">Black and white</b><button class="switch" role="switch" id="pBw" aria-checked="${e.bw}" aria-label="Black and white"></button></div>
    <div class="field"><label for="pCrop">Crop (from the centre)</label><select class="input" id="pCrop">${CROPS.map(([k, l]) => `<option value="${k}" ${e.crop === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
    <div class="sep"></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn primary" data-export="full">Export full size</button><button class="btn" data-export="instagram">Export for Instagram</button></div>
    <div id="pOut">${x ? exportedBlock(x) : ''}</div>
    <div class="sep"></div>
    <div class="row-sw"><span class="eyebrow">Stock library checklist</span><span class="dim" id="pStockSum" style="font-size:12px"></span></div>
    <div id="pStock" class="stock"><span class="dim" style="font-size:12.5px">Checking…</span></div>`;
  const stock = async (given) => {
    const s = given || await api(`/photos/${c.id}/stock`).catch(() => null);
    if (!s || !$('#pStock') || pVisible()[state.psel]?.id !== c.id) return;
    $('#pStockSum').textContent = s.ready ? 'Technical checks pass' : 'Needs attention';
    $('#pStock').innerHTML = s.checks.map((k) => `<div class="ck ${k.ok === true ? 'ok' : k.ok === false ? 'no' : 'you'}"><span class="mk" aria-hidden="true">${k.ok === true ? '✓' : k.ok === false ? '!' : '?'}</span><span><b>${esc(k.name)}</b> <span class="muted">${esc(k.note)}</span></span></div>`).join('')
      + '<span class="dim" style="font-size:12px">A guide to what reviewers check. Each library makes its own decision, and releases and trademarks are yours to judge.</span>';
  };
  stock();
  $$('#photoDetail [data-tier]').forEach((b) => (b.onclick = () => setTier(state.photos, [c.id], b.dataset.tier, drawPhotos)));
  const read = () => ({ auto: $('#pAuto').getAttribute('aria-checked') === 'true', bw: $('#pBw').getAttribute('aria-checked') === 'true', crop: $('#pCrop').value, ...Object.fromEntries($$('#photoDetail [data-k]').map((i) => [i.dataset.k, +i.value])) });
  const show = (ed) => { $('#pImg').src = `/api/photos/${c.id}/preview?` + new URLSearchParams(ed); };
  const changed = () => {
    const ed = read();
    $$('#photoDetail [data-k]').forEach((i) => ($(`[data-o="${i.dataset.k}"]`).textContent = (+i.value).toFixed(2)));
    clearTimeout(previewTimer);
    previewTimer = setTimeout(async () => { show(ed); c.edit = await api(`/photos/${c.id}/edit`, { method: 'PUT', body: ed }).catch(() => c.edit); stock(); }, 140);
  };
  $$('#photoDetail [data-k]').forEach((i) => (i.oninput = changed));
  $$('#pAuto, #pBw').forEach((b) => (b.onclick = () => { b.setAttribute('aria-checked', b.getAttribute('aria-checked') !== 'true'); changed(); }));
  $('#pCrop').onchange = changed;
  $('#pReset').onclick = async () => { c.edit = await api(`/photos/${c.id}/edit`, { method: 'PUT', body: EDIT0 }); drawPhotoDetail(); };
  const cmp = $('#pCompare');
  cmp.onpointerdown = () => show({ ...EDIT0, auto: false, crop: read().crop });
  $('#pTouch').onclick = async (ev) => {
    ev.currentTarget.disabled = true;
    try { const r = await api(`/photos/${c.id}/touchup`, { method: 'POST' }); c.edit = r.edit; state.touched = { id: c.id, changes: r.changes, open: null }; drawPhotoDetail(); toast('Touched up. Your original is unchanged.'); }
    catch (err) { toast(err.message); ev.currentTarget.disabled = false; }
  };
  if (state.touched?.id === c.id) {
    // every change is a row: click it to read what it did, see its control light up, and hold the button to see the picture without it
    const ch = state.touched.changes, open = state.touched.open;
    $('#pDid').innerHTML = `<div class="row-sw"><span class="eyebrow">What the touch-up did</span><span class="dim" style="font-size:12px">Click one to see what it means</span></div>
      <ol class="did">${ch.map((x, i) => `<li class="${open === i ? 'on' : ''}"><button class="dh" data-did="${i}" aria-expanded="${open === i}">${esc(x.title)}</button>${open === i ? `<p>${esc(x.about)}</p><button class="btn sm" data-without="${x.key}">Hold to see the photo without it</button>` : ''}</li>`).join('')}</ol>`;
    $$('[data-did]').forEach((b) => (b.onclick = () => { state.touched.open = open === +b.dataset.did ? null : +b.dataset.did; drawPhotoDetail(); }));
    const key = ch[open]?.key;
    const ctl = key && (key === 'auto' || key === 'sharpen' ? $('#pAuto')?.closest('.row-sw') : $(`#photoDetail [data-k="${key}"]`)?.closest('.bar-row'));
    if (ctl) ctl.classList.add('lit');
    $$('[data-without]').forEach((b) => {
      const off = { auto: { auto: false }, sharpen: { auto: false }, straighten: { straighten: 0 }, denoise: { denoise: 0 }, exposure: { exposure: 0 } }[b.dataset.without];
      b.onpointerdown = () => show({ ...read(), ...off });
      b.onpointerup = b.onpointerleave = () => show(read());
    });
  }
  $('#pSide').onclick = () => sideBySide(c, read());
  cmp.onpointerup = cmp.onpointerleave = () => show(read());
  $('#pGenre').onchange = async (ev) => { try { await api(`/photos/${c.id}/genre`, { method: 'PUT', body: { genre: ev.target.value } }); c.user_genre = ev.target.value; c.genre_final = ev.target.value; drawPhotos(); toast('Genre changed'); } catch (err) { toast(err.message); } };
  if ($('#pGenreAuto')) $('#pGenreAuto').onclick = async () => { await api(`/photos/${c.id}/genre`, { method: 'PUT', body: { genre: null } }); c.user_genre = null; c.genre_final = c.genre || 'other'; drawPhotos(); };
  if ($('#pShowSet')) $('#pShowSet').onclick = () => { state.pset = state.pset ? null : c.set_id; state.psel = state.pset ? pVisible().findIndex((x) => x.id === c.id) : state.photos.filter((x) => state.pfilter === 'all' || x.final === state.pfilter).findIndex((x) => x.id === c.id); render.photos(); };
  $('#pK').onclick = () => setPhotoVerdict('keep');
  $('#pX').onclick = () => setPhotoVerdict('reject');
  if ($('#pQuick')) $('#pQuick').onclick = () => { const b = $('[data-export="full"]', el); if (b) { b.click(); b.scrollIntoView({ block: 'nearest' }); } };
  $$('[data-export]', el).forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { await api(`/photos/${c.id}/edit`, { method: 'PUT', body: read() }); c.exported = await api(`/photos/${c.id}/export`, { method: 'POST', body: { size: b.dataset.export } }); $('#pOut').innerHTML = exportedBlock(c.exported); wireExported(c); toast('Exported. Your original is unchanged.'); }
    catch (err) { toast(err.message); }
    b.disabled = false;
  }));
  wireExported(c);
}
// The original beside the edit, large. Esc or a click outside closes it.
function sideBySide(c, ed) {
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  const q = (o) => `/api/photos/${c.id}/preview?` + new URLSearchParams(o);
  bg.innerHTML = `<div class="panel modal side" role="dialog" aria-modal="true" aria-label="Before and after: ${esc(c.src_name)}">
    <div class="row-sw"><b class="mono">${esc(c.src_name)}</b><button class="btn ghost sm" id="sbClose">Close</button></div>
    <div class="sbs"><figure><img alt="Before" src="${q({ ...EDIT0, auto: false })}"><figcaption>Before · as shot</figcaption></figure><figure><img alt="After" src="${q(ed)}"><figcaption>After · with your edit</figcaption></figure></div>
    <span class="dim" style="font-size:12px">Shown at screen size. The export is made from the full-size original, which is never changed.</span></div>`;
  const close = () => { bg.remove(); removeEventListener('keydown', key); };
  const key = (e) => { if (e.key === 'Escape') close(); };
  bg.onclick = (e) => { if (e.target === bg) close(); };
  document.body.append(bg);
  $('#sbClose').onclick = close;
  $('#sbClose').focus();
  addEventListener('keydown', key);
}
function exportedBlock(x) {
  return `<div class="asked stack" style="gap:8px;margin-top:10px"><span class="dim">Saved ${x.width}×${x.height} to <span class="mono" style="overflow-wrap:anywhere">${esc(x.path)}</span></span>
    ${x.caption ? `<textarea class="input" id="pCap" rows="3">${esc(x.caption)}\n\n${esc((x.hashtags || []).join(' '))}</textarea>` : ''}
    <div style="display:flex;gap:6px;flex-wrap:wrap">${x.caption ? '<button class="btn sm" id="pCopy">Copy caption</button>' : ''}<button class="btn sm" id="pShow">Show file</button><a class="btn sm primary" href="https://www.instagram.com/" target="_blank" rel="noopener">Open Instagram</a></div></div>`;
}
function wireExported(c) {
  if ($('#pCopy')) $('#pCopy').onclick = async () => { try { await navigator.clipboard.writeText($('#pCap').value); toast('Caption and hashtags copied'); } catch { toast('Could not copy. Select the text and copy it by hand.'); } };
  if ($('#pShow')) $('#pShow').onclick = () => api(`/photos/${c.id}/reveal`, { method: 'POST' }).catch((e) => toast(e.message));
}
async function setPhotoVerdict(verdict) {
  const list = pVisible();
  const c = list[state.psel];
  if (!c) return;
  await api(`/clips/${c.id}/verdict`, { method: 'POST', body: { verdict } });
  c.user_verdict = verdict; c.final = verdict || c.verdict;
  if (verdict && state.pfilter === 'all') state.psel = Math.min(list.length - 1, state.psel + 1);
  await refreshShoots();
  if (state.pfilter !== 'all') render.photos(); else drawPhotos();
}
addEventListener('keydown', (e) => {
  if (current() !== 'photos' || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || $('.modal-bg')) return;
  const k = e.key.toLowerCase();
  if (tierKey(e, state.photos, pVisible()[state.psel], drawPhotos)) return;
  if (k === 'k') setPhotoVerdict('keep');
  else if (k === 'x') setPhotoVerdict('reject');
  else if (k === 'u') setPhotoVerdict(null);
  else if (e.key === 'ArrowRight') { state.psel = Math.min(pVisible().length - 1, state.psel + 1); drawPhotos(); }
  else if (e.key === 'ArrowLeft') { state.psel = Math.max(0, state.psel - 1); drawPhotos(); }
});

// ------------------------------------------------------------ stories
const PRESETS = [
  ['YouTube video', 'widescreen, 3 minutes'], ['Reel / Short', 'vertical reel, 30 seconds, fast cuts'],
  ['Highlights', 'best shots first, 45 seconds'], ['Drone only', 'drone only'], ['Calm', 'slow, chill music'], ['On the beat', 'cut on the beat'], ['Follow the energy', 'follow the energy of the music'], ['Every bar', 'cut every bar'], ['No music', 'no music'],
];
const POST_LINKS = { 'YouTube video': ['YouTube upload page ↗', 'https://www.youtube.com/upload'], 'YouTube Short': ['YouTube upload page ↗', 'https://www.youtube.com/upload'], 'Instagram Reel': ['Instagram ↗', 'https://www.instagram.com/'], 'Instagram feed video': ['Instagram ↗', 'https://www.instagram.com/'] };
let readTimer = 0;

// Photo albums: photos gathered by where and when, the best of each picked, and a video of any album in one go.
async function albumsDialog() {
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  bg.innerHTML = '<div class="panel modal" role="dialog" aria-modal="true" aria-label="Albums" style="max-width:1100px;width:94vw;max-height:90vh;overflow:auto"><div class="head"><div class="t"><h2>Albums by place and time</h2><span class="dim" style="font-size:12.5px">Photos taken within eight hours of each other and within 60 km belong to one album. Rejected photos and all but the best of each set of near-duplicates are left out of the picks.</span></div><button class="btn ghost" data-x>Close</button></div><div data-body class="stack" style="gap:12px"><div class="loading"><span class="dim">Gathering your photos…</span></div></div></div>';
  document.body.append(bg);
  const close = () => bg.remove();
  $('[data-x]', bg).onclick = close;
  bg.onclick = (e) => { if (e.target === bg) close(); };
  const body = $('[data-body]', bg);
  let albums = [];
  try { albums = (await api('/photos/albums')).albums; } catch (e) { body.textContent = e.message; return; }
  const songs = state.tracks.filter((t) => t.status === 'analyzed' && !t.dup_of && !t.missing);
  const list = () => {
    body.innerHTML = albums.length ? `<div class="alb-grid">${albums.map((a, i) => `<button class="alb" data-alb="${i}"><img src="/api/clips/${a.cover}/thumb" alt="" loading="lazy"><b>${esc(a.title)}</b><small class="dim">${plural(a.count, 'photo')} · ${a.picks.length} picked${a.in_park ? ' · national park' : ''}</small></button>`).join('')}</div>` : '<div class="empty"><b>No albums yet</b><span>An album needs at least three photos taken around the same time.</span></div>';
    $$('[data-alb]', body).forEach((b) => (b.onclick = () => open(albums[+b.dataset.alb])));
  };
  const open = (a) => {
    const on = new Set(a.picks);
    body.innerHTML = `<div class="row-sw"><button class="btn ghost sm" data-back>← All albums</button><span class="dim" style="font-size:12.5px">${plural(a.count, 'photo')} in the album${a.similar_left_out ? ` · ${a.similar_left_out} near-duplicates left out` : ''}${a.rejected ? ` · ${a.rejected} rejected` : ''}</span></div>
      <div class="field"><label>Title</label><input class="input" data-title maxlength="120" value="${esc(a.title)}"></div>
      <div class="fd-form">
        <div class="field"><label>Music</label><select class="input" data-music><option value="none">No music</option><option value="auto">Pick a song for me</option>${songs.length ? `<optgroup label="From your music library">${songs.map((t) => `<option value="${t.id}">${esc(t.title)} · ${fmtDur(t.duration)}</option>`).join('')}</optgroup>` : ''}</select></div>
        <div class="field"><label>Each photo stays for</label><select class="input" data-hold>${[['', 'Automatic'], [1, '1 second'], [1.5, '1½ seconds'], [2.5, '2½ seconds'], [4, '4 seconds'], [6, '6 seconds']].map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select></div>
        <div class="field"><label>Shape</label><select class="input" data-aspect><option value="">Wide (16:9)</option><option value="9:16">Vertical (9:16)</option><option value="1:1">Square</option></select></div>
        <label class="fd-check"><input type="checkbox" data-shutter checked> A shutter sound as each photo comes in</label>
      </div>
      <span class="dim" style="font-size:12.5px">Click a photo to leave it out or put it back. <span data-n></span></span>
      <div class="alb-picks">${a.picks.map((id) => `<button class="alb-p on" data-p="${id}" aria-pressed="true"><img src="/api/clips/${id}/thumb" alt="" loading="lazy"></button>`).join('')}</div>
      <div style="display:flex;gap:8px;justify-content:flex-end"><button class="btn primary" data-make>Make a video of this album</button></div>`;
    const say = () => { $('[data-n]', body).textContent = `${plural(on.size, 'photo')} in the video.`; $('[data-make]', body).disabled = !on.size; };
    say();
    $('[data-back]', body).onclick = list;
    $$('[data-p]', body).forEach((b) => (b.onclick = () => { const id = +b.dataset.p; if (on.has(id)) on.delete(id); else on.add(id); b.classList.toggle('on', on.has(id)); b.setAttribute('aria-pressed', on.has(id)); say(); }));
    $('[data-make]', body).onclick = async (ev) => {
      ev.target.disabled = true;
      try { await api('/photos/albums/video', { method: 'POST', body: { ids: a.picks.filter((id) => on.has(id)), title: $('[data-title]', body).value, music: $('[data-music]', body).value, shutter: $('[data-shutter]', body).checked, hold: +$('[data-hold]', body).value || null, aspect: $('[data-aspect]', body).value || null } }); toast('Making the video. It appears on the Videos screen when it is done.'); pollJobs(true); close(); } catch (e) { toast(e.message); ev.target.disabled = false; }
    };
  };
  list();
}
// Make a story longer or shorter: a slider for the length, then a new version is cut.
function lengthDialog(id, now, title, onDraft) {   // onDraft: the editor takes the new cut onto its timeline; nothing is rendered
  const bg = document.createElement('div');
  const top = Math.max(180, Math.ceil(now * 3 / 30) * 30), fmt = (t) => `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, '0')}`;
  bg.className = 'modal-bg';
  bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="Change the length" style="max-width:520px">
    <div class="head"><div class="t"><h2>Change the length</h2><span class="dim" style="font-size:12.5px">${esc(title || '')} · now ${fmt(now)}</span></div></div>
    <div class="len-big mono" data-say>${fmt(now)}</div>
    <input type="range" min="10" max="${top}" step="5" value="${Math.round(now / 5) * 5}" data-len aria-label="How long the video should be" style="width:100%;accent-color:var(--accent)">
    <div style="display:flex;gap:6px;flex-wrap:wrap">${[15, 30, 60, 90, 120, 180, 300].map((t) => `<button class="chip" data-to="${t}">${fmt(t)}</button>`).join('')}</div>
    <div class="field" data-longer hidden><label>Where more footage may come from</label><select class="input" data-side><option value="around">Around the video: before its first clip and after its last</option><option value="before">Only before its first clip</option><option value="after">Only after its last clip</option><option value="days">Between two dates I choose</option></select>
      <div data-days hidden style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><input class="input" type="date" data-since aria-label="First day" style="width:auto"><span class="dim">to</span><input class="input" type="date" data-until aria-label="Last day" style="width:auto"></div>
      <label data-hl>Take more footage shot within</label><select class="input" data-hours>${[[6, '6 hours of this video'], [24, 'a day'], [72, 'three days'], [168, 'a week'], [720, 'a month']].map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select>
      <label style="display:flex;gap:8px;align-items:center;font-size:13px"><input type="checkbox" data-wider checked> Look further away when that is not enough</label><span class="dim" data-room style="font-size:12.5px"></span></div>
    <span class="dim" data-what style="font-size:12.5px"></span>
    <div style="display:flex;gap:8px;justify-content:flex-end"><button class="btn ghost" data-no>Cancel</button><button class="btn primary" data-go disabled>Make this version</button></div></div>`;
  document.body.append(bg);
  let room = null;
  const roomSay = () => { if (!room) return; const w = room.within.find((x) => x.hours === +$('[data-hours]', bg).value); $('[data-room]', bg).textContent = `${w && w.clips ? plural(w.clips, 'unused clip') : 'No unused clips'} in that time${room.moments ? `, and ${plural(room.moments, 'more good moment')} in the clips already used` : ''}. ${room.within.map((x) => `${x.hours < 24 ? x.hours + ' h' : x.hours / 24 + ' d'}: ${x.clips}`).join(' · ')}`; };
  api(`/stories/${id}/length`).then((x) => { room = x; roomSay(); }).catch(() => {});
  $('[data-hours]', bg).onchange = roomSay;
  $('[data-side]', bg).onchange = (e) => { const days = e.target.value === 'days'; $('[data-days]', bg).hidden = !days; $('[data-days]', bg).style.display = days ? 'flex' : 'none'; for (const k of ['[data-hours]', '[data-hl]', '[data-room]']) $(k, bg).hidden = days; $('[data-wider]', bg).closest('label').hidden = days; };
  $('[data-days]', bg).style.display = 'none';
  const r = $('[data-len]', bg), go = $('[data-go]', bg);
  const show = () => {
    const v = +r.value;
    $('[data-say]', bg).textContent = fmt(v);
    go.disabled = Math.abs(v - now) < 1;
    $('[data-longer]', bg).hidden = v <= now + 1;
    go.textContent = v > now ? 'Extend to ' + fmt(v) : v < now ? 'Shorten to ' + fmt(v) : 'Make this version';
    if (onDraft && !go.disabled) { $('[data-what]', bg).textContent = (v > now ? 'Longer: the best unused footage from that time (shot the same way, vertical or horizontal) comes onto the timeline where it belongs, then other good moments of the clips already in it.' : 'Shorter: the weakest shots leave the timeline (never the first or the last), then the rest are trimmed.') + ' It happens here in the editor; nothing is written until you press Render.'; return; }
    $('[data-what]', bg).textContent = go.disabled ? 'Drag to the length you want.' : v > now
      ? 'Longer: the best unused footage from that time is added, each shot where it belongs, then other good moments of the clips already in it. Only if that is still not enough do the shots run longer; the new version says what it found. This one stays.'
      : 'Shorter: the weakest shots are left out (never the first or the last), then the rest are trimmed. A new version is made; this one stays.';
  };
  r.oninput = show;
  $$('[data-to]', bg).forEach((b) => (b.onclick = () => { if (+b.dataset.to > +r.max) r.max = b.dataset.to; r.value = b.dataset.to; show(); }));
  const close = () => bg.remove();
  $('[data-no]', bg).onclick = close;
  bg.onclick = (e) => { if (e.target === bg) close(); };
  go.onclick = async () => {
    go.disabled = true;
    if (onDraft) { try { const d = await api(`/stories/${id}/length`, { method: 'POST', body: { draft: true, seconds: +r.value, hours: +$('[data-hours]', bg).value, wider: $('[data-wider]', bg).checked, ...($('[data-side]', bg).value === 'days' ? { since: $('[data-since]', bg).value || null, until: $('[data-until]', bg).value || null } : { side: $('[data-side]', bg).value }) } }); close(); onDraft(d); } catch (e) { toast(e.message); go.disabled = false; } return; }
    try { await api(`/stories/${id}/length`, { method: 'POST', body: { seconds: +r.value, hours: +$('[data-hours]', bg).value, wider: $('[data-wider]', bg).checked, ...($('[data-side]', bg).value === 'days' ? { since: $('[data-since]', bg).value || null, until: $('[data-until]', bg).value || null } : { side: $('[data-side]', bg).value }) } }); toast('Cutting the new version. It appears on the Videos screen when it is done.'); pollJobs(true); close(); } catch (e) { toast(e.message); go.disabled = false; }
  };
  show(); r.focus();
}
window.lengthDialog = lengthDialog;
// Regenerate: a fresh version of a video with the same song, in the order it was shot.
function freshDialog(id, title, onDraft) {   // onDraft: the editor takes the new cut onto its timeline
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="Regenerate" style="max-width:560px">
    <div class="head"><div class="t"><h2>Regenerate</h2><span class="dim" style="font-size:12.5px">${esc(title || '')}</span></div></div>
    <span class="dim" style="font-size:12.5px">${onDraft ? 'Reworks the timeline here in the editor; nothing is written until you press Render.' : 'Makes a new version beside this one.'} The song, the shape and the look stay. Shots are put in the order they were filmed, earliest first.</span>
    <div class="stack" style="gap:6px">
      <label class="kind-row"><input type="radio" name="fr" value="cuts" checked><span><b>Freshen the cuts</b><small>The same footage. Strong, steady shots run a little longer, weaker ones shorter, and some clips show another good moment. The length stays what it is.</small></span></label>
      <label class="kind-row"><input type="radio" name="fr" value="more"><span><b>Bring in more from around that time</b><small>Adds the best unused footage shot near it, each where it belongs in time. The video gets longer.</small></span></label>
      <label class="kind-row"><input type="radio" name="fr" value="both"><span><b>Both</b><small>Retimed cuts and more footage.</small></span></label></div>
    <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center">More footage comes from within <select class="input sm" data-h style="width:auto">${[[2, '2 hours'], [6, '6 hours'], [24, 'a day'], [72, '3 days'], [168, 'a week']].map(([v, l]) => `<option value="${v}" ${v === 6 ? 'selected' : ''}>${l}</option>`).join('')}</select> of it</label>
    <div class="row-sw"><span></span><span style="display:flex;gap:8px"><button class="btn" data-cancel>Cancel</button><button class="btn primary" data-ok>Regenerate</button></span></div></div>`;
  document.body.append(bg);
  const close = () => bg.remove();
  $('[data-cancel]', bg).onclick = close;
  bg.onclick = (e) => { if (e.target === bg) close(); };
  $('[data-ok]', bg).onclick = async () => {
    if (onDraft) { try { const d = await api(`/stories/${id}/refresh`, { method: 'POST', body: { draft: true, how: $('[name="fr"]:checked', bg).value, hours: +$('[data-h]', bg).value } }); close(); onDraft(d); } catch (e) { toast(e.message); } return; }
    try { await api(`/stories/${id}/refresh`, { method: 'POST', body: { how: $('[name="fr"]:checked', bg).value, hours: +$('[data-h]', bg).value } }); close(); toast('Making a fresh version. It appears on the Videos screen when it is done.'); pollJobs(true); }
    catch (e) { toast(e.message); }
  };
}
window.freshDialog = freshDialog;
// Touch up: the same video with a mood, the clips matched to each other, and cinema bars.
const MOOD_NAMES = { '': 'Natural', polish: 'Polished', golden: 'Golden hour', moody: 'Moody', cinema: 'Cinema (teal and warm)', faded: 'Faded film', dreamy: 'Dreamy', crisp: 'Crisp', vivid: 'Vivid', warm: 'Warm', cool: 'Cool', bw: 'Black & white', film: 'Black & white film' };
function touchDialog(id, title, now = {}) {
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  bg.innerHTML = `<div class="panel modal" role="dialog" aria-modal="true" aria-label="Touch up" style="max-width:560px">
    <div class="head"><div class="t"><h2>Touch up</h2><span class="dim" style="font-size:12.5px">${esc(title || '')}</span></div></div>
    <span class="dim" style="font-size:12.5px">Makes a new version beside this one. The cuts, the order and the music stay exactly as they are; only the picture changes. Your original files are not touched.</span>
    <div class="field"><label>Mood</label><div class="scenes" data-moods>${Object.entries(MOOD_NAMES).map(([k, n]) => `<button type="button" class="chip ${(now.look || '') === k ? 'on' : ''}" data-mood="${k}">${n}</button>`).join('')}</div></div>
    <label class="kind-row"><input type="checkbox" data-even ${now.even === false ? '' : 'checked'}><span><b>Match the clips to each other</b><small>Each clip’s colour and contrast is nudged toward the middle of the video’s, so a drone shot and a phone shot sit together.</small></span></label>
    <label class="kind-row"><input type="checkbox" data-bars ${now.bars ? 'checked' : ''}><span><b>Cinema bars</b><small>Black bars top and bottom for the 2.39:1 widescreen of a film. Widescreen videos only; the top and bottom of the picture are covered.</small></span></label>
    <div class="row-sw"><span></span><span style="display:flex;gap:8px"><button class="btn" data-cancel>Cancel</button><button class="btn primary" data-ok>Touch up</button></span></div></div>`;
  document.body.append(bg);
  let mood = now.look || '';
  const close = () => bg.remove();
  $$('[data-mood]', bg).forEach((b) => (b.onclick = () => { mood = b.dataset.mood; $$('[data-mood]', bg).forEach((x) => x.classList.toggle('on', x === b)); }));
  $('[data-cancel]', bg).onclick = close;
  bg.onclick = (e) => { if (e.target === bg) close(); };
  $('[data-ok]', bg).onclick = async () => {
    try { await api(`/stories/${id}/touchup`, { method: 'POST', body: { mood, bars: $('[data-bars]', bg).checked, even: $('[data-even]', bg).checked } }); close(); toast('Touching it up. The new version appears on the Videos screen when it is done.'); pollJobs(true); }
    catch (e) { toast(e.message); }
  };
}
window.touchDialog = touchDialog;
const resolveSay = (r) => `${r.missing.length ? `Saved, but ${plural(r.missing.length, 'source file')} can’t be found right now: plug the drive in before opening it. ` : ''}In DaVinci Resolve: File → Import → Timeline, and choose the .xml file. It opens with your original clips${r.music ? ' and the music on its own track' : ''}. Premiere Pro opens the same file.`;
async function exportResolve(id) {
  try { const r = await api(`/stories/${id}/timeline`, { method: 'POST' }); toast(resolveSay(r)); } catch (e) { toast(e.message); }
}
function packPanel(s) {
  const p = s.pack;
  if (!p) return '';
  // the new menu keeps posting on Publish: a video card only says its words are ready and links there
  if (document.body.classList.contains('lay-new')) return `<div class="pack-line"><span class="dim">Title, caption and hashtags are written${(p.fits || []).length ? ` · fits ${esc(p.fits.join(', '))}` : ''}</span><a class="btn sm" href="#approve" data-pub="${s.id}" title="The words, the thumbnail, the export for upload and the schedule are on Publish">Publish…</a></div>`;
  const links = [...new Map((p.fits || []).map((f) => POST_LINKS[f]).filter(Boolean).map((l) => [l[1], l])).values()];
  return `<div class="pack" data-pack="${s.id}">
    <div class="row-sw"><span class="eyebrow">Ready to post</span><span class="scenes">${(p.fits || []).map((f) => `<span class="chip good">${esc(f)}</span>`).join('')}</span></div>
    <div class="pack-grid">
      <div class="pack-th">${p.thumbnail ? `<img class="pack-thumb r${s.aspect.replace(':', 'x')}" src="/api/stories/${s.id}/thumbnail?v=${encodeURIComponent(JSON.stringify(p.thumb || s.id))}" alt="Thumbnail" loading="lazy">` : ''}<button class="btn sm" data-thumb>Title thumbnail…</button></div>
      <div class="stack" style="gap:8px;min-width:0;flex:1">
        <div class="field"><label>Title</label><input class="input" data-f="title" value="${esc(p.title)}" maxlength="100"></div>
        <div class="field"><label>Caption</label><textarea class="input" data-f="caption" rows="2">${esc(p.caption)}</textarea></div>
        <div class="field"><label>Hashtags</label><input class="input mono" data-f="hashtags" value="${esc((p.hashtags || []).join(' '))}" style="font-size:12px"></div>
      </div>
    </div>
    <div class="th-make" data-thbox hidden></div>
    <div class="dim" style="font-size:11.5px">Written by ${esc(p.writer === 'template' ? 'a simple template' : p.writer)}</div>
    <div class="pack-go">
      <button class="btn sm primary" data-kit title="Puts the video (named after its title), the thumbnail, the description with hashtags, and the subtitles file if the video has a script, in one folder and opens it. Drag the video from there onto the upload page. Nothing is uploaded by the app.">Export for upload</button>
      <button class="btn sm" data-save title="Keeps your title, caption and hashtags">Save wording</button>
      <button class="btn sm" data-copy>Copy caption</button>
      ${links.map((l) => `<a class="btn sm" href="${l[1]}" target="_blank" rel="noopener" data-post title="Opens the page in your browser. You upload the file yourself.">${l[0]}</a>`).join('')}
    </div>
    <div class="pack-kit dim" data-kitsay hidden></div>
  </div>`;
}

// Fonts you imported. The picker lists them, loads them for previews, and can import more.
const fontLib = { list: null, loaded: new Set() };
async function fontList(fresh) {
  if (!fontLib.list || fresh) fontLib.list = (await api('/fonts')).fonts;
  for (const f of fontLib.list) {
    if (fontLib.loaded.has(f.family)) continue;
    fontLib.loaded.add(f.family);
    new FontFace(f.family, `url(/api/fonts/file?family=${encodeURIComponent(f.family)})`).load().then((x) => document.fonts.add(x)).catch(() => {});
  }
  return fontLib.list;
}
const fontOptions = (list, cur, usual) => `<option value="">${usual}</option>${list.map((f) => `<option value="${esc(f.family)}" ${cur === f.family ? 'selected' : ''} style="font-family:'${esc(f.family)}'">${esc(f.family)}</option>`).join('')}<option value="+">Import font files or a .zip…</option><option value="@">Get a font from the web…</option>${cur && list.some((f) => f.family === cur) ? '<option value="-">Remove this font from the app</option>' : ''}`;
// Handles the two action rows of a font <select>. Returns the chosen family ('' = usual), or null when the list changed and must be redrawn.
async function fontPicked(sel, cur) {
  if (sel.value === '+') {
    const files = await new Promise((done) => { const i = document.createElement('input'); i.type = 'file'; i.accept = '.ttf,.otf,.zip'; i.multiple = true; i.onchange = () => done([...i.files]); i.oncancel = () => done([]); i.click(); });
    let last = cur, bad = 0;
    for (const f of files) {
      const res = await fetch(`/api/fonts?name=${encodeURIComponent(f.name)}`, { method: 'PUT', body: f });
      const d = await res.json().catch(() => ({}));
      if (res.ok) { last = d.family; if (d.skipped.length) toast(`${plural(d.skipped.length, 'file')} in ${f.name} could not be read as fonts`); } else { bad++; toast(d.detail || `${f.name} could not be imported`); }
    }
    if (files.length > bad) toast(`${plural(files.length - bad, 'font file')} imported. Your original files were not changed.`);
    await fontList(true);
    return { family: last, redraw: true };
  }
  if (sel.value === '@') {
    const text = prompt('Type the name of a font on Google Fonts (for example Bebas Neue, Playfair Display, Pacifico, Permanent Marker), or paste a link to a .ttf, .otf or .zip font file.\n\nThe app downloads that one font and keeps it. Google Fonts are free to use in videos; for a font from another site, check its licence.');
    if (!text || !text.trim()) { sel.value = cur || ''; return { family: cur, redraw: false }; }
    try {
      const d = await api('/fonts/web', { method: 'POST', body: { text } });
      await fontList(true);
      toast(d.families.length > 1 ? `${d.families.length} fonts added: ${d.families.slice(0, 4).join(', ')}` : `${d.family} added`);
      return { family: d.family, redraw: true };
    } catch (e) { toast(e.message); sel.value = cur || ''; return { family: cur, redraw: false }; }
  }
  if (sel.value === '-') {
    await api(`/fonts?family=${encodeURIComponent(cur)}`, { method: 'DELETE' });
    await fontList(true); toast('Removed from the app. Your original font file is untouched.');
    return { family: '', redraw: true };
  }
  return { family: sel.value, redraw: false };
}

// Make a thumbnail with the title on it, from the frame that best matches the words.
async function thumbMaker(el, id, title) {
  const box = $('[data-thbox]', el);
  if (!box.hidden) { box.hidden = true; return; }
  box.hidden = false; box.innerHTML = '<span class="dim">Looking for the frame that fits the title…</span>';
  let o;
  try { o = await api(`/stories/${id}/thumbnail/options?title=${encodeURIComponent(title)}`); } catch (e) { box.innerHTML = `<span class="dim">${esc(e.message)}</span>`; return; }
  const now = o.now || {};
  let fl = await fontList().catch(() => []);
  const t = { font: now.font && fl.some((f) => f.family === now.font) ? now.font : '', title: now.title || o.title, style: now.style && now.style !== 'plain' ? now.style : 'bold', place: now.place || 'bottom', pick: o.best };
  if (now.at != null) { const i = o.frames.findIndex((f) => Math.abs(f.at - now.at) < 0.06); if (i >= 0) t.pick = i; }
  const draw = () => {
    box.innerHTML = `
      <div class="th-row">
        <div class="field" style="flex:2;min-width:180px"><label>Words on the thumbnail</label><input class="input" data-tt maxlength="70" value="${esc(t.title)}"></div>
        <div class="field"><label>Look</label><select class="input" data-ts>${Object.entries(o.styles).map(([k, n]) => `<option value="${k}" ${t.style === k ? 'selected' : ''}>${esc(n)}</option>`).join('')}<option value="plain" ${t.style === 'plain' ? 'selected' : ''}>No words: the frame only</option></select></div>
        <div class="field"><label>Font</label><select class="input" data-tf style="max-width:190px">${fontOptions(fl, t.font, 'The look’s own font')}</select></div>
        <div class="field"><label>Words sit at the</label><select class="input" data-tp>${o.places.map((k) => `<option value="${k}" ${t.place === k ? 'selected' : ''}>${k}</option>`).join('')}</select></div>
      </div>
      <div class="field"><label>Frame · ${o.matched ? 'the one marked is the closest match to the words' : 'the one marked is the best-scored shot (turn on content search to match the words)'}</label>
        <div class="th-frames" role="radiogroup">${o.frames.map((f, i) => `<button role="radio" aria-checked="${i === t.pick}" data-fr="${i}" title="${esc(f.name)} · ${fmtDur(f.at)}"><img src="/api/clips/${f.clip_id}/thumb" alt="${esc(f.name)}" loading="lazy">${i === o.best ? `<span class="badge">${o.matched ? 'Best match' : 'Best shot'}</span>` : ''}</button>`).join('')}</div></div>
      <div class="row-sw"><button class="btn sm" data-tm>Find the frame for these words</button><span style="display:flex;gap:6px"><button class="btn sm ghost" data-tx>Close</button><button class="btn sm primary" data-tg>Make thumbnail</button></span></div>`;
    $('[data-tt]', box).oninput = (ev) => (t.title = ev.target.value);
    $('[data-ts]', box).onchange = (ev) => (t.style = ev.target.value);
    $('[data-tp]', box).onchange = (ev) => (t.place = ev.target.value);
    $('[data-tf]', box).onchange = async (ev) => { const r = await fontPicked(ev.target, t.font); t.font = r.family; if (r.redraw) { fl = fontLib.list; draw(); } };
    $$('[data-fr]', box).forEach((b) => (b.onclick = () => { t.pick = +b.dataset.fr; $$('[data-fr]', box).forEach((x) => x.setAttribute('aria-checked', x === b)); }));
    $('[data-tx]', box).onclick = () => (box.hidden = true);
    $('[data-tm]', box).onclick = async () => { try { const n = await api(`/stories/${id}/thumbnail/options?title=${encodeURIComponent(t.title)}`); o.frames = n.frames; o.best = n.best; o.matched = n.matched; t.pick = n.best; draw(); } catch (e) { toast(e.message); } };
    $('[data-tg]', box).onclick = async (ev) => {
      ev.target.disabled = true;
      try {
        const p = await api(`/stories/${id}/thumbnail`, { method: 'POST', body: { title: t.title, style: t.style, place: t.place, at: o.frames[t.pick]?.at ?? null, font: t.font || null } });
        const s = state.stories.find((x) => x.id === +id); if (s) s.pack = p;
        let img = $('.pack-thumb', el);
        el.dispatchEvent(new CustomEvent('thumb'));
        if (!img && $('.pack-th', el)) { img = document.createElement('img'); img.className = `pack-thumb r${(s?.aspect || '16:9').replace(':', 'x')}`; img.alt = 'Thumbnail'; $('.pack-th', el).prepend(img); }
        if (img) img.src = `/api/stories/${id}/thumbnail?v=${Date.now()}`;
        toast('Thumbnail saved beside the video as a .jpg');
      } catch (e) { toast(e.message); }
      ev.target.disabled = false;
    };
  };
  draw();
}

// Make a story again with its cuts following the music differently, or on marks you tap.
async function recutPanel(v, id) {
  const box = $(`[data-recutbox="${id}"]`, v);
  if (!box.hidden) { box.hidden = true; return; }
  box.hidden = false; box.innerHTML = '<span class="dim">Loading…</span>';
  let plan;
  try { plan = (await api(`/stories/${id}/plan`)).plan; } catch (e) { box.innerHTML = `<span class="dim">${esc(e.message)}</span>`; return; }
  const s = state.stories.find((x) => x.id === id);
  const track = plan.track;
  const photos = plan.scenes.some((sc) => sc.segments.some((g) => g.kind === 'photo'));
  if (!state.tracks.length) { try { state.tracks = await api('/music'); } catch { /* the list stays empty */ } }
  const songs = state.tracks.filter((x) => x.status === 'analyzed' && !x.dup_of && !x.missing);
  let around = [];
  try { around = (await api(`/stories/${id}/songs`)).songs.filter((x) => x.track_id !== plan.track?.id); } catch { /* the plain list still works */ }
  const aroundIds = new Set(around.map((x) => x.track_id));
  const t = { sync: plan.sync || 'off', shutter: !!plan.render?.shutter, song: '' };
  box.innerHTML = `
    <div class="th-row">
      <div class="field" style="flex:1;min-width:220px"><label>Song</label><select class="input" data-rk ${songs.length ? '' : 'disabled'}><option value="">${track ? `Keep “${esc(track.title)}”` : 'No song'}</option>${songs.length > (track ? 1 : 0) ? '<option value="0">Pick a different one for me</option>' : ''}${around.length ? `<optgroup label="Added to your playlists around when this was filmed">${around.map((x) => `<option value="${x.track_id}">${esc(x.title)} · ${esc(x.playlist)}, ${esc(x.added_on)}</option>`).join('')}</optgroup><optgroup label="The rest of your library">` : ''}${songs.filter((x) => x.id !== track?.id && !aroundIds.has(x.id)).map((x) => `<option value="${x.id}">${esc(x.tags?.title || x.title)}${x.bpm ? ` · ${Math.round(x.bpm)} bpm` : ''}</option>`).join('')}${around.length ? '</optgroup>' : ''}</select>${around.length ? `<span class="dim" style="font-size:12px">${plural(around.length, 'song')} from your playlists around then ${around.length === 1 ? 'is' : 'are'} listed first.</span>` : ''}</div>
      <div class="field" style="flex:1;min-width:220px"><label>How the cuts follow the music${track ? ` (♪ ${esc(track.title)})` : ''}</label><select class="input" data-rs ${track || songs.length ? '' : 'disabled'}>${SYNCS.map(([k, n, d]) => `<option value="${k}" ${t.sync === k ? 'selected' : ''}>${n}: ${d}</option>`).join('')}</select></div>
      ${photos ? `<label class="fd-check"><input type="checkbox" data-rh ${t.shutter ? 'checked' : ''}> Camera shutter sound as each photo comes in</label>` : ''}
    </div>
    ${track || songs.length ? '' : '<span class="dim" style="font-size:12.5px">The music library is empty, so there is no beat to follow. Add songs on the Music screen first.</span>'}
    <div class="row-sw"><span>${track ? '<button class="btn sm" data-rt>Tap the cuts on this song…</button>' : ''}</span><span style="display:flex;gap:6px"><button class="btn sm ghost" data-rx>Close</button><button class="btn sm primary" data-rg>Render</button></span></div>
    <span class="dim" style="font-size:12px">Same clips, order and song. The new version is saved as a new video; this one is kept.</span>`;
  $('[data-rs]', box).onchange = (ev) => (t.sync = ev.target.value);
  if (songs.length) songFinder($('[data-rk]', box));
  $('[data-rk]', box).onchange = (ev) => { t.song = ev.target.value; if ($('[data-rt]', box)) $('[data-rt]', box).disabled = t.song !== ''; };
  if ($('[data-rh]', box)) $('[data-rh]', box).onchange = (ev) => (t.shutter = ev.target.checked);
  $('[data-rx]', box).onclick = () => (box.hidden = true);
  if ($('[data-rt]', box)) $('[data-rt]', box).onclick = () => { closeTap(); state.tapping = track.id; state.tapReturn = { id, title: s?.title || plan.title, shutter: photos ? t.shutter : null }; state.vibe = 'all'; location.hash = '#music'; };
  $('[data-rg]', box).onclick = (ev) => recut(id, track || t.song !== '' ? t.sync : null, photos ? t.shutter : null, ev.target, t.song === '' ? null : +t.song);
}
async function recut(id, sync, shutter, btn, track_id = null) {
  if (btn) btn.disabled = true;
  try { await api(`/stories/${id}/recut`, { method: 'POST', body: { sync, shutter, track_id } }); toast('Rendering the new version. It appears on the Videos screen when it is done.'); pollJobs(true); return true; }
  catch (e) { toast(e.message); if (btn) btn.disabled = false; return false; }
}

function stylePanel() {
  const st = state.style;
  if (!st) return '';
  const p = st.profile;
  const mine = st.mode === 'mine' && p;
  return `<div class="panel pad stack" id="stylePanel">
    <div class="head"><div class="t"><h2>Editing style</h2><span class="dim" style="font-size:12.5px">${mine ? 'New videos follow how you cut your own videos.' : 'New videos use the tool’s recommended cut.'} A typed request still wins where it is specific.</span></div>
      <div class="seg" id="modeSeg"><button data-m="recommended" class="${mine ? '' : 'on'}">Recommended</button><button data-m="mine" class="${mine ? 'on' : ''}" ${p ? '' : 'disabled title="Learn your style first"'}>My style</button></div></div>
    ${p ? `<div class="scenes"><span class="dim" style="font-size:12px">Learned from ${[p.videos ? plural(p.videos, 'video') : '', p.edits_learned ? plural(p.edits_learned, 'editor render') : ''].filter(Boolean).join(' + ')} · ${p.shots_measured} shots:</span>${p.summary.map((x) => `<span class="chip ${mine ? 'amber' : ''}">${esc(x)}</span>`).join('')}${Object.entries(p.sections || {}).map(([k, s]) => `<span class="chip info" title="Your usual shot length during song ${esc(k)} sections">${esc(k)}: ${s}s</span>`).join('')}</div>` : '<span class="dim" style="font-size:12.5px">Point this at a folder of videos you have already finished—or just render edits in the Video editor and the app learns your style automatically.</span>'}
    <div data-jobs="style" hidden></div>
    <div class="row-sw"><button class="btn" id="learnStyle">${ICON.folder}${p ? 'Study more finished videos…' : 'Learn from my finished videos…'}</button>
      ${st.videos.length ? `<details class="studied"><summary class="dim">${plural(st.videos.length, 'video')} studied</summary>${st.videos.map((x) => `<div class="row-sw"><span><b style="font-weight:500">${esc(x.title)}</b> <span class="dim mono" style="font-size:11.5px">${x.error ? 'could not be read' : `${fmtDur(x.duration)} · ${x.cuts} cuts · ${x.shot_seconds} s shots${x.on_beat != null ? ` · ${Math.round(x.on_beat * 100)}% in time` : ''}`}</span></span><button class="btn ghost sm" data-unlearn="${x.id}" title="Stops counting this video. The file is not touched.">Remove</button></div>`).join('')}</details>` : ''}</div>
  </div>`;
}

render.stories = () => {
  const v = $('#v-stories');
  const KINDS = { video: 'Video only', photos: 'Photos only', both: 'Video and photos' };
  const SORTS = { newest: ['Newest first', (a, b) => b.id - a.id], oldest: ['Oldest first', (a, b) => a.id - b.id], shot: ['Date shot, latest first', (a, b) => String(b.started_at || '').localeCompare(String(a.started_at || ''))], long: ['Longest first', (a, b) => (b.duration || 0) - (a.duration || 0)], short: ['Shortest first', (a, b) => (a.duration || 0) - (b.duration || 0)], title: ['Title, A to Z', (a, b) => String(a.title).localeCompare(String(b.title))] };
  const every = state.stories;
  if (state.skind && !every.some((s) => s.made_of === state.skind)) state.skind = '';
  const songsOf = (s) => (s.songs && s.songs.length ? s.songs : ['']);
  const songCount = {};
  every.forEach((s) => songsOf(s).forEach((t) => { songCount[t] = (songCount[t] || 0) + 1; }));
  if (state.ssong != null && !(state.ssong in songCount)) state.ssong = null;
  const nDrafts = every.filter((s) => s.draft).length;
  if (!nDrafts) state.sdraft = false;
  const made = every.filter((s) => !!s.draft === !!state.sdraft && (!state.skind || s.made_of === state.skind) && (state.ssong == null || songsOf(s).includes(state.ssong))).sort(SORTS[state.ssort || 'newest'][1]);
  const busy = new Set(state.jobs.filter((j) => j.kind === 'story' && (j.status === 'running' || j.status === 'queued')).map((j) => j.title));
  const ps = state.promptStatus;
  state.smarked ||= new Set();
  for (const id of [...state.smarked]) if (!made.some((s) => s.id === id)) state.smarked.delete(id);
  const cards = made.map((s) => `
    <div class="panel story ${state.smarked.has(s.id) ? 'marked' : ''}" data-scard="${s.id}">
      <div class="frame r${(s.aspect || '16:9').replace(':', 'x')}">${s.work_at && s.exists ? `<a class="work-badge" href="#editor/${s.id}" title="Changes saved in the editor ${new Date(s.work_at).toLocaleString()}, not rendered yet: open it to carry on, or Render">✎ Changes not rendered</a>` : ''}${s.exists ? `<video preload="metadata" playsinline controls src="/api/stories/${s.id}/video#t=0.5" data-vid="${s.id}"></video>` : s.unrendered ? `<a class="ph" href="#editor/${s.id}" style="text-decoration:none">Laid out, not rendered yet. Open it in the editor and press Render.</a>` : s.on_drive ? `<div class="ph">${s.drive_here ? 'Saved on your drive and cleaned off this computer' : 'Saved on your drive, which is not connected'}: <span class="mono" style="font-size:11px;word-break:break-all">${esc(s.on_drive)}</span></div>` : '<div class="ph">The video file was moved or deleted</div>'}</div>
      <div class="body">
        <div class="row-sw"><b>${esc(s.title)}</b><span style="display:flex;gap:8px;align-items:center"><span class="chip info" title="${s.made_of === 'both' ? `${plural(s.videos, 'clip')} and ${plural(s.photos, 'photo')}` : ''}">${KINDS[s.made_of] || ''}</span><span class="chip ${s.mode === 'mine' ? 'amber' : ''}">${s.mode === 'mine' ? 'My style' : 'Recommended'}</span><span class="mono dim" style="font-size:12px">${fmtDur(s.duration)}</span></span></div>
        <div class="dim" style="font-size:12px">${plural(s.clips, 'clip')} · ${plural(s.scenes.length, 'scene')}${s.track ? ` · ♪ ${esc(s.track)}` : ''}</div>
        ${s.prompt ? `<div class="asked"><span class="dim">You asked:</span> “${esc(s.prompt)}”<div class="scenes" style="margin-top:6px">${(s.understood || []).map((u) => `<span class="chip amber">${esc(u)}</span>`).join('') || '<span class="dim">Nothing in that request was recognised, so the usual cut was made.</span>'}</div></div>` : ''}
        ${(s.notes || []).map((n) => `<div class="dim" style="font-size:12px">${esc(n)}</div>`).join('')}
        <div class="scenes">${s.scenes.map((sc, i) => `<button class="chip" data-seek="${s.id}" data-t="${sc.start}" title="Jump to this scene">${i + 1} · ${esc(sc.label)}</button>`).join('')}</div>
        ${s.exists ? packPanel(s) : ''}
        ${s.draft ? `<div class="draft-row"><span class="dim">The app made this on its own.</span><button class="btn sm primary" data-keep="${s.id}">Keep</button><button class="btn sm" data-forget="${s.id}" title="Takes it off the list. The video file stays in the folder your videos are saved to.">Discard</button></div>` : ''}
        <div class="st-path mono dim" title="${esc(s.path)}"><bdo dir="ltr">${esc(s.path)}</bdo></div>
        <div class="th-make" data-recutbox="${s.id}" hidden></div>
        <div class="st-btns"><a class="btn sm" href="#editor/${s.id}/cut" title="Opens the editor with the song ready to play: tap where each cut goes and the app fills the cuts with footage, bringing in more from around that time if needed. You can change the song there too.">Recut to the song</a><button class="btn sm" data-recut="${s.id}" title="Make this video again with a different song, or with the cuts following the music differently, without opening the editor">Quick recut</button><button class="btn sm key" data-touch="${s.id}" title="The same cut with a mood (a light colour grade), the clips matched to each other, and cinema bars">Touch up</button><button class="btn sm key" data-fresh="${s.id}" title="A fresh version with the same song and look: the cuts retimed, more footage from around that time, or both. Shots go in the order they were filmed.">Regenerate</button><button class="btn sm key" data-length="${s.id}" data-now="${s.duration}" title="Make it longer with more footage from around that time, or shorter by leaving out the weakest shots. Pick the length on a slider.">Extend / shorten</button><a class="btn sm primary" href="#editor/${s.id}" title="Change the shots, the song, the cuts and the look, then render a new version">Open in the editor</a><a class="btn sm" href="#script/${s.id}" title="Narration, subtitles and voiceover">Script</a><button class="btn sm" data-resolve="${s.id}" title="Saves a timeline file beside the video. DaVinci Resolve (and Premiere Pro) open it with your original clips, the cuts, the speed changes and the music on its own track, so you can keep editing there.">Export to Resolve</button><button class="btn sm key" data-reveal="${s.id}" title="Opens the video in Explorer or Finder, and the folders holding the clips it was cut from, with the first clip of each selected">Show files and sources</button><button class="btn ghost sm" data-forget="${s.id}" title="Removes it from this list. The video file is kept.">Remove</button></div>
        ${s.videos ? `<div class="more-row"><span class="dim">Add more from around that time:</span>${[['camera', 'Camera'], ['drone', 'Drone'], ['phone', 'Phone'], ['action', 'Action camera']].map(([k, l]) => `<button class="btn ghost sm" data-more-sort="${k}" data-sid="${s.id}" title="Makes a new version with up to 3 more of the best unused ${l.toLowerCase()} clips shot within 6 hours of this video, each set where it belongs in time. This version stays.">+ ${l}</button>`).join('')}</div>` : ''}
      </div>
    </div>`).join('');
  const rows = state.shoots.map((s) => {
    const n = every.filter((x) => x.shoot_id === s.id).length;
    const usable = s.keep + s.review + s.photos;
    const mixable = s.clips > 0 && s.photos > 0;
    const working = busy.has(`Video · ${s.name}`);
    return `<div class="card-detect">
      <div class="ico">${ICON.film}</div>
      <div class="txt"><b>${esc(s.name)}</b><small>${fmtDate(s.started_at)} · ${plural(s.keep, 'keeper')}${s.review ? ` · ${plural(s.review, 'close call')}` : ''}${s.photos ? ` · ${plural(s.photos, 'photo')}` : ''}${s.pending ? ` · ${s.pending} still analyzing` : ''}${n ? ` · ${plural(n, 'video', 'videos')} made` : ''}</small></div>
      <a class="btn ghost sm" href="#review/${s.id}">Review clips</a>
      ${mixable ? `<select class="input sm" data-use="${s.id}" aria-label="What the video is made of" style="width:auto" title="This shoot has film and photos. Video and photos sets the photos between the clips: film, a photo of the place, back to film."><option value="">Film and photos as they come</option><option value="both">Video and photos, woven</option><option value="video">Video only</option><option value="photos">Photos only</option></select>` : ''}
      <button class="btn" data-story="${s.id}" ${usable && !s.pending && !working ? '' : 'disabled'}>${working ? 'Cutting…' : n ? 'Build again' : 'Build video'}</button>
    </div>`;
  }).join('');
  const helpers = !ps ? '' : `
    <span>${ps.model ? `Requests are read by <b>${esc(ps.model)}</b>, running on this PC.` : 'Requests are read by built-in rules. For free-form wording, install <a href="https://ollama.com" target="_blank" rel="noopener">Ollama</a> and one model; it is free and runs on this PC.'}</span>
    <span>${ps.vision.ready ? 'Content search is on: you can ask for what is in the shot, like “the waves” or “no people”.' : ps.vision.packages ? `Content search is off. <button class="btn sm" id="visionOn">Turn on (one ${ps.vision.download_mb} MB download)</button>` : esc(ps.vision.why || 'Content search is not available.')}</span>`;
  v.innerHTML = `
    <div class="head"><div class="t"><span class="eyebrow">${state.skind || state.ssong != null ? `${made.length} of ` : ''}${plural(every.length, 'video', 'videos')}</span><h1>Videos</h1></div>
      <span style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;justify-content:flex-end">${state.smarked.size ? `<span class="bulk" style="margin:0"><b>${state.smarked.size} selected</b><button class="btn sm primary" id="selResolve">Export these to Resolve</button><button class="btn sm" id="selForget" title="Removes them from this list. The video files are kept.">Remove from the list</button><button class="btn sm ghost" id="selClear">Clear</button></span>` : made.length > 1 ? '<span class="dim" style="font-size:12px">Ctrl-click a card to select it, Shift-click for everything in between</span>' : ''}${made.length ? `<button class="btn" id="allResolve" title="One project file with a timeline for each of the ${plural(made.length, 'video', 'videos')} listed here, all pointing at your original clips. Opens in DaVinci Resolve and Premiere Pro.">Export all to Resolve</button>` : ''}<button class="btn" id="photoReels" hidden title="Indexing makes videos from film first. This makes a compilation for each shoot that holds only photos."></button><span class="muted" style="font-size:13px">Saved to <span class="mono">${esc(state.status?.config?.stories_root || '')}</span></span></span></div>
    ${state.shoots.length ? `<div class="panel pad stack ask">
      <div class="head"><h2>Describe the edit</h2></div>
      ${askWhenHtml()}
      <div class="row-sw" id="askSongBox" style="gap:8px;flex-wrap:wrap;justify-content:flex-start"></div>
      <div class="foot stack" id="askFoot" hidden></div>
      <textarea class="input" id="askText" rows="2" placeholder="e.g. 45 second vertical reel, fast cuts, drone only, energetic music" aria-label="Describe the edit you want">${esc(state.askText || '')}</textarea>
      <div class="scenes">${PRESETS.map(([n, t]) => `<button class="chip" data-preset="${esc(t)}">+ ${n}</button>`).join('')}</div>
      <div class="row-sw"><div class="scenes" id="askRead"></div><span style="display:flex;gap:8px;flex:none;flex-wrap:wrap"><button class="btn" id="askNow" title="One tap: cuts the video and renders it now, without opening the editor. It appears here when it is done.">Build and render now</button><button class="btn primary" id="askGo" title="Lays the best and good clips of that time on a timeline in the video editor, cut to a song. Nothing is rendered until you press Render there.">Build this edit</button></span></div>
      <div class="dim stack" style="font-size:12px;gap:4px">${helpers}</div>
    </div>` : ''}
    ${stylePanel()}
    <div class="ai-note">${ICON.spark}<span>Each shoot gets one video. Scenes follow the order you shot them, split by breaks in time and changes of place. Rejected clips and weaker duplicate takes are left out, and each clip gives its best moment. Every video comes with a thumbnail, title, caption and hashtags to review. Nothing is posted for you.</span></div>
    ${every.length ? `<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><select class="input" id="sSong" aria-label="Show only the videos that use a song" style="width:auto;max-width:300px"><option value="\u0000">Any song</option>${Object.keys(songCount).sort((a, b) => (a === '') - (b === '') || a.localeCompare(b)).map((t) => `<option value="${esc(t)}" ${state.ssong === t ? 'selected' : ''}>${t ? esc(t) : 'No music'} (${songCount[t]})</option>`).join('')}</select><div class="seg" id="sKinds"><button data-k="" class="${state.skind ? '' : 'on'}">All <span class="mono dim">${every.length}</span></button>${Object.entries(KINDS).map(([k, l]) => `<button data-k="${k}" class="${state.skind === k ? 'on' : ''}" ${every.some((s) => s.made_of === k) ? '' : 'disabled'}>${l} <span class="mono dim">${every.filter((s) => s.made_of === k).length}</span></button>`).join('')}</div>
      <label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center;margin-left:auto">Order<select class="input sm" id="sSort" style="width:auto">${Object.entries(SORTS).map(([k, [l]]) => `<option value="${k}" ${(state.ssort || 'newest') === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label></div>` : ''}
    ${nDrafts ? `<div class="grp-tabs in"><a class="${state.sdraft ? '' : 'on'}" href="#stories" data-sdraft="0">Finished (${every.length - nDrafts})</a><a class="${state.sdraft ? 'on' : ''}" href="#stories" data-sdraft="1">Drafts (${nDrafts})</a><span class="dim" style="font-size:12.5px">${state.sdraft ? 'Videos the app made on its own wait here until you keep or discard them.' : ''}</span></div>` : ''}
    ${made.length ? `<div class="stories">${cards}</div>` : `<div class="empty"><b>No videos yet</b><span>Index a drive or import a card from the Studio screen, then describe an edit above or build one from a shoot below.</span></div>`}
    ${state.shoots.length ? `<div class="stack"><div class="head"><h2>Build the standard cut</h2></div>${rows}</div>` : ''}`;

  const text = $('#askText', v);
  if (text) {
    const read = async () => {
      state.askText = text.value;
      const el = $('#askRead'); if (!el) return;
      if (!text.value.trim()) { el.innerHTML = '<span class="dim" style="font-size:12px">Leave it empty for the standard cut.</span>'; return; }
      try { const r = await api('/prompt/read', { method: 'POST', body: { prompt: text.value } }); if ($('#askRead')) $('#askRead').innerHTML = r.understood.map((u) => `<span class="chip amber">${esc(u)}</span>`).join('') || '<span class="dim" style="font-size:12px">Nothing recognised yet. Try a length, pace, format, music mood or “drone only”.</span>'; } catch { /* engine busy */ }
    };
    text.oninput = () => { clearTimeout(readTimer); readTimer = setTimeout(read, state.promptStatus?.model ? 900 : 250); };
    read();
    askWhenWire(v);
    drawFoot(v);
    $$('[data-preset]', v).forEach((b) => (b.onclick = () => { text.value = [text.value.trim().replace(/[,.]$/, ''), b.dataset.preset].filter(Boolean).join(', '); read(); text.focus(); }));
    const go = async (ev, render) => {
      const body = askWhenBody();
      if (!body) return;
      const b = ev.currentTarget; b.disabled = true; const was = b.textContent; b.textContent = render ? 'Starting…' : 'Laying out the clips…';
      try {
        const song = askSong();
        const r = await api('/stories/start', { method: 'POST', body: { ...body, prompt: text.value, render, ...(song === 'none' ? { music: false } : song ? { track_id: +song } : {}) } });
        if (render) { toast('Cutting the video. It appears here when it is done.'); pollJobs(true); }
        else { await refreshStories(); location.hash = `#editor/${r.id}`; toast(`${plural(r.clips, 'clip')} of the ${r.from} usable from ${r.title} are on the timeline, ${fmtDur(r.duration)}. Change anything, then press Render.`); }
      } catch (err) { toast(err.message); }
      b.disabled = false; b.textContent = was;
    };
    const songBox = async () => {      // the song: picked for the footage, none, or one from the library
      const el = $('#askSongBox', v);
      if (!el) return;
      if (!state.tracks.length) { try { state.tracks = await api('/music'); } catch { /* the list stays empty */ } }
      const songs = state.tracks.filter((x) => x.status === 'analyzed' && !x.dup_of && !x.missing).sort((a, b) => String(a.title).localeCompare(String(b.title)));
      let cur = askSong();
      if (cur && cur !== 'none' && !songs.some((x) => String(x.id) === cur)) { cur = ''; localStorage.removeItem('iss.askSong'); }
      el.innerHTML = `<label class="dim" style="font-size:12.5px;display:inline-flex;gap:6px;align-items:center">Song<select class="input sm" id="askSong" aria-label="Song" style="width:auto;max-width:340px">
        <option value="">One that suits the footage</option><option value="none" ${cur === 'none' ? 'selected' : ''}>No music: the camera’s own sound</option>
        ${songs.length ? `<optgroup label="Your music">${songs.map((x) => `<option value="${x.id}" ${String(x.id) === cur ? 'selected' : ''}>${esc(x.title)}${x.artist ? ` · ${esc(x.artist)}` : ''} · ${fmtDur(x.duration || 0)}${x.bpm ? ` · ${Math.round(x.bpm)} BPM` : ''}</option>`).join('')}</optgroup>` : ''}</select></label>
        <span class="dim" style="font-size:12px" id="askSongSay"></span>`;
      const tell = () => {
        const s = askSong(), t = songs.find((x) => String(x.id) === s);
        $('#askSongSay', v).textContent = t ? `The whole song, ${fmtDur(t.duration || 0)}, as far as the footage reaches. Change how much of it on the song bar in the editor.` : s === 'none' ? '' : songs.length ? '' : 'Your music library is empty: add songs on the Music screen.';
      };
      $('#askSong', v).onchange = (ev) => { if (ev.target.value) localStorage.setItem('iss.askSong', ev.target.value); else localStorage.removeItem('iss.askSong'); tell(); };
      tell();
    };
    songBox();
    $('#askGo', v).onclick = (ev) => go(ev, false);
    $('#askNow', v).onclick = (ev) => go(ev, true);
    if ($('#visionOn', v)) $('#visionOn', v).onclick = async (e) => { e.target.disabled = true; try { await api('/vision/install', { method: 'POST' }); toast('Downloading the image model. This happens once.'); pollJobs(true); } catch (err) { toast(err.message); } };
  }
  $$('#modeSeg button', v).forEach((b) => (b.onclick = async () => { await api('/config', { method: 'PUT', body: { story_mode: b.dataset.m } }); state.style.mode = b.dataset.m; render.stories(); toast(b.dataset.m === 'mine' ? 'New videos will follow your style' : 'New videos will use the recommended cut'); }));
  if ($('#learnStyle', v)) $('#learnStyle', v).onclick = async () => { const p = await pickFolder('Learn from my finished videos', 'Choose the folder with videos you have already edited. They are only read.'); if (!p) return; try { await api('/style/learn', { method: 'POST', body: { path: p } }); toast('Studying your videos: cuts, pacing, music and colour'); pollJobs(true); } catch (e) { toast(e.message); } };
  $$('[data-unlearn]', v).forEach((b) => (b.onclick = async () => { await api(`/style/videos/${b.dataset.unlearn}`, { method: 'DELETE' }); state.style = await api('/style'); render.stories(); }));
  $$('[data-more-sort]', v).forEach((b) => (b.onclick = async () => {
    b.disabled = true; b.classList.add('loading');
    try { await api(`/stories/${b.dataset.sid}/more`, { method: 'POST', body: { sort: b.dataset.moreSort } }); toast('Making a new version with more ' + b.textContent.slice(2).toLowerCase() + ' footage'); pollJobs(true); } catch (err) { toast(err.message); }
    b.disabled = false; b.classList.remove('loading');
  }));
  $$('[data-story]', v).forEach((b) => (b.onclick = () => { b.disabled = true; startStory(+b.dataset.story, '', $(`[data-use="${b.dataset.story}"]`, v)?.value || ''); }));
  $$('#sKinds button', v).forEach((b) => (b.onclick = () => { state.skind = b.dataset.k; render.stories(); }));
  if ($('#sSong')) $('#sSong').onchange = () => { const x = $('#sSong').value; state.ssong = x === '\u0000' ? null : x; render.stories(); };
  $$('[data-touch]', v).forEach((b) => (b.onclick = () => touchDialog(+b.dataset.touch, state.stories.find((x) => x.id === +b.dataset.touch)?.title)));
  $$('[data-fresh]', v).forEach((b) => (b.onclick = () => freshDialog(+b.dataset.fresh, state.stories.find((x) => x.id === +b.dataset.fresh)?.title)));
  if ($('#sSort', v)) $('#sSort', v).onchange = (e) => { state.ssort = e.target.value; render.stories(); };
  $$('[data-seek]', v).forEach((b) => (b.onclick = () => { const vid = $(`[data-vid="${b.dataset.seek}"]`, v); if (vid) { vid.currentTime = +b.dataset.t; vid.play().catch(() => {}); } }));
  $$('[data-reveal]', v).forEach((b) => (b.onclick = () => api(`/stories/${b.dataset.reveal}/reveal?sources=1`, { method: 'POST' }).then((r) => toast(`Opened the video${r.opened ? ` and ${plural(r.opened, 'folder')} of source clips` : ''}. It was cut from ${plural(r.files.length, 'file')} in ${plural(r.folders.length, 'folder')}${r.folders.length > r.opened ? `; the other folders: ${r.folders.slice(r.opened).join(', ')}` : ''}.${r.missing ? ` ${plural(r.missing, 'source file')} can’t be found right now: is the drive plugged in?` : ''}`)).catch((e) => toast(e.message))));
  $$('[data-resolve]', v).forEach((b) => (b.onclick = () => exportResolve(b.dataset.resolve)));
  $$('[data-scard]', v).forEach((el) => (el.onclick = (ev) => {
    if (!(ev.shiftKey || ev.ctrlKey || ev.metaKey) || ev.target.closest('button,a,input,textarea,select,video')) return;
    const id = +el.dataset.scard, order = made.map((s) => s.id);
    if (ev.shiftKey && state.slast != null && order.includes(state.slast)) { const a = order.indexOf(state.slast), z = order.indexOf(id); for (const x of order.slice(Math.min(a, z), Math.max(a, z) + 1)) state.smarked.add(x); }
    else state.smarked.has(id) ? state.smarked.delete(id) : state.smarked.add(id);
    state.slast = id; getSelection()?.removeAllRanges(); render.stories();
  }));
  if ($('#selResolve')) $('#selResolve').onclick = async () => { try { const r = await api('/stories/timelines', { method: 'POST', body: { ids: [...state.smarked] } }); toast(`${plural(r.timelines, 'timeline')} saved in one project file, and its folder is open. In DaVinci Resolve: File → Import → Timeline.`); } catch (e) { toast(e.message); } };
  if ($('#selForget')) $('#selForget').onclick = async () => { for (const id of state.smarked) await api(`/stories/${id}`, { method: 'DELETE' }).catch(() => {}); const n = state.smarked.size; state.smarked.clear(); await refreshStories(); render.stories(); toast(`${n} removed from the list. The video files are still in the folder your videos are saved to.`); };
  if ($('#selClear')) $('#selClear').onclick = () => { state.smarked.clear(); render.stories(); };
  $$('[data-length]', v).forEach((b) => (b.onclick = () => lengthDialog(+b.dataset.length, +b.dataset.now, state.stories.find((x) => x.id === +b.dataset.length)?.title)));
  if ($('#allResolve')) $('#allResolve').onclick = async (ev) => {
    ev.target.disabled = true;
    try {
      const r = await api('/stories/timelines', { method: 'POST', body: { ids: made.map((s) => s.id) } });
      toast(`${plural(r.timelines, 'timeline')} saved in one project file, and its folder is open. ${r.missing.length ? `${plural(r.missing.length, 'source file')} can’t be found right now: plug the drive in first. ` : ''}In DaVinci Resolve: File → Import → Timeline, and choose “All stories.xml”.${r.skipped.length ? ` Passed over: ${r.skipped.join(', ')}.` : ''}`);
    } catch (e) { toast(e.message); }
    ev.target.disabled = false;
  };
  $$('[data-recut]', v).forEach((b) => (b.onclick = () => recutPanel(v, +b.dataset.recut)));
  if ($('#photoReels')) $('#photoReels').onclick = async (ev) => {
    const shutter = confirm('Add a camera shutter sound as each photo comes in?\n\nOK = with the shutter sound\nCancel = without it');
    ev.target.disabled = true;
    try { await api('/stories/photo-reels', { method: 'POST', body: { shutter } }); toast('Making the photo compilations. They appear here as each one is done.'); pollJobs(true); } catch (e) { toast(e.message); ev.target.disabled = false; }
  };
  api('/stories/photo-reels').then((r) => { const b = $('#photoReels'); if (b && r.waiting) { b.hidden = false; b.textContent = `Make photo compilations (${plural(r.waiting, 'photo shoot')})`; } }).catch(() => {});
  $$('[data-sdraft]', v).forEach((a) => (a.onclick = (ev) => { ev.preventDefault(); state.sdraft = a.dataset.sdraft === '1'; render.stories(); }));
  $$('[data-keep]', v).forEach((b) => (b.onclick = async () => { try { await api(`/stories/${b.dataset.keep}/keep`, { method: 'POST' }); await refreshStories(); render.stories(); toast('Kept. It is with your finished videos now.'); } catch (e) { toast(e.message); } }));
  $$('[data-forget]', v).forEach((b) => (b.onclick = async () => { await api(`/stories/${b.dataset.forget}`, { method: 'DELETE' }); await refreshStories(); render.stories(); toast('Removed from the list. The video file is still in the folder your videos are saved to.'); }));
  $$('[data-pub]', v).forEach((a) => (a.onclick = () => { state.postFocus = +a.dataset.pub; }));
  $$('[data-pack]', v).forEach((el) => {
    const id = el.dataset.pack;
    const val = (f) => $(`[data-f="${f}"]`, el).value;
    const save = async () => { const p = await api(`/stories/${id}/pack`, { method: 'PATCH', body: { title: val('title'), caption: val('caption'), hashtags: val('hashtags').split(/[\s,]+/).filter(Boolean) } }); const s = state.stories.find((x) => x.id === +id); if (s) s.pack = p; $('[data-f="hashtags"]', el).value = p.hashtags.join(' '); return p; };
    const copy = async () => { const p = await save(); const txt = `${p.caption}\n\n${p.hashtags.join(' ')}`; try { await navigator.clipboard.writeText(txt); return true; } catch { return false; } };
    $('[data-thumb]', el).onclick = () => thumbMaker(el, id, val('title'));
    $('[data-save]', el).onclick = () => save().then(() => toast('Saved. The .txt file beside the video was updated.')).catch((e) => toast(e.message));
    $('[data-copy]', el).onclick = async () => toast((await copy()) ? 'Caption and hashtags copied' : 'Could not copy. Select the text and copy it by hand.');
    const kit = async () => {
      await save();
      const k = await api(`/stories/${id}/upload-kit`, { method: 'POST' });
      const say = $('[data-kitsay]', el); say.hidden = false;
      say.innerHTML = `Exported to <span class="mono">${esc(k.folder)}</span>, and the folder is open. In it: the video named “${esc(k.title)}” (YouTube takes the title from the file name), ${k.files.thumbnail ? 'the thumbnail, ' : ''}Description.txt to paste${k.subtitles ? ', and the subtitles as an .srt file (on YouTube: Subtitles → Add → Upload file → With timing)' : `. There are no subtitles yet: write them on the <a href="#script/${id}">Script</a> screen and export again`}.`;
      return k;
    };
    $('[data-kit]', el).onclick = async (ev) => { ev.target.disabled = true; try { await kit(); toast('Exported. Drag the video from the open folder onto the upload page.'); } catch (e) { toast(e.message); } ev.target.disabled = false; };
    $$('[data-post]', el).forEach((a) => (a.onclick = async () => { const ok = await copy().catch(() => false); kit().catch(() => {}); toast(ok ? 'Caption copied and the export folder is open. Drag the video onto the upload page.' : 'The export folder is open. Drag the video onto the upload page.'); }));
  });
};

// ---- which file types imports and indexing take
const TYPE_ABOUT = { '.arw': 'Sony raw', '.dng': 'raw (DJI, phones, Adobe)', '.heic': 'iPhone photo', '.hif': 'Sony HEIF', '.jpg': '', '.jpeg': '', '.tif': '', '.tiff': '', '.mp4': '', '.mov': '', '.mxf': 'pro camera video', '.m4v': '' };
async function drawTypes() {
  const box = $('#typesBox');
  if (!box) return;
  box.ontoggle = () => { state.typesOpen = box.open; };
  const ft = (state.fileTypes = state.fileTypes || await api('/filetypes').catch(() => null));
  if (!ft || !$('#typesList')) return;
  const skip = new Set(ft.skip);
  const say = () => { $('#typesSum').textContent = skip.size ? `${plural(skip.size, 'type')} left out` : 'All types'; $('#typesSum').classList.toggle('amber', skip.size > 0); };
  const group = (name, list) => `<fieldset><legend>${name} <button class="lnk" data-all="${name}">all</button> <button class="lnk" data-none="${name}">none</button></legend>${list.map((x) => `<label class="fd-check" title="${esc(TYPE_ABOUT[x] || '')}"><input type="checkbox" data-type="${x}" data-g="${name}" ${skip.has(x) ? '' : 'checked'}> <span class="mono">${x}</span></label>`).join('')}</fieldset>`;
  $('#typesList').innerHTML = group('Videos', ft.video) + group('Photos', ft.photo) + group('Music', ft.audio) +
    `<span class="dim" style="font-size:12px;flex-basis:100%">Unticked types are skipped by Import, Index a drive and Import music from now on. Files already in your library stay. Anything else (documents, sidecar and system files) is always skipped.</span>`;
  const save = async () => {
    try { await api('/config', { method: 'PUT', body: { skip_types: [...skip] } }); ft.skip = [...skip]; say(); pollSources(); } catch (e) { toast(e.message); }
  };
  const set = (cb, on) => { cb.checked = on; if (on) skip.delete(cb.dataset.type); else skip.add(cb.dataset.type); };
  $$('#typesList [data-type]').forEach((cb) => (cb.onchange = () => { set(cb, cb.checked); save(); }));
  $$('#typesList [data-all], #typesList [data-none]').forEach((b) => (b.onclick = (e) => { e.preventDefault(); const g = b.dataset.all || b.dataset.none; $$(`#typesList [data-g="${g}"]`).forEach((cb) => set(cb, !!b.dataset.all)); save(); }));
  say();
}

// ------------------------------------------------------------ music
const audio = new Audio();
let playingTrack = null;
document.addEventListener('play', (ev) => { if (ev.target instanceof HTMLVideoElement && !audio.paused) audio.pause(); }, true);      // a song preview never plays on under a video
audio.onended = () => { playingTrack = null; drawTracks(); };
audio.onpause = audio.onplay = () => { const b = $('#tapPlay'); if (b) b.textContent = playingTrack !== state.tapping || audio.paused ? '▶ Play' : '❚❚ Pause'; };
audio.ontimeupdate = () => drawPlayhead();
function playFrom(id, seconds) {
  const go = () => { audio.currentTime = seconds; audio.play().catch(() => toast('This file type can’t play in the browser, but it was still analyzed.')); };
  if (playingTrack === id && audio.src) { go(); return; }
  playingTrack = state.lastTrack = id;
  audio.src = `/api/music/${id}/audio`;
  if (seconds > 0) audio.addEventListener('loadedmetadata', go, { once: true }); else go();
}
function seek(id, seconds) { if (playingTrack === id && audio.readyState) audio.currentTime = Math.max(0, Math.min(seconds, (audio.duration || seconds))); drawPlayhead(); }
function markPlaying() { $$('#trackList [data-play]').forEach((b) => { const on = +b.dataset.play === playingTrack; b.classList.toggle('on', on); b.textContent = on ? '■' : '▶'; }); }
function drawPlayhead() {
  $$('#trackList [data-seek]').forEach((r) => {
    const on = +r.dataset.seek === playingTrack, ph = $('.ph', r);
    ph.hidden = !on;
    if (!on) return;
    const d = audio.duration || state.tracks.find((x) => x.id === playingTrack)?.duration || 1;
    ph.style.left = `${Math.min(100, (audio.currentTime / d) * 100)}%`;
    r.setAttribute('aria-valuenow', Math.round(audio.currentTime));
    r.setAttribute('aria-valuetext', `${fmtDur(audio.currentTime)} of ${fmtDur(d)}`);
  });
}

// ---- Recommended: the trips and chapters in the library, found from when and where the footage was shot, each
// with a song for its time. One press lays a chapter out for the editor with every usable file and the cuts on the
// song; then you review, edit and render. Videos laid out from a chapter are listed on its card.
render.recommended = async () => {
  const v = $('#v-recommended');
  if (!state.recs) v.innerHTML = '<div class="panel dim">Finding the trips and chapters in your footage…</div>';
  try { state.recs = (await api('/recommend')).chapters; } catch (err) { v.innerHTML = `<div class="panel">${esc(err.message)}</div>`; return; }
  if (!state.tracks.length) { try { state.tracks = await api('/music'); } catch { /* the list stays empty */ } }
  state.recSong ||= {};
  const list = state.recs, fresh = list.filter((c) => !c.made.length);
  const songSel = (c) => {
    const pick = state.recSong[c.key] ?? (c.song ? String(c.song.id) : 'none');
    const opts = [...(c.song ? [[String(c.song.id), `♪ ${c.song.title} · recommended`]] : []), ...c.alts.map((a) => [String(a.id), `♪ ${a.title}${a.bpm ? ` · ${a.bpm} BPM` : ''}`]),
      ...state.tracks.filter((t) => t.status === 'analyzed' && t.id !== c.song?.id && !c.alts.some((a) => a.id === t.id)).map((t) => [String(t.id), t.title]), ['none', 'No music: the camera’s own sound']];
    return `<select class="input sm" data-recsong="${c.key}" aria-label="Song for ${esc(c.title)}" style="max-width:100%">${opts.map(([k, l]) => `<option value="${k}" ${k === pick ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  };
  const card = (c) => `
    <div class="panel rec ${c.made.length ? 'done' : ''}" data-rec="${c.key}">
      <div class="rec-cover" style="background-image:url(/api/clips/${c.cover}/thumb)">${c.drone ? `<span class="chip">✈ ${c.drone} from the air</span>` : ''}</div>
      <div class="rec-body">
        <b>${esc(c.place || 'Footage')}</b>
        <div class="dim" style="font-size:12.5px">${esc(c.when)} · ${plural(c.days, 'day')}</div>
        <div class="dim" style="font-size:12.5px">${plural(c.videos, 'video clip')} (${fmtDur(c.seconds)} of film)${c.photos ? ` · ${plural(c.photos, 'photo')}` : ''}${c.keepers ? ` · ${c.keepers} keepers` : ''} · about ${fmtDur(c.length)} long</div>
        ${songSel(c)}
        ${c.song ? `<div class="dim" style="font-size:12px">Recommended: ${esc(c.song.title)}, because ${esc(c.song.why)}.</div>` : '<div class="dim" style="font-size:12px">No songs in the music library yet: it is laid out to the camera’s own sound.</div>'}
        ${c.made.map((m) => `<div class="rec-made"><a href="#editor/${m.id}">${esc(m.title)}</a><span class="chip ${m.rendered ? 'ok' : 'info'}">${m.rendered ? 'Rendered' : 'Laid out · not rendered'}</span></div>`).join('')}
        <div class="rec-btns">${c.made.length ? `<a class="btn sm primary" href="#editor/${c.made[c.made.length - 1].id}">Review in the editor</a><button class="btn sm" data-recmake="${c.key}" title="Lays it out again as another video, with the song chosen above">Lay out another</button>` : `<button class="btn sm primary" data-recmake="${c.key}" title="Every usable clip and photo of these days, laid on the chosen song with recommended cuts, saved for the editor. Nothing is rendered yet.">Lay it out</button>`}</div>
      </div>
    </div>`;
  v.innerHTML = `
    <div class="row-sw" style="margin-bottom:10px"><div><h2 style="margin:0">Recommended videos</h2><div class="dim" style="font-size:13px;max-width:760px">The trips in your library, split into chapters where you moved on to a new place (more than 60 km) or after five days, each with a song suggested for its time: one you added to a playlist around then, else one your videos have used least. Lay one out and it opens in the editor with every usable clip and photo cut to the song; review, edit, render.</div></div>
      ${fresh.length ? `<button class="btn primary" id="recAll" title="Lays out every chapter that has no video yet, each with its recommended song. Nothing is rendered.">Lay out all ${plural(fresh.length, 'new chapter')}</button>` : ''}</div>
    ${list.length ? `<div class="rec-grid">${list.map(card).join('')}</div>` : '<div class="panel dim">No trips found yet: a chapter needs at least three usable video clips shot within a few days of each other (or two, with photos). Bring footage into the Library first.</div>'}`;
  $$('[data-recsong]', v).forEach((s) => (s.onchange = () => { state.recSong[s.dataset.recsong] = s.value; }));
  const make = async (key) => {
    const c = list.find((x) => x.key === key), pick = state.recSong[key] ?? (c.song ? String(c.song.id) : 'none');
    return api('/recommend/make', { method: 'POST', body: { key, ...(pick === 'none' ? { music: false } : { track_id: +pick }) } });
  };
  $$('[data-recmake]', v).forEach((b) => (b.onclick = async () => {
    b.disabled = true; b.textContent = 'Laying it out…';
    try { const r = await make(b.dataset.recmake); toast(`“${r.title}” laid out: ${plural(r.clips, 'shot')}, ${fmtDur(r.duration)}. Opening it in the editor.`); location.hash = `#editor/${r.id}`; }
    catch (err) { toast(err.message); render.recommended(); }
  }));
  if ($('#recAll')) $('#recAll').onclick = async () => {
    const b = $('#recAll'); b.disabled = true; let ok = 0;
    for (const [k, c] of fresh.entries()) {
      b.textContent = `Laying out ${k + 1} of ${fresh.length}…`;
      try { await make(c.key); ok += 1; } catch (err) { toast(`${c.title}: ${err.message}`); }
    }
    toast(`${plural(ok, 'video')} laid out, each on its card below and in All videos. Open one to review, edit and render.`);
    render.recommended();
  };
};

// ------------------------------------------------------------ photos: touch-ups, interval shoots, the editor
// Which kind of device: a dedicated camera first, whenever there is something from one and something else too.
const PDK = [['camera', 'Camera'], ['drone', 'Drone'], ['phone', 'Phone'], ['action', 'Action camera']];
function devPick(key, list, of = (x) => x.device) {
  const has = new Set(list.map((x) => of(x) || 'camera'));
  if (state[key] === undefined) state[key] = has.has('camera') && has.size > 1 ? 'camera' : '';
  if (state[key] && !has.has(state[key])) state[key] = '';
  return state[key];
}
function devRow(key, list, of = (x) => x.device) {
  const n = (k) => list.filter((x) => (of(x) || 'camera') === k).length;
  const kinds = PDK.filter(([k]) => n(k));
  if (kinds.length < 2) return '';
  return `<div class="scenes" role="group" aria-label="Which device"><span class="dim" style="font-size:12px;min-width:52px">From</span>${kinds.map(([k, l]) => `<button class="chip ${state[key] === k ? 'on' : ''}" data-dkey="${key}" data-dval="${k}" aria-pressed="${state[key] === k}">${l} <b>${n(k)}</b></button>`).join('')}<button class="chip ${state[key] ? '' : 'on'}" data-dkey="${key}" data-dval="" aria-pressed="${!state[key]}">Every device <b>${list.length}</b></button></div>`;
}
const devWire = (v, again) => $$('[data-dkey]', v).forEach((b) => (b.onclick = () => { state[b.dataset.dkey] = b.dataset.dval; again(); }));
const FMT_TAG = { pair: 'RAW+JPEG', raw: 'RAW', jpeg: 'JPEG' };

render.touchups = async () => {
  const v = $('#v-touchups');
  v.innerHTML = '<div class="head"><div class="t"><h1>Touch-ups</h1></div></div><p class="dim">Looking for photos worth a touch-up…</p>';
  let r;
  try { r = await api('/photos/touchups'); } catch (e) { v.innerHTML = `<div class="empty"><b>Could not load</b><span>${esc(e.message)}</span></div>`; return; }
  if (current() !== 'touchups') return;
  const dev = devPick('tudev', r.photos), list = r.photos.filter((p) => !dev || (p.device || 'camera') === dev);
  state.peQueue = list.map((p) => p.id);
  v.innerHTML = `
    <div class="head"><div class="t"><span class="eyebrow">${plural(list.length, 'photo')} worth a touch-up</span><h1>Touch-ups</h1></div>
      ${list.length ? `<button class="btn primary" id="tuAll">${ICON.spark}Touch up all ${list.length}</button>` : ''}</div>
    <div class="ai-note">${ICON.spark}<span>Good photos you have not edited yet, with something that can be fixed: a tilted horizon, a dark frame, highlights close to white, flat light or grain from a high ISO. Kept photos first, then by score. A touch-up is saved as settings: your original file is never changed, and the RAW and JPEG of one photo get the same edit. Open one in the <b>Editor</b> to see before and after, and where it changed.</span></div>
    ${devRow('tudev', r.photos)}
    ${list.length ? `<div class="tu-grid">${list.map((p) => `<div class="tu-card" data-tu="${p.id}">
      <a class="tu-frame" href="#photoedit/${p.id}" title="Open in the editor">${p.thumb ? `<img src="/api/clips/${p.id}/thumb" alt="" loading="lazy">` : '<div class="ph">No preview</div>'}${p.keeper ? '<span class="badge b-tl">Keeper</span>' : ''}${p.twin ? '<span class="badge b-tr">RAW+JPEG</span>' : ''}</a>
      <div class="tu-body"><b class="mono">${esc(p.name)}</b><span class="dim">${esc(p.camera || '')} · ${fmtDate(p.at)}</span>
        <div class="tu-why">${p.why.map((w) => `<span>${esc(w)}</span>`).join('')}</div>
        <div class="tu-act"><button class="btn sm" data-tuone="${p.id}">${ICON.spark}Touch up</button><a class="btn ghost sm" href="#photoedit/${p.id}">Editor</a></div></div></div>`).join('')}</div>`
    : `<div class="empty"><b>Nothing to touch up</b><span>${r.photos.length ? 'Nothing from this device needs it. Choose another above.' : 'Every good photo is either edited already or needs nothing. Photos are listed here once they are analyzed.'}</span><a class="btn" href="#photos">All photos</a></div>`}`;
  devWire(v, render.touchups);
  const one = async (id) => api(`/photos/${id}/touchup`, { method: 'POST' });
  $$('[data-tuone]', v).forEach((b) => (b.onclick = async () => {
    b.disabled = true; b.textContent = 'Touching up…';
    try { const x = await one(+b.dataset.tuone); const card = b.closest('.tu-card'); $('.tu-why', card).innerHTML = x.changes.map((c) => `<span class="ok">${esc(c.title)}</span>`).join(''); b.outerHTML = `<span class="dim" style="font-size:12px">Done</span>`; }
    catch (e) { toast(e.message); b.disabled = false; }
  }));
  if ($('#tuAll')) $('#tuAll').onclick = async (ev) => {
    const b = ev.currentTarget; b.disabled = true;
    let done = 0;
    for (const p of list) { b.textContent = `Touching up ${done + 1} of ${list.length}…`; try { await one(p.id); done++; } catch { /* one that fails is left as it was */ } if (current() !== 'touchups') return; }
    toast(`Touched up ${plural(done, 'photo')}. They are in All photos with their edits; open one in the Editor to compare.`);
    render.touchups();
  };
};

render.intervals = async () => {
  const v = $('#v-intervals');
  v.innerHTML = '<div class="head"><div class="t"><h1>Interval shoots</h1></div></div><p class="dim">Looking for interval shoots…</p>';
  let r;
  try { r = await api('/photos/series'); } catch (e) { v.innerHTML = `<div class="empty"><b>Could not load</b><span>${esc(e.message)}</span></div>`; return; }
  if (current() !== 'intervals') return;
  const all = r.series, dev = devPick('ivdev', all);
  const fmt = state.ivfmt || '';
  const okF = (f) => !fmt || f.format === fmt;
  const ss = all.filter((s) => !dev || (s.device === 'unknown' ? 'camera' : s.device) === dev).map((s) => ({ ...s, shown: s.frames.filter(okF) })).filter((s) => s.shown.length);
  const duds = ss.flatMap((s) => s.shown.filter((f) => f.dud && !f.kept)), files = (fs) => fs.reduce((a, f) => a + (f.twin ? 2 : 1), 0);
  const fcount = (k) => all.filter((s) => !dev || (s.device === 'unknown' ? 'camera' : s.device) === dev).reduce((a, s) => a + s.frames.filter((f) => !k || f.format === k).length, 0);
  v.innerHTML = `
    <div class="head"><div class="t"><span class="eyebrow">${plural(ss.length, 'interval shoot')} · ${plural(ss.reduce((a, s) => a + s.shown.length, 0), 'frame')} · ${plural(duds.length, 'dud')}</span><h1>Interval shoots</h1></div>
      ${duds.length ? `<button class="btn primary" id="ivAllDuds" title="Moves them into a To delete folder on their own drive. Nothing is deleted yet: delete them for good from Clean up.">Move all ${plural(duds.length, 'dud')} to To delete (${plural(files(duds), 'file')})</button>` : ''}</div>
    <div class="ai-note">${ICON.spark}<span>An interval shoot is a run of at least ${8} frames from one camera at a steady beat: a timelapse, or the camera's interval timer. Duds are frames that are blurred, black, badly exposed, rejected by you, or far weaker than the frames around them. The best frames are picked across the whole run. A RAW and the JPEG of the same press are one frame: keeping, editing or deleting one does the same to the other. Deleting is two steps: duds move into a To delete folder on their drive first (each can be put back), then <a class="lnk" href="#cleanup">Clean up</a> deletes them for good once you type DELETE.</span></div>
    ${devRow('ivdev', all, (s) => (s.device === 'unknown' ? 'camera' : s.device))}
    <div class="scenes" role="group" aria-label="File type"><span class="dim" style="font-size:12px;min-width:52px">Files</span>${[['', 'Every frame'], ['pair', 'RAW + JPEG'], ['raw', 'RAW only'], ['jpeg', 'JPEG only']].map(([k, l]) => { const n = fcount(k); return k && !n ? '' : `<button class="chip ${fmt === k ? 'on' : ''}" data-ivfmt="${k}" aria-pressed="${fmt === k}">${l} <b>${n}</b></button>`; }).join('')}</div>
    <div data-jobs="cleanup" hidden></div>
    ${ss.length ? ss.map((s) => ivCard(s)).join('') : `<div class="empty"><b>No interval shoots${all.length ? ' here' : ''}</b><span>${all.length ? 'None from this device or of this file type. Choose another above.' : 'None found yet. A run of 8 or more frames from one camera, a steady 0.5 to 120 seconds apart, shows up here once its photos are analyzed.'}</span><a class="btn" href="#photos">All photos</a></div>`}`;
  devWire(v, render.intervals);
  $$('[data-ivfmt]', v).forEach((b) => (b.onclick = () => { state.ivfmt = b.dataset.ivfmt; render.intervals(); }));
  const hold = async (ids, b) => {
    if (!ids.length) return;
    b.disabled = true;
    try { await api('/photos/series/hold', { method: 'POST', body: { ids } }); toast(`Moving ${plural(ids.length, 'dud')} and their RAW or JPEG twins to the To delete folder. Delete them for good from Clean up.`); pollJobs(true); setTimeout(() => current() === 'intervals' && render.intervals(), 2500); }
    catch (e) { toast(e.message); b.disabled = false; }
  };
  if ($('#ivAllDuds')) $('#ivAllDuds').onclick = (ev) => hold(duds.map((f) => f.id), ev.currentTarget);
  $$('[data-ivduds]', v).forEach((b) => (b.onclick = () => { const s = ss.find((x) => x.id === +b.dataset.ivduds); hold(s.shown.filter((f) => f.dud && !f.kept).map((f) => f.id), b); }));
  $$('[data-ivkeep]', v).forEach((b) => (b.onclick = async () => {
    const s = ss.find((x) => x.id === +b.dataset.ivkeep);
    try { await api('/clips/verdicts', { method: 'POST', body: { ids: s.frames.filter((f) => f.best).map((f) => f.id), verdict: 'keep' } }); toast(`Kept the best ${plural(s.best.length, 'frame')}, RAW and JPEG`); render.intervals(); } catch (e) { toast(e.message); }
  }));
  $$('[data-ivedit]', v).forEach((b) => (b.onclick = () => { const s = ss.find((x) => x.id === +b.dataset.ivedit); state.peQueue = s.frames.filter((f) => f.best).map((f) => f.id); location.hash = `photoedit/${state.peQueue[0]}`; }));
  $$('[data-ivall]', v).forEach((b) => (b.onclick = () => { state.ivOpen = { ...(state.ivOpen || {}), [b.dataset.ivall]: true }; render.intervals(); }));
  // a click on a frame rejects it (it becomes a dud) or takes the rejection back
  $$('[data-ivf]', v).forEach((b) => (b.onclick = async () => {
    const f = ss.flatMap((s) => s.frames).find((x) => x.id === +b.dataset.ivf);
    const to = f.dud === 'You rejected it' ? null : f.dud ? 'keep' : 'reject';
    try { await api(`/clips/${f.id}/verdict`, { method: 'POST', body: { verdict: to } }); render.intervals(); } catch (e) { toast(e.message); }
  }));
};
const IV_SHOW = 240;
function ivCard(s) {
  const when = (t) => new Date(t).toLocaleString(undefined, { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' });
  const open = state.ivOpen?.[s.id], fs = open ? s.shown : s.shown.slice(0, IV_SHOW);
  const duds = s.shown.filter((f) => f.dud && !f.kept), best = s.shown.filter((f) => f.best);
  return `<div class="panel pad stack iv-card">
    <div class="row-sw" style="flex-wrap:wrap;gap:10px;align-items:flex-start"><div class="stack" style="gap:2px"><b>${esc(s.camera)} · ${esc(when(s.start))}</b>
      <span class="dim" style="font-size:12.5px">${plural(s.count, 'frame')} every ${s.beat < 10 ? s.beat.toFixed(1) : Math.round(s.beat)} s over ${fmtDur(s.seconds)}${s.pairs ? ` · ${plural(s.pairs, 'RAW + JPEG pair')}` : ''}${s.raw ? ` · ${s.raw} RAW only` : ''}${s.jpeg ? ` · ${s.jpeg} JPEG only` : ''} · ${plural(s.files, 'file')}</span>
      <span style="font-size:12.5px"><span class="iv-key best">★ ${best.length} best</span> <span class="iv-key dud">✕ ${plural(duds.length, 'dud')}</span> <span class="dim">· click a frame to reject it or take that back</span></span></div>
      <span style="display:flex;gap:6px;flex-wrap:wrap">${best.length ? `<button class="btn sm" data-ivkeep="${s.id}">Keep the best ${best.length}</button><button class="btn sm" data-ivedit="${s.id}">Edit the best</button>` : ''}${duds.length ? `<button class="btn sm" data-ivduds="${s.id}">Move ${plural(duds.length, 'dud')} to To delete</button>` : ''}</span></div>
    <div class="iv-grid">${fs.map((f) => `<button class="iv-f ${f.dud && !f.kept ? 'dud' : ''} ${f.best ? 'best' : ''}" data-ivf="${f.id}" title="${esc(f.name)}${f.twin_name ? ' + ' + esc(f.twin_name) : ''} · ${f.score ?? '?'}${f.dud ? ' · ' + esc(f.dud) : ''}${f.best ? ' · one of the best' : ''}">${f.thumb ? `<img src="/api/clips/${f.id}/thumb" alt="" loading="lazy">` : ''}<i>${FMT_TAG[f.format] || ''}</i>${f.best ? '<b>★</b>' : f.dud && !f.kept ? '<b>✕</b>' : ''}</button>`).join('')}</div>
    ${s.shown.length > fs.length ? `<button class="btn ghost sm" data-ivall="${s.id}">Show all ${s.shown.length} frames</button>` : ''}</div>`;
}

// The photo editor: one photo at a time, with before and after, where it changed, one-click touch-up and grades.
const PE_SLIDERS = [['exposure', 'Exposure', -1, 1], ['contrast', 'Contrast', -1, 1], ['saturation', 'Saturation', -1, 1], ['warmth', 'Warmth', -1, 1], ['straighten', 'Straighten', -10, 10], ['denoise', 'Reduce grain', 0, 1]];
const PE_MODES = [['split', 'Before | after'], ['side', 'Side by side'], ['after', 'After'], ['changes', 'Where it changed']];
const editQ = (e) => new URLSearchParams(Object.entries(e).map(([k, x]) => [k, String(x)])).toString();
render.photoedit = async (arg) => {
  const v = $('#v-photoedit');
  let id = +arg || state.peId;
  if (!id) {
    try { const t = await api('/photos/touchups'); id = t.photos[0]?.id; state.peQueue ||= t.photos.map((p) => p.id); } catch { /* none */ }
    if (!id) { try { id = (await api('/photos?limit=1')).photos[0]?.id; } catch { /* none */ } }
  }
  if (!id) { v.innerHTML = '<div class="head"><div class="t"><h1>Photo editor</h1></div></div><div class="empty"><b>No photos yet</b><span>Index a drive or import a card from the Studio screen, then open any photo here.</span><a class="btn" href="#photos">All photos</a></div>'; return; }
  state.peId = id;
  let c, grades;
  try { [c, grades] = await Promise.all([api(`/photos/${id}/info`), state.grades || api('/photos/grades').then((g) => g.grades)]); } catch (e) { v.innerHTML = `<div class="empty"><b>Could not open that photo</b><span>${esc(e.message)}</span><a class="btn" href="#photos">All photos</a></div>`; return; }
  state.grades = grades;
  if (!state.peQueue?.includes(id)) { try { state.peQueue = (await api(`/photos?shoot=${c.shoot_id}`)).photos.filter((p) => !(p.fmt === 'pair' && isRaw(p))).map((p) => p.id); } catch { state.peQueue = [id]; } }
  if (current() !== 'photoedit' || state.peId !== id) return;
  const pe = (state.pe = { id, edit: { ...EDIT0, grade: 'none', grade_amount: 0.8, ...(c.edit || {}) }, did: state.pe?.id === id ? state.pe.did : null, mode: state.peMode || 'split' });
  const q = state.peQueue, at = q.indexOf(id);
  const gbtn = (g) => `<button class="chip ${pe.edit.grade === g.key ? 'on' : ''}" data-grade="${g.key}" title="${esc(g.about)}" aria-pressed="${pe.edit.grade === g.key}">${esc(g.name)}</button>`;
  v.innerHTML = `
    <div class="head"><div class="t"><span class="eyebrow">${at >= 0 ? `${at + 1} of ${q.length} · ` : ''}${esc(c.camera || '')} · ${fmtDate(c.recorded_at)}</span><h1 class="mono" style="font-size:22px">${esc(c.src_name)}</h1>
      ${c.twin_name ? `<span class="dim" style="font-size:12.5px">Shot as RAW + JPEG: every change here is made on <span class="mono">${esc(c.twin_name)}</span> too.</span>` : ''}</div>
      <span style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="pePrev" ${at > 0 ? '' : 'disabled'} aria-label="Previous photo">‹ Previous</button><button class="btn" id="peNext" ${at >= 0 && at < q.length - 1 ? '' : 'disabled'} aria-label="Next photo">Next ›</button><button class="btn primary" id="peExport">Export JPEG</button></span></div>
    <div class="pe-wrap">
      <div class="pe-stage">
        <div class="seg" id="peModes" role="group" aria-label="How to compare">${PE_MODES.map(([k, l]) => `<button data-pem="${k}" class="${pe.mode === k ? 'on' : ''}" aria-pressed="${pe.mode === k}">${l}</button>`).join('')}</div>
        <div class="pe-view" id="peView"></div>
        <div class="dim pe-say" id="peSay"></div>
      </div>
      <div class="pe-side">
        <div class="stack" style="gap:8px"><button class="btn" id="peTouch">${ICON.spark}One-click touch-up</button>
          <div id="peDid" class="pe-did">${pe.did ? pe.did.map((d) => `<div><b>${esc(d.title)}</b><span>${esc(d.about)}</span></div>`).join('') : ''}</div></div>
        <div class="stack" style="gap:6px"><b class="pe-h">Grade by mood</b><div class="pe-grades">${grades.filter((g) => g.for === 'mood').map(gbtn).join('')}</div>
          <b class="pe-h">Grade by setting</b><div class="pe-grades">${grades.filter((g) => g.for === 'setting').map(gbtn).join('')}<button class="chip ${pe.edit.grade === 'none' ? 'on' : ''}" data-grade="none">No grade</button></div>
          <label class="pe-sl">Strength<input type="range" min="0" max="1" step="0.05" id="peAmt" value="${pe.edit.grade_amount}" ${pe.edit.grade === 'none' ? 'disabled' : ''}><span id="peAmtV">${Math.round(pe.edit.grade_amount * 100)}%</span></label>
          <span class="dim" id="peGradeSay" style="font-size:12px">${esc(grades.find((g) => g.key === pe.edit.grade)?.about || 'A grade sets the colour and mood on top of the adjustments below.')}</span></div>
        <div class="stack" style="gap:6px"><b class="pe-h">Adjust</b>
          <label class="pe-tg"><input type="checkbox" id="peAuto" ${pe.edit.auto ? 'checked' : ''}> Auto enhance</label>
          ${PE_SLIDERS.map(([k, l, lo, hi]) => `<label class="pe-sl">${l}<input type="range" min="${lo}" max="${hi}" step="${k === 'straighten' ? 0.1 : 0.02}" data-pes="${k}" value="${pe.edit[k]}"><span data-pev="${k}">${k === 'straighten' ? pe.edit[k].toFixed(1) + '°' : Math.round(pe.edit[k] * 100)}</span></label>`).join('')}
          <label class="pe-tg"><input type="checkbox" id="peBw" ${pe.edit.bw ? 'checked' : ''}> Black and white</label>
          <label class="pe-sl">Crop<select class="input sm" id="peCrop">${CROPS.map(([k, l]) => `<option value="${k}" ${pe.edit.crop === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label></div>
        <div class="row-sw"><button class="btn ghost sm" id="peReset">Reset to the original</button><span class="dim" id="peSaved" style="font-size:12px">Changes save as you make them</span></div>
      </div>
    </div>`;
  const before = () => editQ({ auto: false, exposure: 0, contrast: 0, saturation: 0, warmth: 0, bw: false, crop: pe.edit.crop, straighten: pe.edit.straighten, denoise: 0, grade: 'none' });
  let tPrev = 0, tSave = 0;
  const draw = () => {
    const view = $('#peView'), a = `/api/photos/${id}/preview?${editQ(pe.edit)}`, b = `/api/photos/${id}/preview?${before()}`;
    if (!view) return;
    if (pe.mode === 'split') {
      const x = state.peSplit ?? 50;
      view.innerHTML = `<div class="pe-split" id="peSplit"><img src="${b}" alt="Before"><img src="${a}" alt="After" style="clip-path:inset(0 0 0 ${x}%)"><i style="left:${x}%"></i><span class="pe-tag l">Before</span><span class="pe-tag r">After</span></div>`;
      const el = $('#peSplit'), set = (ev) => { const r = el.getBoundingClientRect(); state.peSplit = Math.max(0, Math.min(100, ((ev.clientX - r.left) / r.width) * 100)); $('img[alt="After"]', el).style.clipPath = `inset(0 0 0 ${state.peSplit}%)`; $('i', el).style.left = `${state.peSplit}%`; };
      el.onpointerdown = (ev) => { el.setPointerCapture(ev.pointerId); set(ev); el.onpointermove = set; };
      el.onpointerup = () => { el.onpointermove = null; };
      $('#peSay').textContent = 'Drag across the picture to move the line between before and after.';
    } else if (pe.mode === 'side') {
      view.innerHTML = `<div class="pe-side2"><figure><img src="${b}" alt="Before"><figcaption>Before</figcaption></figure><figure><img src="${a}" alt="After"><figcaption>After</figcaption></figure></div>`;
      $('#peSay').textContent = 'The original on the left, with the same crop and straightening so the two line up.';
    } else if (pe.mode === 'changes') {
      view.innerHTML = `<div class="pe-one"><img src="/api/photos/${id}/changes?${editQ(pe.edit)}" alt="Where the edit changed the picture"></div>`;
      $('#peSay').innerHTML = '<span class="pe-leg"><i style="background:#e76624"></i>Brighter <i style="background:#338ced"></i>Darker <i style="background:#9887ef"></i>Colour only</span> <span id="peSum">Measuring…</span>';
      api(`/photos/${id}/changes?${editQ(pe.edit)}&info=true`).then((s) => { const el = $('#peSum'); if (el) el.textContent = `${Math.round(s.brighter * 100)}% of the picture brighter, ${Math.round(s.darker * 100)}% darker, ${Math.round(s.colour * 100)}% changed in colour only, ${Math.round(s.untouched * 100)}% left as it was${s.cropped ? ' (inside the crop)' : ''}.`; }).catch(() => {});
    } else {
      view.innerHTML = `<div class="pe-one"><img src="${a}" alt="After"></div>`;
      $('#peSay').textContent = 'Press and hold B to see the original.';
    }
  };
  const changed = (save = true) => {
    clearTimeout(tPrev); tPrev = setTimeout(draw, 160);
    if (!save) return;
    $('#peSaved').textContent = 'Saving…';
    clearTimeout(tSave); tSave = setTimeout(async () => { try { await api(`/photos/${id}/edit`, { method: 'PUT', body: pe.edit }); if ($('#peSaved')) $('#peSaved').textContent = c.twin_name ? 'Saved, on the RAW and the JPEG' : 'Saved'; } catch (e) { toast(e.message); } }, 500);
  };
  draw();
  $$('[data-pem]', v).forEach((b) => (b.onclick = () => { pe.mode = state.peMode = b.dataset.pem; $$('[data-pem]', v).forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b); }); draw(); }));
  $$('[data-pes]', v).forEach((s) => (s.oninput = () => { const k = s.dataset.pes; pe.edit[k] = +s.value; $(`[data-pev="${k}"]`, v).textContent = k === 'straighten' ? (+s.value).toFixed(1) + '°' : Math.round(s.value * 100); changed(); }));
  $('#peAuto').onchange = (ev) => { pe.edit.auto = ev.target.checked; changed(); };
  $('#peBw').onchange = (ev) => { pe.edit.bw = ev.target.checked; changed(); };
  $('#peCrop').onchange = (ev) => { pe.edit.crop = ev.target.value; changed(); };
  $('#peAmt').oninput = (ev) => { pe.edit.grade_amount = +ev.target.value; $('#peAmtV').textContent = `${Math.round(ev.target.value * 100)}%`; changed(); };
  $$('[data-grade]', v).forEach((b) => (b.onclick = () => {
    pe.edit.grade = b.dataset.grade;
    $$('[data-grade]', v).forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b); });
    $('#peAmt').disabled = pe.edit.grade === 'none';
    $('#peGradeSay').textContent = grades.find((g) => g.key === pe.edit.grade)?.about || 'No grade: the adjustments below only.';
    changed();
  }));
  $('#peTouch').onclick = async (ev) => {
    ev.currentTarget.disabled = true;
    try { const r = await api(`/photos/${id}/touchup`, { method: 'POST' }); state.pe.did = r.changes; state.pe.edit = { ...pe.edit, ...r.edit }; render.photoedit(id); toast('Touched up. Compare before and after, or see where it changed.'); }
    catch (e) { toast(e.message); ev.currentTarget.disabled = false; }
  };
  $('#peReset').onclick = async () => { pe.edit = { ...EDIT0, auto: false, grade: 'none', grade_amount: 0.8 }; pe.did = null; await api(`/photos/${id}/edit`, { method: 'PUT', body: pe.edit }); render.photoedit(id); };
  $('#peExport').onclick = async (ev) => { ev.currentTarget.disabled = true; try { clearTimeout(tSave); await api(`/photos/${id}/edit`, { method: 'PUT', body: pe.edit }); const r = await api(`/photos/${id}/export`, { method: 'POST', body: { size: 'full' } }); toast(`Exported to ${r.path || 'the Photos folder'}`); } catch (e) { toast(e.message); } ev.currentTarget.disabled = false; };
  const go = (d) => { const n = q[at + d]; if (n) location.hash = `photoedit/${n}`; };
  $('#pePrev').onclick = () => go(-1);
  $('#peNext').onclick = () => go(1);
  state.peKeys = (ev, down) => {
    if (current() !== 'photoedit' || /INPUT|SELECT|TEXTAREA/.test(ev.target.tagName)) return;
    if (down && ev.key === 'ArrowRight') go(1);
    else if (down && ev.key === 'ArrowLeft') go(-1);
    else if (ev.key === 'b' || ev.key === 'B') { const img = $('#peView img[alt="After"]'); if (img && pe.mode === 'after') img.src = down ? `/api/photos/${id}/preview?${before()}` : `/api/photos/${id}/preview?${editQ(pe.edit)}`; }
  };
};
addEventListener('keydown', (ev) => { if (!ev.repeat) state.peKeys?.(ev, true); });
addEventListener('keyup', (ev) => state.peKeys?.(ev, false));

render.music = () => {
  const v = $('#v-music');
  const all = state.tracks;
  const ok = all.filter((t) => t.status === 'analyzed');
  v.innerHTML = `
    <div class="head"><div class="t"><span class="eyebrow">${ok.length} songs analyzed${all.length - ok.length ? ` · ${all.length - ok.length} pending or unreadable` : ''}</span><h1>Music library</h1></div>
      <button class="btn primary" id="addMusic">${ICON.folder}Import music folder…</button></div>
    <div class="ai-note">${ICON.spark}<span>Each song's tempo, beat grid, sections and energy are measured, and its vibe is estimated. If a vibe looks wrong, change it here. The editor will use your choice when it picks songs for each edit.</span></div>
    <div class="vibe-filter" id="vibeFilter">
      <button class="chip ${state.vibe === 'all' ? 'on' : ''}" data-v="all">All <b>${ok.length}</b></button>
      ${Object.entries(VIBES).map(([k, n]) => `<button class="chip ${state.vibe === k ? 'on' : ''}" data-v="${k}">${n} <b>${ok.filter((t) => inCat(t, k)).length}</b></button>`).join('')}
    </div>
    <div id="musMissing"></div>
    ${genreRow(ok)}
    <div class="mus-find">
      <input class="input" id="musQ" type="search" value="${esc(state.musQ || '')}" placeholder="Search by song, artist or album" aria-label="Search songs">
      <select class="input" id="musSort" aria-label="Sort by">${[['title', 'Sort: title'], ['artist', 'Sort: artist'], ['album', 'Sort: album'], ['short', 'Sort: shortest first'], ['long', 'Sort: longest first'], ['slow', 'Sort: slowest first'], ['fast', 'Sort: fastest first'], ['calm', 'Sort: calmest first'], ['loud', 'Sort: most energy first']].map(([k, l]) => `<option value="${k}" ${(state.musSort || 'title') === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <select class="input" id="musTempo" aria-label="Tempo">${[['', 'Any tempo'], ['0-90', 'Under 90 BPM'], ['90-120', '90 to 120 BPM'], ['120-150', '120 to 150 BPM'], ['150-999', 'Over 150 BPM']].map(([k, l]) => `<option value="${k}" ${(state.musTempo || '') === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <select class="input" id="musLen" aria-label="Length">${[['', 'Any length'], ['0-120', 'Under 2 minutes'], ['120-240', '2 to 4 minutes'], ['240-99999', 'Over 4 minutes']].map(([k, l]) => `<option value="${k}" ${(state.musLen || '') === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <span class="dim" id="musCount" style="font-size:12.5px"></span>
    </div>
    <div class="mus-find">
      <span class="muted" style="font-size:13px">No song that fits? Compose a simple atmospheric track:</span>
      <select class="input" id="genVibe" aria-label="Vibe of the new track">${Object.entries(VIBES).map(([k, n]) => `<option value="${k}" ${state.vibe === k ? 'selected' : ''}>${n}</option>`).join('')}</select>
      <select class="input" id="genLen" aria-label="Length of the new track">${[[30, '30 seconds'], [60, '1 minute'], [90, '1½ minutes'], [180, '3 minutes'], [300, '5 minutes']].map(([v, l]) => `<option value="${v}" ${v === 90 ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <button class="btn" id="genGo">${ICON.spark} Compose a track</button>
    </div>
    <div data-jobs="compose music" hidden></div>
    <span class="dim" style="font-size:12.5px">Click a category to list its songs. A song can be filed under more than one: use <b style="font-weight:500">Move or copy</b> on its row, or drag its name onto a category above (hold Ctrl to copy). Click anywhere on a song's timeline to play from there; <kbd>Space</kbd> pauses and plays.</span>
    <div class="panel"><div class="tracks" id="trackList"></div></div>
    <div class="panel pad auto-bar"><b style="font-weight:500">Automatic videos</b><span id="musAutoBox"><span class="dim">…</span></span><span class="dim" style="font-size:12px">How far apart footage may have been shot to share one video, and how long each video is. Used whenever the app makes videos on its own: after indexing or importing, and Make videos.</span></div>
    <details class="types" id="plBox" ${state.plOpen ? 'open' : ''}><summary><span>Playlists from Spotify</span><span class="chip" id="plSum">…</span></summary><div id="plList" class="stack" style="gap:10px;padding:12px"></div></details>
    <details class="types" id="sfxBox" ${state.sfxOpen ? 'open' : ''}><summary><span>Sound effects library</span><span class="chip" id="sfxSum">…</span></summary><div id="sfxList" class="sfx-list"></div></details>`;
  drawSfx();
  drawPlaylists();
  $('#plBox').ontoggle = () => { state.plOpen = $('#plBox').open; };
  $('#musAutoBox').innerHTML = autoHtml(state.status?.config || {}, 'musAuto'); autoWire('musAuto');
  $('#genGo').onclick = async (ev) => { ev.currentTarget.disabled = true; try { await api('/music/generate', { method: 'POST', body: { vibe: $('#genVibe').value, seconds: +$('#genLen').value } }); toast('Composing. The new track appears in the list when it is done.'); pollJobs(true); } catch (e) { toast(e.message); } };
  $('#musQ').oninput = () => { state.musQ = $('#musQ').value; drawTracks(); };
  wireGenres();
  drawMissing();
  $('#musSort').onchange = () => { state.musSort = $('#musSort').value; drawTracks(); };
  $('#musTempo').onchange = () => { state.musTempo = $('#musTempo').value; drawTracks(); };
  $('#musLen').onchange = () => { state.musLen = $('#musLen').value; drawTracks(); };
  $('#addMusic').onclick = async () => { const p = await pickFolder('Import a music folder', 'Choose the folder with songs you want to edit to.'); if (p) startMusic(p); };
  $$('#vibeFilter button').forEach((b) => {
    b.onclick = () => { state.vibe = b.dataset.v; history.replaceState(null, '', '#music' + (state.vibe === 'all' ? '' : '/' + state.vibe)); render.music(); };
    if (b.dataset.v === 'all') return;
    b.ondragover = (e) => { if (dragTrack) { e.preventDefault(); e.dataTransfer.dropEffect = e.ctrlKey || e.altKey ? 'copy' : 'move'; b.classList.add('drop'); } };
    b.ondragleave = () => b.classList.remove('drop');
    b.ondrop = (e) => { e.preventDefault(); b.classList.remove('drop'); const t = state.tracks.find((x) => x.id === dragTrack); dragTrack = null; if (t) fileSong(t, e.ctrlKey || e.altKey ? 'copy' : 'move', b.dataset.v); };
  });
  drawTracks();
};

// A song's genres, from its own tags: "Rock; Indie" is two. Written one way, so "hip hop" and "Hip-Hop" are one.
const GENRE_SPLIT = /\s*[;,|\u0000]\s*|\s+\/\s+/;
const genreKey = (g) => g.toLowerCase().replace(/[-_]+/g, ' ').replace(/\s+/g, ' ').trim();
function songGenres(t) {
  const raw = String(t.tags?.genre || '').trim();
  return raw ? [...new Set(raw.split(GENRE_SPLIT).map(genreKey).filter(Boolean))] : [];
}
function genreList(list) {
  const n = new Map(), label = new Map();
  for (const t of list) for (const raw of String(t.tags?.genre || '').split(GENRE_SPLIT)) {
    const k = genreKey(raw); if (!k) continue;
    n.set(k, (n.get(k) || 0) + 1);
    if (!label.has(k)) label.set(k, raw.trim().replace(/\b\w/g, (c) => c.toUpperCase()));
  }
  return [...n.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([k, c]) => ({ k, label: label.get(k), n: c }));
}
const genreOk = (t) => { const pick = state.musGenres || []; if (!pick.length) return true; const g = songGenres(t); return pick.some((k) => (k === '' ? !g.length : g.includes(k))); };

// The songs to list: the search box looks in the title, artist, album, genre and file name; then filters and order.
function songsShown(list) {
  const words = (state.musQ || '').toLowerCase().split(/\s+/).filter(Boolean);
  const text = (t) => [t.title, t.tags?.artist, t.tags?.album, t.tags?.genre, t.tags?.year, t.path.split(/[\\/]/).pop()].filter(Boolean).join(' ').toLowerCase();
  const range = (v, r) => { if (!r) return true; const [a, b] = r.split('-').map(Number); return v != null && v >= a && v < b; };
  const energy = (t) => { const e = t.energy || []; return e.length ? e.reduce((a, b) => a + b, 0) / e.length : 0; };
  const name = (s) => (s || '\uffff').toLowerCase();
  const by = { title: (a, b) => name(a.tags?.title || a.title).localeCompare(name(b.tags?.title || b.title)), artist: (a, b) => name(a.tags?.artist).localeCompare(name(b.tags?.artist)),
    album: (a, b) => name(a.tags?.album).localeCompare(name(b.tags?.album)), short: (a, b) => (a.duration ?? 1e9) - (b.duration ?? 1e9), long: (a, b) => (b.duration ?? 0) - (a.duration ?? 0),
    slow: (a, b) => (a.bpm ?? 1e9) - (b.bpm ?? 1e9), fast: (a, b) => (b.bpm ?? 0) - (a.bpm ?? 0), calm: (a, b) => energy(a) - energy(b), loud: (a, b) => energy(b) - energy(a) };
  return list.filter((t) => words.every((w) => text(t).includes(w)) && range(t.bpm, state.musTempo) && range(t.duration, state.musLen) && genreOk(t)).sort(by[state.musSort || 'title']);
}
const inCat = (t, k) => (t.categories || [t.vibe]).includes(k);
let dragTrack = null;
// Move, copy or remove a song between categories. "Move" takes it out of the category being listed (or its main
// one, when all songs are listed); "copy" files it under another as well. The first category is its main one.
async function fileSong(t, how, to) {
  const cats = [...(t.categories || [t.vibe])];
  const from = state.vibe !== 'all' && cats.includes(state.vibe) ? state.vibe : cats[0];
  let next;
  if (how === 'remove') next = cats.filter((c) => c !== to);
  else if (cats.includes(to)) { if (how === 'copy') { toast(`“${t.title}” is already in ${VIBES[to]}`); return; } next = cats.filter((c) => c !== from); }
  else if (how === 'copy') next = [...cats, to];
  else next = cats.map((c) => (c === from ? to : c));
  if (!next.length) { toast('A song needs at least one category'); return; }
  try {
    await api(`/music/${t.id}`, { method: 'PATCH', body: { categories: next } });
    await refreshTracks(); render.music();
    toast(how === 'remove' ? `Removed “${t.title}” from ${VIBES[to]}` : how === 'copy' ? `“${t.title}” is now also in ${VIBES[to]}` : `Moved “${t.title}” from ${VIBES[from]} to ${VIBES[to]}`);
  } catch (e) { toast(e.message); }
}

const marksHtml = (t) => (t.marks || []).map((m, i) => `<b class="mk" data-mark="${i}" style="left:${(m / (t.duration || 1)) * 100}%" title="Cut at ${fmtDur(m)} (${m.toFixed(1)} s). Click to remove"></b>`).join('');
function ribbon(t, big = false) {
  const d = t.duration || 1;
  const e = t.energy || [];
  const n = 80;
  const curve = Array.from({ length: n }, (_, i) => { const a = Math.floor((i / n) * e.length), b = Math.max(a + 1, Math.floor(((i + 1) / n) * e.length)); const s = e.slice(a, b); return s.length ? s.reduce((x, y) => x + y, 0) / s.length : 0; });
  const secs = (t.sections || []).map((s) => `<span class="sec" style="left:${(s.start / d) * 100}%;width:${((s.end - s.start) / d) * 100}%;background:rgba(232,176,74,${(0.05 + s.energy * 0.22).toFixed(2)})" title="${esc(s.name)} · ${fmtDur(s.start)}–${fmtDur(s.end)}">${(s.end - s.start) / d > 0.09 ? esc(s.name) : ''}</span>`).join('');
  return `<div class="ribbon ${big ? 'big' : ''}" data-seek="${t.id}" role="slider" tabindex="0" aria-label="Position in ${esc(t.title)}" aria-valuemin="0" aria-valuemax="${Math.round(d)}" aria-valuenow="0"><i class="ph" hidden></i><span class="at" hidden></span>${secs}${(t.used || []).map((u) => `<span class="use" style="left:${(Math.min(u.start, d) / d) * 100}%;width:${((Math.min(u.end, d) - Math.min(u.start, d)) / d) * 100}%" title="Used in “${esc(u.title)}”: ${fmtDur(u.start)} to ${fmtDur(Math.min(u.end, d))}${u.end > d + 0.5 ? ' (the video runs past the end of the song)' : ''}"></span>`).join('')}<span class="mks">${marksHtml(t)}</span><div class="curve">${curve.map((x) => `<i style="height:${Math.round(x * 100)}%"></i>`).join('')}</div></div>`;
}

// Playlists read from Spotify's own data export: what you added and when, matched to the songs you have.
async function drawPlaylists() {
  const el = $('#plList');
  if (!el) return;
  let d;
  try { d = await api('/playlists'); } catch (e) { el.textContent = e.message; return; }
  $('#plSum').textContent = d.songs ? `${plural(d.songs, 'song')} · ${d.in_library} in your library` : 'not imported';
  el.innerHTML = `<span class="muted" style="font-size:13px">A video of a trip can use a song you were adding to playlists on that trip. Ask Spotify for your data (Account → Privacy → <b style="font-weight:500">Download your data</b>, the “Account data” package; it arrives by email in a few days), then choose the folder it unpacks to, or type the path of the .zip. If you use <b style="font-weight:500">Soundify</b>, choose the folder it saves playlists to instead: that also brings the time of day each song was added, and the songs it saved can be added to this library. Nothing is sent to Spotify and no login is needed. Songs you do not have are listed with a link to open them in Spotify; the app does not download music.</span>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="plImport">${ICON.folder}Choose the Spotify data or Soundify folder…</button><a class="btn" href="https://www.spotify.com/account/privacy/" target="_blank" rel="noopener">Spotify privacy page ↗</a>${d.songs ? '<button class="btn ghost" id="plClear">Forget these playlists</button>' : ''}</div>
    ${d.songs ? `<div class="stack" id="plFoot" style="gap:8px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b style="font-weight:500">Songs added while you were filming</b><label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center">footage within <select class="input sm" id="plDays" style="width:auto">${[[0, 'the same day'], [1, 'a day'], [3, '3 days'], [7, 'a week'], [14, '2 weeks'], [30, 'a month']].map(([v, l]) => `<option value="${v}" ${+(state.plDays ?? 3) === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label><label class="dim" style="font-size:12.5px;display:flex;gap:6px;align-items:center"><input type="checkbox" id="plPhotos" ${state.plPhotos === false ? '' : 'checked'}> photos too</label></div><div id="plFootList" class="pl-songs"><span class="dim" style="font-size:12.5px">Looking…</span></div></div>` : ''}
    ${d.songs ? '<div class="stack" id="plWant" style="gap:6px" hidden></div>' : ''}
    <div class="stack" id="plDup" style="gap:6px" hidden></div>
    <div id="plGone" hidden></div>
    ${d.playlists.map((p) => `<details class="pl"><summary><b style="font-weight:500">${esc(p.name)}</b> <span class="dim">${plural(p.songs.length, 'song')} · ${p.in_library} in your library${p.first ? ` · added ${esc(p.first)}${p.last !== p.first ? ' to ' + esc(p.last) : ''}` : ''}</span></summary>
      <div class="pl-songs">${p.songs.map((s) => `<div class="pl-song"><span class="mono dim">${esc(s.added_on || '')}</span><span><b style="font-weight:500">${esc(s.title)}</b> <span class="dim">${esc(s.artist)}</span></span>${s.track_id ? '<span class="chip good">in your library</span>' : s.link ? `<a class="lnk" href="${esc(s.link)}" target="_blank" rel="noopener">Open in Spotify ↗</a>` : '<span class="dim">not in your library</span>'}</div>`).join('')}</div></details>`).join('')}`;
  $('#plImport').onclick = async () => { const p = await pickFolder('Spotify data', 'Choose the folder Spotify\'s data export unpacked to (it holds Playlist1.json), or type the path of the .zip.'); if (!p) return; try { const r = await api('/playlists/import', { method: 'POST', body: { path: p } }); if (r.audio_files && confirm(`Soundify saved ${plural(r.audio_files, 'song file')} in that folder. Add them to the music library too? They are listened to for tempo and mood; nothing in that folder is changed.`)) startMusic(r.audio_folder); toast(`${plural(r.playlists, 'playlist')}, ${plural(r.songs, 'song')}: ${r.in_library} in your music library, ${r.dated} with the day they were added.`); drawPlaylists(); } catch (e) { toast(e.message); } };
  if ($('#plFoot')) {
    const foot = async () => {
      const box = $('#plFootList');
      let r;
      try { r = await api('/playlists/footage?days=' + (state.plDays ?? 3)); } catch (e) { box.textContent = e.message; return; }
      const songs = state.tracks.filter((t) => t.status === 'analyzed' && !t.dup_of && !t.missing);
      box.innerHTML = r.songs.length ? r.songs.map((s) => `<div class="pl-song pl-foot"><span class="mono dim">${esc(s.added_on)}</span><span><b style="font-weight:500">${esc(s.title)}</b> <span class="dim">${esc(s.artist)} · ${esc(s.playlist)}${s.also.length ? ` · first of ${s.also.length + 1} adds` : ''}${s.matched_by === 'title' ? ' · tied by title only' : ''}</span><small class="dim" style="display:block">${[s.videos ? plural(s.videos, 'video') : '', s.photos ? plural(s.photos, 'photo') : ''].filter(Boolean).join(', ')} shot ${fmtDate(s.first)}${fmtDate(s.last) !== fmtDate(s.first) ? ' to ' + fmtDate(s.last) : ''}</small></span>
        <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;justify-content:flex-end">${s.track_id ? `<button class="btn sm key" data-plmake="${s.id}">Make a video with this song</button>` : `${s.link ? `<a class="lnk" href="${esc(s.link)}" target="_blank" rel="noopener">Open in Spotify ↗</a>` : ''}${songs.length ? `<select class="input sm" data-plsong="${s.id}" style="width:auto;max-width:180px" aria-label="A song from your library to use instead"><option value="">A song that suits it</option>${songs.map((t) => `<option value="${t.id}">${esc(t.title)}</option>`).join('')}</select>` : ''}<button class="btn sm" data-plmake="${s.id}" title="This song is not in your music library, so the video uses the song you pick here, or one that suits the footage">Make a video of that time</button>`}</span></div>`).join('')
        : '<span class="dim" style="font-size:12.5px">No song was added to a playlist that close to anything in the library. Try a wider time.</span>';
      $$('[data-plmake]', box).forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        const pick = $(`[data-plsong="${b.dataset.plmake}"]`, box);
        try { await api('/playlists/video', { method: 'POST', body: { song: +b.dataset.plmake, days: +(state.plDays ?? 3), photos: state.plPhotos !== false, ...(pick && pick.value ? { track_id: +pick.value } : {}) } }); toast('Making the video. It appears on the Videos screen when it is done.'); pollJobs(true); }
        catch (e) { toast(e.message); }
        b.disabled = false;
      }));
    };
    $('#plDays').onchange = () => { state.plDays = +$('#plDays').value; foot(); };
    $('#plPhotos').onchange = () => { state.plPhotos = $('#plPhotos').checked; };
    foot();
    api('/playlists/suggest').then((r) => {
      const box = $('#plWant');
      if (!box || !r.playlists.length) return;
      box.hidden = false;
      box.innerHTML = `<b style="font-weight:500">Playlists worth adding to your library</b><span class="dim" style="font-size:12.5px">These have songs you added within a week of footage in the library, but the songs are not in your music library yet. Get them with Soundify (or any way you own them), then choose Soundify’s folder above and add its songs. This app does not download music.</span>
        ${r.playlists.slice(0, 12).map((p) => `<div class="pl-song"><span><b style="font-weight:500">${esc(p.name)}</b><small class="dim" style="display:block">${plural(p.missing_while_filming, 'song')} missing that you added while filming (${esc(p.first)}${p.last !== p.first ? ' to ' + esc(p.last) : ''}) · up to ${[p.videos ? plural(p.videos, 'video') : '', p.photos ? plural(p.photos, 'photo') : ''].filter(Boolean).join(', ')} shot near one of them · ${p.missing} of ${plural(p.songs, 'song')} missing in all</small></span><span class="dim" style="font-size:12px;text-align:right">${p.examples.map((x) => x.link ? `<a class="lnk" href="${esc(x.link)}" target="_blank" rel="noopener">${esc(x.title)} ↗</a>` : esc(x.title)).join(' · ')}</span></div>`).join('')}`;
    }).catch(() => {});
  }
  api('/music/duplicates').then((r) => {
    const box = $('#plDup');
    if (!box || !r.songs.length) return;
    box.hidden = false;
    box.innerHTML = `<b style="font-weight:500">Songs you have twice</b><span class="dim" style="font-size:12.5px">${plural(r.copies, 'extra copy', 'extra copies')} of ${plural(r.songs.length, 'song')}. Each counts as one song: automatic videos use the first copy, and its date is the first time you added it to any playlist.</span>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><button class="btn sm" id="plDupAll">Remove ${plural(r.copies, 'extra copy', 'extra copies')} from the library</button><span class="dim" style="font-size:12px">Only the library entry goes. The song files stay on disk, untouched, and playlist dates, cut marks and finished videos move to the copy that is kept.</span></div>
      ${r.songs.slice(0, 30).map((g) => `<div class="pl-song"><span><b style="font-weight:500">${esc(g.title)}</b><small class="dim" style="display:block">used: ${esc(g.kept)}</small>${g.copies.map((c) => `<small class="dim" style="display:block">copy: ${esc(c.path)} <button class="lnk" data-duprm="${c.id}">Remove from library</button></small>`).join('')}</span><span class="dim" style="font-size:12px;text-align:right">${g.first_added ? `first added ${esc(String(g.first_added).slice(0, 10))}<br>${esc(g.first_playlist || '')}` : 'not on an imported playlist'}</span></div>`).join('')}
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><button class="btn sm" id="plDupWrite" ${r.folder ? '' : 'disabled'}>Write this list into the Soundify folder</button><span class="dim" style="font-size:12px">${r.folder ? `Makes a “duplicates” folder in ${esc(r.folder)} holding duplicates.txt and duplicates.json. A list only.` : 'Read your Soundify folder above once, and the list can be written into it.'}</span></div>`;
    $('#plDupAll').onclick = async () => {
      if (!confirm(`Remove ${plural(r.copies, 'extra copy', 'extra copies')} from the music library?\n\nThe song files stay on disk. Only the second entries go, and reading the music folder again will not bring them back.`)) return;
      try { const d = await api('/music/duplicates/remove', { method: 'POST' }); await refreshTracks(); toast(`${plural(d.removed, 'extra copy', 'extra copies')} removed from the library. The files are still on disk.`); route(); } catch (e) { toast(e.message); }
    };
    $$('[data-duprm]', box).forEach((b) => (b.onclick = () => removeSong(+b.dataset.duprm)));
    $('#plDupWrite').onclick = async () => { try { const w = await api('/music/duplicates/write', { method: 'POST', body: {} }); toast(`List written to ${w.folder}`); } catch (e) { toast(e.message); } };
  }).catch(() => {});
  api('/music/removed').then((gone) => {
    const box = $('#plGone');
    if (!box || !gone.length) return;
    box.hidden = false;
    box.innerHTML = `<span class="dim" style="font-size:12.5px">${plural(gone.length, 'song')} taken out of the library (the files are still on disk). <button class="lnk" id="plGoneBack">Let them come back</button></span>`;
    $('#plGoneBack').onclick = async () => { try { await api('/music/removed/restore', { method: 'POST', body: {} }); toast('They are added again the next time their music folder is read.'); box.hidden = true; } catch (e) { toast(e.message); } };
  }).catch(() => {});
  if ($('#plClear')) $('#plClear').onclick = async () => { try { await api('/playlists', { method: 'DELETE' }); drawPlaylists(); } catch (e) { toast(e.message); } };
}
// Under a song: what was filmed around each time you added it to a playlist, and a button to make a video of it.
async function drawTrackFoot(tid) {
  const box = $(`[data-footbox="${tid}"]`);
  if (!box) return;
  const days = +(state.footDays ?? 3);
  let r;
  try { r = await api(`/music/${tid}/footage?days=${days}`); } catch (e) { box.textContent = e.message; return; }
  if (!box.isConnected) return;
  const pick = `<label class="dim" style="font-size:12.5px;display:inline-flex;gap:6px;align-items:center">Footage from within <select class="input sm" data-footdays style="width:auto">${[[0, 'the same day'], [1, 'a day'], [3, '3 days'], [5, '5 days'], [7, 'a week'], [14, '2 weeks'], [30, 'a month']].map(([v, l]) => `<option value="${v}" ${v === days ? 'selected' : ''}>${l}</option>`).join('')}</select> of the day you added it</label>`;
  box.innerHTML = !r.adds.length
    ? '<span class="dim" style="font-size:12.5px">The app has no playlist date for this song. Soundify’s information files are read by themselves when you add its folder under Music folders, and again each time the app starts. <button class="btn sm" data-plre>Read them again now</button> Or pick footage for it in Find &amp; build.</span>'
    : `${pick}${r.adds.map((a) => `<div class="tu-row"><span class="tu-nm"><b>${esc(a.playlist)} · first added ${esc(a.added_on)}</b><small class="dim">${a.exact ? 'Soundify recorded the exact time of this.' : 'Known to the day.'}${a.also.length ? ` Added again later (not counted): ${a.also.map((x) => `${esc(x.added_on)} to ${esc(x.playlist)}`).join(', ')}.` : ''} ${a.matched_by === 'file' ? 'This is the very file Soundify saved for it.' : a.matched_by === 'title' ? '<b style="font-weight:500;color:var(--warn,#d9a13b)">Tied to this file by its title alone, since the file carries no artist. Check it is the same song.</b>' : 'Tied to this file by title and artist.'}</small><small class="dim">${a.videos || a.photos ? `${[a.videos ? plural(a.videos, 'video') : '', a.photos ? plural(a.photos, 'photo') : ''].filter(Boolean).join(', ')} shot ${fmtDate(a.first)}${fmtDate(a.last) !== fmtDate(a.first) ? ' to ' + fmtDate(a.last) : ''}` : 'Nothing in the library was shot that close to it. Try a wider time.'}</small>
        ${a.shoots.length ? `<small class="dim">${a.shoots.map((s) => `<a class="lnk" href="#${s.videos ? 'review' : 'photos'}/${s.id}">${esc(s.name)}</a> (${[s.videos ? plural(s.videos, 'video') : '', s.photos ? plural(s.photos, 'photo') : ''].filter(Boolean).join(', ')})`).join(' · ')}</small>` : ''}</span>
        <span class="tu-btns">${a.videos || a.photos ? `<label class="dim" style="font-size:12px;display:inline-flex;gap:4px;align-items:center"><input type="checkbox" data-footph="${a.id}" ${a.photos ? 'checked' : 'disabled'}> photos too</label><button class="btn sm key" data-footmake="${a.id}">Generate a video</button>` : ''}</span></div>`).join('')}`;
  if ($('[data-plre]', box)) $('[data-plre]', box).onclick = async (ev) => { ev.target.disabled = true; try { const r = await api('/playlists/refresh', { method: 'POST' }); toast(r.folders ? `Read ${plural(r.songs, 'song')} on ${plural(r.playlists, 'playlist')}; ${r.in_library} are in your library.` : 'No Soundify information file was found in your music folders or the folder above them.'); drawTrackFoot(tid); } catch (e) { toast(e.message); ev.target.disabled = false; } };
  if ($('[data-footdays]', box)) $('[data-footdays]', box).onchange = (e) => { state.footDays = +e.target.value; drawTrackFoot(tid); };
  $$('[data-footmake]', box).forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { await api('/playlists/video', { method: 'POST', body: { song: +b.dataset.footmake, days, photos: !!$(`[data-footph="${b.dataset.footmake}"]`, box)?.checked, track_id: tid } }); toast('Making the video. It appears on the Videos screen when it is done.'); pollJobs(true); }
    catch (e) { toast(e.message); }
    b.disabled = false;
  }));
}
// The videos cut to a song, listed under it: where each one cuts on the song, and the way into the editor to redo them.
function usedPanel(t) {
  const vids = [...new Map((t.used || []).map((u) => [u.story, u])).values()];
  if (!vids.length) return '';
  const open = state.trackOpen === t.id, d = t.duration || 1;
  const head = `<button class="lnk" data-used="${t.id}" aria-expanded="${open}">${open ? '▾' : '▸'} ${plural(vids.length, 'video')} cut to this song</button>`;
  if (!open) return `<div class="trk-used">${head}</div>`;
  return `<div class="trk-used open">${head}${vids.map((v) => {
    const parts = t.used.filter((u) => u.story === v.story);
    const cuts = parts.flatMap((u) => u.cuts || []);
    return `<div class="tu-row"><span class="tu-nm"><b>${esc(v.title)}</b><small class="dim">${fmtDur(v.seconds || 0)} · ${plural(cuts.length + 1, 'shot')} · plays ${parts.map((u) => `${fmtDur(u.start)}–${fmtDur(u.end)}`).join(', ')} of the song</small></span>
      <div class="tu-bar" title="Where this video cuts on the song">${parts.map((u) => `<i class="span" style="left:${(u.start / d) * 100}%;width:${(Math.max(0, u.end - u.start) / d) * 100}%"></i>`).join('')}${cuts.map((c) => `<i class="cut" style="left:${(c / d) * 100}%"></i>`).join('')}</div>
      <span class="tu-btns"><a class="btn sm key" href="#editor/${v.story}/cut" title="Opens the editor with this song ready: play it and tap where each cut goes, then the cuts are filled with footage">Redo the cuts</a><a class="btn sm" href="#editor/${v.story}">Open in the editor</a></span></div>`;
  }).join('')}</div>`;
}
function drawTracks() {
  const el = $('#trackList');
  if (!el) return;
  const inCategory = state.tracks.filter((t) => state.vibe === 'all' || inCat(t, state.vibe));
  const every = songsShown(inCategory);
  const need = Math.max(...[state.tapping, state.trackOpen, state.trackFoot, playingTrack].map((id) => (id ? every.findIndex((t) => t.id === id) : -1)));
  state.tshown = Math.max(state.tshown || SONGS_PAGE, Math.ceil((need + 1) / SONGS_PAGE) * SONGS_PAGE);
  const ts = every.slice(0, state.tshown), tleft = every.length - ts.length;
  if ($('#musCount')) $('#musCount').textContent = every.length === inCategory.length ? '' : `${every.length} of ${plural(inCategory.length, 'song')}`;
  if (inCategory.length && !ts.length) { el.innerHTML = `<div class="empty" style="border:0"><b>No song matches</b><span>Nothing here fits that search and those filters.</span><button class="btn sm" id="musReset">Show all songs</button></div>`; $('#musReset').onclick = () => { state.musQ = state.musTempo = state.musLen = ''; state.musGenres = []; render.music(); }; return; }
  if (state.tracks.length && !ts.length) { el.innerHTML = `<div class="empty" style="border:0"><b>No ${VIBES[state.vibe]} songs yet</b><span>Open another category and move or copy a song here, or drag a song's name onto this category.</span></div>`; return; }
  if (!state.tracks.length) { el.innerHTML = `<div class="empty" style="border:0"><b>No music yet</b><span>Import the folder with songs you like to edit to. Every song gets its tempo, sections and vibe measured.</span></div>`; return; }
  el.innerHTML = `<div class="trk th"><span></span><span>Song</span><span>Categories</span><span>Tempo</span><span class="len">Length</span><span class="ribbon-h">Sections &amp; energy</span></div>` +
    ts.map((t) => `<div class="trk ${(t.used || []).length || t.foot ? 'has-more' : ''}" data-card="${t.id}" ${(t.used || []).length || t.foot ? 'title="Click to show the videos cut to this song and the footage to edit to it"' : ''}>
      <button class="pbtn ${playingTrack === t.id ? 'on' : ''}" data-play="${t.id}" aria-label="Play ${esc(t.title)}">${playingTrack === t.id ? '■' : '▶'}</button>
      <span class="nm" ${t.status === 'analyzed' ? `draggable="true" data-drag="${t.id}"` : ''}><b title="${esc(t.title)}">${esc(t.tags?.title || t.title)}</b>${t.tags?.artist || t.tags?.album ? `<small class="by">${esc([t.tags.artist, t.tags.album, t.tags.year].filter(Boolean).join(' · '))}</small>` : ''}<small>${t.status === 'analyzed' ? esc((t.sections || []).map((s) => s.name).join(' → ')) : t.status === 'error' ? esc(t.error || 'Could not read this file') : 'Waiting to be analyzed'}</small></span>
      ${t.status === 'analyzed' ? `<span class="cats">${(t.categories || [t.vibe]).map((k, i, all) => `<span class="chip ${i === 0 ? 'amber' : ''}" title="${i === 0 ? 'Main category' : 'Also filed here'}${t.vibe_auto === k ? ' · the app’s own guess' : ''}">${VIBES[k]}${all.length > 1 ? `<button data-uncat="${t.id}" data-k="${k}" aria-label="Remove ${esc(t.title)} from ${VIBES[k]}" title="Remove from ${VIBES[k]}">×</button>` : ''}</span>`).join('')}
        <select class="input" data-file="${t.id}" aria-label="Move or copy ${esc(t.title)}"><option value="">Move or copy…</option><optgroup label="Move to">${Object.entries(VIBES).filter(([k]) => !inCat(t, k)).map(([k, n]) => `<option value="move:${k}">${n}</option>`).join('')}</optgroup><optgroup label="Copy to">${Object.entries(VIBES).filter(([k]) => !inCat(t, k)).map(([k, n]) => `<option value="copy:${k}">${n}</option>`).join('')}</optgroup></select></span>` : '<span></span>'}
      <span class="tempo"><span class="mono" style="font-size:12.5px">${t.bpm ? Math.round(t.bpm) + ' BPM' : '–'}</span>${t.status === 'analyzed' ? `<span class="oct"><button data-tempo="half" data-t="${t.id}" title="Tempo reads too fast? Halve it">½×</button><button data-tempo="double" data-t="${t.id}" title="Tempo reads too slow? Double it">2×</button>${t.bpm_auto != null ? `<button data-tempo="reset" data-t="${t.id}" title="Back to the measured tempo, ${Math.round(t.bpm_auto)} BPM">Reset</button>` : ''}</span>` : ''}</span>
      <span class="mono dim len" style="font-size:12.5px">${fmtDur(t.duration)}</span>
      ${t.status === 'analyzed' ? `<div class="rib">${ribbon(t)}<div class="rib-b"><button class="lnk cutbtn ${state.tapping === t.id ? 'on' : ''}" data-tap="${t.id}" title="Play the song and tap where you want the cuts">${state.tapping === t.id ? 'Close marking' : '✂ Mark cuts'}</button><button class="lnk cutbtn on" data-cutto="${t.id}" title="Opens Make (Find &amp; build) with this song and the cuts you marked on it. There you drag the bracket over as much of the song as you want, up to all of it, choose the clips, and make the video.">✂ Cut to this song →</button><span class="dim" data-nmarks="${t.id}">${(t.marks || []).length ? plural(t.marks.length, 'cut mark') : ''}</span>${(t.used || []).length ? `<span class="dim usedin" title="${esc(t.used.map((u) => `${u.title}: ${fmtDur(u.start)} to ${fmtDur(u.end)}`).join('\n'))}">[ ] used in ${plural(t.used.length, 'video')}</span>` : ''}</div></div>` : '<span></span>'}
    </div>${state.tapping === t.id ? tapPanel(t) : ''}${t.missing ? '<div class="trk-used"><span class="dim" style="font-size:12.5px;color:var(--bad)">This song’s file is no longer where it was. It is left out of the song menus until its folder is added again. <button class="lnk" data-rmsong="' + t.id + '">Remove from the library</button></span></div>' : ''}${t.dup_of ? `<div class="trk-used"><span class="dim" style="font-size:12.5px">A second copy of “${esc(state.tracks.find((x) => x.id === t.dup_of)?.title || 'another song')}”. The first copy is the one automatic videos use. <button class="lnk" data-rmsong="${t.id}">Remove this copy from the library</button></span></div>` : ''}${usedPanel(t)}${t.status === 'analyzed' && t.foot ? `<div class="trk-used ${state.trackFoot === t.id ? 'open' : ''}"><button class="lnk" data-foot="${t.id}" aria-expanded="${state.trackFoot === t.id}">${state.trackFoot === t.id ? '▾' : '▸'} Footage to edit to this song · ${t.foot.videos || t.foot.photos ? [t.foot.videos ? plural(t.foot.videos, 'video') : '', t.foot.photos ? plural(t.foot.photos, 'photo') : ''].filter(Boolean).join(', ') : 'none within 3 days, some within a month'}</button>${state.trackFoot === t.id ? `<div data-footbox="${t.id}"><span class="dim" style="font-size:12.5px">Looking…</span></div>` : ''}</div>` : ''}`).join('') + (tleft > 0 ? `<button class="btn" id="moreSongs" style="margin:10px 0">Show ${Math.min(SONGS_PAGE, tleft)} more songs (${tleft} not shown; search finds any of them)</button>` : '');
  if ($('#moreSongs')) $('#moreSongs').onclick = () => { state.tshown += SONGS_PAGE; drawTracks(); };
  $$('[data-rmsong]', el).forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); removeSong(+b.dataset.rmsong); }));
  $$('[data-foot]', el).forEach((b) => (b.onclick = () => { state.trackFoot = state.trackFoot === +b.dataset.foot ? null : +b.dataset.foot; drawTracks(); }));
  // a click anywhere on a song's row (not on one of its buttons) opens or closes everything under it
  $$('.trk.has-more', el).forEach((row) => (row.onclick = (ev) => {
    if (ev.target.closest('button,select,input,a,canvas,.rib')) return;
    const id = +row.dataset.card, t = state.tracks.find((x) => x.id === id), open = state.trackOpen === id || state.trackFoot === id;
    state.trackOpen = !open && (t.used || []).length ? id : state.trackOpen === id ? null : state.trackOpen;
    state.trackFoot = !open && t.foot ? id : state.trackFoot === id ? null : state.trackFoot;
    drawTracks();
  }));
  if (state.trackFoot && $(`[data-footbox="${state.trackFoot}"]`, el)) drawTrackFoot(state.trackFoot);
  wireTap(el);
  $$('[data-used]', el).forEach((b) => (b.onclick = () => { state.trackOpen = state.trackOpen === +b.dataset.used ? null : +b.dataset.used; drawTracks(); }));
  $$('[data-play]', el).forEach((b) => (b.onclick = () => {
    const id = +b.dataset.play;
    if (playingTrack === id) { audio.pause(); playingTrack = null; }
    else playFrom(id, 0);
    drawTracks();
  }));
  $$('[data-uncat]', el).forEach((b) => (b.onclick = () => fileSong(state.tracks.find((x) => x.id === +b.dataset.uncat), 'remove', b.dataset.k)));
  $$('[data-file]', el).forEach((s) => (s.onchange = () => { const [how, to] = s.value.split(':'); if (to) fileSong(state.tracks.find((x) => x.id === +s.dataset.file), how, to); }));
  $$('[data-drag]', el).forEach((n) => { n.ondragstart = (e) => { dragTrack = +n.dataset.drag; e.dataTransfer.effectAllowed = 'copyMove'; e.dataTransfer.setData('text/plain', n.textContent.trim()); }; n.ondragend = () => { dragTrack = null; }; });
  // the timeline: click or drag anywhere on it to play from there
  $$('[data-seek]', el).forEach((r) => {
    const t = state.tracks.find((x) => x.id === +r.dataset.seek);
    const at = (e) => { const b = r.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - b.left) / b.width)) * (t.duration || 0); };
    const tip = $('.at', r);
    r.onpointermove = (e) => { tip.hidden = false; tip.textContent = fmtDur(at(e)); tip.style.left = `${(at(e) / (t.duration || 1)) * 100}%`; if (r.dataset.down) seek(t.id, at(e)); };
    r.onpointerleave = () => { tip.hidden = true; };
    r.onpointerdown = (e) => { if (e.target.dataset.mark != null) { e.preventDefault(); dropMark(t, +e.target.dataset.mark); return; } r.dataset.down = '1'; r.setPointerCapture(e.pointerId); const fresh = playingTrack !== t.id; playFrom(t.id, at(e)); if (fresh) markPlaying(); };
    r.onpointerup = () => { delete r.dataset.down; };
    r.onkeydown = (e) => { const step = e.key === 'ArrowRight' ? 5 : e.key === 'ArrowLeft' ? -5 : 0; if (!step) return; e.preventDefault(); const now = playingTrack === t.id ? audio.currentTime : 0; if (playingTrack === t.id) seek(t.id, now + step); else { playFrom(t.id, Math.max(0, step)); markPlaying(); } };
  });
  drawPlayhead();
  $$('[data-tempo]', el).forEach((b) => (b.onclick = async () => {
    try { await api(`/music/${b.dataset.t}`, { method: 'PATCH', body: { tempo: b.dataset.tempo } }); await refreshTracks(); drawTracks(); toast(b.dataset.tempo === 'reset' ? 'Tempo back to the measured value' : 'Tempo corrected. Beats re-gridded'); } catch (e) { toast(e.message); }
  }));
}

// ---- the sound effects library: listen to each sound
const sfxPlayer = new Audio();
async function drawSfx() {
  const box = $('#sfxBox');
  if (!box) return;
  box.ontoggle = () => { state.sfxOpen = box.open; };
  const lib = (state.sfx = await api('/sfx').catch(() => null));
  if (!lib || !$('#sfxList')) return;
  const own = lib.sounds.filter((x) => x.own);
  $('#sfxSum').textContent = `${lib.sounds.length - own.length} built in${own.length ? ` · ${own.length} of yours` : ''}`;
  const row = (x) => `<div class="sfx-row"><button class="pbtn" data-sfx="${esc(x.key)}" aria-label="Play ${esc(x.name)}">▶</button><span><b style="font-weight:500">${esc(x.name)}</b><br><span class="dim" style="font-size:12px">${esc(x.about)}</span></span></div>`;
  const part = (title, list) => list.length ? `<span class="eyebrow" style="flex-basis:100%">${title}</span>${list.map(row).join('')}` : '';
  $('#sfxList').innerHTML = part('Atmosphere · plays under a stretch of the video', lib.sounds.filter((x) => x.kind === 'ambience' && !x.own)) +
    part('Transitions and accents · one sound at one moment', lib.sounds.filter((x) => x.kind === 'oneshot' && !x.own)) + part('Your own files', own) +
    `<span class="dim" style="font-size:12px;flex-basis:100%">The built-in sounds are made in the app from noise and simple tones, so they are plain and free to use anywhere. To use your own recordings, choose a folder of sound files in <a href="#settings">Settings</a>${lib.folder ? ` (now: <span class="mono">${esc(lib.folder)}</span>)` : ''}. Add effects to a video in the editor, or let the app place them: tick it when you make a video, or turn it on for every video in Settings.</span>`;
  $$('#sfxList [data-sfx]').forEach((b) => (b.onclick = () => {
    const on = b.classList.contains('on');
    $$('#sfxList [data-sfx]').forEach((o) => { o.classList.remove('on'); o.textContent = '▶'; });
    sfxPlayer.pause();
    if (on) return;
    sfxPlayer.src = `/api/sfx/audio?key=${encodeURIComponent(b.dataset.sfx)}`; sfxPlayer.play().catch(() => {});
    b.classList.add('on'); b.textContent = '■';
    sfxPlayer.onended = () => { b.classList.remove('on'); b.textContent = '▶'; };
  }));
}

// ---- cut marks: play a song and tap where the cuts should be
const SYNCS = [['off', 'Off', 'cut where the clips say, ignore the beat'], ['loose', 'Loose', 'nudge cuts onto nearby beats'], ['tight', 'On the beat', 'every cut lands on a beat'],
  ['energy', 'Follow the energy', 'on the beat, quicker where the song is louder'], ['beat', 'Every beat', 'a cut on each beat, very fast'], ['beat2', 'Every 2 beats', 'a cut on every second beat'],
  ['bar', 'Every bar', 'a cut every 4 beats'], ['bar2', 'Every 2 bars', 'a cut every 8 beats, slow and steady'], ['marks', 'On my marks', 'cut where you tapped on the song (Music library → Mark cuts)']];
const MUSIC_IN = [['quick', 'Straight in'], ['soft', 'Soft to loud, 3 seconds'], ['slow', 'Slow build, 8 seconds']];
const MUSIC_OUT = [['quick', 'Quick, 1 second'], ['soft', 'Loud to soft, 2½ seconds'], ['slow', 'Long fade, 6 seconds']];
const SONGS = [['one', 'One song'], ['several', 'More than one, changing with the scenes']];
let tapBeats = [], tapTimer = null, tapKeyAt = 0;
const tapOrder = [];  // the marks you tapped, in the order you tapped them
const tapHistory = [];
const tapTrack = () => state.tracks.find((x) => x.id === state.tapping);
function tapPanel(t) {
  const paused = playingTrack !== t.id || audio.paused;
  return `<div class="tap" id="tapPanel">
    <div><b style="font-weight:500">Mark the cuts in “${esc(t.tags?.title || t.title)}”</b><br><span class="muted" style="font-size:13px">Play the song and tap on every moment you want a cut: click the big button, or press <kbd>Enter</kbd>. <kbd>Space</kbd> pauses and plays, <kbd>Backspace</kbd> removes your last mark. Click a mark on the timeline to remove it.${(t.used || []).length ? ' The amber brackets show the part of the song your videos use.' : ''} Marks are saved as you go.</span></div>
    ${ribbon(t, true)}
    <div class="tap-row">
      <button class="btn" id="tapPlay">${paused ? '▶ Play' : '❚❚ Pause'}</button>
      <button class="btn ghost sm" id="tapStart">Back to the start</button>
      <button class="btn primary" id="tapHit">Tap for a cut <kbd>Enter</kbd></button>
      <button class="btn ghost sm" id="tapUndo" ${tapHistory.length ? '' : 'disabled'}>Undo</button>
      <button class="btn ghost sm" id="tapClear" ${(t.marks || []).length ? '' : 'disabled'}>Clear all</button>
      <span class="mono" id="tapCount" style="font-size:12.5px">${plural((t.marks || []).length, 'mark')}</span>
    </div>
    <div class="tap-row">
      <select class="input" id="tapRate" aria-label="Playback speed">${[[1, 'Normal speed'], [0.75, 'Slower: 75%'], [0.5, 'Half speed']].map(([v, l]) => `<option value="${v}" ${(state.tapRate || 1) === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <label class="fd-check"><input type="checkbox" id="tapSnap" ${state.tapSnap ? 'checked' : ''}> Snap my taps to the nearest beat</label>
      <select class="input" id="tapFill" aria-label="Start from a preset"><option value="">Start from a preset…</option>${[['beat', 'A mark on every beat'], ['beat2', 'A mark every 2 beats'], ['bar', 'A mark every bar (4 beats)'], ['bar2', 'A mark every 2 bars'], ['sections', 'A mark where each section starts']].map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select>
      <button class="btn sm" id="tapDone">Done</button>
      ${state.tapReturn ? `<button class="btn sm primary" id="tapRecut">Recut “${esc(state.tapReturn.title)}” on these marks</button>` : ''}
    </div>
    <div class="tap-row"><button class="btn primary" id="tapCutTo" title="Opens Find &amp; build with the whole of this song and these marks as its cuts. Choose the footage there and make the video.">Cut a video to these marks →</button><span class="dim" style="font-size:12.5px">The whole song is used, from its first second to its last. Or choose <b style="font-weight:500">On my marks</b> under “How cuts follow the music” wherever a video is made.</span></div>
  </div>`;
}
function drawMarks() {
  const t = tapTrack();
  if (!t) return;
  $$(`#trackList [data-seek="${t.id}"] .mks`).forEach((m) => (m.innerHTML = marksHtml(t)));
  const n = (t.marks || []).length;
  if ($('#tapCount')) $('#tapCount').textContent = plural(n, 'mark');
  const small = $(`#trackList [data-nmarks="${t.id}"]`);
  if (small) small.textContent = n ? plural(n, 'cut mark') : '';
  if ($('#tapUndo')) $('#tapUndo').disabled = !tapHistory.length;
  if ($('#tapClear')) $('#tapClear').disabled = !n;
}
function setMarks(t, marks, save = true) {
  tapHistory.push((t.marks || []).slice());
  if (tapHistory.length > 200) tapHistory.shift();
  t.marks = marks.slice().sort((a, b) => a - b);
  drawMarks();
  if (!save) return;
  clearTimeout(tapTimer);
  tapTimer = setTimeout(() => api(`/music/${t.id}`, { method: 'PATCH', body: { marks: t.marks } }).catch((e) => toast(e.message)), 300);
}
function dropMark(t, i) { const m = t.marks[i]; setMarks(t, t.marks.filter((_, j) => j !== i)); toast(`Mark at ${fmtDur(m)} removed`); }
function addMark() {
  const t = tapTrack();
  if (!t) return;
  if (playingTrack !== t.id) { playFrom(t.id, 0); drawTracks(); return; }  // the first tap starts the song
  let at = audio.currentTime;
  if (state.tapSnap && tapBeats.length) at = tapBeats.reduce((a, b) => (Math.abs(b - at) < Math.abs(a - at) ? b : a));
  at = Math.round(at * 1000) / 1000;
  if (at < 0.05 || at > (t.duration || 1e9) - 0.05 || (t.marks || []).some((m) => Math.abs(m - at) < 0.2)) return;
  setMarks(t, [...(t.marks || []), at]);
  tapOrder.push(at);
  const b = $('#tapHit');
  if (b) { b.classList.remove('hit'); void b.offsetWidth; b.classList.add('hit'); }
}
function dropLast() {
  const t = tapTrack();
  if (!t || !(t.marks || []).length) return;
  let m;
  while (tapOrder.length && !t.marks.includes((m = tapOrder.pop()))) m = undefined;  // skip ones already removed
  if (m === undefined) m = t.marks[t.marks.length - 1];
  dropMark(t, t.marks.indexOf(m));
}
function closeTap() { state.tapping = null; tapHistory.length = 0; tapOrder.length = 0; audio.playbackRate = audio.defaultPlaybackRate = 1; state.tapRate = 1; }
function wireTap(el) {
  $$('[data-cutto]', el).forEach((b) => (b.onclick = () => { audio.pause(); window.cutToSong(+b.dataset.cutto); }));
  $$('[data-tap]', el).forEach((b) => (b.onclick = async () => {
    const id = +b.dataset.tap;
    if (state.tapping === id) { closeTap(); drawTracks(); return; }
    closeTap(); state.tapping = id; tapBeats = [];
    drawTracks();
    $('#tapPanel')?.scrollIntoView({ block: 'nearest' }); $('#tapHit')?.focus();
    tapBeats = (await api(`/music/${id}/beats`).catch(() => ({ beats: [] }))).beats;
  }));
  const t = tapTrack();
  if (!t || !$('#tapPanel')) return;
  $('#tapPlay').onclick = () => { if (playingTrack !== t.id) playFrom(t.id, 0); else if (audio.paused) audio.play(); else audio.pause(); drawTracks(); };
  $('#tapStart').onclick = () => { playFrom(t.id, 0); if (!$('#trackList .pbtn.on')) drawTracks(); };
  $('#tapHit').onpointerdown = (e) => { if (e.button === 0) addMark(); };
  $('#tapHit').onclick = (e) => { if (e.detail === 0 && Date.now() - tapKeyAt > 400) addMark(); };  // pressed by something other than the mouse or a key we saw
  $('#tapUndo').onclick = () => { if (!tapHistory.length) return; const was = tapHistory.pop(); setMarks(t, was); tapHistory.pop(); drawMarks(); };
  $('#tapClear').onclick = () => { setMarks(t, []); toast('All marks removed. Undo brings them back.'); };
  $('#tapRate').onchange = (e) => { state.tapRate = +e.target.value; audio.playbackRate = audio.defaultPlaybackRate = state.tapRate; };
  $('#tapSnap').onchange = (e) => { state.tapSnap = e.target.checked; };
  $('#tapFill').onchange = async (e) => {
    const how = e.target.value; e.target.value = '';
    if (!how) return;
    try { clearTimeout(tapTimer); const r = await api(`/music/${t.id}`, { method: 'PATCH', body: { fill: how } }); setMarks(t, r.marks, false); toast(r.marks.length ? `${plural(r.marks.length, 'mark')} placed. Click any you do not want.` : 'This song has no beats or sections to start from'); } catch (err) { toast(err.message); }
  };
  // after any control here is used, Enter goes back to tapping
  ['tapPlay', 'tapStart', 'tapUndo', 'tapClear'].forEach((k) => $('#' + k).addEventListener('click', () => $('#tapHit')?.focus()));
  ['tapRate', 'tapSnap', 'tapFill'].forEach((k) => $('#' + k).addEventListener('change', () => $('#tapHit')?.focus()));
  if ($('#tapRecut')) $('#tapRecut').onclick = async (ev) => {
    const back = state.tapReturn;
    if (await recut(back.id, 'marks', back.shutter, ev.target)) { state.tapReturn = null; audio.pause(); closeTap(); location.hash = '#stories'; }
  };
  $('#tapCutTo').onclick = () => { clearTimeout(tapTimer); api(`/music/${t.id}`, { method: 'PATCH', body: { marks: t.marks || [] } }).catch(() => {}); const id = t.id; state.tapReturn = null; closeTap(); audio.pause(); window.cutToSong(id); };
  $('#tapDone').onclick = () => { const n = (t.marks || []).length; state.tapReturn = null; closeTap(); drawTracks(); toast(n ? `${plural(n, 'cut mark')} saved for this song` : 'No marks on this song'); };
}
document.addEventListener('keydown', (e) => {
  if (!state.tapping || (e.key !== 'Enter' && e.key !== 'Backspace') || e.ctrlKey || e.metaKey || e.altKey) return;
  const panel = $('#tapPanel');
  if (!panel || !panel.offsetParent) return;
  const on = e.target, tag = on.tagName;
  if (on.id !== 'tapHit' && (['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON', 'A'].includes(tag) || on.isContentEditable)) return;
  e.preventDefault();
  if (e.key === 'Backspace') { if (!e.repeat) dropLast(); return; }
  tapKeyAt = Date.now();
  if (!e.repeat) addMark();
});
// Space plays and pauses the song anywhere on the Music screen, except while typing or on another control
const spaceIsOurs = (on) => on === document.body || on.id === 'tapHit' || on.id === 'tapPlay' || on.matches?.('#trackList [data-play], #trackList [data-seek]') || !(['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON', 'A'].includes(on.tagName) || on.isContentEditable);
document.addEventListener('keydown', (e) => {
  if (e.key !== ' ' || e.ctrlKey || e.metaKey || e.altKey || !$('#trackList')?.offsetParent || !spaceIsOurs(e.target)) return;
  e.preventDefault();
  if (e.repeat) return;
  if (playingTrack != null) { if (audio.paused) audio.play().catch(() => {}); else audio.pause(); return; }
  const id = state.tapping || state.lastTrack || +($('#trackList [data-play]')?.dataset.play || 0);
  if (id && state.tracks.some((t) => t.id === id)) { playFrom(id, 0); drawTracks(); }
});
document.addEventListener('keyup', (e) => { if (e.key === ' ' && $('#trackList')?.offsetParent && spaceIsOurs(e.target)) e.preventDefault(); });

// ------------------------------------------------------------ settings
render.settings = () => {
  const v = $('#v-settings');
  const c = state.status?.config || {};
  const sw = (id, on, label, hint) => `<div class="row-sw"><span><b style="font-weight:500">${label}</b><br><span class="dim" style="font-size:12.5px">${hint}</span></span><button class="switch" role="switch" id="${id}" aria-checked="${!!on}" aria-label="${label}"></button></div>`;
  v.innerHTML = `
    <div class="head"><div class="t"><span class="eyebrow">Setup</span><h1>Settings</h1></div></div>
    <div class="panel pad guide" style="max-width:760px;margin-bottom:16px" id="guide">
      <span class="eyebrow">Guide</span><h2 style="margin:2px 0 8px">How to make a video that is good to watch</h2>
      <details><summary>The quick way</summary><ol><li>Plug in a card or drive, or add a folder on the Studio screen. The app indexes and scores everything; your files are never changed.</li><li>Open <a href="#find">Find &amp; build</a>, pick footage by date, place, device or frame rate. <b>Look through them one at a time</b> plays each in the order it was shot; take out what you do not want, or choose <b>Best of both</b>. Say what the video is about (type or dictate), and press <b>Make the video</b>.</li><li>Open the result in the editor to move, trim, slow or swap any shot.</li></ol></details>
      <details><summary>Cut a video to a song, with your own cuts</summary><ol><li>In the <a href="#music">Music library</a>, open a song and tap along to mark where cuts should fall.</li><li>Press <b>✂ Cut to this song →</b> on that song. Find &amp; build opens with the song and your marks on a timeline.</li><li>Drag the bracket on the song, or either of its ends, over as much of the song as you want: the video is as long as what the bracket covers.</li><li>Choose the footage below it and press <b>Make the video</b>.</li></ol></details>
      <details><summary>Let the song place the cuts (the cut generator)</summary><p>On the timeline in Find &amp; build, <b>Generate cuts…</b> reads the song (its quiet opening, grooves, drops and breakdowns) and places cuts at one of three levels. <b>Calm</b>: long holds. <b>Balanced</b>: cuts on the bar, and the two beats before each drop become four quick cuts. <b>Lively</b>: cuts on the beat and quick cuts wherever the song picks up. <b>Another variation</b> keeps the level and arranges the long and short shots differently. Quick cuts are the same shot jumped forward, or a run of photos; every run is answered by a held shot, from the air or steady, so the big moment lands.</p></details>
      <details><summary>Slow motion and frames a second</summary><p>Slow motion is only smooth when the camera filmed more frames than the video shows. In a 30-frame video, film shot at 60 plays at half speed. In a 24-frame video (cinematic), film shot at 30 plays at 80% and film shot at 60 at 40%. Choose the frame rate here, in Find &amp; build, or per video in the editor. The app slows shots on its own only within those limits, in the quiet parts of a song, on the first shot of a drop and at the close. In the editor you can set any shot from 8× slower to 8× faster; slower than the frame rate gives, frames are blended and the plan says so. To find film that can be slowed, use the frame-rate chips in Find &amp; build.</p></details>
      <details><summary>Photos with film, ground with air</summary><p>On the timeline you choose where photos go: mixed in, in the quick cuts (film takes the paced shots), the first half, the second half, after the film has run out, or not at all. Of photos that look alike only the best is used. <b>Ground first</b> prefers film with the camera’s own sound; <b>Air first</b> prefers views from the air, which are silent, so the music carries them. Grey stretches of the timeline have no music: the camera’s sound plays there at full volume.</p></details>
      <details><summary>Clean drone footage</summary><p>Every drone clip is read a second at a time: hover, rise, orbit, yaw or jerky. A shot never includes a yaw or a jerk, orbits and hovers are preferred, and views from the air are never jump cut. Camera film is cut from its calmest stretch; a shot with a quick pan inside is noted in the plan.</p></details>
      <details><summary>Plan it with Claude</summary><p>In Find &amp; build, <b>Plan it with Claude</b> writes a prompt from your footage and what you want. You paste it into Claude and paste the reply back; the app sends nothing itself.</p></details>
      <details><summary>Finishing elsewhere</summary><p>In the editor, <b>Export to Resolve</b> saves a timeline with your original clips, the cuts, speeds and music, a script that builds the bins, and a list of every clip.</p></details>
    </div>
    <div class="panel pad stack" style="max-width:760px">
      <div class="field"><label for="libRoot">Library folder: where imported footage is copied</label><div class="row-in"><input class="input mono" id="libRoot" value="${esc(c.library_root)}"><button class="btn" data-browse="libRoot">Browse…</button></div></div>
      <div class="field"><label for="bakRoot">Backup folder: a second copy on another drive (recommended)</label><div class="row-in"><input class="input mono" id="bakRoot" value="${esc(c.backup_root)}" placeholder="No backup copy"><button class="btn" data-browse="bakRoot">Browse…</button></div></div>
      <div class="sep"></div>
      ${sw('swVerify', c.verify_copies, 'Verify every copy', 'Re-reads each copied file and compares it with the card. Slower, but you can trust the backup.')}
      ${sw('swProxy', c.make_proxies, 'Make preview files', 'Small 540p copies for smooth playback while reviewing. Uses your NVIDIA GPU when available. Turning this off makes analysis much faster; clips then play from the original files while reviewing.')}
      <div style="display:flex;gap:16px;flex-wrap:wrap">
        <div class="field"><label for="anWorkers">Files analyzed at the same time</label><select class="input" id="anWorkers" style="max-width:260px">${[[0, 'Automatic (from this computer’s processor)'], [1, '1 (slowest, lightest on the PC)'], [2, '2'], [3, '3'], [4, '4'], [6, '6'], [8, '8']].map(([k, n]) => `<option value="${k}" ${(c.analyze_workers || 0) === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
        <div class="field"><label for="rnWorkers">Shots rendered at the same time</label><select class="input" id="rnWorkers" style="max-width:260px">${[[0, 'Automatic (2 on GPU, up to 4 on CPU)'], [1, '1 (sequential)'], [2, '2'], [3, '3'], [4, '4']].map(([k, n]) => `<option value="${k}" ${(c.render_workers || 0) === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
      </div>
      <div class="field"><label for="stMix">Which devices a video takes its film from</label>${mixHtml('stMix', c.story_mix || { mode: 'auto' })}<span class="dim" style="font-size:12px">Used when the app chooses the clips: videos made while indexing, <i>Build video</i> and <i>Describe the edit</i>. A video you make from clips you picked yourself uses what you picked, unless you choose a mix there.</span></div>
      <div class="field"><label for="idxUse">Videos made while indexing are cut from</label><select class="input" id="idxUse" style="max-width:420px">${[['video', 'Video only'], ['both', 'Video with photos set between the clips'], ['photos', 'Photos only'], ['asis', 'Film and photos as they come']].map(([k, l]) => `<option value="${k}" ${(c.index_story_use || 'video') === k ? 'selected' : ''}>${l}</option>`).join('')}</select><span class="dim" style="font-size:12px">You can still build any shoot the other ways from the Videos screen.</span></div>
      <div class="field"><label for="stFps">Frames a second videos are made at</label><select class="input" id="stFps" style="max-width:420px">${[[24, '24 · cinematic: 30-frame film can play at 80%, 60-frame film at 40%'], [30, '30 · standard: 60-frame film can play at half speed'], [60, '60 · smooth: slow motion only from 120-frame film']].map(([k, n]) => `<option value="${k}" ${(c.story_fps || 30) === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
      <div class="field"><label for="stMusicality">How the cuts play with the song</label><select class="input" id="stMusicality" style="max-width:420px">${[['calm', 'Calm: long holds, no quick cuts'], ['balanced', 'Balanced: quick cuts into each drop, then a held shot'], ['lively', 'Lively: quick cuts wherever the song picks up'], ['mine', 'My style: the pace and length of the finished videos I taught it']].map(([k, n]) => `<option value="${k}" ${(c.story_musicality || 'balanced') === k ? 'selected' : ''}>${n}</option>`).join('')}</select><span class="dim" style="font-size:12px">For the Trip vlog style. The cut generator in Find &amp; build has the same three levels for cuts you place yourself.</span></div>
      ${sw('swSpeed', c.story_speed, 'Slow motion and speed-ups where a shot suits them', 'In automatic cuts: at most one shot in four is slowed, and only footage whose frame rate allows it (60 frames a second in a 30-frame video; 30 in a 24-frame video), so it stays smooth. Long steady moves (a drone pass, a walk) play at double speed. A shot whose speed changes plays without its own sound.')}
      ${sw('swShapes', c.story_split_shapes !== false, 'A vertical video from vertical footage', 'When videos are made automatically and a shoot holds both, the horizontal clips make the wide video and the clips filmed upright make their own vertical one for phones and reels. Off: everything goes into one wide video, with bars beside the upright clips.')}
      ${sw('swArc', c.story_arc !== false, 'Shape each video as a story', 'Each scene opens on a wide or aerial shot when it has one, wide, people and close shots alternate instead of standing three in a row, and the video ends on people walking away when the last scene has such a shot. Scenes stay in the order they were filmed and no shot moves more than a quarter of an hour, so the light and the time of day stay together.')}
      ${sw('swMoves', c.story_moves !== false, 'Cut on matching camera moves', 'When one shot ends on a quick pan or tilt and another starts on one the same way, they are set together and cut in the middle of the move, so the two read as one sweep. Inside a scene a shot may move a few places to sit after its partner.')}
      <div id="movesWait" class="dim" style="font-size:12.5px" hidden></div>
      ${sw('swVariety', c.story_variety !== false, 'Vary the shots in an automatic cut', 'No two shots that look alike side by side, and no two drone shots in a row: one swaps places with a later shot of the same scene, and the same shot taken twice is used once. Videos made from clips you picked are left as picked.')}
      ${sw('swPhotoStories', c.index_photo_stories, 'Make photo compilations while indexing', 'Off: indexing makes videos from film only, and shoots that hold only photos wait for the “Make photo compilations” button on the Videos screen.')}
      <div class="field"><label for="shakeRule">Judge shake in video clips by</label><select class="input" id="shakeRule" style="max-width:420px"><option value="best" ${(c.shake_rule || 'best') === 'best' ? 'selected' : ''}>The best moment only (run-and-gun: move, settle, stop)</option><option value="whole" ${c.shake_rule === 'whole' ? 'selected' : ''}>The whole clip</option></select><span class="dim" style="font-size:12px">With “best moment”, a clip that shakes on the way in is kept if it settles for a couple of seconds, and that settled part is what videos use. Changing this re-scores every clip in a few seconds; your own Keep and Reject calls stay.</span></div>
      <div class="row-sw"><span><b style="font-weight:500">Camera names</b><br><span class="dim" style="font-size:12px">Looks again at which DJI device made each file (drone, action camera…), for drives that are connected. Names you corrected yourself are kept.</span></span><button class="btn sm" id="camRecheck">Check cameras again</button></div>
      <div data-jobs="cameras" hidden></div>
      <div class="field"><label for="gap">Start a new shoot after a break of (hours)</label><input class="input" id="gap" type="number" min="1" max="72" step="1" value="${c.shoot_gap_hours ?? 6}" style="max-width:120px"></div>
      <div class="sep"></div>
      <h2>Drives and videos</h2>
      ${sw('swAuto', c.auto_drive_stories, 'Build videos when a drive is plugged in', 'While this app is running, a newly connected drive is indexed where it sits, every clip is scored and a video is cut for each shoot. The drive is only read: nothing on it is copied, moved, renamed or deleted.')}
      <div class="field"><label for="storyRoot">Videos folder: where finished videos are saved (on this PC, never on the footage drive)</label><div class="row-in"><input class="input mono" id="storyRoot" value="${esc(c.stories_root)}"><button class="btn" data-browse="storyRoot">Browse…</button></div></div>
      <div class="field"><label for="photoRoot">Photos folder: where edited photos are exported (on this PC)</label><div class="row-in"><input class="input mono" id="photoRoot" value="${esc(c.photos_root)}"><button class="btn" data-browse="photoRoot">Browse…</button></div></div>
      ${sw('swMusic', c.story_music, 'Add music to videos', 'Uses a song from your music library, cuts on its beats and keeps the camera sound quietly underneath.')}
      <div class="field"><label for="musicSync">How cuts follow the music</label><select class="input" id="musicSync" style="max-width:520px">
        ${SYNCS.map(([k, n, about]) => `<option value="${k}" ${c.music_sync === k ? 'selected' : ''}>${n}: ${about}</option>`).join('')}</select></div>
      <div style="display:flex;gap:16px;flex-wrap:wrap">
        <div class="field"><label for="musicIn">The music comes in</label><select class="input" id="musicIn">${MUSIC_IN.map(([k, n]) => `<option value="${k}" ${(c.music_in || 'quick') === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
        <div class="field"><label for="musicOut">The music goes out</label><select class="input" id="musicOut">${MUSIC_OUT.map(([k, n]) => `<option value="${k}" ${(c.music_out || 'soft') === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
        <div class="field"><label for="storyWords">Words on the picture</label><select class="input" id="storyWords" title="For videos made automatically. They come in on a cut or a beat and go out a few beats later.">${[['none', 'None'], ['title', 'The title over the opening shot'], ['stamps', 'Place and date in the corner as each scene opens'], ['both', 'Title, and place and date stamps']].map(([k, n]) => `<option value="${k}" ${(c.story_words || 'none') === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
        <div class="field"><label for="musicAmount">How much music</label><select class="input" id="musicAmount" title="Steps back: where someone talks or a clip's own sound stands out, that shot is held longer and the music fades away for it, then returns.">${[...[['breaks', 'Steps back for moments worth hearing'], ['full', 'All the way through'], ['little', 'Only at the opening and the close']], ['vary', 'Vary it: a different amount from one video to the next, some with none']].map(([k, n]) => `<option value="${k}" ${(c.music_amount || 'breaks') === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
        <div class="field"><label for="musicPl">Songs from your playlists</label><select class="input" id="musicPl" title="Needs playlists imported in the Music library"><option value="1" ${c.music_playlists !== false ? 'selected' : ''}>Prefer a song added around when the footage was shot</option><option value="0" ${c.music_playlists === false ? 'selected' : ''}>Do not use playlist dates</option></select></div>
        <div class="field"><label for="musicSongs">Songs in one video</label><select class="input" id="musicSongs">${SONGS.map(([k, n]) => `<option value="${k}" ${(c.music_songs || 'one') === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
      </div>
      ${sw('swSfx', c.story_sfx, 'Add sound effects to videos', 'Atmosphere under shots that have no sound of their own (sea, rain, forest, city, wind) when the picture shows it, a whoosh on each change of scene, and a riser into the song’s biggest lift. All sounds are made in the app.')}
      <div class="field"><label for="sfxRoot">Your own sound effects: a folder of sound files (optional)</label><div class="row-in"><input class="input mono" id="sfxRoot" value="${esc(c.sfx_root || '')}" placeholder="None"><button class="btn" data-browse="sfxRoot">Browse…</button></div></div>
      <div class="field"><label for="lutRoot">Custom camera .cube LUTs folder (optional: drop slog3.cube, dlogm.cube to override built-in Log conversion)</label><div class="row-in"><input class="input mono" id="lutRoot" value="${esc(c.lut_root || '')}" placeholder="Built-in S-Log3 / D-Log M LUTs"><button class="btn" data-browse="lutRoot">Browse…</button></div></div>
      <div style="display:flex;gap:16px;flex-wrap:wrap">
        <div class="field"><label for="storySec">Video length (seconds)</label><input class="input" id="storySec" type="number" min="10" max="900" step="5" value="${c.story_seconds ?? 90}" style="max-width:120px"></div>
        <div class="field"><label for="sceneGap">New scene after a break of (minutes)</label><input class="input" id="sceneGap" type="number" min="1" max="240" step="1" value="${c.scene_gap_minutes ?? 20}" style="max-width:120px"></div>
      </div>
      <div><button class="btn primary" id="saveSettings">Save settings</button></div>
    </div>
    <div class="panel pad stack" style="max-width:760px" id="stoBox"><h2>Save and clean up what the app made</h2><div id="stoBody" class="stack dim">Measuring…</div></div>
    <div class="panel pad stack" style="max-width:760px"><h2>System</h2>
      <dl class="kv"><dt>FFmpeg</dt><dd>${state.status?.ffmpeg ? 'Installed' : 'Missing. Install with: winget install Gyan.FFmpeg'}</dd>
      <dt>GPU</dt><dd>${esc(state.status?.gpu?.name || 'No NVIDIA GPU detected')}</dd>
      <dt>This app now</dt><dd id="sysUse">Measuring…</dd>
      <dt>Whole computer</dt><dd id="sysPc">Measuring…</dd>
      <dt>Previews and catalog</dt><dd id="sysCache">Measuring…</dd>
      <dt>Library drive</dt><dd>${state.status?.disk ? `${fmtBytes(state.status.disk.free)} free of ${fmtBytes(state.status.disk.total)}` : 'Not found'}</dd>
      <dt>Library</dt><dd>${state.status?.counts?.clips ?? 0} files · ${fmtBytes(state.status?.counts?.bytes)}</dd>
      <dt>Version</dt><dd>${esc(state.status?.version || '')}</dd></dl></div>`;
  $$('.switch', v).forEach((s) => (s.onclick = () => s.setAttribute('aria-checked', s.getAttribute('aria-checked') !== 'true')));
  mixWire('stMix');
  drawStorage();
  $$('[data-browse]', v).forEach((b) => (b.onclick = async () => { const p = await pickFolder('Choose a folder'); if (p) $('#' + b.dataset.browse).value = p; }));
  api('/moves').then((m) => {
    const el = $('#movesWait'); if (!el || !m.waiting) return;
    el.hidden = false;
    el.innerHTML = `${plural(m.waiting, 'clip')} ${m.waiting === 1 ? 'was' : 'were'} analyzed before camera moves were kept, so ${m.waiting === 1 ? 'it' : 'they'} cannot be matched yet. <button class="btn sm" id="movesGo">Measure them now</button> <span class="dim">Each file is read once; nothing is changed on your drives.</span>`;
    $('#movesGo').onclick = async (ev) => { ev.target.disabled = true; try { await api('/moves', { method: 'POST' }); toast('Measuring camera moves. New videos use them as they come in.'); pollJobs(true); } catch (e) { toast(e.message); } };
  }).catch(() => {});
  $('#saveSettings').onclick = async () => {
    try {
      await api('/config', { method: 'PUT', body: { library_root: $('#libRoot').value.trim(), backup_root: $('#bakRoot').value.trim(), verify_copies: $('#swVerify').getAttribute('aria-checked') === 'true', make_proxies: $('#swProxy').getAttribute('aria-checked') === 'true', analyze_workers: +$('#anWorkers').value, render_workers: +$('#rnWorkers').value, lut_root: $('#lutRoot').value.trim(), shake_rule: $('#shakeRule').value, story_mix: mixRead('stMix'), index_story_use: $('#idxUse').value, index_photo_stories: $('#swPhotoStories').getAttribute('aria-checked') === 'true', story_variety: $('#swVariety').getAttribute('aria-checked') === 'true', story_moves: $('#swMoves').getAttribute('aria-checked') === 'true', story_arc: $('#swArc').getAttribute('aria-checked') === 'true', story_split_shapes: $('#swShapes').getAttribute('aria-checked') === 'true', story_speed: $('#swSpeed').getAttribute('aria-checked') === 'true', story_fps: +$('#stFps').value, story_musicality: $('#stMusicality').value, shoot_gap_hours: +$('#gap').value || 6, stories_root: $('#storyRoot').value.trim(), photos_root: $('#photoRoot').value.trim(), auto_drive_stories: $('#swAuto').getAttribute('aria-checked') === 'true', story_music: $('#swMusic').getAttribute('aria-checked') === 'true', music_sync: $('#musicSync').value, music_in: $('#musicIn').value, music_out: $('#musicOut').value, music_songs: $('#musicSongs').value, music_playlists: $('#musicPl').value === '1', music_amount: $('#musicAmount').value, story_words: $('#storyWords').value, story_sfx: $('#swSfx').getAttribute('aria-checked') === 'true', sfx_root: $('#sfxRoot').value.trim(), story_seconds: +$('#storySec').value || 90, scene_gap_minutes: +$('#sceneGap').value || 20 } });
      await refreshStatus(); toast('Settings saved');
    } catch (e) { toast(e.message); }
  };
};

// ------------------------------------------------------------ settings: save what the app made to a drive, see the room it takes, clean up
// ---- storage at a glance: a ring per disk, 0 to 100% full, its used part split into what the app made, footage,
// and everything else; and one bar splitting what the app keeps on this computer into its three kinds.
const RING = { app: ['#338ced', 'Made by this app'], footage: ['#e76624', 'Footage'], other: ['#7a7a7a', 'Everything else'] };
function ringSvg(d) {
  const r = 52, c = 2 * Math.PI * r, gap = 3, total = d.total || 1;
  const other = Math.max(0, d.used - d.app - d.footage);
  const parts = [['app', d.app], ['footage', d.footage], ['other', other]].filter(([, b]) => b / total * c > gap + 0.5);
  let at = 0;
  const arcs = parts.map(([k, b]) => {
    const len = (b / total) * c, s = `<circle r="${r}" cx="64" cy="64" fill="none" stroke="${RING[k][0]}" stroke-width="12" stroke-linecap="butt" stroke-dasharray="${Math.max(0.5, len - gap)} ${c}" stroke-dashoffset="${-at}" transform="rotate(-90 64 64)"><title>${RING[k][1]}: ${fmtBytes(b)} (${Math.round((b / total) * 100)}%)</title></circle>`;
    at += len; return s;
  }).join('');
  const pct = Math.round((d.used / total) * 100);
  return `<svg viewBox="0 0 128 128" class="sto-ring" role="img" aria-label="${pct}% full: ${fmtBytes(d.used)} used of ${fmtBytes(d.total)}"><circle r="${r}" cx="64" cy="64" fill="none" stroke="var(--ring-track,#2a2a2a)" stroke-width="12"><title>Free: ${fmtBytes(d.free)}</title></circle>${arcs}<text x="64" y="57" text-anchor="middle" class="sto-ring-pct">${pct}%</text><text x="64" y="75" text-anchor="middle" class="sto-ring-gb">${fmtBytes(d.used)}</text><text x="64" y="89" text-anchor="middle" class="sto-ring-sub">of ${fmtBytes(d.total)}</text></svg>`;
}
function ringCard(d, name, sub) {
  const full = d.total ? d.used / d.total : 0;
  const warn = full >= 0.97 ? ['crit', '⛔ Nearly out of room'] : full >= 0.9 ? ['warn', '⚠ Almost full'] : null;
  const other = Math.max(0, d.used - d.app - d.footage);
  const leg = [['app', d.app], ['footage', d.footage], ['other', other]].map(([k, b]) => `<span class="sto-leg"><i style="background:${RING[k][0]}"></i>${RING[k][1]}<b class="mono">${fmtBytes(b)}</b></span>`).join('')
    + `<span class="sto-leg"><i class="free"></i>Free<b class="mono">${fmtBytes(d.free)}</b></span>`;
  return `<div class="sto-card">${ringSvg(d)}<div class="sto-card-txt"><b>${esc(name)}</b><span class="dim" style="font-size:11.5px;overflow-wrap:anywhere">${esc(sub)}</span><span style="font-size:12.5px"><b>${fmtBytes(d.used)}</b> used of <b>${fmtBytes(d.total)}</b> · ${fmtBytes(d.free)} free</span>${warn ? `<span class="sto-st ${warn[0]}">${warn[1]}</span>` : ''}<div class="sto-legs">${leg}</div></div></div>`;
}
function appBar(u) {
  const ks = [['output', '#338ced', 'Made by the app'], ['cache', '#00a888', 'Made again when needed'], ['kept', '#9887ef', 'Kept: the app needs these']];
  const by = ks.map(([k, col, name]) => [k, col, name, u.groups.filter((g) => g.kind === k).reduce((a, g) => a + g.bytes, 0)]);
  const all = by.reduce((a, x) => a + x[3], 0) || 1;
  const blocks = by.filter((x) => x[3] > 0).map(([k, col, name, b]) => { const pc = (b / all) * 100; return `<div class="sto-seg" style="flex:${b} 1 0;background:${col}" title="${esc(name)}: ${fmtBytes(b)} (${Math.round(pc)}%)">${pc >= 12 ? `${Math.round(pc)}%` : ''}</div>`; }).join('');
  return `<div class="sto-bar" role="img" aria-label="${by.map((x) => `${x[2]} ${fmtBytes(x[3])}`).join(', ')}">${blocks}</div><div class="sto-legs">${by.map(([, col, name, b]) => `<span class="sto-leg"><i style="background:${col}"></i>${esc(name)}<b class="mono">${fmtBytes(b)}</b></span>`).join('')}</div>`;
}
// ---- the sidebar's disks and drives: how full each is, at a glance; click one for what to do with it
const FILE_APP = /Mac/i.test(navigator.platform || navigator.userAgent) ? 'Finder' : /Win/i.test(navigator.platform || navigator.userAgent) ? 'File Explorer' : 'the file manager';
async function drawSideDrives() {
  const box = $('#sideDrives');
  if (!box) return;
  let cap;
  try { cap = await api('/storage/capacity?light=1'); } catch { return; }
  state.sideCap = cap;
  const rows = [...cap.disks.map((d, i) => ({ ...d, name: cap.disks.length > 1 ? `This PC ${i + 1}` : 'This PC', local: true })), ...cap.drives.map((d) => ({ ...d, name: d.label || d.path }))];
  if (!rows.length) { box.innerHTML = ''; return; }
  const bar = (d) => {
    const t = d.total || 1, other = Math.max(0, d.used - d.footage - d.app);
    return `<span class="sd-bar">${[['#e76624', d.footage], ['#338ced', d.app], ['#7a7a7a', other]].filter(([, b]) => b > 0).map(([c, b]) => `<i style="width:${(b / t) * 100}%;background:${c}"></i>`).join('')}</span>`;
  };
  box.innerHTML = `<div class="eyebrow nav-label" style="padding-left:0">Drives</div>` + rows.map((d, k) => {
    const full = d.used / (d.total || 1);
    return `<button class="sd-row ${full >= 0.9 ? 'warn' : ''}" data-sd="${k}" title="${esc(d.path)} · ${fmtBytes(d.free)} free${d.local ? '' : d.indexed ? ` · ${plural(d.indexed, 'file')} indexed` : ' · not indexed yet'}. Click for what to do with it.">
      <span class="sd-top"><b>${esc(d.name)}</b><span class="mono">${fmtBytes(d.used)} / ${fmtBytes(d.total)}</span></span>${bar(d)}
      <span class="sd-sub dim">${full >= 0.97 ? '⛔ ' : full >= 0.9 ? '⚠ ' : ''}${Math.round(full * 100)}% full${d.local ? '' : d.indexed ? ` · ${plural(d.indexed, 'file')} indexed` : ' · not indexed'}</span></button>`;
  }).join('');
  $$('[data-sd]', box).forEach((b) => (b.onclick = () => sideDriveMenu(rows[+b.dataset.sd], b)));
}
function sideDriveMenu(d, anchor) {
  $('#sdMenu')?.remove();
  const m = document.createElement('div');
  m.id = 'sdMenu'; m.className = 'ed-menu panel'; m.setAttribute('role', 'menu');
  const it = (k, label, note = '') => `<button role="menuitem" data-sdm="${k}"><span>${label}</span>${note ? `<small class="dim">${note}</small>` : ''}</button>`;
  m.innerHTML = `<b>${esc(d.name)} · ${fmtBytes(d.free)} free of ${fmtBytes(d.total)}</b>
    ${d.local ? '' : it('index', d.indexed ? 'Index it again…' : 'Index it…', 'catalog it where it sits; choose to analyze and make videos too')}
    ${it('open', `Open in ${FILE_APP}`)}
    ${(d.shoots || []).map((s) => it(`shoot-${s.id}`, `Review: ${esc(s.name)}`, `${plural(s.files, 'file')}: rate, sort, mark moments`)).join('')}
    ${d.local ? '' : d.indexed ? it('photos', 'Sort its photos', 'genres, places, people; edit and export keepers') + it('make', 'Make videos from it…', 'from what is analyzed') : ''}
    ${!d.local && d.ok ? it('save', 'Save everything to it', 'the videos and the library copy, in one folder') : ''}
    ${it('storage', 'Storage in Settings', 'what the app keeps, rings for every drive')}`;
  document.body.append(m);
  const r = anchor.getBoundingClientRect(), mr = m.getBoundingClientRect();
  m.style.left = `${Math.min(r.right + 8, innerWidth - mr.width - 8)}px`; m.style.top = `${Math.max(8, Math.min(r.top, innerHeight - mr.height - 8))}px`;
  const off = (ev) => { if (!m.contains(ev.target) && !anchor.contains(ev.target)) { m.remove(); removeEventListener('pointerdown', off, true); } };
  setTimeout(() => addEventListener('pointerdown', off, true), 0);
  $$('[data-sdm]', m).forEach((b) => (b.onclick = async () => {
    const k = b.dataset.sdm; m.remove();
    if (k === 'index') startIndex(d.path);
    else if (k === 'open') { try { await api('/storage/open', { method: 'POST', body: { path: d.path } }); } catch (e) { toast(e.message); } }
    else if (k.startsWith('shoot-')) location.hash = `#review/${k.slice(6)}`;
    else if (k === 'photos') location.hash = '#photos';
    else if (k === 'make') { try { await api('/index', { method: 'POST', body: { path: d.path, steps: ['stories'] } }); toast('Making videos from what is analyzed on this drive. They appear on the Videos screen.'); pollJobs(true); } catch (e) { toast(e.message); } }
    else if (k === 'save') { (state.sto ||= { pick: new Set(['preview', 'render', 'sfx', 'dropped']), only: true, dest: '' }).dest = d.path; location.hash = '#settings'; setTimeout(() => $('#stoBox')?.scrollIntoView({ behavior: 'smooth' }), 400); }
    else if (k === 'storage') { location.hash = '#settings'; setTimeout(() => $('#stoBox')?.scrollIntoView({ behavior: 'smooth' }), 400); }
  }));
}
async function drawStorage() {
  const box = $('#stoBody');
  if (!box) return;
  let u, dr, cap;
  try { [u, dr, cap] = await Promise.all([api('/storage'), api('/storage/drives'), api('/storage/capacity').catch(() => null)]); } catch (e) { box.textContent = e.message; return; }
  if (!$('#stoBody')) return;
  const st = (state.sto ||= { pick: new Set(['preview', 'render', 'sfx', 'dropped']), only: true, dest: '' });
  const drives = dr.drives;
  if (!st.dest) st.dest = u.save_root || drives.find((d) => d.ok)?.path || '';
  const outs = u.groups.filter((g) => g.kind === 'output'), caches = u.groups.filter((g) => g.kind === 'cache'), kept = u.groups.filter((g) => g.kind === 'kept');
  const sum = (gs) => gs.reduce((a, g) => a + g.bytes, 0);
  const unsaved = outs.reduce((a, g) => a + g.bytes - g.saved_bytes, 0);
  const savedSay = (g) => !g.items ? '<span class="dim">nothing</span>' : !u.save_ok ? '<span class="dim">not saved to a drive</span>' : g.saved_items === g.items ? '<span class="sto-ok">✓ all on the drive</span>' : `${g.saved_items} of ${g.items} on the drive`;
  const row = (g, can) => `<tr class="${can ? '' : 'dim'}"><td>${can ? `<input type="checkbox" data-sto="${g.key}" ${st.pick.has(g.key) && g.bytes ? 'checked' : ''} ${g.bytes ? '' : 'disabled'} aria-label="${esc(g.name)}">` : ''}</td><td>${esc(g.name)}${g.note ? `<br><span class="dim" style="font-size:11.5px">${esc(g.note)}</span>` : ''}</td><td class="mono" style="text-align:right">${g.bytes ? fmtBytes(g.bytes) : '<span class="dim">empty</span>'}</td><td style="font-size:12px">${g.kind === 'output' ? savedSay(g) : g.kind === 'cache' ? 'made again' : 'kept'}</td></tr>`;
  const chosen = u.groups.filter((g) => st.pick.has(g.key));
  const freeable = chosen.reduce((a, g) => a + (g.kind === 'output' && st.only ? g.saved_bytes : g.bytes), 0);
  const destOk = drives.find((d) => d.path === st.dest);
  const rings = cap ? [...cap.disks.map((d) => ringCard(d, `This computer · ${cap.computer}`, `${d.path} · holds ${d.roles.join(', ')}`)), ...cap.drives.map((d) => ringCard(d, d.label || d.path, `${d.path}${d.saved ? ' · your saves are here' : ''}${d.ok ? '' : ' · footage indexed from it'}`))].join('') : '';
  box.innerHTML = `
    ${rings ? `<div class="stack" style="gap:8px"><div class="row-sw"><b style="font-size:13.5px">How full each disk is</b><span class="dim" style="font-size:12px">${cap.drives.length ? `This computer and ${plural(cap.drives.length, 'connected drive')}` : 'No other drive is connected'} · hold the mouse over a ring for sizes</span></div><div class="sto-rings">${rings}</div></div><div class="sep"></div>` : ''}
    <div class="stack" style="gap:8px">
      <b style="font-size:13.5px">Save everything to a drive</b>
      <span class="dim" style="font-size:12.5px">Copies the finished videos, Resolve folders, timeline files, upload kits, exports, exported photos, and a copy of the library (every edit, rendered or not) into one folder, <span class="mono">${esc(u.save_root ? u.save_root.replace(/[\\/]+$/, '') : '…')}/IntelScraperStudio</span>, sorted by kind. Nothing here is moved or deleted; saving again copies only what is new. A drive footage was indexed from is never written to.</span>
      <div class="row-in" style="flex-wrap:wrap;gap:6px"><select class="input" id="stoDest" style="max-width:420px" aria-label="Drive to save to">
        ${drives.map((d) => `<option value="${esc(d.path)}" ${d.path === st.dest ? 'selected' : ''} ${d.ok ? '' : 'disabled'}>${esc(d.label || d.path)} (${esc(d.path)}) · ${fmtBytes(d.free)} free${d.ok ? '' : ' · footage is indexed from it'}</option>`).join('')}
        ${st.dest && !destOk ? `<option value="${esc(st.dest)}" selected>${esc(st.dest)}</option>` : ''}
        ${!drives.length && !st.dest ? '<option value="">No drive is connected</option>' : ''}</select>
        <button class="btn" id="stoBrowse">Other folder…</button>
        <button class="btn primary" id="stoSave" ${st.dest ? '' : 'disabled'}>Save everything to this drive</button></div>
      <span class="dim" style="font-size:12px">${u.save_ok ? (unsaved ? `${fmtBytes(unsaved)} made here is not on the drive yet.` : 'Everything made here is on the drive.') : u.save_root ? 'The drive saved to last is not connected.' : 'Nothing saved to a drive yet.'}${drives.some((d) => !d.ok) ? ' Drives footage was indexed from are listed but cannot be chosen.' : ''}</span>
    </div>
    <div class="sep"></div>
    <div class="row-sw"><b style="font-size:13.5px">What the app keeps on this computer: ${fmtBytes(u.total)}</b><span class="dim" style="font-size:12.5px">${u.disk ? `${fmtBytes(u.disk.free)} free of ${fmtBytes(u.disk.total)} on this drive` : ''}</span></div>
    ${appBar(u)}
    <table class="sto-tab"><thead><tr><th></th><th>What</th><th style="text-align:right">Size</th><th>On the drive</th></tr></thead><tbody>
      <tr class="sto-h"><td colspan="4"><i class="sto-key" style="background:#338ced"></i>Made by the app (${fmtBytes(sum(outs))})</td></tr>${outs.map((g) => row(g, true)).join('')}
      <tr class="sto-h"><td colspan="4"><i class="sto-key" style="background:#00a888"></i>Made again when needed (${fmtBytes(sum(caches))})</td></tr>${caches.map((g) => row(g, true)).join('')}
      <tr class="sto-h"><td colspan="4"><i class="sto-key" style="background:#9887ef"></i>Kept: the app needs these (${fmtBytes(sum(kept))})</td></tr>${kept.map((g) => row(g, false)).join('')}
    </tbody></table>
    <div class="row-in" style="flex-wrap:wrap;gap:10px;align-items:center">
      <label class="fd-check" title="Finished videos, Resolve folders and the rest are deleted here only when the same file is on the drive, the same size"><input type="checkbox" id="stoOnly" ${st.only ? 'checked' : ''}> Only what is saved to the drive</label>
      <button class="btn danger" id="stoClean" ${freeable ? '' : 'disabled'}>Delete the ticked ones here (${fmtBytes(freeable)})</button>
      <button class="btn ghost sm" id="stoAgain">Measure again</button></div>
    <span class="dim" style="font-size:12px">Your original footage is never in these folders and is never deleted. A video cleaned off this computer stays on the drive; its card says where.</span>`;
  $$('[data-sto]', box).forEach((c) => (c.onchange = () => { c.checked ? st.pick.add(c.dataset.sto) : st.pick.delete(c.dataset.sto); drawStorage(); }));
  $('#stoOnly').onchange = (ev) => { st.only = ev.target.checked; drawStorage(); };
  $('#stoDest').onchange = (ev) => { st.dest = ev.target.value; drawStorage(); };
  $('#stoAgain').onclick = () => { box.innerHTML = 'Measuring…'; drawStorage(); };
  $('#stoBrowse').onclick = async () => { const p = await pickFolder('Save everything to', 'Choose a drive or folder. Not one footage was indexed from.'); if (p) { st.dest = p; drawStorage(); } };
  $('#stoSave').onclick = async (ev) => {
    ev.target.disabled = true;
    try { await api('/storage/save', { method: 'POST', body: { folder: st.dest } }); toast('Saving everything to the drive. Only what is new is copied.'); pollJobs(true); }
    catch (e) { toast(e.message); ev.target.disabled = false; }
  };
  $('#stoClean').onclick = async () => {
    const what = chosen.filter((g) => g.bytes).map((g) => `• ${g.name}: ${fmtBytes(g.kind === 'output' && st.only ? g.saved_bytes : g.bytes)}`).join('\n');
    if (!confirm(`Delete these from this computer?\n\n${what}\n\n${st.only ? 'Only files that are on the drive are deleted.' : 'Files that are not on the drive are deleted too and cannot be brought back.'}`)) return;
    try {
      const r = await api('/storage/clean', { method: 'POST', body: { keys: [...st.pick], only_saved: st.only } });
      toast(`${fmtBytes(r.freed)} freed (${plural(r.removed, 'item')} deleted)${r.kept ? `; ${plural(r.kept, 'item')} kept${st.only ? ' because not on the drive yet' : ''}` : ''}.${r.notes.length ? ' ' + r.notes.join('. ') + '.' : ''}`);
      await refreshStories().catch(() => {});
      drawStorage();
    } catch (e) { toast(e.message); }
  };
}

// ------------------------------------------------------------ quit and restart
function curtain(html) {
  let c = $('#curtain');
  if (!c) { c = document.createElement('div'); c.id = 'curtain'; document.body.append(c); }
  c.innerHTML = `<div class="panel pad stack">${html}</div>`;
}
async function stopApp(restart) {
  let info;
  try { info = await api('/app'); } catch (e) { return toast(e.message); }
  const n = info.running_jobs;
  const busy = n ? `${plural(n, 'task')} ${n === 1 ? 'is' : 'are'} still running and will be stopped. Work already finished is kept; the rest has to be started again.\n\n` : '';
  if (!confirm(`${busy}${restart ? 'Restart the app now?' : 'Quit the app now?'}`)) return;
  try { await api(restart ? '/app/restart' : '/app/quit', { method: 'POST' }); } catch (e) { return toast(e.message); }
  if (!restart) {
    return curtain('<h2>The app has stopped</h2><span class="dim">Your library and everything you made are saved. To start it again, double-click <b>run.bat</b> (Windows) or <b>Start intelscraperstudio.command</b> (Mac) in the app’s folder. You can close this tab.</span>');
  }
  curtain('<h2>Restarting…</h2><span class="dim" id="curtainMsg">This usually takes under a minute. The page reloads by itself.</span>');
  const began = Date.now();
  const tick = async () => {
    try { const a = await (await fetch('/api/app', { cache: 'no-store' })).json(); if (a.started && a.started !== info.started) return location.reload(); } catch { /* still down */ }
    if (Date.now() - began > 180000) { $('#curtainMsg').innerHTML = 'It has not come back. Look at the app’s window for a message, or start it again by double-clicking <b>run.bat</b> (Windows) or <b>Start intelscraperstudio.command</b> (Mac).'; return; }
    setTimeout(tick, 1000);
  };
  setTimeout(tick, 1500);
}
// Correct which camera made a clip (the name is a button beside the file name).
document.addEventListener('click', async (ev) => {
  if (ev.target.id === 'camRecheck') {
    try { await api('/cameras/recheck', { method: 'POST' }); toast('Checking cameras. Progress shows in the corner.'); pollJobs(true); } catch (e) { toast(e.message); }
    return;
  }
  const b = ev.target.closest('[data-camfix]');
  if (!b) return;
  const was = b.dataset.cam;
  const name = prompt('Which camera made this?\n\nType its name, for example DJI Osmo Action 3, DJI Mavic 3 or Sony A7C. A name with “drone”, Mavic, Avata, or DJI Mini / Air in it is treated as a drone; anything else is not.', was);
  if (!name || !name.trim() || name.trim() === was) return;
  const folder = confirm(`Also change every other “${was}” file in the same folder?\n\nOK = the whole folder (one card is usually one camera)\nCancel = only this file`);
  try {
    const r = await api(`/clips/${b.dataset.camfix}/camera`, { method: 'POST', body: { camera: name, folder } });
    toast(`${plural(r.changed, 'file')} now ${r.camera}${r.drone ? ' (a drone)' : ''}`);
    await refreshShoots(); route();
  } catch (e) { toast(e.message); }
});
$('#appQuit').onclick = () => stopApp(false);
$('#appRestart').onclick = () => stopApp(true);

// ------------------------------------------------------------ polling
async function refreshStatus() {
  try {
    const hadLayout = state.status?.config?.layout;
    const s = (state.status = await api('/status'));
    if (s.config?.layout !== hadLayout) drawLayout(current());
    $('#devOs').textContent = s.platform.startsWith('win') ? 'Windows' : s.platform === 'darwin' ? 'macOS' : 'Linux';
    $('#gpuName').textContent = s.gpu ? s.gpu.name.replace('NVIDIA GeForce ', '') : 'No NVIDIA GPU found';
    $('#gpuPct').textContent = s.gpu ? s.gpu.util + '%' : '';
    if (s.gpu) $('#gpuPct').parentElement.title = `Graphics card in use: ${s.gpu.compute ?? s.gpu.util}% for computing, ${s.gpu.video ?? 0}% for decoding and encoding video. Measuring sharpness and shake runs on the processor.`;
    $('#gpuBar').style.width = (s.gpu ? s.gpu.util : 0) + '%';
    $('#devDot').classList.toggle('off', !s.ffmpeg);
    $('#diskTxt').textContent = s.disk ? `${fmtBytes(s.disk.used)} / ${fmtBytes(s.disk.total)}` : '–';
  } catch { $('#devDot').classList.add('off'); }
}
async function refreshUsage() {
  if (document.hidden) return;
  try {
    const { usage: u, gpu: g } = await api('/usage');
    if (g) {
      $('#gpuPct').textContent = g.util + '%'; $('#gpuBar').style.width = g.util + '%';
      $('#vramRow').hidden = !g.mem_total; $('#vramTxt').textContent = `${(g.mem_used / 1024).toFixed(1)} / ${(g.mem_total / 1024).toFixed(0)} GB`;
    }
    $('#useBox').hidden = !u;
    if (!u) return;
    state.usage = u;
    const pct = (a, b) => Math.min(100, Math.round((a / b) * 100)) + '%';
    $('#cpuTxt').textContent = `${Math.round(u.app.cpu)}%`;
    $('#cpuBar').style.width = Math.min(100, u.app.cpu) + '%'; $('#cpuPc').style.width = Math.min(100, u.pc.cpu) + '%';
    $('#cpuRow').title = `This app is keeping about ${u.app.cores_busy} of ${u.pc.cores} processor cores busy. The whole computer is at ${Math.round(u.pc.cpu)}% (the faint bar).`;
    $('#ramTxt').textContent = fmtBytes(u.app.ram);
    $('#ramBar').style.width = pct(u.app.ram, u.pc.ram_total); $('#ramPc').style.width = pct(u.pc.ram_used, u.pc.ram_total);
    $('#ramRow').title = `This app holds ${fmtBytes(u.app.ram)}. The whole computer uses ${fmtBytes(u.pc.ram_used)} of ${fmtBytes(u.pc.ram_total)} (the faint bar); ${fmtBytes(u.pc.ram_free)} is free.`;
    const tools = Object.entries(u.app.helper_names).map(([n, c]) => (c > 1 ? `${c} × ${n}` : n)).join(', ');
    $('#busyTxt').textContent = u.jobs.running || u.jobs.waiting ? `${plural(u.jobs.running, 'job')} running${u.jobs.waiting ? `, ${u.jobs.waiting} waiting` : ''}${tools ? ` · ${tools}` : ''}` : 'Idle';
    const sys = $('#sysUse');
    if (sys) sys.textContent = `Processor ${Math.round(u.app.cpu)}% (about ${u.app.cores_busy} of ${u.pc.cores} cores) · Memory ${fmtBytes(u.app.ram)} · ${plural(u.app.threads, 'thread')} · ${plural(u.app.helpers, 'helper program')}${tools ? ` (${tools})` : ''}`;
    if ($('#sysPc')) $('#sysPc').textContent = `Processor ${Math.round(u.pc.cpu)}% · Memory ${fmtBytes(u.pc.ram_used)} of ${fmtBytes(u.pc.ram_total)}, ${fmtBytes(u.pc.ram_free)} free`;
    if ($('#sysCache') && u.cache_bytes != null) $('#sysCache').textContent = fmtBytes(u.cache_bytes);
  } catch { /* the next look will do */ }
}
async function refreshShoots() {
  state.shoots = await api('/shoots');
  navCount('review', state.shoots.reduce((a, s) => a + s.clips, 0), 'clip');
  navCount('photos', state.shoots.reduce((a, s) => a + (s.photos || 0), 0), 'photo');
}
async function refreshTracks() { state.tracks = await api('/music'); }

// Genre chips over the song list: pick any number; none picked lists every song.
const GENRES_SHOWN = 14;
function genreRow(ok) {
  const gs = genreList(ok);
  if (!gs.length) return '';
  const pick = state.musGenres || [];
  const none = ok.filter((t) => !songGenres(t).length).length;
  const shown = state.musGenresAll ? gs : gs.slice(0, GENRES_SHOWN).concat(gs.slice(GENRES_SHOWN).filter((g) => pick.includes(g.k)));
  const more = gs.length - shown.length;
  return `<div class="scenes" id="musGenres"><span class="dim" style="font-size:12px;min-width:52px">Genre</span>
    <button class="chip ${pick.length ? '' : 'on'}" data-mg="*" aria-pressed="${!pick.length}">All genres</button>
    ${shown.map((g) => `<button class="chip ${pick.includes(g.k) ? 'on' : ''}" data-mg="${esc(g.k)}" aria-pressed="${pick.includes(g.k)}">${esc(g.label)} <b>${g.n}</b></button>`).join('')}
    ${none ? `<button class="chip ${pick.includes('') ? 'on' : ''}" data-mg="" aria-pressed="${pick.includes('')}" title="Songs whose files carry no genre tag">No genre tag <b>${none}</b></button>` : ''}
    ${more > 0 ? `<button class="lnk" id="mgMore">${plural(more, 'more genre')}</button>` : state.musGenresAll && gs.length > GENRES_SHOWN ? '<button class="lnk" id="mgMore">Fewer</button>' : ''}
    ${pick.length > 1 ? '<span class="dim" style="font-size:12px">Songs in any of these</span>' : ''}</div>`;
}
function wireGenres() {
  $$('[data-mg]').forEach((b) => (b.onclick = () => {
    const k = b.dataset.mg, pick = new Set(state.musGenres || []);
    if (k === '*') pick.clear(); else if (pick.has(k)) pick.delete(k); else pick.add(k);
    state.musGenres = [...pick]; state.tshown = 0; render.music();
  }));
  if ($('#mgMore')) $('#mgMore').onclick = () => { state.musGenresAll = !state.musGenresAll; render.music(); };
}

// Songs whose file is gone. The server takes out copies that have another copy left and finds moved files again;
// what is left has no copy anywhere the app knows of.
async function drawMissing() {
  const box = $('#musMissing');
  if (!box || !state.tracks.some((t) => t.missing)) return;
  let r;
  try { r = await api('/music/missing'); } catch { return; }
  if (r.merged.length || r.relinked.length) { await refreshTracks(); drawTracks(); }
  const said = [r.merged.length ? `${plural(r.merged.length, 'extra copy', 'extra copies')} whose file you deleted ${r.merged.length === 1 ? 'was' : 'were'} taken out of the library; the copy that is left is used instead` : '',
    r.relinked.length ? `${plural(r.relinked.length, 'song')} that moved ${r.relinked.length === 1 ? 'was' : 'were'} found again in your music folders` : ''].filter(Boolean).join('. ');
  if (!$('#musMissing')) return;
  if (!r.lost.length) { $('#musMissing').innerHTML = said ? `<div class="ai-note">${ICON.spark}<span>${esc(said)}.</span></div>` : ''; return; }
  $('#musMissing').innerHTML = `<div class="panel pad stack" style="gap:8px;border-color:var(--bad)">
    <b style="font-weight:500">${plural(r.lost.length, 'song')} with no copy left</b>
    <span class="muted" style="font-size:12.5px">${said ? esc(said) + '. ' : ''}The file${r.lost.length === 1 ? '' : 's'} below ${r.lost.length === 1 ? 'is' : 'are'} gone and the library holds no other copy: every copy was deleted or moved somewhere the app does not read. If ${r.lost.length === 1 ? 'it was' : 'they were'} deleted by mistake, look in the Recycle Bin or Trash and put ${r.lost.length === 1 ? 'it' : 'them'} back, then reopen this page. Otherwise take ${r.lost.length === 1 ? 'it' : 'them'} out of the library.</span>
    <details><summary class="lnk">Show the songs</summary><div class="stack" style="gap:4px;margin-top:6px">${r.lost.map((t) => `<div style="font-size:12.5px"><b style="font-weight:500">${esc(t.title)}</b> <span class="mono dim">${esc(t.path)}</span>${t.folder_there ? '' : ' <span class="dim">(its folder is not there either: is a drive unplugged?)</span>'}</div>`).join('')}</div></details>
    <div><button class="btn" id="musLostRm">Take ${r.lost.length === 1 ? 'it' : 'them all'} out of the library</button> <span class="dim" style="font-size:12px">No file is touched.</span></div></div>`;
  $('#musLostRm').onclick = async (ev) => {
    ev.currentTarget.disabled = true;
    try { const x = await api('/music/missing/remove', { method: 'POST' }); await refreshTracks(); render.music(); toast(`Took ${plural(x.removed, 'song')} out of the library`); } catch (e) { toast(e.message); }
  };
}
// Take one song out of the library. Its file is never touched.
async function removeSong(id) {
  const t = state.tracks.find((x) => x.id === id);
  if (!confirm(`Remove “${t?.title || 'this song'}” from the music library?\n\nThe file stays on disk. Only its entry here goes.`)) return;
  try { await api(`/music/${id}`, { method: 'DELETE' }); await refreshTracks(); toast('Removed from the library. The file is still on disk.'); route(); } catch (e) { toast(e.message); }
}
async function refreshStories() {
  state.stories = await api('/stories');
  state.promptStatus = await api('/prompt/status').catch(() => state.promptStatus);
  state.style = await api('/style').catch(() => state.style);
  navCount('stories', state.stories.length, 'video');
}

let lastRunning = new Set();
let jobTimer = 0;
async function pollJobs(soon = false) {
  clearTimeout(jobTimer);
  try {
    state.jobs = await api('/jobs');
    const running = new Set(state.jobs.filter((j) => j.status === 'running' || j.status === 'queued').map((j) => j.id));
    const finished = [...lastRunning].filter((id) => !running.has(id));
    if (finished.length) {
      await Promise.all([refreshShoots(), refreshTracks(), refreshStories(), refreshStatus()]);
      finished.forEach((id) => { const j = state.jobs.find((x) => x.id === id); if (j) toast(j.status === 'error' ? `Problem: ${j.error}` : j.status === 'lost' ? `${j.title}: ${j.error}` : j.status === 'cancelled' ? `Stopped: ${j.title}` : summary(j)); });
      if (state.sortAfterVision && finished.some((id) => state.jobs.find((x) => x.id === id && x.kind === 'vision' && x.status === 'done'))) { state.sortAfterVision = false; api('/photos/sort', { method: 'POST' }).then(() => pollJobs(true)).catch(() => {}); }
      if (state.listenAfterSpeech && finished.some((id) => state.jobs.find((x) => x.id === id && x.kind === 'speech' && x.status === 'done'))) { state.listenAfterSpeech = false; api('/speech/listen', { method: 'POST', body: {} }).then(() => pollJobs(true)).catch(() => {}); }
      if ((current() === 'photos' && $('#photoGrid')) || current() === 'editor' || current() === 'script') { /* keep unsaved work on screen */ } else if (current() !== 'review') render[current()](); else render.review();
    } else if (running.size && current() === 'studio') {
      await refreshShoots();
      const grid = $('.shoots'); if (grid) grid.innerHTML = state.shoots.map(shootCard).join('');
    }
    lastRunning = running;
    drawJobs();
    if (!running.size && state.jobs.some((j) => j.status === 'done' && Date.now() / 1000 - j.finished < 9)) setTimeout(drawJobs, 8500);  // clear the "done" note
    jobTimer = setTimeout(pollJobs, running.size || soon ? 1200 : 4000);
  } catch { jobTimer = setTimeout(pollJobs, 5000); }
}
async function pollSources() {
  try {
    const before = JSON.stringify(state.sources);
    state.sources = await api('/sources');
    if (JSON.stringify(state.sources) !== before && current() === 'studio') {
      if (state.sources.length > JSON.parse(before || '[]').length) { const n = state.sources.at(-1); toast(n.kind === 'drive' ? `Drive connected: ${n.label}` : `Card detected: ${n.camera}`); }
      render.studio();
    }
  } catch { /* engine restarting */ }
  setTimeout(pollSources, 6000);
}

// ------------------------------------------------------------ topographic background
function drawTopo() {
  const m = $('#main'); const w = Math.min(1800, m.clientWidth || 1200), h = Math.min(1300, m.clientHeight || 900);
  const c = document.createElement('canvas'); c.width = w; c.height = h; const x = c.getContext('2d'); if (!x) return;
  const hash = (i, j) => { const n = Math.sin(i * 127.1 + j * 311.7 + 17.3) * 43758.5453; return n - Math.floor(n); };
  const sm = (t) => t * t * (3 - 2 * t);
  const noise = (px, py) => { const i = Math.floor(px), j = Math.floor(py), fx = sm(px - i), fy = sm(py - j); const a = hash(i, j), b = hash(i + 1, j), cc = hash(i, j + 1), d = hash(i + 1, j + 1); return a + (b - a) * fx + (cc - a) * fy + (a - b - cc + d) * fx * fy; };
  const fbm = (px, py) => noise(px, py) * 0.6 + noise(px * 2.1 + 5, py * 2.1 + 9) * 0.28 + noise(px * 4.3 + 11, py * 4.3 + 3) * 0.12;
  const S = 7, cols = Math.ceil(w / S) + 1, rows = Math.ceil(h / S) + 1, F = new Float32Array(cols * rows), sc = 1 / 300;
  let lo = 9, hi = -9;
  for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) { const v = fbm(i * S * sc + 3.7, j * S * sc + 1.3); F[j * cols + i] = v; if (v < lo) lo = v; if (v > hi) hi = v; }
  const T = { 1: [[3, 2]], 2: [[2, 1]], 3: [[3, 1]], 4: [[0, 1]], 5: [[3, 0], [2, 1]], 6: [[0, 2]], 7: [[3, 0]], 8: [[3, 0]], 9: [[0, 2]], 10: [[0, 1], [3, 2]], 11: [[0, 1]], 12: [[3, 1]], 13: [[2, 1]], 14: [[3, 2]] };
  const step = (hi - lo) / 22; let k = 0;
  for (let L = lo + step; L < hi; L += step, k++) {
    x.beginPath(); x.strokeStyle = k % 5 === 4 ? 'rgba(236,235,231,.075)' : 'rgba(236,235,231,.035)'; x.lineWidth = k % 5 === 4 ? 1.1 : 0.8;
    for (let j = 0; j < rows - 1; j++) for (let i = 0; i < cols - 1; i++) {
      const tl = F[j * cols + i], tr = F[j * cols + i + 1], bl = F[(j + 1) * cols + i], br = F[(j + 1) * cols + i + 1];
      const segs = T[(tl > L) * 8 + (tr > L) * 4 + (br > L) * 2 + (bl > L)]; if (!segs) continue;
      const x0 = i * S, y0 = j * S;
      const pt = (e) => e === 0 ? [x0 + (S * (L - tl)) / (tr - tl), y0] : e === 1 ? [x0 + S, y0 + (S * (L - tr)) / (br - tr)] : e === 2 ? [x0 + (S * (L - bl)) / (br - bl), y0 + S] : [x0, y0 + (S * (L - tl)) / (bl - tl)];
      for (const [e1, e2] of segs) { const p1 = pt(e1), p2 = pt(e2); x.moveTo(p1[0], p1[1]); x.lineTo(p2[0], p2[1]); }
    }
    x.stroke();
  }
  m.style.backgroundImage = `url(${c.toDataURL('image/png')})`;
}

installCleanup({ $, $$, esc, api, toast, state, render, fmtDate, fmtBytes, plural, pollJobs, drawJobs });
installAutopilot({ $, $$, esc, api, toast });
installPlan({ $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pollJobs, VIBES, dictation });
installTribute({ $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pollJobs, songFinder });
installToday({ $, $$, esc, api, toast, state, render, fmtDur, plural, pollJobs });
installFind({ $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pollJobs, drawJobs, ICON, VIBES, SYNCS, MUSIC_IN, MUSIC_OUT, SONGS, mixHtml, mixRead, mixWire });
const posting = installPosting({ $, $$, esc, api, toast, state, render, fmtDur, fmtDate, plural, pickFolder, pollJobs, refreshStories, ICON, SYNCS, MUSIC_IN, MUSIC_OUT, SONGS, fontList, fontOptions, fontPicked, thumbMaker });

// ------------------------------------------------------------ boot
(async function boot() {
  drawTopo();
  let t = 0; addEventListener('resize', () => { clearTimeout(t); t = setTimeout(drawTopo, 300); });
  // each part of the library is asked for by name, so a page that will not start says which one it waits on
  const waits = new Set(), slowOnes = [];
  const part = (name, p) => { waits.add(name); window.pageWaits = [...waits].join(', '); const t = performance.now(); return p.catch((err) => window.pageSays?.('error', `Loading ${name}: ${err.message}`)).finally(() => { waits.delete(name); window.pageWaits = [...waits].join(', '); if (performance.now() - t > 3000) slowOnes.push(`${name} ${((performance.now() - t) / 1000).toFixed(1)} s`); }); };
  await Promise.all([part('status', refreshStatus()), part('shoots', refreshShoots()), part('music', refreshTracks()), part('videos', refreshStories()), part('posts', posting.loadPosts())]);
  window.pageWaits = 'drawing the first screen';
  route();
  window.pageUp = true;
  window.pageSays?.('stage', `page up${slowOnes.length ? '; slow to load: ' + slowOnes.join(', ') : ''}`);
  pollJobs(); pollSources(); installDrop();
  setInterval(refreshStatus, 5000);
  drawSideDrives(); setInterval(drawSideDrives, 30000);
  refreshUsage(); setInterval(refreshUsage, 2000);
})();
