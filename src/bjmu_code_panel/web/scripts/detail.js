function showPane(title, content, drawer = false) {
  dialogKey = null;
  const pane = $('pane');
  pane.className = drawer ? 'drawer' : 'modal';
  $('paneBody').innerHTML =
    `<div class="pane-head hpair"><h2 id="paneTitle">${title}</h2><button class="ib" data-action="close" aria-label="Close">${ic('x', 20)}</button></div>${content}`;
  if (!pane.open) {
    focusOnClose = document.activeElement;
    pane.showModal();
  }
  pane.scrollTop = 0;
  $('paneBody').querySelector('[data-action=close]').focus({ preventScroll: true });
}
function getTask(k) {
  return items.find((t) => t.key === k) || reportTasks.find((t) => t.key === k);
}
function pinLabel(key) {
  return pinned.has(key) ? 'Unpin task' : 'Pin task';
}
function archiveLabel(t) {
  return archived.has(t.key) ? 'Restore task' : 'Archive task';
}
function detail(key) {
  const t = getTask(key);
  if (!t) return;
  showPane('Task Details', '<section id="detail"></section>', true);
  dialogKey = key;
  updateDetail();
}
function trend(t) {
  const pts = snapshots.get(t.key) || [];
  if (pts.length < 2 || stageUnit(t.unit) || !pts.some((p) => p.val > 0)) return '';
  const peak = Math.max(...pts.map((p) => p.val), 0.001);
  const factor = peak < 1 ? 60 : 1;
  const xs = pts.map((p) => 18 + (364 * (p.ts - pts[0].ts)) / Math.max(1, pts.at(-1).ts - pts[0].ts));
  const ys = pts.map((p) => 103 - (p.val * 78) / peak);
  const seg = xs.map((x, i) => x.toFixed(1) + ',' + ys[i].toFixed(1)).join(' ');
  return `<section class="detail-block"><div class="hpair"><h3>Processing rate</h3><span class="muted sub">${esc(t.unit)}/${factor === 60 ? 'min' : 's'}</span></div>
 <div class="plot"><svg role="img" aria-label="Processing rate over time, peak ${fmt(peak * factor, 2)}" viewBox="0 0 400 137" width="100%">
 <defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="var(--brand)" stop-opacity=".23"/><stop offset="1" stop-color="var(--brand)" stop-opacity=".01"/></linearGradient></defs>
 ${[25, 64, 103].map((y) => `<path d="M18 ${y} H382" stroke="var(--rule)" stroke-dasharray="4 4"/>`).join('')}
 <polygon points="18,103 ${seg} 382,103" fill="url(#shade)"/>
 <polyline points="${seg}" stroke="var(--brand)" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
 <circle cx="382" cy="${ys.at(-1)}" r="4" stroke="var(--panel)" stroke-width="1.6" fill="var(--brand)"/>
 ${xs.map((x, i) => `<circle cx="${x}" cy="${ys[i]}" r="5" fill="transparent"><title>${time(pts[i].ts)} · ${fmt(pts[i].val * factor, 2)} ${esc(t.unit)}/${factor === 60 ? 'min' : 's'}</title></circle>`).join('')}
 <g fill="var(--muted)" font-size="11"><text x="18" y="14">Peak ${fmt(peak * factor, 2)}</text><text x="18" y="124">${time(pts[0].ts)}</text><text x="382" y="124" text-anchor="end">${time(pts.at(-1).ts)}</text></g>
 </svg></div></section>`;
}
function detailProgress(t) {
  const counted = t.current != null && !stageUnit(t.unit);
  const value = counted ? ratio(t) : null;
  const units = counted ? `<span class="meta">${esc(qty(t))}</span>` : '';
  if (value == null)
    return `<div class="d-progress progress ${stateOf(t)}" id="detailProgress" hidden>
   <div class="prog" id="detailTimeProgress"></div>${units}</div>`;
  const pct = value >= 100 ? 100 : Math.min(99.9, Math.round(value * 10) / 10);
  return `<div class="d-progress progress ${stateOf(t)}">
  <div class="metric" role="progressbar" aria-label="Measured progress" title="Measured progress" aria-valuenow="${pct}">
   <div class="track"><div class="fill" style="width:${pct}%"></div></div><span>${pct}%</span>
  </div>${units}</div>`;
}
function updateTaskClock() {
  const box = $('taskTimes');
  if (!box || !$('pane').open || !dialogKey) return;
  const t = getTask(dialogKey);
  if (!t) return;
  const { remaining, elapsed, finish, progress: estimate } = taskTiming(t);
  const timed = $('detailTimeProgress');
  if (timed && timed.timePercent !== estimate) {
    $('detailProgress').hidden = estimate == null && !$('detailProgress').querySelector('.meta');
    timed.hidden = estimate == null;
    timed.innerHTML = estimate == null ? '' : timeBar(estimate);
    timed.timePercent = estimate;
  }
  $('taskElapsed').textContent = dur(elapsed);
  $('taskFinish').textContent = finish ? time(finish) : '—';
  $('taskFinishDate').textContent = finish
    ? new Date(finish).toLocaleDateString('en-CA', { year: 'numeric', month: 'short', day: 'numeric' })
    : '';
  $('taskRemaining').textContent =
    t.status === 'done' ? dur(0) : remaining == null ? '—' : dur(Math.ceil(remaining));
}
setInterval(() => {
  if (document.hidden || !pageSeconds || screen !== 'overview' || fault) return;
  updateRunningRows();
  if (dialogKey) updateTaskClock();
}, 1000);
function updateDetail() {
  const t = getTask(dialogKey);
  if (!t) {
    $('detail').innerHTML = '<p class="notice">Task unavailable</p>';
    return;
  }
  const k = esc(t.key),
    logs = t.logs || [];
  const description = t.raw.description || (!t.raw.slurm && t.raw.detail) || '—';
  const statusNote = t.off ? 'Stale' : t.status === 'running' || t.status === 'done' ? '' : t.note;
  const source = {
    rate: 'Estimated from recent progress',
    agent: 'Agent estimate',
    worker: 'Worker estimate',
  }[t.raw.eta_source];
  const timing =
    source && t.raw.eta_checked_at ? source + ' · Checked ' + date(t.raw.eta_checked_at * 1000) : '';
  replacePreserving(
    'detail',
    `<div class="hpair task-heading"><div><h2 class="detail-title">${esc(t.name)}</h2><span class="sub muted">${esc(t.raw.project || 'Unassigned')}</span></div>${stateTag(stateOf(t))}</div>
 <section class="task-description"><h3>Description</h3><p>${esc(description)}</p></section>
 ${executionInfo(t)}
 <div class="metrics" id="taskTimes">
  <span>Elapsed<b id="taskElapsed"></b></span>
  <span title="${esc(timing)}">${finished(t) ? 'Finished' : 'Est. finish'}<b id="taskFinish"></b><small id="taskFinishDate"></small></span>
  <span>Remaining<b id="taskRemaining"></b></span>
 </div>
 ${statusNote ? `<div class="notice ${t.status === 'failed' ? 'error' : t.off ? '' : 'plain'}">${ic(t.status === 'failed' ? 'alert' : 'info', 16)}<span>${esc(statusNote)}</span></div>` : ''}
 ${detailProgress(t)}
 ${trend(t)}
 ${reportMembers(t)}
 <section class="detail-block"><h3>Recent Activity</h3>
 ${logs.length ? `<pre class="logs">${esc(logs.join('\n'))}</pre>` : '<p class="muted sub">No activity yet</p>'}</section>
 ${
   t.members
     ? ''
     : `<div class="line actions">
 <button class="btn" data-action="pin" data-key="${k}">${ic('pin', 16)}${pinLabel(t.key)}</button>
 ${finished(t) ? `<button class="btn" data-action="archive" data-key="${k}">${ic('archive', 16)}${archiveLabel(t)}</button>` : ''}</div>`
 }`,
  );
  updateTaskClock();
}
