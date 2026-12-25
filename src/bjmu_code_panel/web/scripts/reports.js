// Combined reports reference real jobs. Detail links and logs keep using the original records.
let reportTasks = [],
  groupedIds = new Set();
const sourcesOf = (t) => t.members || [t];
const sourceText = (t) =>
  sourcesOf(t)
    .map((m) =>
      [m.name, m.id, m.ref, m.raw.project, m.raw.description, systems[m.p].name, systems[m.p].id].join(
        ' ',
      ),
    )
    .join(' ');
function assembleReports(reports, now) {
  const byId = new Map(items.map((t) => [t.id, t]));
  reportTasks = [];
  groupedIds = new Set();
  for (const report of reports || []) {
    const members = report.members.map((id) => byId.get(id)).filter(Boolean);
    if (members.length < 2) continue;
    const key = 'report:' + report.id;
    const pending = members.filter((m) => !finished(m));
    const status = ['unknown', 'running', 'queued', 'failed', 'cancelled', 'done'].find((s) =>
      members.some((m) => m.status === s),
    );
    const complete = !pending.length;
    const ended =
      complete && members.every((m) => Number.isFinite(m.ended))
        ? Math.max(...members.map((m) => m.ended))
        : null;
    const lastEventAt = Math.max(...members.map((m) => m.lastEventAt));
    const starts = members.map((m) => m.raw.started).filter(Number.isFinite);
    const started = starts.length ? Math.min(...starts) : null;
    const elapsed = started != null ? Math.max(0, (ended ? ended / 1000 : now) - started) : 0;
    const estimates = members.map((m) => m.raw.etd_at);
    const project = [...new Set(members.map((m) => m.raw.project).filter(Boolean))].join(' / ');
    const raw = {
      ...report,
      project,
      started,
      etd_at: !started && estimates.every(Number.isFinite) ? Math.min(...estimates) : null,
      owner: members.length + ' tasks',
      eta_at:
        pending.length && pending.every((m) => eta(m, now) != null)
          ? Math.max(...pending.map((m) => m.raw.eta_at))
          : null,
    };
    const issues = members.filter((m) => m.status === 'failed' || m.status === 'cancelled');
    const logs = members
      .flatMap((m) =>
        m.raw.events.map((e) => ({ at: e.at, text: m.name + ' · ' + eventText(e, m.raw.unit) })),
      )
      .sort((a, b) => a.at - b.at)
      .slice(-20)
      .map((e) => e.text);
    const task = {
      key,
      id: report.id,
      name: taskTitle(report.name, project),
      raw,
      members,
      p: members[0].p,
      status,
      asOf: now,
      elapsed,
      ended,
      lastEventAt,
      off: pending.some((m) => m.off),
      desc: issues.length ? issues.length + ' unsuccessful' : '',
      note: issues.map((m) => m.name + ' · ' + labels[m.status]).join(' · '),
      logs,
    };
    for (const m of members) groupedIds.add(m.key);
    if (members.some((m) => pinned.has(m.key))) pinned.add(key);
    reportTasks.push(task);
  }
}
function deviceLabel(id) {
  const name = hostName(id);
  return isSSH(id) && name !== id ? name + ' · ' + id : name;
}
const cny = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const preciseCny = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 4 });
function amountCny(value, precise = false) {
  if (!Number.isFinite(value)) return '—';
  const formatter = precise || (value > 0 && value < 0.01) ? preciseCny : cny;
  return '¥' + formatter.format(value);
}
function executionCost(row, complete) {
  const value = complete ? row.cost_cny : row.budget_cny;
  const hint = `${complete ? 'Cost' : 'Budget'} ${amountCny(value, true)}`;
  return `<b role="cell" data-label="Budget / Cost" title="${hint}" aria-label="${hint}">${amountCny(value)}</b>`;
}
function executionInfo(t) {
  const complete = t.raw.finished ?? finished(t);
  const rows = t.raw.execution?.length
    ? t.raw.execution
    : [{ device: t.raw.platform, type: t.raw.compute_type, gpus: [] }];
  const withGPU = rows.some((row) => row.type === 'GPU');
  const columns = ['Device', 'Type', ...(withGPU ? ['GPUs'] : []), 'Budget / Cost'];
  const header = columns.map((label) => `<span role="columnheader">${label}</span>`).join('');
  const format = (card) =>
    [card.model, card.count == null ? '—' : fmt(card.count)].filter(Boolean).join(' × ');
  const devices = rows.map((row) => {
    const cards = (row.gpus || []).map((g) => esc(format(g))).join('<br>');
    return `<div class="device-line" role="row">
      <b role="cell" data-label="Device">${esc(deviceLabel(row.device))}</b>
      <b role="cell" data-label="Type">${esc(row.type || '—')}</b>
      ${withGPU ? `<b role="cell" data-label="GPUs">${cards || '—'}</b>` : ''}
      ${executionCost(rows.length === 1 ? { ...t.raw, ...row } : row, row.finished ?? complete)}
    </div>`;
  });
  return `<div class="execution${withGPU ? ' with-gpu' : ''}" role="table" aria-label="Compute resources">
  <div class="device-line device-head" role="row">${header}</div>
  ${devices.join('')}
  ${rows.length > 1 ? `<div class="device-line device-total" role="row">
    <span role="rowheader" aria-colspan="${columns.length - 1}">Total</span>${executionCost(t.raw, complete)}
  </div>` : ''}
 </div>`;
}
