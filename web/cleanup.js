// Clean up: weak photos and the frames of a set that lost to a better shot. This is the only screen that changes
// your own photo files, so it goes in two steps: move to a "To delete" folder (can be undone), then delete for good.
export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, fmtDate, fmtBytes, plural, pollJobs } = ctx;
  const c = (state.cleanup = { shoot: '', data: null, picked: new Set(), busy: false });
  const thumb = (id) => `/api/clips/${id}/thumb`;

  async function load(keep = false) {
    c.data = await api('/cleanup' + (c.shoot ? `?shoot=${c.shoot}` : ''));
    const ids = new Set(c.data.candidates.map((x) => x.id));
    c.picked = keep ? new Set([...c.picked].filter((i) => ids.has(i))) : new Set(ids);  // everything that could go starts ticked
    draw();
  }
  async function whenDone(job) {
    c.busy = true; draw(); pollJobs(true);
    let j = job;
    while (j && !['done', 'error', 'cancelled', 'lost'].includes(j.status)) { await new Promise((r) => setTimeout(r, 700)); j = await api('/jobs/' + job.id).catch(() => null); }
    c.busy = false;
    return j;
  }

  function card(x, held) {
    const on = c.picked.has(x.id);
    return `<div class="clip cu ${held ? 'held' : on ? 'go' : ''}" ${held ? '' : `data-pick="${x.id}" role="checkbox" aria-checked="${on}" tabindex="0"`}>
      <div class="cu-th">${x.thumb ? `<img loading="lazy" src="${thumb(x.id)}" alt="">` : ''}${held ? '' : `<span class="cu-tick">${on ? '✓ will be moved' : 'stays'}</span>`}</div>
      <b class="cu-n" title="${esc(held ? x.from || x.path : x.path)}">${esc(x.name)}</b>
      <span class="dim" style="font-size:12px">${esc(x.why)}${x.score != null ? ` · score ${x.score}` : ''} · ${fmtBytes(x.bytes)}${x.has_backup ? ' · and its backup copy' : ''}</span>
      ${!held && x.pick ? `<span class="cu-pick"><img loading="lazy" src="${thumb(x.pick)}" alt=""><span class="dim">Kept instead:<br><b style="font-weight:500;color:var(--fg)">${esc(x.pick_name || '')}</b></span></span>` : ''}
      ${held ? `<span class="dim" style="font-size:11.5px">${x.there ? `Moved ${fmtDate(x.held_at)}` : 'Its drive is not connected'}</span><button class="btn sm" data-back="${x.id}" ${x.there ? '' : 'disabled'}>Put back</button>` : ''}
    </div>`;
  }

  function draw() {
    const v = $('#v-cleanup'), d = c.data;
    if (!d) { v.innerHTML = '<div class="empty"><b>Looking through your photos…</b></div>'; return; }
    const weak = d.candidates.filter((x) => x.group === 'weak'), similar = d.candidates.filter((x) => x.group === 'similar');
    const pickedBytes = d.candidates.filter((x) => c.picked.has(x.id)).reduce((a, x) => a + x.bytes, 0);
    const sp = d.spared, spared = [[sp.kept, 'you marked Keep'], [sp.exported, 'already exported'], [sp.in_video, 'used in a video'], [sp.missing, 'on a drive that is not connected']].filter(([n]) => n).map(([n, l]) => `${n} ${l}`).join(' · ');
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">Photos</span><h1>Clean up weak photos</h1></div>
        <div style="display:flex;gap:10px;align-items:center"><select class="input" id="cuShoot" aria-label="Shoot" style="width:auto"><option value="">All photos</option>${state.shoots.filter((s) => s.photos).map((s) => `<option value="${s.id}" ${String(c.shoot) === String(s.id) ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</select><a class="btn ghost" href="#photos">Back to Photos</a></div></div>
      <div class="ai-note warn"><span>⚠</span><span>This is the only screen that changes your own photo files. It works in two steps. <b style="font-weight:500">Step 1</b> moves the photos you tick into a folder named “To delete - intelscraperstudio” on the same drive; nothing is deleted and each one can be put back. <b style="font-weight:500">Step 2</b> deletes what is in that folder for good, and only when you type ${esc(d.confirm)}. Photos you marked Keep, exported or used in a video are never offered.</span></div>
      <div data-jobs="cleanup" hidden></div>
      <div class="panel pad stack">
        <div class="head" style="align-items:center"><div class="t"><span class="eyebrow">Step 1 · can be undone</span><h2>${d.candidates.length ? `${plural(d.candidates.length, 'photo')} could go · ${fmtBytes(d.bytes)}` : 'Nothing to clean up here'}</h2>
          <span class="muted" style="font-size:13px">${d.candidates.length ? `${plural(weak.length, 'weak or blurry photo')} and ${plural(similar.length, 'frame')} that lost to a better shot of the same view. Click a photo to keep it out of the move.` : 'No rejected photos and no weaker frames of a set were found. Sort your photos first if you have not yet.'}${spared ? `<br>Left alone: ${spared}.` : ''}</span></div></div>
        ${d.candidates.length ? `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <button class="btn primary" id="cuMove" ${c.picked.size && !c.busy ? '' : 'disabled'}>Move ${plural(c.picked.size, 'photo')} to the To delete folder · ${fmtBytes(pickedBytes)}</button>
          <button class="btn ghost sm" data-sel="all">Tick all</button><button class="btn ghost sm" data-sel="weak">Only weak or blurry (${weak.length})</button><button class="btn ghost sm" data-sel="similar">Only weaker frames of a set (${similar.length})</button><button class="btn ghost sm" data-sel="none">Tick none</button></div>` : ''}
        ${weak.length ? `<span class="eyebrow">Weak or blurry · ${weak.length}</span><div class="clips">${weak.map((x) => card(x)).join('')}</div>` : ''}
        ${similar.length ? `<span class="eyebrow">Weaker frames of a set · ${similar.length}</span><div class="clips">${similar.map((x) => card(x)).join('')}</div>` : ''}
      </div>
      <div class="panel pad stack" id="cuHeld">
        <div class="head" style="align-items:center"><div class="t"><span class="eyebrow">Step 2 · cannot be undone</span><h2>${d.held.length ? `${plural(d.held.length, 'photo')} in the To delete folder · ${fmtBytes(d.held_bytes)}` : 'The To delete folder is empty'}</h2>
          ${d.folders.length ? `<span class="muted mono" style="font-size:12px">${d.folders.map(esc).join('<br>')}</span>` : ''}</div>
          ${d.held.length ? `<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="cuOpen">Open the folder</button><button class="btn" id="cuBackAll" ${c.busy ? 'disabled' : ''}>Put all back</button></div>` : ''}</div>
        ${d.held.length ? `<div class="clips">${d.held.map((x) => card(x, true)).join('')}</div>
        <div class="cu-del"><label for="cuWord">Look through the folder first. To delete these ${plural(d.held.length, 'photo')} for good${d.held.some((x) => x.has_backup) ? ', with their backup copies' : ''}, type <b>${esc(d.confirm)}</b>:</label>
          <input class="input mono" id="cuWord" autocomplete="off" spellcheck="false" style="max-width:140px"><button class="btn danger" id="cuDelete" disabled>Delete ${plural(d.held.length, 'photo')} for good</button></div>` : ''}
      </div>`;
    $('#cuShoot').onchange = (e) => { c.shoot = e.target.value; load(); };
    const toggle = (el) => { const id = +el.dataset.pick; if (c.picked.has(id)) c.picked.delete(id); else c.picked.add(id); draw(); };
    $$('[data-pick]', v).forEach((el) => { el.onclick = () => toggle(el); el.onkeydown = (e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toggle(el); } }; });
    $$('[data-sel]', v).forEach((b) => (b.onclick = () => { const k = b.dataset.sel; c.picked = new Set(d.candidates.filter((x) => k === 'all' || x.group === k).map((x) => x.id)); draw(); }));
    if ($('#cuMove')) $('#cuMove').onclick = async () => {
      try {
        const j = await whenDone(await api('/cleanup/hold', { method: 'POST', body: { ids: [...c.picked] } }));
        const r = j?.result || {};
        toast(j?.status === 'done' ? `${plural(r.moved, 'photo')} moved to the To delete folder${r.failed?.length ? ` · ${r.failed.length} could not be moved` : ''}` : j?.error || 'The move was stopped');
      } catch (e) { toast(e.message); }
      await load();
      $('#cuHeld')?.scrollIntoView({ block: 'start' });
    };
    const back = async (ids) => { try { const r = await api('/cleanup/restore', { method: 'POST', body: { ids } }); toast(`${plural(r.restored, 'photo')} put back${r.failed.length ? ` · ${r.failed.length} could not be moved` : ''}`); } catch (e) { toast(e.message); } load(); };
    $$('[data-back]', v).forEach((b) => (b.onclick = () => back([+b.dataset.back])));
    if ($('#cuBackAll')) $('#cuBackAll').onclick = () => back(d.held.map((x) => x.id));
    if ($('#cuOpen')) $('#cuOpen').onclick = () => api('/cleanup/reveal', { method: 'POST' }).catch((e) => toast(e.message));
    if ($('#cuWord')) {
      $('#cuWord').oninput = () => { $('#cuDelete').disabled = $('#cuWord').value !== d.confirm || c.busy; };
      $('#cuDelete').onclick = async () => {
        try {
          const j = await whenDone(await api('/cleanup/delete', { method: 'POST', body: { ids: d.held.map((x) => x.id), confirm: $('#cuWord').value } }));
          const r = j?.result || {};
          toast(j?.status === 'done' ? `${plural(r.deleted, 'photo')} deleted for good · ${fmtBytes(r.bytes)} freed${r.failed?.length ? ` · ${r.failed.length} could not be deleted` : ''}` : j?.error || 'Stopped');
        } catch (e) { toast(e.message); }
        load();
      };
    }
    ctx.drawJobs();
  }

  render.cleanup = (arg) => { if (arg !== undefined && arg !== '') c.shoot = arg === 'all' ? '' : arg; c.data = null; draw(); load().catch((e) => toast(e.message)); };
}
