function slurmIssue(r) {
  if (fault) return 'Stale';
  if (r.error && r.failures) return r.failures === 1 ? 'Retrying' : 'Offline';
  if (r.loading) return 'Loading';
  return !r.online || r.stale ? 'Stale' : '';
}
// Normalize both sources to the same GPU array used by SSH hosts.
// Slurm CPU/GPU allocations remain separate from the measured percentages.
function clusterNodes(r) {
  if (!r) return [];
  const config = display.cluster || {},
    logins = config.loginNodes || [];
  const byName = new Map(),
    issue = slurmIssue(r);
  for (const part of r.partitions || []) {
    for (const n of part.members || []) {
      if (!n.name) continue;
      if (!byName.has(n.name)) byName.set(n.name, { ...n, parts: [], sampled: r.sampled });
      const node = byName.get(n.name);
      if (!node.parts.includes(part.name)) node.parts.push(part.name);
      if (!node.model && node.gpus) node.model = displayEntry('partitions', part.name).gpuModel || '';
    }
  }
  const aliases = new Map();
  for (const n of byName.values()) {
    if (n.login_alias) aliases.set(n.login_alias, n.name);
    n.issue = issue || (n.stale ? 'Stale' : '');
    n.stale = !!n.issue;
    const cards = new Map((n.devices || []).map((g) => [g.index, g]));
    n.gpuAlloc = n.gpu;
    n.cpuAlloc = n.cpu;
    // Slurm reports allocated cores. Only login hosts supply live utilization.
    n.cpu = null;
    n.gpu = Array.from({ length: n.gpus }, (_, index) => {
      const g = cards.get(index);
      return { ...g, index, name: g?.name || n.model || '' };
    });
    n.users = n.users?.length ? n.users : n.cpuAlloc || n.gpuAlloc ? null : [];
  }
  for (const [i, name] of logins.entries()) {
    const v = r.logins?.[name] || {};
    // Keep the physical node identity stable when login samples arrive or go stale.
    const id = aliases.get(name) || name,
      alias = id === name ? '' : name,
      slurm = byName.get(id);
    const period = i ? Math.max(config.loginScanSeconds, r.interval) : r.interval;
    const problem = r.login_errors?.[name];
    if (slurm && !v.sampled && !problem) {
      byName.set(id, { ...slurm, name: id, alias, login: true });
      continue;
    }
    const expired = Date.now() / 1000 - (v.sampled || 0) > Math.max(period * 2 + 60, 160);
    const stale = !!(fault || problem || v.stale || expired);
    // A live login probe remains useful even during Slurm retries. Do not merge
    // cached grants into its process list or claim those cards are unallocated.
    const current = slurm?.stale ? null : slurm;
    const cards = new Map((current?.gpu || []).map((g) => [g.index, g]));
    for (const [i, g] of (v.gpu || []).entries()) {
      const index = g.index ?? i,
        assigned = cards.get(index);
      const grants = (assigned?.tasks || []).filter((t) => t.job);
      const tasks = grants.length
        ? [
            ...grants.map((t) => ({ ...t, sampled: r.sampled })),
            ...(g.tasks || []).filter((t) => !grants.some((job) => job.user === t.user)),
          ]
        : g.tasks;
      cards.set(index, {
        ...assigned,
        ...g,
        index,
        reserved:
          slurm?.stale || !!assigned?.owners?.length || !!(current?.gpuAlloc && assigned?.owners == null),
        tasks,
        owners: g.owners ?? (assigned?.owners?.length ? assigned.owners : null),
      });
    }
    const gpu = [...cards.values()].sort((a, b) => a.index - b.index);
    const users = v.owners?.map((a) => a.name) ?? current?.users;
    byName.set(id, {
      ...v,
      name: id,
      machine_id: slurm?.machine_id,
      alias,
      login: true,
      stale,
      issue: problem && !fault ? 'Retrying' : !v.sampled ? 'Loading' : stale ? 'Stale' : '',
      gpu,
      users,
      slurmState: slurm?.state,
      mem_used: v.mem_used == null ? null : v.mem_used / 1048576,
      memory: v.memory ? v.memory / 1048576 : null,
      parts: slurm?.parts || [],
      state: v.sampled && !stale ? 'ONLINE' : v.stale || v.sampled ? 'STALE' : '—',
    });
  }
  const rank = (n) =>
    n.parts.some((p) => p.startsWith('gpu_'))
      ? 0
      : n.gpu.length
        ? 1
        : n.login
          ? 2
          : n.parts.includes('__unassigned__')
            ? 4
            : 3;
  return [...byName.values()].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
}
function nodeLabels(node) {
  const primary = displayEntry('nodes', node.name);
  const alias = node.alias ? displayEntry('nodes', node.alias) : {};
  // A Slurm name can be a hostname without a physical node ID, including outside the login list.
  const machine = node.machine_id || node.name.match(/^c\d+b\d+n\d+(?=\.|$)/i)?.[0];
  const label = primary.name || alias.name || node.name;
  return {
    name: machine ? (machine === node.name ? label : machine) : '-',
    alias: machine === node.name ? node.alias : label,
    note: primary.note || alias.note,
  };
}
// Each physical host appears once per partition. Shared nodes keep every membership.
function partitionGroups(r) {
  const summary = new Map((r?.partitions || []).map((p) => [p.name, p]));
  const groups = new Map();
  for (const node of clusterNodes(r)) {
    const names = new Set(node.parts.filter((k) => k && k !== '__unassigned__' && k !== '(null)'));
    if (!names.size) names.add('Unassigned');
    for (const id of names) {
      if (!groups.has(id)) groups.set(id, { id, summary: summary.get(id), nodes: [] });
      groups.get(id).nodes.push(node);
    }
  }
  const rank = (g) =>
    g.id === 'Unassigned' ? 3 : g.id.startsWith('gpu_') ? 0 : g.summary?.gpus ? 1 : 2;
  return [...groups.values()].sort((a, b) => rank(a) - rank(b));
}
function partitionRow({ id, nodes, summary }, r) {
  const gpuNodes = nodes.filter((n) => n.gpu.length);
  const gpu = gpuNodes.flatMap((n) => n.gpu);
  const users = [...new Set(nodes.flatMap((n) => n.users || []))];
  const sampled = nodes.map((n) => n.sampled).filter(Number.isFinite);
  const issue = (summary && slurmIssue(r)) || nodes.find((n) => n.issue)?.issue;
  const stamp = issue || (sampled.length ? time(Math.min(...sampled) * 1000) : 'Loading');
  return {
    id,
    name: displayEntry('partitions', id).name || id,
    gpu,
    stamp,
    users: namesText(users.length ? users : nodes.some((n) => n.users === null) ? null : []),
    online: nodes.some((n) => n.sampled && !n.stale && !unavailable(n)),
    gpuNodes,
    nodeCount: nodes.length,
    gpuAllocation: summary ? allocation(summary.gpu, summary.gpus) : '—',
  };
}
function quotaValue(kib) {
  if (!Number.isFinite(kib)) return '—';
  if (kib >= 2 ** 30) return fmt(kib / 2 ** 30, 2) + ' TiB';
  if (kib >= 2 ** 20) return fmt(kib / 2 ** 20, 1) + ' GiB';
  return fmt(kib / 1024, 1) + ' MiB';
}
function storageRows(r) {
  const s = r?.storage;
  const mounts = (display.cluster?.lustreMounts || []).map((m) => m.slice(1));
  return `<section class="storage-block"><h2>${esc(uiLabel('lustre', 'Lustre Storage'))}</h2>${mounts
    .map(
      (fs) => `<div class="volume">
 <h3>${esc(fs)}</h3>${['group', 'user']
   .map((k) => {
     const v = s?.filesystems?.[fs]?.[k],
       ratio = v?.limit ? (100 * v.used) / v.limit : null;
     const stale =
       fault ||
       s?.stale ||
       v?.stale ||
       Date.now() / 1000 - (v?.sampled || 0) > Math.max(r.interval * 2 + 60, 160);
     const state = v && stale ? 'Stale' : ratio == null ? '' : fmt(ratio, 1) + '%';
     const title = uiLabel(k, k === 'group' ? 'Group' : 'User') + ' · ' + (s?.[k] || '—');
     const used = v ? quotaValue(v.used) + (v.limit ? ' / ' + quotaValue(v.limit) : '') : '—';
     const tooltip = v
       ? (stale ? 'Quota data may be outdated. ' : '') +
         'Used ' +
         quotaValue(v.used) +
         (v.limit ? ' · Free ' + quotaValue(Math.max(0, v.limit - v.used)) : '') +
         ' · ' +
         time(v.sampled * 1000)
       : 'No quota sample is available.';
     return `<div class="quota${ratio >= display.cluster.quotaWarningPercent ? ' high' : ''}${stale ? ' stale' : ''}" title="${esc(tooltip)}">
    <div class="quota-label"><span>${esc(title)}</span><b>${state}</b></div>
    <div class="quota-meter"><span class="track"><span class="fill" style="width:${Math.min(100, ratio || 0)}%"></span></span><span>${used}</span></div>
  </div>`;
   })
   .join('')}</div>`,
    )
    .join('')}</section>`;
}
function clusterPanel(r) {
  return display.cluster?.lustreMounts?.length
    ? `<div class="sheet cluster-panel">${storageRows(r)}</div>`
    : '';
}
