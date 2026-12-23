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
function stateTag(key) {
  const glyph =
    key === 'running'
      ? '<i class="dot"></i>'
      : ic({ done: 'check', failed: 'alert', queued: 'timer', lost: 'off', unknown: 'info' }[key], 14);
  return `<span class="status ${key}">${glyph}${labels[key]}</span>`;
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
function finishCell(t, finish) {
  if (finish == null) return '<span class="muted">—</span>';
  const d = new Date(finish),
    clock = time(finish);
  const day = d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  const label = finished(t) ? 'Actual finish' : 'Estimated finish';
  return `<time datetime="${d.toISOString()}" aria-label="${label} ${day} ${clock}" title="${day} ${clock}">
  <span>${clock}</span><small>${day}</small></time>`;
}
// Tick active rows in place so keyboard focus and action buttons remain stable.
let runningRows = [];
function updateRowTime(node, task) {
  const { elapsed, progress, finish } = taskTiming(task),
    label = dur(elapsed);
  if (node.elapsedLabel !== label) {
    node.querySelector('.elapsed-value').textContent = label;
    node.elapsedLabel = label;
  }
  if (node.timePercent !== progress) {
    node.querySelector('.prog').innerHTML = timeBar(progress);
    node.timePercent = progress;
  }
  if (node.finishAt !== finish) {
    node.querySelector('.finish').innerHTML = finishCell(task, finish);
    node.finishAt = finish;
  }
}
function updateRunningRows() {
  for (const { node, task } of runningRows) updateRowTime(node, task);
}
function rowActions(t) {
  const k = esc(t.key),
    name = esc(t.name),
    pin = pinned.has(t.key);
  const group = !!t.members,
    canArchive = !group && finished(t);
  const pinHint = group ? 'Pin individual tasks in details' : pinLabel(t.key);
  const archiveHint = group
    ? 'Archive individual tasks in details'
    : canArchive
      ? archiveLabel(t)
      : 'Archive once the task has ended';
  return `<div class="row-actions">
  <button type="button" data-action="pin" data-key="${k}" title="${pinHint}" aria-label="${pinLabel(t.key)} · ${name}" aria-pressed="${pin}" ${group ? 'disabled' : ''}>${ic('pin', 16)}</button>
  <button type="button" data-action="archive" data-key="${k}" title="${archiveHint}" aria-label="${archiveLabel(t)} · ${name}" ${canArchive ? '' : 'disabled'}>${ic('archive', 16)}</button>
 </div>`;
}
function row(t) {
  const k = esc(t.key),
    type = stateOf(t),
    project = esc(t.raw.project || 'Unassigned');
  return `<div class="cols row" data-row="${k}">
 <div class="task"><button class="open-name" data-action="details" aria-haspopup="dialog" data-key="${k}" title="${esc(t.name)}"><span class="ellipsis">${esc(t.name)}</span></button><span class="meta ellipsis" title="${project}">${project}</span></div>
 ${taskPlatforms(t)}
 <div class="tag">${stateTag(type)}</div>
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
  if (screen === 'overview') replacePreserving('projects', projectList());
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
  const warning = fault || configWarning || (lost.length ? 'Stale data · ' + lost.join(', ') : '');
  $('warning').hidden = !warning;
  $('warning').innerHTML = ic('info', 17) + '<div>' + esc(warning) + '</div>';
  const devices = new Set(systems.map((item) => item.device));
  if (deviceFilter && !devices.has(deviceFilter)) deviceFilter = '';
  const list = visibleTasks(),
    counts = { all: list.length };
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
  replacePreserving(
    'tabs',
    keys
      .map(
        (k) =>
          `<button data-action="status" data-tab="${k}" aria-pressed="${tab === k}" class="tab ${k === tab ? 'on' : ''} ${k === 'failed' && counts[k] ? 'problem' : ''}">${labels[k]} <span class="num">${counts[k] || 0}</span></button>`,
      )
      .join(''),
  );
  for (const button of $('deviceFilters').children) {
    button.hidden = !devices.has(button.dataset.device);
    button.setAttribute('aria-pressed', String(button.dataset.device === deviceFilter));
  }
  const visible = sortedTasks(list),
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
  if (screen === 'assets' && !liveLoading) loadAssets();
  if (screen === 'doc' && !liveLoading) loadDocs();
  if ($('pane').open) $('pane').close();
  clearAll();
  render();
  window.scrollTo(0, 0);
}
function schedule() {
  clearTimeout(timer);
  if (pageSeconds) timer = setTimeout(() => refresh(false), pageSeconds * 1000);
}
async function refresh(user) {
  if (busy) return;
  busy = true;
  $('refresh').disabled = true;
  if (user) {
    const el = $('refresh').querySelector('svg');
    el.classList.remove('spin');
    void el.offsetWidth;
    el.classList.add('spin');
  }
  try {
    await pollLive(user);
    if (!fault) lastScan = Date.now();
    render();
    if (
      user &&
      !fault &&
      !(screen === 'assets' && assetView.problem) &&
      !(screen === 'doc' && docView.error)
    )
      toast('Refreshed · ' + time(lastScan));
  } finally {
    busy = false;
    $('refresh').disabled = false;
    schedule();
  }
}
