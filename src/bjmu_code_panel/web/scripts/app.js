let toastTimer;
function toast(msg) {
  const target = $('pane').open ? $('pane') : document.body;
  if ($('toast').parentNode !== target) target.append($('toast'));
  $('toast').textContent = msg;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($('toast').hidden = true), 3200);
}
function saveTheme(dark) {
  document.documentElement.classList.toggle('dark', dark);
  $('theme').innerHTML = ic(dark ? 'sun' : 'moon', 19);
  $('theme').title = dark ? 'Switch to light mode' : 'Switch to dark mode';
  $('theme').setAttribute('aria-label', $('theme').title);
  try {
    localStorage.setItem('coding-panel-color', dark ? 'dark' : 'light');
  } catch {}
}
function stateTag(key, issue = null, context = '') {
  const label = issue?.label || labels[key];
  const hint = esc([issue?.title || statusHelp[key], context].filter(Boolean).join('\n'));
  const glyph =
    key === 'running'
      ? '<i class="dot"></i>'
      : ic(issue?.icon || { done: 'check', failed: 'alert', queued: 'timer', lost: 'off' }[key], 14);
  return `<span class="status ${key}" role="img" title="${hint}" aria-label="${label} · ${hint}">${glyph}${label}</span>`;
}
function taskStateTag(t, issue = statusIssue(t)) {
  const key = stateOf(t);
  if (!t.members) return stateTag(key, issue, t.raw.reason);
  const counts = new Map();
  for (const m of t.members) {
    const label = statusIssue(m)?.label || labels[m.status];
    counts.set(label, (counts.get(label) || 0) + 1);
  }
  const summary = [...counts].map(([label, n]) => label + ' ' + n).join(' · ');
  return stateTag(key, issue, 'Combined report · ' + summary);
}
function statusTab(key, count) {
  const active = key === tab;
  const problem = key === 'failed' && count > 0;
  const hint = esc(statusHelp[key]);
  return `<button data-action="status" data-tab="${key}" aria-pressed="${active}" title="${hint}" aria-description="${hint}" class="tab ${active ? 'on' : ''} ${problem ? 'problem' : ''}">${labels[key]} <span class="num" title="${hint}">${count}</span></button>`;
}
function taskPlatforms(t) {
  const hosts = [...new Set(sourcesOf(t).map((m) => systems[m.p]))];
  const title = hosts.map((x) => (x.name === x.id ? x.name : x.name + ' (' + x.id + ')')).join(' / ');
  const visible = hosts.length > 2 ? hosts.slice(0, 1) : hosts;
  const names = visible
    .map(
      (x) => `<span class="plat">${ic(x.icon, 16)}<span class="ellipsis">${esc(x.name)}</span></span>`,
    )
    .join('');
  return `<div class="platform" title="${esc(title)}">${names}${hosts.length > 2 ? `<span class="extra-hosts">+${hosts.length - 1}</span>` : ''}</div>`;
}
function timeBar(value) {
  if (value == null) return '<span class="muted">—</span>';
  const label = value === 100 ? 'Completed' : 'Estimated time progress';
  return `<div class="metric" role="progressbar" aria-label="${label}" aria-valuenow="${value}" title="${label} · ${value}%">
  <span class="track"><span class="fill" style="width:${value}%"></span></span><span>${value}%</span></div>`;
}
function updateTimeBar(node, progress) {
  if (node.timePercent === progress) return;
  node.innerHTML = timeBar(progress);
  node.timePercent = progress;
}
function calendarDate(d) {
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
}
function finishCell(t, finish, estimate) {
  if (finish == null) {
    if (estimate?.expired && t.status === 'running')
      return `<span class="estimate-expired" title="${esc(estimate.title)}">Expired</span>`;
    return '<span class="muted">—</span>';
  }
  const d = new Date(finish),
    clock = time(finish);
  const day = calendarDate(d);
  const label = finished(t) ? 'Actual finish' : 'Estimated finish';
  const title = day + ' ' + clock + (estimate ? ' · ' + estimate.title : '');
  return `<time datetime="${d.toISOString()}" aria-label="${label} ${esc(title)}" title="${esc(title)}">
  <span>${clock}</span><small>${day}</small></time>`;
}
// Tick active rows in place so keyboard focus and action buttons remain stable.
let runningRows = [];
function updateRowTime(node, task) {
  const { elapsed, progress, finish, estimate } = taskTiming(task),
    label = dur(elapsed);
  if (node.elapsedLabel !== label) {
    node.querySelector('.elapsed-value').textContent = label;
    node.elapsedLabel = label;
  }
  updateTimeBar(node.querySelector('.prog'), progress);
  if (node.finishAt !== finish || node.finishHint !== estimate?.title) {
    node.querySelector('.finish').innerHTML = finishCell(task, finish, estimate);
    node.finishAt = finish;
    node.finishHint = estimate?.title;
  }
}
function updateRunningRows() {
  for (const { node, task } of runningRows) updateRowTime(node, task);
}
function rowActions(t) {
  if (archived.has(t.key))
    return `<div class="row-actions">${archiveTools('Task', t.key, t.name)}</div>`;
  const k = esc(t.key),
    name = esc(t.name),
    pin = pinned.has(t.key);
  const canArchive = finished(t);
  const archiveHint = canArchive ? archiveLabel(t) : 'Archive once the task has ended';
  return `<div class="row-actions">
  <button type="button" data-action="pin" data-key="${k}" title="${pinLabel(t.key)}" aria-label="${pinLabel(t.key)} · ${name}" aria-pressed="${pin}">${ic('pin', 16)}</button>
  <button type="button" data-action="archive" data-key="${k}" title="${archiveHint}" aria-label="${archiveLabel(t)} · ${name}" ${canArchive ? '' : 'disabled'}>${ic('archive', 16)}</button>
 </div>`;
}
function row(t) {
  const k = esc(t.key),
    type = stateOf(t),
    project = esc(t.raw.project || 'Unassigned');
  const saved = archived.has(t.key);
  const title = `<span class="ellipsis" title="${esc(t.name)}">${esc(t.name)}</span>`;
  const name = saved
    ? `<span class="open-name">${title}</span>`
    : `<button class="open-name" data-action="details" aria-haspopup="dialog" data-key="${k}">${title}</button>`;
  return `<div class="cols row${saved ? ' archived-row' : ''}" ${saved ? '' : `data-row="${k}"`}>
 <div class="task">${name}<span class="meta ellipsis" title="${project}">${project}</span></div>
 ${taskPlatforms(t)}
 <div class="tag">${taskStateTag(t)}</div>
 <div class="prog ${type}"></div>
 <div class="duration"><span class="mob">Elapsed </span><span class="elapsed-value"></span></div>
 <div class="finish"></div>
 ${rowActions(t)}</div>`;
}
function watchRunningRows(visible) {
  runningRows = [];
  const nodes = $('rows').children;
  visible.forEach((task, i) => {
    const node = nodes[i];
    updateRowTime(node, task);
    if (task.status === 'running' && !task.off) runningRows.push({ node, task });
  });
}
function replacePreserving(id, html) {
  const el = $(id);
  if (el.__html === html) return;
  const saved = el.contains(document.activeElement) ? document.activeElement : null;
  el.innerHTML = html;
  el.__html = html;
  if (saved?.dataset.action) {
    const hit = Array.from(el.querySelectorAll('[data-action]')).find((e) =>
      ['action', 'key', 'tab', 'host'].every((k) => e.dataset[k] === saved.dataset[k]),
    );
    hit?.focus({ preventScroll: true });
  }
}
function render() {
  if (screen === 'overview') renderProjects();
  liveHeader();
  if (screen === 'assets') {
    renderAssets();
    return;
  }
  if (screen === 'doc') {
    renderDocs();
    return;
  }
  if (screen === 'resources') {
    renderResources();
    return;
  }
  updateLog();
  const lost = summaries.map((x, i) => (x.off && !x.absent ? systems[i].name : null)).filter(Boolean);
  const warning = fault || configWarning || (lost.length ? 'Offline · ' + lost.join(', ') : '');
  $('warning').hidden = !warning;
  $('warning').innerHTML = ic('info', 17) + '<div>' + esc(warning) + '</div>';
  const devices = new Set(systems.map((item) => item.device));
  if (deviceFilter && !devices.has(deviceFilter)) deviceFilter = '';
  const list = visibleTasks(tasksForScreen()),
    saved = visibleTasks(items.filter((t) => archived.has(t.key))),
    counts = { all: list.length, archived: saved.length };
  list.forEach((t) => {
    const name = stateOf(t);
    counts[name] = (counts[name] || 0) + 1;
  });
  const keys = [
    'all',
    'running',
    'queued',
    'failed',
    'done',
    ...['unknown', 'lost'].filter((k) => counts[k] || tab === k),
  ];
  if (counts.cancelled || tab === 'cancelled') keys.push('cancelled');
  keys.push('archived');
  replacePreserving('tabs', keys.map((k) => statusTab(k, counts[k] || 0)).join(''));
  for (const button of $('deviceFilters').children) {
    button.hidden = !devices.has(button.dataset.device);
    button.setAttribute('aria-pressed', String(button.dataset.device === deviceFilter));
  }
  const visible = sortedTasks(tab === 'archived' ? saved : list),
    filtered = deviceFilter || tab !== 'all' || $('q').value;
  replacePreserving(
    'rows',
    visible.length
      ? visible.map((t) => row(t)).join('')
      : `<div class="empty">${ic(filtered ? 'search' : 'folder', 30)}${filtered ? 'No matching tasks' : 'No tasks yet'}${filtered ? '<button class="textbtn" data-action="clear">Clear filters</button>' : ''}</div>`,
  );
  watchRunningRows(visible);
  if (dialogKey && $('pane').open) updateDetail();
}
function clearAll() {
  projectFilter = '';
  deviceFilter = '';
  tab = 'all';
  $('q').value = '';
}
function navigate() {
  const name = location.hash.slice(1);
  screen = ['resources', 'assets', 'doc'].includes(name) ? name : 'overview';
  if (name && name !== screen) history.replaceState(null, '', '#overview');
  document.querySelectorAll('nav a').forEach((a) => {
    if (a.id === 'nav-' + screen) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  for (const id of ['overview', 'resources', 'assets', 'doc']) $(id).hidden = screen !== id;
  if ($('pane').open) $('pane').close();
  liveLoading = !snapshots.has(screen);
  render();
  window.scrollTo(0, 0);
  refresh(false, true);
}
// A manual retry may finish after the local snapshot, even with auto-refresh disabled.
// Follow only pre-existing failures and stop once they have been checked again.
let retryWatch = null;
function retryPending() {
  if (!retryWatch) return false;
  const hosts = snapshots.get(screen)?.doc.resources || [];
  if (
    !fault &&
    performance.now() < retryWatch.until &&
    hosts.some((host) =>
      [host, ...Object.values(host.login_errors || {})].some(
        (issue) => issue.error && issue.attempt <= retryWatch.at,
      ),
    )
  ) return true;
  retryWatch = null;
  return false;
}
function schedule(started = performance.now()) {
  clearTimeout(timer);
  const seconds = retryPending() ? Math.min(5, pageSeconds || 5) : pageSeconds;
  if (!seconds || document.hidden) return;
  const delay = Math.max(500, seconds * 1000 - (performance.now() - started));
  timer = setTimeout(() => refresh(false), delay);
}
let refreshCycle = 0;
async function refresh(user, navigation = false) {
  if (busy && !navigation) return;
  const cycle = ++refreshCycle;
  const started = performance.now();
  clearTimeout(timer);
  busy = true;
  $('refresh').disabled = true;
  if (user) {
    const el = $('refresh').querySelector('svg');
    el.classList.remove('spin');
    void el.offsetWidth;
    el.classList.add('spin');
  }
  try {
    const current = await pollLive(user);
    if (!current) return;
    render();
    if (user && !fault) {
      // Read first so a service restart supplies its new token on this same click.
      const at = snapshots.get(screen).doc.now;
      try {
        const { requested } = await postAction({ action: 'retryOffline' });
        if (cycle !== refreshCycle) return;
        if (requested) retryWatch = { at, until: performance.now() + 60000 };
        toast(requested ? 'Retry requested for offline sources' : 'Refreshed · ' + time(lastScan));
      } catch {
        if (cycle === refreshCycle) toast('Refreshed · Could not request a retry');
      }
    }
  } finally {
    if (cycle === refreshCycle) {
      busy = false;
      $('refresh').disabled = false;
      schedule(started);
    }
  }
}
