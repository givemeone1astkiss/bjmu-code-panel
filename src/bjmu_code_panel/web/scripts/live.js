const service = 'http://127.0.0.1:<!--PORT-->';
const isServed = location.protocol === 'http:' && location.hostname === '127.0.0.1';
let apiToken = '',
  resources = [],
  resourceSelect = 'bjmu',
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
  const refreshTitle = screen === 'assets' ? 'Refresh assets' : 'Refresh now';
  $('refresh').title = refreshTitle;
  $('refresh').setAttribute('aria-label', refreshTitle);
  const folder = $('openProject');
  const chosen = screen === 'overview' ? projectFilter : screen === 'doc' ? docView.project : '';
  const project = chosen ? projects.find((p) => p.id === chosen) : null;
  folder.title = project ? 'Open project folder · ' + project.name : 'Open project folder';
  folder.setAttribute('aria-label', folder.title);
  folder.dataset.project = project?.id || '';
  $('clock').textContent = lastScan ? 'Updated ' + time(lastScan) : '';
}
function startLive() {
  liveLoading = true;
  navigate();
  refresh(false);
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
function acceptSnapshot(doc) {
  display = doc.display || {};
  pageSeconds = display.pageRefreshSeconds ?? 5;
  configWarning = doc.config_warning || '';
  resources = doc.resources;
  projects = doc.projects || [];
  projectRoot = doc.project_root || '';
  archivedProjects = new Set(projects.filter((p) => p.archived).map((p) => p.id));
  apiToken = doc.token;
  systems = resources.map((r) => systemFor(r.host));
  for (const t of doc.tasks)
    if (!systems.some((s) => s.id === t.platform)) systems.push(systemFor(t.platform));
  summaries = systems.map((s, i) => ({
    ts: resources[i]?.sampled * 1000,
    off: resources[i] && !resources[i].online && !resources[i].loading,
    absent: !resources[i],
  }));
  pinned = new Set();
  archived = new Set();
  const samples = new Map();
  items = doc.tasks.map((t) => {
    const p = systems.findIndex((s) => t.platform === s.id);
    const elapsed =
      (t.elapsed_s || 0) + (t.status === 'running' ? Math.max(0, doc.now - t.elapsed_at) : 0);
    const stale =
      t.slurm || t.watch_pid
        ? !!(summaries[p].off || summaries[p].absent)
        : doc.now - t.updated > (t.heartbeat_s || 300);
    const off = stale && !finished(t);
    const speed = doc.now - (t.progress_at || 0) < 300 ? t.rate_per_s : null;
    if (t.pinned) pinned.add(t.id);
    if (t.archived) archived.add(t.id);
    samples.set(
      t.id,
      t.samples.filter((s) => Number.isFinite(s[2])).map((s) => ({ ts: s[0] * 1000, val: s[2] })),
    );
    return {
      p,
      id: t.id,
      key: t.id,
      name: taskName(t.id, t.name, t.project),
      status: t.status,
      ref: t.ref,
      raw: t,
      unit: t.unit,
      current: t.current,
      total: t.total,
      asOf: doc.now,
      elapsed: off ? t.elapsed_s : elapsed,
      rate: speed,
      lastEventAt: t.events.at(-1)?.at ?? t.created ?? 0,
      ended: t.ended ? t.ended * 1000 : null,
      off,
      desc: t.stage || t.detail,
      note: [t.reason, t.note].filter(Boolean).join(' · '),
      logs: t.events.map((e) => eventText(e, t.unit)),
    };
  });
  snapshots = samples;
  fault = '';
  assembleReports(doc.reports, doc.now);
}
async function pollLive(manual = false) {
  try {
    const res = await fetch('/api/snapshot', { cache: 'no-store', signal: AbortSignal.timeout(8000) });
    if (!res.ok) throw Error();
    const doc = await res.json();
    if (doc.service !== 'Coding Panel') throw Error();
    acceptSnapshot(doc);
    if (screen === 'assets' && (manual || assetView.revision !== doc.asset_revision)) await loadAssets();
    if (screen === 'doc') await loadDocs(manual);
  } catch {
    fault = 'Monitoring service offline';
    for (const t of [...items, ...reportTasks]) if (!finished(t)) t.off = true;
    for (const r of resources) {
      r.online = false;
      r.loading = false;
      r.error = 'Service disconnected';
    }
  } finally {
    liveLoading = false;
  }
}
async function mutate(body) {
  if (!apiToken) {
    toast('Connecting to the local service. Try again shortly.');
    return;
  }
  try {
    const r = await fetch('/api/actions', {
      method: 'POST',
      headers: { 'X-Panel': apiToken, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(5000),
    });
    const data = await r.json();
    if (!r.ok) throw Error(data.error || 'The service restarted. Refresh and try again.');
    if (body.action === 'openProject' || body.action === 'openConfig') return;
    if (body.action === 'archiveProject') {
      archivesOpen = true;
      if (body.value && projectFilter === body.project) projectFilter = '';
      await pollLive();
      render();
      toast(body.value ? 'Project archived' : 'Project restored');
      $('projects')
        .querySelector('[data-action="archiveProject"][data-key="' + CSS.escape(body.project) + '"]')
        ?.focus({ preventScroll: true });
      return;
    }
    if (body.action !== 'pin' && $('pane').open) $('pane').close();
    await pollLive();
    render();
    toast(
      {
        pin: body.value ? 'Task pinned' : 'Task unpinned',
        archive: body.value ? 'Task archived' : 'Task restored',
      }[body.action],
    );
  } catch (e) {
    toast(e.message || 'Could not save changes. Refresh and try again.');
  }
}
