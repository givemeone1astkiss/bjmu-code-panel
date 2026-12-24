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
function canViewTask(t) {
  return !!t && !archived.has(t.key) && !archivedProjects.has(projectOf(t));
}
function pinLabel(key) {
  return pinned.has(key) ? 'Unpin task' : 'Pin task';
}
function archiveLabel(t) {
  return archived.has(t.key) ? 'Restore task' : 'Archive task';
}
function detail(key) {
  const t = getTask(key);
  if (!canViewTask(t)) return;
  showPane('Task Details', '<section id="detail"></section>', true);
  dialogKey = key;
  updateDetail();
}
function setTaskTime(id, value, estimate = null) {
  const el = $(id);
  if (el.displayedAt === value && el.hint === estimate?.title) return;
  el.displayedAt = value;
  el.hint = estimate?.title;
  el.textContent = value ? time(value) : estimate?.expired ? 'Expired' : '—';
  el.classList.toggle('estimate-expired', !!estimate?.expired);
  el.title = estimate?.title || '';
  if (value && estimate?.review) el.insertAdjacentHTML('beforeend', ic('timer', 13, 'review-eta'));
  $(id + 'Date').textContent = value ? calendarDate(new Date(value)) : '';
}
function updateTaskClock() {
  const box = $('taskTimes');
  if (!box || !$('pane').open || !dialogKey) return;
  const t = getTask(dialogKey);
  if (!t) return;
  const { remaining, elapsed, departure, finish, progress, estimate } = taskTiming(t);
  const bar = $('detailProgress');
  bar.hidden = progress == null;
  updateTimeBar(bar, progress);
  $('taskElapsed').textContent = dur(elapsed);
  setTaskTime('taskStart', departure, t.status === 'queued' ? estimate : null);
  setTaskTime('taskFinish', finish, t.status === 'running' ? estimate : null);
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
  if (!canViewTask(t)) {
    $('pane').close();
    return;
  }
  const k = esc(t.key),
    logs = t.logs || [];
  const description = t.raw.description || (!t.raw.slurm && t.raw.detail) || '—';
  const issue = statusIssue(t);
  const statusNote = issue?.title || (t.status === 'running' || t.status === 'done' ? '' : t.note);
  replacePreserving(
    'detail',
    `<div class="hpair task-heading"><div><h2 class="detail-title">${esc(t.name)}</h2><span class="sub muted">${esc(t.raw.project || 'Unassigned')}</span></div>${stateTag(stateOf(t), issue)}</div>
 <section class="task-description"><h3>Description</h3><p>${esc(description)}</p></section>
 ${executionInfo(t)}
 <div class="metrics" id="taskTimes">
  <span>ETD / ATD<b id="taskStart"></b><small id="taskStartDate"></small></span>
  <span>Elapsed<b id="taskElapsed"></b></span>
  <span>ETA / ATA<b id="taskFinish"></b><small id="taskFinishDate"></small></span>
  <span>Remaining<b id="taskRemaining"></b></span>
 </div>
 ${statusNote ? `<div class="notice ${t.status === 'failed' ? 'error' : t.off ? '' : 'plain'}">${ic(t.status === 'failed' ? 'alert' : 'info', 16)}<span>${esc(statusNote)}</span></div>` : ''}
 <div class="prog ${stateOf(t)}" id="detailProgress" hidden></div>
 <section class="detail-block"><h3>Recent Activity</h3>
 ${logs.length ? `<pre class="logs">${esc(logs.join('\n'))}</pre>` : '<p class="muted sub">No activity yet</p>'}</section>
 <div class="line actions">
 <button class="btn" data-action="pin" data-key="${k}">${ic('pin', 16)}${pinLabel(t.key)}</button>
 ${finished(t) ? `<button class="btn" data-action="archive" data-key="${k}">${ic('archive', 16)}${archiveLabel(t)}</button>` : ''}</div>`,
  );
  updateTaskClock();
}
