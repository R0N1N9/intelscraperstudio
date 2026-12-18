// Today: what to shoot for stock, when and how; then, after the camera comes in, one place to approve what goes
// to the stock agencies. Every reason shown comes from the app's own checks (light, forecast, season, your library,
// Adobe Stock when you add a key). Nothing is sent until you press Approve, and Portfolio never goes to microstock.
export function install(ctx) {
  const { $, $$, esc, api, toast, state, render, fmtDur, plural, pollJobs } = ctx;
  const t = (state.today = { brief: null, review: null, set: null, off: new Set(), err: '', busy: false });

  // Times are shown as they are where you shoot (the clock in the brief), whatever this browser's time zone.
  const time = (iso) => {
    const m = /T(\d\d):(\d\d)/.exec(iso || '');
    if (!m) return '–';
    const h = +m[1];
    return `${h % 12 || 12}:${m[2]} ${h < 12 ? 'AM' : 'PM'}`;
  };
  const list = (xs) => `<ul class="td-list">${xs.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`;

  function shotCard(s, i, backup) {
    const ln = s.lens || {};
    const lens = ln.lens ? `${esc(ln.lens)}, at ${esc(ln.focal)}` : esc(ln.focal || '');
    return `<article class="panel td-shot">
      <header><span class="td-n">${backup ? '↺' : i + 1}</span><div><span class="eyebrow">${backup ? 'If the weather turns' : esc(s.genre)}${s.indoor ? ' · indoors' : ''}</span><h2>${esc(s.name)}</h2><span class="muted">${esc(s.when)}</span></div></header>
      <div class="td-why">${s.why.map((w) => `<span class="chip">${esc(w)}</span>`).join('')}</div>
      <div class="td-cols">
        <section><h3>Angles</h3>${list(s.angles)}
          <h3>Lens</h3><p class="${ln.fits === false ? 'td-warn' : ''}">${lens}${ln.note ? `<br><span class="dim">${esc(ln.note)}</span>` : ''}</p>
          <h3>Orientation</h3><p>${esc(s.orientation)}</p></section>
        <section><h3>Photo, A7C</h3>${list(s.photo)}</section>
        <section><h3>Video, A7C</h3>${list(s.video.clips)}<details><summary class="dim">Camera settings</summary>${list(s.video.settings)}</details></section>
      </div>
      <div class="td-foot"><span class="dim">Keywords to start from:</span> ${s.keywords.map((k) => `<span class="chip">${esc(k)}</span>`).join('')}
        <details><summary class="dim">Keep it sellable</summary>${list(s.avoid)}</details></div>
    </article>`;
  }

  function briefHtml(b) {
    if (!b) return `<div class="panel pad dim">${t.err ? esc(t.err) : 'Working out today’s shoot…'}</div>`;
    const sun = b.sun || {}, wx = b.weather || {};
    const day = new Date(b.date + 'T12:00').toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' });
    const wxHtml = wx.ok
      ? ['morning', 'midday', 'evening'].filter((k) => wx[k]).map((k) => `<span><b>${k}</b> ${esc(wx[k].text)}, ${esc(wx[k].temp)}${wx[k].rain_chance ? `, ${wx[k].rain_chance}% rain` : ''}</span>`).join('') + `<span class="dim">${esc(wx.source)}${wx.near ? ' · near ' + esc(wx.near) : ''}</span>`
      : `<span class="dim">${esc(wx.note || '')}</span>`;
    return `
      <div class="panel pad td-strip">
        <div><span class="eyebrow">Shoot day</span><b>${esc(day)}</b><span class="dim">${b.place ? esc(b.place.label) : 'No location yet'}</span></div>
        ${sun.sunrise ? `<div><span class="eyebrow">Light</span><span>Golden ${time(sun.sunrise)}–${time(sun.golden_am_end)} · ${time(sun.golden_pm_start)}–${time(sun.sunset)}</span><span>Blue hour ${time(sun.sunset)}–${time(sun.dusk)}</span></div>` : ''}
        <div class="td-wx"><span class="eyebrow">Weather</span>${wxHtml}</div>
      </div>
      ${(b.notes || []).map((n) => `<div class="ai-note"><span>${esc(n)}</span></div>`).join('')}
      <div class="td-shots">${b.shots.map((s, i) => shotCard(s, i)).join('')}${b.backup ? shotCard(b.backup, 0, true) : ''}</div>`;
  }

  function reviewHtml(r) {
    if (!r) return '<div class="panel pad dim">Loading what is waiting…</div>';
    const on = r.stock.filter((x) => !t.off.has(x.id));
    const ag = r.agencies.length ? `Goes to ${r.agencies.join(', ')} after export.` : 'No stock agency is switched on, so the export folder is made with its CSVs and you upload it yourself (Stock accounts are under Photos).';
    return `
      <div class="head"><div class="t"><span class="eyebrow">Before anything is sold</span><h2>Waiting for your review</h2></div>
        <div class="td-acts"><button class="btn sm" data-all>${t.off.size ? 'Select all' : 'Select none'}</button>
        <button class="btn primary" data-send ${on.length && !t.busy ? '' : 'disabled'}>Approve ${plural(on.length, 'file')} and send</button></div></div>
      <p class="muted" style="font-size:12.5px">${r.stock_total ? `${plural(r.stock_total, 'file')} the app put in Stock that have not been sent yet. Untick any you would rather keep, or move it to Social or Portfolio. Approving touches up photos you have not edited, writes titles and keywords, and exports them. ${esc(ag)} You still press Submit in each agency’s portal.` : 'Nothing is waiting. Plug in the camera (with import on plug-in switched on below) or import a card on the Overview, and Stock picks appear here.'}</p>
      ${r.stock_total > r.stock.length ? `<p class="dim">Showing the newest ${r.stock.length}.</p>` : ''}
      <div class="td-grid">${r.stock.map((x) => `
        <figure class="td-item ${t.off.has(x.id) ? 'off' : ''}" data-id="${x.id}">
          <label class="td-frame"><input type="checkbox" data-pick="${x.id}" ${t.off.has(x.id) ? '' : 'checked'} aria-label="Send ${esc(x.name)}"><img src="/api/clips/${x.id}/thumb" alt="" loading="lazy">${x.kind === 'video' && x.duration ? `<span class="badge b-br">${fmtDur(x.duration)}</span>` : ''}${x.offline ? '<span class="badge b-tr">Drive not connected</span>' : ''}</label>
          <figcaption><b title="${esc(x.title)}">${esc(x.title)}</b><span class="dim">${esc((x.keywords || []).slice(0, 8).join(', '))}</span>
            <span class="td-move">${x.mine ? '<span class="dim">Your call</span>' : '<span class="dim">Suggested</span>'}<button class="btn sm ghost" data-tier="social" data-id="${x.id}">Social</button><button class="btn sm ghost" data-tier="portfolio" data-id="${x.id}">Portfolio</button></span></figcaption>
        </figure>`).join('')}</div>
      ${r.portfolio_total ? `<div class="panel pad stack"><div><span class="eyebrow">Kept off microstock</span><h3>${plural(r.portfolio_total, 'Portfolio file')}</h3><span class="dim" style="font-size:12.5px">Your strongest work. Never sent to stock agencies; export it to your portfolio site from Photos.</span></div>
        <div class="td-port">${r.portfolio.map((x) => `<img src="/api/clips/${x.id}/thumb" alt="" loading="lazy" title="${esc(x.name)}">`).join('')}</div></div>` : ''}`;
  }

  function setHtml(s) {
    if (!s) return '';
    return `<details class="panel pad td-set" ${s.shoot_lat == null || !s.my_lenses.length ? 'open' : ''}><summary><b>Location, lenses, phone alerts and auto import</b></summary>
      <div class="td-form">
        <div class="field"><label for="tdLat">Where you shoot (latitude, longitude)</label><span style="display:flex;gap:6px"><input class="input mono" id="tdLat" placeholder="36.60" value="${s.shoot_lat ?? ''}"><input class="input mono" id="tdLon" placeholder="-121.89" value="${s.shoot_lon ?? ''}"></span>
          <input class="input" id="tdPlace" placeholder="A name for it, e.g. Monterey" value="${esc(s.shoot_place || '')}"><span class="dim" style="font-size:12px">Empty: the GPS of your latest footage. Right-click a spot in Google Maps to copy its numbers.</span></div>
        <div class="field"><label for="tdLenses">Your lenses, one per line</label><textarea class="input" id="tdLenses" rows="3" placeholder="FE 28-60mm F4-5.6&#10;FE 85mm F1.8">${esc((s.my_lenses || []).join('\n'))}</textarea></div>
        <div class="field"><label for="tdTopic">Phone alerts with ntfy</label><input class="input mono" id="tdTopic" placeholder="a long, hard-to-guess topic name" value="${esc(s.ntfy_topic || '')}">
          <span class="dim" style="font-size:12px">Install the free ntfy app, subscribe to the same topic. Anyone who knows the name can read it, so make it long.</span>
          <label class="dim"><input type="checkbox" id="tdAlert" ${s.brief_alert ? 'checked' : ''}> Send the brief every morning at <input class="input mono" id="tdHour" type="number" min="0" max="23" value="${s.brief_hour ?? 6}" style="width:64px;display:inline-block;padding:3px 6px">:00</label>
          <span><button class="btn sm" id="tdTest">Send to my phone now</button></span></div>
        <div class="field"><label>Camera plugged in</label><label class="dim"><input type="checkbox" id="tdAuto" ${s.auto_import_cards ? 'checked' : ''}> Import the card as soon as the camera or card is plugged in, score it, and alert my phone with what is waiting for review</label>
          <span class="dim" style="font-size:12px">On the A7C, set USB Connection to Mass Storage. Nothing is exported or uploaded until you approve here.</span></div>
        <div class="field"><label for="tdAdobe">Adobe Stock API key (optional, free)</label><input class="input mono" id="tdAdobe" type="password" placeholder="${s.adobe_key ? 'Saved. Type a new one to replace it, or clear to remove.' : 'From Adobe Developer Console'}" autocomplete="off">
          <span class="dim" style="font-size:12px">Used only for search counts (how crowded a subject is, how many of its most downloaded are new). Kept on this PC.</span></div>
      </div>
      <div><button class="btn primary sm" id="tdSave">Save</button></div></details>`;
  }

  function draw() {
    const v = $('#v-today');
    v.innerHTML = `
      <div class="head"><div class="t"><span class="eyebrow">Shoot brief</span><h1>Today</h1></div>
        <div class="td-acts"><button class="btn sm" id="tdAgain">Work it out again</button></div></div>
      ${setHtml(t.set)}
      ${briefHtml(t.brief)}
      <div class="stack" style="margin-top:22px">${reviewHtml(t.review)}</div>`;
    wire(v);
  }

  async function load(rebuild = false) {
    try {
      const [b, r, s] = await Promise.all([api('/today' + (rebuild ? '?rebuild=true' : '')), api('/today/review'), api('/today/settings')]);
      Object.assign(t, { brief: b, review: r, set: s, err: '' });
    } catch (e) { t.err = e.message; }
    if (!$('#v-today').hidden) draw();
  }

  function wire(v) {
    $('#tdAgain', v)?.addEventListener('click', () => { t.brief = null; draw(); load(true); });
    $('[data-all]', v)?.addEventListener('click', () => { if (t.off.size) t.off.clear(); else t.review.stock.forEach((x) => t.off.add(x.id)); draw(); });
    $$('[data-pick]', v).forEach((c) => c.addEventListener('change', () => { const id = +c.dataset.pick; c.checked ? t.off.delete(id) : t.off.add(id); draw(); }));
    $$('[data-tier]', v).forEach((b) => b.addEventListener('click', async () => {
      try { await api('/tiers/set', { method: 'POST', body: { ids: [+b.dataset.id], tier: b.dataset.tier } }); toast(b.dataset.tier === 'portfolio' ? 'Moved to Portfolio: it will not go to microstock.' : 'Moved to Social.'); load(); } catch (e) { toast(e.message); }
    }));
    $('[data-send]', v)?.addEventListener('click', async () => {
      const ids = t.review.stock.filter((x) => !t.off.has(x.id)).map((x) => x.id);
      t.busy = true; draw();
      try { await api('/today/send', { method: 'POST', body: { ids } }); toast(`Exporting ${plural(ids.length, 'file')} for stock. The folder opens on Photos when it is done.`); pollJobs(true); } catch (e) { toast(e.message); }
      t.busy = false; load();
    });
    $('#tdSave', v)?.addEventListener('click', async () => {
      const lat = $('#tdLat', v).value.trim(), lon = $('#tdLon', v).value.trim(), key = $('#tdAdobe', v).value;
      const body = { my_lenses: $('#tdLenses', v).value.split('\n'), shoot_place: $('#tdPlace', v).value, ntfy_topic: $('#tdTopic', v).value,
        brief_alert: $('#tdAlert', v).checked, brief_hour: +$('#tdHour', v).value || 0, auto_import_cards: $('#tdAuto', v).checked };
      if (lat || lon) Object.assign(body, { shoot_lat: +lat, shoot_lon: +lon }); else body.clear_place = true;
      if (key) body.adobe_key = key.trim();
      try { t.set = await api('/today/settings', { method: 'PUT', body }); toast('Saved. Working out the brief again.'); t.brief = null; draw(); load(true); } catch (e) { toast(e.message); }
    });
    $('#tdTest', v)?.addEventListener('click', async () => {
      try { await api('/today/test-alert', { method: 'POST' }); toast('Sent. Check the ntfy app on your phone.'); } catch (e) { toast(e.message); }
    });
  }

  render.today = () => { draw(); load(); };
}
