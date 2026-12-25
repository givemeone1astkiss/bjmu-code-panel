let systems = [];
// Keep the Worktop filters in this order, even when a status has no matches.
const labels = {
  all: 'Active',
  running: 'Running',
  queued: 'Queued',
  failed: 'Failed',
  done: 'Done',
  unknown: 'Unknown',
  lost: 'Stale',
  cancelled: 'Canceled',
  archived: 'Archived',
};
const statusHelp = {
  all: 'All unarchived tasks in active projects, including finished tasks.',
  running: 'Work is in progress.',
  queued: 'Waiting to start or resume.',
  failed: 'Execution ended with an error.',
  done: 'Execution completed successfully.',
  cancelled: 'Execution was canceled before completion.',
  unknown: 'The current task state could not be confirmed.',
  lost: 'The task heartbeat expired or monitoring is unavailable.',
  archived: 'Archived tasks from active projects. Restore a task to view its details.',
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
const taskNow = (t) => (pageSeconds && !fault && !t.off ? Date.now() / 1000 : t.asOf);
// Manual runs use their own heartbeat. A watched process or job needs a working host probe.
function taskIssue(t, host, name, now) {
  if (finished(t)) return null;
  if (t.slurm || t.watch_pid) {
    if (host.absent) return { label: 'No data', icon: 'info', title: 'No monitor · ' + name };
    if (host.off) {
      const sampled = host.ts ? ' · Last sample ' + date(host.ts) : '';
      return { label: 'Offline', icon: 'off', title: 'Host offline · ' + name + sampled };
    }
  } else if (now - t.updated > (t.heartbeat_s || 300)) {
    return {
      label: 'Stale',
      icon: 'pulse',
      title: 'Task heartbeat expired · Last update ' + date(t.updated * 1000),
    };
  }
  return null;
}
function statusIssue(t) {
  if (!t?.off || finished(t)) return null;
  if (fault) return { label: 'Offline', icon: 'off', title: fault };
  if (!t.members) return t.issue;
  const affected = t.members.filter((m) => m.issue);
  if (!affected.length) return null;
  const first = affected[0].issue;
  const mixed = affected.some((m) => m.issue.label !== first.label);
  return {
    label: mixed ? 'Stale' : first.label,
    icon: mixed ? 'alert' : first.icon,
    title: affected.map((m) => m.name + ' · ' + m.issue.title).join('\n'),
  };
}
// A monitor drops an elapsed estimate on its next sample. Only label it expired
// when the journal confirms it passed. An explicit "unknown" remains unknown.
function lastExpiredEstimate(t) {
  const field = t.status === 'queued' ? 'etd_at' : 'eta_at';
  if (finished(t) || t[field] != null) return null;
  const changes = t.events.filter((e) => field in e.changes);
  const cleared = changes.at(-1);
  const previous = changes.at(-2)?.changes[field];
  if (
    !previous ||
    !['PID', 'Slurm'].includes(cleared.actor) ||
    cleared.status !== t.status ||
    cleared.changes[field] !== null ||
    previous > cleared.at ||
    t.eta_checked_at > cleared.at
  )
    return null;
  return previous;
}
const rateExpired = (raw, now) => raw.eta_source === 'rate' && now - raw.progress_at >= 300;
function estimateStatus(t, now) {
  if (t.status !== 'running' && t.status !== 'queued') return null;
  const queued = t.status === 'queued';
  let check = null;
  for (const m of sourcesOf(t)) {
    if (m.status !== t.status) continue;
    const raw = m.raw;
    const deadline = (queued ? raw.etd_at : raw.eta_at) ?? m.expiredAt;
    if (!Number.isFinite(deadline)) continue;
    const prefix = t.members ? m.name + ' · ' : '';
    if (deadline <= now)
      return {
        expired: true,
        title: prefix + (queued ? 'ETD' : 'ETA') + ' expired · ' + date(deadline * 1000),
      };
    if (queued) continue;
    if (rateExpired(raw, now))
      return {
        expired: true,
        title: prefix + 'ETA expired · Last sample ' + date(raw.progress_at * 1000),
      };
    const checked = raw.eta_checked_at;
    if (!checked) continue;
    // A future manual estimate stays valid even if a review is due.
    const review = now - checked > (raw.heartbeat_s || 300);
    if (!check || (review !== check.review ? review : checked < check.checked))
      check = { checked, prefix, review };
  }
  if (!check) return null;
  const label = check.review ? 'Review ETA · Last checked ' : 'Last checked ';
  return {
    review: check.review,
    title: check.prefix + label + date(check.checked * 1000),
  };
}
function eta(t, now = taskNow(t)) {
  if (t.status !== 'running' || t.off || !Number.isFinite(t.raw.eta_at)) return null;
  if (t.members?.some((m) => !finished(m) && eta(m, now) == null)) return null;
  if (rateExpired(t.raw, now)) return null;
  return t.raw.eta_at > now ? t.raw.eta_at - now : null;
}
// Both views measure time from the actual start. A queued estimate never advances the bar.
function taskTiming(t, now = taskNow(t)) {
  const remaining = eta(t, now),
    start = t.raw.started,
    expected = t.status === 'queued' && t.raw.etd_at > now ? t.raw.etd_at : null;
  const departure = start || expected;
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
  return {
    elapsed,
    departure: departure ? departure * 1000 : null,
    finish,
    remaining,
    progress,
    estimate: estimateStatus(t, now),
  };
}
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
  summaries = [];
function stateOf(t) {
  return t.off && !finished(t) ? 'lost' : t.status;
}
function visibleTasks(tasks, query) {
  return tasks.filter(
    (t) =>
      sourcesOf(t).some(
        (m) =>
          (!projectFilter || projectOf(m) === projectFilter) &&
          (!deviceFilter || systems[m.p].device === deviceFilter),
      ) &&
      (!query ||
        [t.name, t.raw.name, t.id, t.desc, t.raw.description, t.raw.detail, t.raw.reason, sourceText(t)]
          .join(' ')
          .toLowerCase()
          .includes(query)),
  );
}
function sortedTasks(list) {
  const filtered = list.filter((t) => tab === 'all' || tab === 'archived' || tab === stateOf(t));
  return filtered.sort(
    (a, b) =>
      (tab !== 'archived' && Number(pinned.has(b.key)) - Number(pinned.has(a.key))) ||
      b.lastEventAt - a.lastEventAt ||
      a.key.localeCompare(b.key),
  );
}
