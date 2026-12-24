const service = 'http://127.0.0.1:<!--PORT-->';
const isServed = location.protocol === 'http:' && location.hostname === '127.0.0.1';
let apiToken = '',
  resources = [],
  resourceNames = new Map(),
  resourceSelect = null,
  liveLoading = false;
const average = (arr) => {
  const a = arr.filter(Number.isFinite);
  return a.length ? Math.round(a.reduce((s, n) => s + n, 0) / a.length) : null;
};
const pct = (n) => (Number.isFinite(n) ? Math.round(n) + '%' : '—');
const portion = (x, y) => (x != null && y ? Math.min(100, (100 * x) / y) : null);
const isSSH = (h) => !['bjmu', 'local'].includes(h);
const glyphByHost = (h) => (h === 'bjmu' ? 'server' : h === 'local' ? 'monitor' : 'chip');
let display = {},
  configWarning = '';
const uiLabel = (key, fallback) => display.labels?.[key] || fallback;
function taskTitle(name, project) {
  const title = (name || '').trim(),
    i = title.indexOf('·');
  if (i > 0 && title.slice(0, i).trim() === project) return title.slice(i + 1).trim() || title;
  return title;
}
function taskName(id, name, project) {
  const alias = Object.hasOwn(display.taskNames || {}, id) && display.taskNames[id];
  return taskTitle(alias || name, project);
}
const displayEntry = (kind, key) => (Object.hasOwn(display[kind] || {}, key) ? display[kind][key] : {});
const platformName = (id) => displayEntry('platforms', id).name || id;
const hostName = (id) => (isSSH(id) ? displayEntry('servers', id).name || id : platformName(id));
function systemFor(id) {
  const device = isSSH(id) ? 'ssh' : id;
  return {
    id,
    name: hostName(id),
    device,
    icon: { local: 'laptop', bjmu: 'server', ssh: 'ssh' }[device],
  };
}
function liveHeader() {
  const worktop = uiLabel('worktop', 'Worktop'),
    resourcesTitle = uiLabel('resources', 'Resources');
  $('worktopLabel').textContent = worktop;
  $('resourcesLabel').textContent = resourcesTitle;
  $('assetsLabel').textContent = uiLabel('assets', 'Assets');
  $('docLabel').textContent = uiLabel('doc', 'Doc');
  document.title = 'Coding Panel · ' + $('nav-' + screen).innerText.trim();
  const refreshTitle = 'Refresh panel and retry offline sources';
  $('refresh').title = refreshTitle;
  $('refresh').setAttribute('aria-label', refreshTitle);
  const folder = $('openProject');
  const chosen = screen === 'overview' ? projectFilter : screen === 'doc' ? docView.project : '';
  const folders = screen === 'doc' ? docView.groups || [] : projects;
  const project = chosen ? folders.find((p) => p.id === chosen) : null;
  folder.title = project ? 'Open project folder · ' + project.name : 'Open project folder';
  folder.setAttribute('aria-label', folder.title);
  folder.dataset.project = project?.id || '';
  $('clock').textContent = lastScan ? 'Updated ' + time(lastScan) : '';
  $('clock').title = 'Last page refresh. Resource timestamps show when each host was sampled.';
}
function eventText(e, unit) {
  const v = e.changes;
  const a = [
    labels[e.status],
    v.project,
    v.stage,
    v.current != null && !stageUnit(v.unit || unit)
      ? fmt(v.current, 2) + (v.total ? '/' + v.total : '') + ' ' + (v.unit || '')
      : '',
    v.note,
    v.reason,
  ];
  if (v.eta_at) a.push('ETA ' + date(v.eta_at * 1000));
  if (v.pinned != null && !v.name) a.push(v.pinned ? 'Pinned' : 'Unpinned');
  if (v.archived != null && !v.name) a.push(v.archived ? 'Archived' : 'Restored');
  return date(e.at * 1000) + '  ' + e.actor + '  ' + a.filter(Boolean).join(' · ');
}
// Navigation renders the last samples before fetching. Discard inactive views
// too, so a slow or failed refresh cannot bring back a disabled cluster.
function clearClusterViews() {
  for (const view of ['overview', 'resources', 'assets']) snapshots.delete(view);
  resources = [];
  resourceNames.clear();
  assetView.items = null;
  projects = [];
  systems = [];
  summaries = [];
  items = [];
  reportTasks = [];
  if (deviceFilter === 'bjmu') deviceFilter = '';
  if (resourceSelect === 'bjmu') resourceSelect = null;
}
function acceptSnapshot(doc, manual = false) {
  if (display.platforms?.bjmu?.enabled && doc.display?.platforms?.bjmu?.enabled === false)
    clearClusterViews();
  display = doc.display || {};
  pageSeconds = display.pageRefreshSeconds ?? 5;
  configWarning = doc.config_warning || '';
  apiToken = doc.token;
  fault = '';
  if (screen === 'assets') {
    assetView.items = doc.assets;
    const ids = new Set(doc.assets.map((a) => a.id));
    for (const id of assetView.open) if (!ids.has(id)) assetView.open.delete(id);
    return;
  }
  if (screen === 'doc') {
    docView.groups = doc.documents;
    if (manual) docView.reload++;
    return;
  }
  if (screen === 'resources') {
    resources = doc.resources;
    resourceNames = new Map(doc.tasks.map((t) => [t.id, taskName(t.id, t.name, t.project)]));
    return;
  }
  projects = doc.projects || [];
  projectRoot = doc.project_root || '';
  archivedProjects = new Set(projects.filter((p) => p.archived).map((p) => p.id));
  const available = doc.tasks.filter((t) => !archivedProjects.has(t.project_id));
  const hosts = doc.resources;
  systems = hosts.map((r) => systemFor(r.host));
  for (const t of available)
    if (!systems.some((s) => s.id === t.platform)) systems.push(systemFor(t.platform));
  summaries = systems.map((s, i) => ({
    ts: hosts[i]?.sampled * 1000,
    off: hosts[i] && !hosts[i].online && !hosts[i].loading,
    absent: !hosts[i],
  }));
  pinned = new Set();
  archived = new Set();
  items = available.map((t) => {
    const p = systems.findIndex((s) => t.platform === s.id);
    const elapsed =
      (t.elapsed_s || 0) + (t.status === 'running' ? Math.max(0, doc.now - t.elapsed_at) : 0);
    const issue = taskIssue(t, summaries[p], systems[p].name, doc.now);
    const off = !!issue;
    if (t.pinned) pinned.add(t.id);
    if (t.archived) archived.add(t.id);
    return {
      p,
      id: t.id,
      key: t.id,
      name: taskName(t.id, t.name, t.project),
      status: t.status,
      ref: t.ref,
      raw: t,
      asOf: doc.now,
      elapsed: off ? t.elapsed_s : elapsed,
      lastEventAt: t.events.at(-1)?.at ?? t.created ?? 0,
      ended: t.ended ? t.ended * 1000 : null,
      expiredAt: lastExpiredEstimate(t),
      issue,
      off,
      desc: t.stage || t.detail,
      note: [t.reason, t.note].filter(Boolean).join(' · '),
      logs: t.events.map((e) => eventText(e, t.unit)),
    };
  });
  assembleReports(doc.reports, doc.now);
}
// Each screen has an independent base. Never edit cached rows to show a local error.
const snapshots = new Map();
function mergeSnapshot(base, response) {
  if (response.snapshot) return response.snapshot;
  if (!base || response.base !== base.revision) throw Error('Snapshot base changed');
  const doc = { ...base.doc, ...response.fields };
  for (const [name, patch] of Object.entries(response.changes)) {
    const key = name === 'resources' ? 'host' : 'id';
    const rows = new Map(doc[name].map((item) => [item[key], item]));
    for (const item of patch.items) rows.set(item[key], item);
    doc[name] = patch.order ? patch.order.map((id) => rows.get(id)) : [...rows.values()];
    if (doc[name].some((item) => !item)) throw Error('Incomplete snapshot');
  }
  return doc;
}
// An older automatic refresh must not undo the state returned after a Worktop action.
let snapshotRequest = 0;
async function pollLive(manual = false) {
  const request = ++snapshotRequest;
  const view = screen;
  const base = snapshots.get(view);
  const headers = { 'X-Panel-View': view };
  if (base?.revision) headers['X-Panel-Since'] = base.revision;
  try {
    const res = await fetch('/api/snapshot', {
      headers,
      cache: 'no-store',
      signal: AbortSignal.timeout(8000),
    });
    if (!res.ok) throw Error();
    const response = await res.json();
    if (request !== snapshotRequest || view !== screen) return false;
    const doc = mergeSnapshot(base, response);
    if (doc.service !== 'Coding Panel') throw Error();
    acceptSnapshot(doc, manual);
    snapshots.set(view, { revision: response.revision, doc });
    lastScan = Date.now();
  } catch {
    if (request !== snapshotRequest || view !== screen) return false;
    snapshots.delete(view);
    fault = 'Monitoring service offline';
    for (const t of [...items, ...reportTasks]) if (!finished(t)) t.off = true;
    resources = resources.map((r) => ({
      ...r,
      online: false,
      loading: false,
      error: 'Service disconnected',
    }));
  }
  liveLoading = false;
  return true;
}
async function postAction(body) {
  const response = await fetch('/api/actions', {
    method: 'POST',
    headers: { 'X-Panel': apiToken, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(5000),
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || 'The service restarted. Refresh and try again.');
  return data;
}
async function mutate(body) {
  if (!apiToken) {
    toast('Connecting to the local service. Try again shortly.');
    return;
  }
  try {
    await postAction(body);
    if (body.action === 'openProject' || body.action === 'openConfig') return;
    if (body.action !== 'pin' && $('pane').open) $('pane').close();
    await pollLive();
    render();
    if (body.action === 'archiveProject' || body.action === 'deleteProject') {
      $('projects').querySelector('[data-action="project"][aria-pressed="true"]')?.focus({
        preventScroll: true,
      });
    }
    toast(
      {
        archiveProject: body.value ? 'Project archived' : 'Project restored',
        deleteProject: 'Project moved to trash',
        deleteTask: 'Task deleted',
        pin: body.value ? 'Task pinned' : 'Task unpinned',
        archive: body.value ? 'Task archived' : 'Task restored',
      }[body.action],
    );
  } catch (e) {
    toast(e.message || 'Could not save changes. Refresh and try again.');
  }
}
