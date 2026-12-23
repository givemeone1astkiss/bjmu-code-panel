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
    const sameUnit = members.every(
      (m) => m.unit === members[0].unit && m.total > 0 && m.current != null,
    );
    const current = sameUnit
      ? members.reduce((sum, m) => sum + m.current, 0)
      : members.filter((m) => m.status === 'done').length;
    const total = sameUnit ? members.reduce((sum, m) => sum + m.total, 0) : members.length;
    const project = [...new Set(members.map((m) => m.raw.project).filter(Boolean))].join(' / ');
    const raw = {
      ...report,
      project,
      started,
      owner: members.length + ' tasks',
      eta_at:
        pending.length && pending.every((m) => eta(m, now) != null)
          ? Math.max(...pending.map((m) => m.raw.eta_at))
          : null,
    };
    const issues = members.filter((m) => m.status === 'failed' || m.status === 'cancelled');
    const logs = members
      .flatMap((m) =>
        m.raw.events.map((e) => ({ at: e.at, text: m.name + ' · ' + eventText(e, m.unit) })),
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
      current,
      total,
      unit: sameUnit ? members[0].unit : 'tasks',
      desc: issues.length ? issues.length + ' unsuccessful' : '',
      note: issues.map((m) => m.name + ' · ' + labels[m.status]).join(' · '),
      logs,
    };
    for (const m of members) groupedIds.add(m.key);
    if (members.some((m) => pinned.has(m.key))) pinned.add(key);
    reportTasks.push(task);
  }
}
function reportMembers(t) {
  if (!t.members) return '';
  return `<section class="detail-block"><h3>Tasks</h3>${t.members
    .map(
      (m) => `<div class="journal-task member">
  <button type="button" class="textbtn" data-action="details" data-key="${esc(m.key)}">${esc(m.name)}</button>
  <span class="sub">${esc(systems[m.p].name)}</span>${stateTag(stateOf(m))}</div>`,
    )
    .join('')}</section>`;
}
function deviceLabel(id) {
  const name = hostName(id);
  return isSSH(id) && name !== id ? name + ' · ' + id : name;
}
function executionInfo(t) {
  const rows = t.raw.execution || [{ device: t.raw.platform, type: t.raw.compute_type, gpus: [] }];
  const withGPU = rows.some((row) => row.type === 'GPU');
  const format = (card) =>
    [card.model, card.count == null ? '—' : fmt(card.count)].filter(Boolean).join(' × ');
  return `<div class="execution" role="table" aria-label="Compute resources">
  <div class="device-line" role="row"><span role="columnheader">Device</span><span role="columnheader">Type</span>${withGPU ? '<span role="columnheader">GPUs</span>' : ''}</div>
  ${rows
    .map(
      (row) => `<div class="device-line" role="row"><b role="cell">${esc(deviceLabel(row.device))}</b>
   <b role="cell">${esc(row.type || '—')}</b>${withGPU ? `<b role="cell">${row.gpus.map((g) => esc(format(g))).join('<br>')}</b>` : ''}</div>`,
    )
    .join('')}
 </div>`;
}
