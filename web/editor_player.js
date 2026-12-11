// Double-buffered, audio-clock-synchronized editor playback + live CSS look approximations.

export const LOOK_CSS = {
  '': '',
  bw: 'grayscale(1)',
  film: 'grayscale(1) contrast(1.14) brightness(0.97)',
  vivid: 'saturate(1.32) contrast(1.06)',
  warm: 'sepia(0.18) saturate(1.12)',
  cool: 'hue-rotate(-8deg) saturate(0.95) brightness(1.02)',
  polish: 'contrast(1.05) saturate(1.07)',
  golden: 'sepia(0.22) saturate(1.18) contrast(1.04)',
  moody: 'contrast(1.1) saturate(0.82) brightness(0.93)',
  cinema: 'contrast(1.08) saturate(1.06) sepia(0.08)',
  faded: 'contrast(0.9) brightness(1.04) saturate(0.86)',
  dreamy: 'contrast(0.95) saturate(1.1) brightness(1.06)',
  crisp: 'contrast(1.08) saturate(1.03)',
};

export function createEditorPlayer({ $, $$, fmtDur }) {
  const allAudio = new Audio();
  allAudio.preload = 'auto';
  let allRun = 0;
  let allRaf = 0;
  let allPause = null;

  const stopAll = () => {
    allRun += 1;
    cancelAnimationFrame(allRaf);
    allPause = null;
    allAudio.pause();
    const o = $('#edAll');
    if (o) o.remove();
    const b = $('#edPlayAll');
    if (b) b.textContent = '▶ Play the whole edit';
    $$('.ed-blk.playing').forEach((x) => x.classList.remove('playing'));
  };

  function playAll(e, from = null) {
    if ($('#edAll')) {
      stopAll();
      if (from == null) return;
    }
    from = Math.max(0, Math.min(from || 0, e.segs.length - 1));
    const view = $('.ed-view');
    const run = ++allRun;
    if (!view || !e.segs.length) return;

    const times = [];
    let acc = 0;
    for (const x of e.segs) {
      times.push([acc, acc + x.length]);
      acc += x.length;
    }
    const total = acc;

    const o = document.createElement('div');
    o.id = 'edAll';
    if (e.bars) o.classList.add('has-bars');
    if (e.aspect === '9:16') o.classList.add('asp-tall');
    if (e.aspect === '1:1') o.classList.add('asp-sq');
    o.innerHTML = `<video data-buf="0" playsinline muted preload="auto"></video><video data-buf="1" playsinline muted preload="auto" hidden></video><img alt="" hidden><div class="ed-live-words" hidden></div><span class="ed-all-say mono"></span><button class="btn sm ed-all-pause" type="button" title="Pause the picture and the song together. Also Space, or click the picture.">❚❚ Pause</button>`;
    view.append(o);

    const bufs = [o.querySelector('[data-buf="0"]'), o.querySelector('[data-buf="1"]')];
    const img = $('img', o);
    const wBox = $('.ed-live-words', o);
    const say = $('.ed-all-say', o);
    const pb = $('.ed-all-pause', o);
    const filt = LOOK_CSS[e.look || ''] || '';
    bufs.forEach((v) => (v.style.filter = filt));
    img.style.filter = filt;

    const song = e.track_id && !(e.lane && e.lane.track_id === 0);
    const songOff = e.lane && e.lane.track_id === e.track_id ? e.lane.offset : (e.cut?.offset ?? e.offset0 ?? 0);
    const startAt = times[from][0];
    let paused = false;
    let wall0 = performance.now() - startAt * 1000;
    let pausedAt = startAt;
    let activeBuf = 0;
    let curIdx = -1;
    const preloaded = { idx: -1, buf: -1 };

    const preloadNext = (nextIdx) => {
      if (nextIdx >= e.segs.length || preloaded.idx === nextIdx) return;
      const nx = e.segs[nextIdx];
      const nc = e.byId[nx.clip_id];
      const standby = 1 - activeBuf;
      preloaded.idx = nextIdx;
      preloaded.buf = standby;
      if (!nc || nc.kind !== 'video') {
        const pre = new Image();
        pre.src = `/api/clips/${nx.clip_id}/thumb`;
        return;
      }
      const v = bufs[standby];
      const src = `/api/clips/${nx.clip_id}/video`;
      v.pause();
      if (v.dataset.src !== src) {
        v.dataset.src = src;
        v.src = src;
        v.onloadedmetadata = () => { if (run === allRun) v.currentTime = nx.start || 0; };
      } else {
        try { v.currentTime = nx.start || 0; } catch {}
      }
    };

    const showShot = (idx) => {
      curIdx = idx;
      const x = e.segs[idx];
      const c = e.byId[x.clip_id];
      $$('.ed-blk').forEach((b, k) => b.classList.toggle('playing', k === idx));
      const ws = (x.words || []).map((w) => w.text).filter(Boolean);
      wBox.hidden = !ws.length;
      wBox.textContent = ws.join(' · ');
      if (!c || c.kind !== 'video') {
        bufs.forEach((v) => { v.pause(); v.hidden = true; });
        img.hidden = false;
        img.classList.toggle('as-card', e.photo_style !== 'full');
        img.src = `/api/clips/${x.clip_id}/thumb`;
        preloadNext(idx + 1);
        return;
      }
      img.hidden = true;
      if (preloaded.idx === idx && preloaded.buf >= 0) activeBuf = preloaded.buf;
      const v = bufs[activeBuf];
      const other = bufs[1 - activeBuf];
      other.pause();
      other.hidden = true;
      v.hidden = false;
      const sp = x.speed || 1;
      const src = `/api/clips/${x.clip_id}/video`;
      v.playbackRate = sp;
      v.muted = sp !== 1 || x.mute || (!!song && e.camera_sound === false);
      v.volume = song ? 0.3 : 1;
      const go = () => { if (run === allRun && !paused) v.play().catch(() => {}); };
      if (v.dataset.src !== src) {
        v.dataset.src = src;
        v.src = src;
        v.onloadedmetadata = () => { v.currentTime = x.start || 0; go(); };
      } else {
        if (Math.abs((v.currentTime || 0) - (x.start || 0)) > 0.15) v.currentTime = x.start || 0;
        go();
      }
      preloadNext(idx + 1);
    };

    const nowTime = () =>
      song && !allAudio.paused && allAudio.readyState >= 2
        ? Math.max(0, allAudio.currentTime - songOff)
        : (performance.now() - wall0) / 1000;

    const toggle = () => {
      if (run !== allRun) return;
      paused = !paused;
      if (paused) {
        pausedAt = nowTime();
        bufs.forEach((v) => v.pause());
        allAudio.pause();
        pb.textContent = '▶ Resume';
        o.classList.add('paused');
      } else {
        wall0 = performance.now() - pausedAt * 1000;
        if (!bufs[activeBuf].hidden) bufs[activeBuf].play().catch(() => {});
        if (song) {
          allAudio.currentTime = songOff + pausedAt;
          allAudio.play().catch(() => {});
        }
        pb.textContent = '❚❚ Pause';
        o.classList.remove('paused');
        allRaf = requestAnimationFrame(step);
      }
    };

    allPause = toggle;
    pb.onclick = (ev) => { ev.stopPropagation(); toggle(); };
    o.onclick = () => toggle();
    $('#edPlayAll').textContent = '■ Stop';
    if (song) {
      allAudio.src = `/api/music/${e.track_id}/audio`;
      allAudio.currentTime = songOff + startAt;
      allAudio.volume = 0.85;
      allAudio.play().catch(() => {});
    }
    const step = () => {
      if (run !== allRun || paused) return;
      const t = nowTime();
      if (t >= total - 0.02) { stopAll(); return; }
      let idx = curIdx >= 0 ? curIdx : from;
      while (idx < e.segs.length - 1 && t >= times[idx][1] - 0.015) idx += 1;
      while (idx > 0 && t < times[idx][0] - 0.05) idx -= 1;
      if (idx !== curIdx) showShot(idx);
      say.textContent = `${idx + 1} / ${e.segs.length} · ${fmtDur(t)} of ${fmtDur(total)}`;
      allRaf = requestAnimationFrame(step);
    };
    showShot(from);
    allRaf = requestAnimationFrame(step);
  }

  return {
    playAll,
    stopAll,
    togglePause: () => allPause && allPause(),
    isPlaying: () => !!allPause,
  };
}
