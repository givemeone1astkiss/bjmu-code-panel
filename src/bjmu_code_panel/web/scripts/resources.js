function usage(label, sub, percent) {
  return `<div class="usage"><div class="hpair"><span>${label}</span><b>${sub}</b></div><div class="track"><div class="fill" style="width:${Math.min(100, Math.max(0, Number(percent) || 0))}%"></div></div></div>`;
}
function memlabel(x, y) {
  return x != null && y ? fmt(x) + ' / ' + fmt(y) + ' GiB' : '—';
}

function tableMeter(kind, label, value, percent) {
  const valid = Number.isFinite(percent);
  const width = valid ? Math.max(0, Math.min(100, percent)) : null;
  const track = valid
    ? `<span class="track" role="progressbar" aria-label="${label}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${width.toFixed(2)}" aria-valuetext="${esc(value)}"><span class="fill" style="width:${width}%"></span></span>`
    : '';
  return `<span ${kind === 'summary-meter' ? '' : 'role="cell" '}class="table-meter ${kind}"><span class="meter-label">${label}</span><span class="meter-value">${valid ? esc(value) : '—'}</span>${track}</span>`;
}
function tableHeadings(rowClass, labels) {
  return `<div class="${rowClass} titles" role="row">${labels.map((label) => `<span role="columnheader">${label}</span>`).join('')}</div>`;
}
function taskCells(tasks, owners, sampled, kind) {
  // Keep the task's own account, even if one account runs several processes.
  const rows = [...(tasks || [])];
  const shown = new Set(rows.map((run) => run.user || 'Invisible'));
  for (const user of new Set(owners || [])) if (!shown.has(user)) rows.push({ user });
  if (!rows.length) rows.push({ user: owners == null ? 'Invisible' : '—' });
  const users = [],
    names = [],
    times = [];
  for (const run of rows) {
    const id = run.job ? 'slurm-' + run.job : run.task_id;
    const ref = run.job ? 'Job ' + run.job : run.pid ? 'PID ' + run.pid : '';
    const label = (id && resourceNames.get(id)) || run.name || ref || '—';
    const title = [label, run.user, ref].filter(Boolean).join(' · ');
    users.push(`<span title="${esc(run.user || 'Invisible')}">${ownerName(run.user || null)}</span>`);
    names.push(`<span title="${esc(title)}">${esc(label)}</span>`);
    const valid = Number.isFinite(run.elapsed) && run.elapsed >= 0;
    const since = (run.sampled || sampled) - run.elapsed;
    times.push(
      `<span title="${esc(title)}"${valid && Number.isFinite(since) ? ` data-since="${since}"` : ''}>${valid ? dur(run.elapsed) : '—'}</span>`,
    );
  }
  return `<div class="run-grid" role="presentation" style="--lines:${rows.length}">
  <div role="cell" class="${kind === 'gpu' ? 'gpu-owners' : 'node-users'}" data-label="Users">${users.join('')}</div>
  <div role="cell" class="${kind}-task" data-label="Task">${names.join('')}</div>
  <div role="cell" class="${kind}-time run-time" data-label="Time">${times.join('')}</div>
 </div>`;
}
// Elapsed time advances locally between samples. No extra server requests.
function tickTaskTimes() {
  if (screen !== 'resources' || document.hidden || fault) return;
  const now = Date.now() / 1000;
  for (const el of document.querySelectorAll('#resourceSummary [data-retry]')) {
    if (Number(el.dataset.retry) <= now) {
      el.textContent = 'Retrying…';
      delete el.dataset.retry;
    }
  }
  if (!pageSeconds) return;
  for (const el of document.querySelectorAll('#resources .hardware:not(.lost) .run-time [data-since]')) {
    el.textContent = dur(Math.max(0, Math.floor(now - Number(el.dataset.since))));
  }
}
setInterval(tickTaskTimes, 1000);
function gpuRows(r) {
  if (!r.gpu?.length) return '';
  const headings = ['Device', 'Model', 'Users', 'Task', 'Time', 'GPU Util.', 'VRAM'];
  return `<div class="gpu-list" role="table" aria-label="GPU details">${tableHeadings('gpu-row', headings)}
 ${r.gpu
   .map((g) => {
     const model = (g.name || '').replace(/^NVIDIA (?:GeForce )?/, '') || '—';
     const memory = g.used != null && g.total > 0 ? memlabel(g.used / 1024, g.total / 1024) : '—';
     return `<div class="gpu-row" role="row">
   <span role="rowheader" class="gpu-id">GPU ${esc(g.index)}</span>
   <span role="cell" class="gpu-model" title="${esc(g.name)}">${esc(model)}</span>
   ${taskCells(
     g.tasks,
     g.owners?.map((o) => o.name),
     r.sampled,
     'gpu',
   )}
   ${tableMeter('compute', 'GPU Util.', pct(g.load), g.load)}
   ${tableMeter('vram', 'VRAM', memory, portion(g.used, g.total))}
  </div>`;
   })
   .join('')}</div>`;
}
function cpuRows(n) {
  const measured = n.login || n.host === 'local';
  const labels = ['Device', 'Users', 'Task', 'Time'];
  let metrics = '';
  if (measured) {
    labels.push('CPU Util', 'RAM');
    metrics =
      tableMeter('compute', 'CPU Util', pct(n.cpu), n.cpu) +
      `<span role="cell" class="cpu-memory"><span class="meter-label">RAM</span>${memlabel(n.mem_used, n.memory)}</span>`;
  }
  return `<div class="node-list${measured ? '' : ' compute-only'}" role="table" aria-label="CPU details">${tableHeadings('node-row', labels)}
 <div class="node-row" role="row"><b role="rowheader">${n.cores ? esc(n.cores) + ' CPU' : 'CPU'}</b>
 ${taskCells(n.tasks, n.users, n.sampled, 'node')}
 ${metrics}</div></div>`;
}
function serverStats(r) {
  const g = r.gpu || [],
    mean = average(g.map((x) => x.load));
  const gpu = usage(g.length ? 'Avg. GPU' : 'No GPU data', pct(mean), mean);
  const cpu = usage('CPU Util', pct(r.cpu), r.cpu);
  const ram = usage('RAM', memlabel(r.mem_used, r.memory), portion(r.mem_used, r.memory));
  const disk = usage('Disk', pct(portion(r.disk_used, r.disk)), portion(r.disk_used, r.disk));
  const tasks = r.host === 'local' && r.cpu_tasks?.length ? r.cpu_tasks : null;
  const localCPU = tasks ? cpuRows({ ...r, tasks, users: tasks.map((t) => t.user) }) : '';
  return `<div class="meters">${gpu + cpu + ram + disk}</div>${gpuRows(r)}${localCPU}`;
}
function nodeStats(node) {
  return node.gpu.length ? gpuRows(node) : cpuRows(node);
}
function unavailable(n) {
  return n && /DOWN|DRAIN|FAIL|MAINT|NO_RESPOND|UNKNOWN/.test(n.state);
}
function configNote(note) {
  return note ? `<span class="sub config-note">${esc(note)}</span>` : '';
}
function resourceDetail(r, node) {
  const host = node || r,
    id = node?.name || r.host;
  const meta = node ? nodeLabels(node) : isSSH(id) ? displayEntry('servers', id) : {};
  const name = node ? meta.name : hostName(id),
    alias = meta.alias;
  const flag = node
    ? node.issue || (unavailable(node) ? 'Unavailable' : 'Online')
    : r.loading ? 'Loading' : !r.online ? 'Stale' : 'Online';
  const hint = resourceHelp[flag] + (host.sampled ? ' Last sample ' + date(host.sampled * 1000) : '');
  const content = host.sampled
    ? node
      ? nodeStats(node)
      : serverStats(r)
    : flag === 'Loading'
      ? '<div class="blank">Waiting for data</div>'
      : '';
  return `<article class="sheet hardware${flag === 'Online' ? '' : ' lost'}" data-node="${esc(node?.name || r.host)}" aria-label="${esc(name === '-' ? alias : [name, alias].filter(Boolean).join(' '))}">
 <div class="machine-name">${ic(glyphByHost(r.host), 21)}<h2 title="${esc(id)}">${esc(name)}</h2>${alias ? `<span class="alias">${esc(alias)}</span>` : ''}${configNote(meta.note)}<span class="online" title="${esc(hint)}"><i class="dot${flag === 'Retrying' ? ' retrying' : ''}"></i>${flag}</span></div>
 ${content}</article>`;
}
function retryMessage(item) {
  const retry = item.retry;
  const label = retry > Date.now() / 1000 ? 'Retry at ' + time(retry * 1000) : 'Retrying…';
  return esc(item.error) + (retry ? ` · <span data-retry="${esc(retry)}">${label}</span>` : '');
}
function resourceNotice(r) {
  if (!r || fault) return '';
  const messages = [];
  if (r.error) messages.push((r.failures >= 2 ? 'Offline · ' : '') + retryMessage(r));
  for (const item of Object.values(r.login_errors || {})) messages.push(retryMessage(item));
  if (!messages.length) return '';
  const [first, ...more] = messages;
  const content = more.length
    ? `<details><summary>${first} · +${more.length} more</summary>${more.map((msg) => `<div>${msg}</div>`).join('')}</details>`
    : `<span>${first}</span>`;
  return `<div class="notice">${ic('alert', 16)}${content}</div>`;
}
function clusterView(r) {
  if (!r) return {};
  const groups = partitionGroups(r);
  const current = groups.find((g) => g.id === resourceFocus.bjmu) || groups[0];
  const panel = clusterPanel(r) + resourceNotice(r);
  if (!current)
    return { summary: panel + (r.error ? '' : '<div class="sheet blank">Waiting for nodes</div>') };
  resourceFocus.bjmu = current.id;
  return {
    summary: panel + compactStats(groups.map((g) => partitionRow(g, r)), true),
    label: (displayEntry('partitions', current.id).name || current.id) + ' nodes',
    details: current.nodes.map((node) => resourceDetail(r, node)).join(''),
  };
}
function hostView(key) {
  const group = resources.filter((r) => (key === 'ssh' ? isSSH(r.host) : r.host === 'local'));
  const current = group.find((r) => r.host === resourceFocus[key]) || group[0];
  if (!current) return {};
  resourceFocus[key] = current.host;
  return {
    summary: (key === 'ssh' ? compactStats(group.map(sshRow)) : '') + resourceNotice(current),
    label: hostName(current.host),
    details: resourceDetail(current),
  };
}
function renderResources() {
  const groups = [...new Set(resources.map((r) => (isSSH(r.host) ? 'ssh' : r.host)))];
  if (groups.length && !groups.includes(resourceSelect)) resourceSelect = groups[0];
  const key = resourceSelect,
    warning = fault || configWarning;
  const head = `<div class="resource-bar"><div class="res-tabs" role="group" aria-label="Platforms">${groups.map((k) => `<button class="choice" data-action="sourceTab" data-host="${k}" aria-pressed="${key === k}"><span>${esc(platformName(k))}</span></button>`).join('')}</div>
 ${configNote(displayEntry('platforms', key).note)}
 </div>`;
  const { summary, details, label } = liveLoading
    ? { summary: '<div class="boot">Loading</div>' }
    : key === 'bjmu'
      ? clusterView(resources.find((r) => r.host === key))
      : hostView(key);
  const expanded = $('resourceSummary').querySelector('.notice details[open]');
  replacePreserving(
    'resourceSummary',
    head +
      (warning ? `<div class="notice" role="status">${esc(warning)}</div>` : '') +
      (summary || (!details && !fault ? '<div class="blank">No resources</div>' : '')),
  );
  const notice = $('resourceSummary').querySelector('.notice details');
  if (expanded && notice) notice.open = true;
  // A new reading from another server must not replace the selected device's table.
  const list = $('machineDetails');
  list.hidden = !details;
  list.setAttribute('aria-label', label || 'Device details');
  replacePreserving('machineDetails', details || '');
  tickTaskTimes();
}
