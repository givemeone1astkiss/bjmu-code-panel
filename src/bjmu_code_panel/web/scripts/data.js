let systems = [];
const labels = {
  cancelled: 'Canceled',
  all: 'All',
  running: 'Running',
  queued: 'Queued',
  failed: 'Failed',
  done: 'Done',
  unknown: 'Unknown',
  lost: 'Stale',
};
const uid = (p, id) => p + '/' + id,
  pad = (i) => String(i).padStart(2, '0');
const time = (t) =>
  new Date(t).toLocaleTimeString('en-GB', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
const date = (t) => {
  const d = new Date(t);
  return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + time(t).slice(0, 5);
};
const dur = (n) =>
  n == null
    ? '—'
    : [Math.floor(n / 3600), Math.floor(n / 60) % 60, Math.floor(n % 60)].map(pad).join(':');
const fmt = (n, d = 1) => Number(n).toLocaleString('en-US', { maximumFractionDigits: d });
const finished = (t) => ['done', 'failed', 'cancelled'].includes(t.status);
const stageUnit = (unit) => /^(stages?|阶段)$/i.test((unit || '').trim());
const ratio = (t) =>
  t.total > 0 && t.current != null ? Math.min(100, (100 * t.current) / t.total) : null;
const taskNow = (t) => (pageSeconds && !fault && !t.off ? Date.now() / 1000 : t.asOf);
function eta(t, now = taskNow(t)) {
  if (t.status !== 'running' || t.off || !Number.isFinite(t.raw.eta_at)) return null;
  if (t.members?.some((m) => !finished(m) && eta(m, now) == null)) return null;
  if (t.raw.eta_source === 'rate' && now - t.raw.progress_at >= 300) return null;
  return t.raw.eta_at > now ? t.raw.eta_at - now : null;
}
// Worktop estimates wall-clock progress. Recorded work units stay in Task Details.
function taskTiming(t, now = taskNow(t)) {
  const remaining = eta(t, now),
    start = t.raw.started;
  const elapsed =
    t.status === 'queued' && !t.elapsed
      ? null
      : t.elapsed + (t.status === 'running' ? Math.max(0, now - t.asOf) : 0);
  const finish = finished(t) ? t.ended : remaining != null ? t.raw.eta_at * 1000 : null;
  let progress = null;
  if (t.status === 'done') progress = 100;
  else if (remaining != null && Number.isFinite(start) && start <= now) {
    const fraction = (now - start) / (t.raw.eta_at - start);
    progress = Math.min(99, Math.max(0, Math.round(fraction * 100)));
  }
  return { elapsed, finish, remaining, progress };
}
const qty = (t) =>
  t.current == null
    ? 'No progress reported'
    : fmt(t.current, 2) + (t.total ? ' / ' + fmt(t.total, 2) : '') + ' ' + t.unit;
let busy = false,
  fault = '',
  lastScan = 0;
let pageSeconds = 5,
  timer,
  screen = 'overview',
  deviceFilter = '',
  tab = 'all',
  dialogKey = null,
  focusOnClose;
let pinned = new Set(),
  archived = new Set(),
  items = [],
  summaries = [],
  snapshots = new Map();
function stateOf(t) {
  return t.off && !finished(t) ? 'lost' : t.status;
}
function visibleTasks() {
  return tasksForScreen().filter((t) =>
    sourcesOf(t).some(
      (m) =>
        (!projectFilter || projectOf(m) === projectFilter) &&
        (!deviceFilter || systems[m.p].device === deviceFilter),
    ),
  );
}
function sortedTasks(list) {
  const query = $('q').value.trim().toLowerCase();
  const filtered = list.filter(
    (t) =>
      (tab === 'all' || tab === stateOf(t)) &&
      (!query ||
        [t.name, t.raw.name, t.id, t.desc, t.raw.description, t.raw.detail, t.raw.reason, sourceText(t)]
          .join(' ')
          .toLowerCase()
          .includes(query)),
  );
  return filtered.sort(
    (a, b) =>
      Number(pinned.has(b.key)) - Number(pinned.has(a.key)) ||
      b.lastEventAt - a.lastEventAt ||
      a.key.localeCompare(b.key),
  );
}
