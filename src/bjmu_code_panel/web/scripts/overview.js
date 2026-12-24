const resourceFocus = { bjmu: null, ssh: null, local: 'local' };
const allocation = (used, total) => (total ? fmt(used) + ' / ' + fmt(total) : '—');
function cardBars(gpus, gpuNodes, fresh) {
  const mean = average(gpus.map((g) => g.load));
  if (!gpus.length || (!gpuNodes && mean == null)) return '—';
  const bar = (g, node) => {
    const valid = Number.isFinite(g.load);
    const idle =
      fresh &&
      !node?.stale &&
      !unavailable(node) &&
      g.load === 0 &&
      g.owners?.length === 0 &&
      !g.reserved &&
      Number.isFinite(g.used) &&
      g.used <= 16;
    const label = node && nodeLabels(node);
    const title =
      (label ? (label.name === '-' ? label.alias : label.name) + ' · ' : '') +
      'GPU ' +
      g.index +
      ' · ' +
      pct(g.load) +
      (idle ? ' · Idle' : '');
    return `<span class="mini-track${idle ? ' idle' : valid ? '' : ' missing'}" title="${esc(title)}"><span style="height:${valid ? Math.max(0, Math.min(g.load, 100)) : 0}%"></span></span>`;
  };
  const chart = gpuNodes
    ? gpuNodes
        .map(
          (n) =>
            `<span class="gpu-node" data-gpu-node="${esc(n.name)}">${n.gpu.map((g) => bar(g, n)).join('')}</span>`,
        )
        .join('')
    : gpus.map((g) => bar(g)).join('');
  return `<span class="bars${gpuNodes ? ' grouped' : gpus.length > 8 ? ' many' : ''}" aria-hidden="true">${chart}</span><span class="gpu-mean">${pct(mean)}</span>`;
}
const resourceHelp = {
  Online: 'The latest resource sample is current.',
  Loading: 'Waiting for the first resource sample.',
  Retrying: 'The last check failed. Waiting for a new sample.',
  Offline: 'Repeated checks failed. The last known readings are shown.',
  Stale: 'The latest readings could not be refreshed. Displayed values may be outdated.',
  Unavailable: 'The scheduler reports this node as unavailable for new jobs.',
};
function sshRow(r) {
  const gpu = r.gpu || [];
  return {
    id: r.host,
    name: hostName(r.host),
    online: r.online,
    gpu,
    values: [r.cpu, portion(r.mem_used, r.memory), portion(r.disk_used, r.disk)],
    stamp: r.sampled && r.online ? time(r.sampled * 1000) : r.loading ? 'Loading' : 'Stale',
  };
}
// Shared row layout for both SSH servers and BJMU partitions.
function compactStats(rows, cluster = false) {
  const labels = cluster
    ? ['Partition', 'Nodes', 'Users', 'GPU Util', 'GPU Alloc', 'Updated']
    : ['Server', 'GPU Util.', 'CPU Util', 'RAM', 'Disk', 'Updated'];
  const metric = (i, value, cls = '') =>
    `<span class="stat-value ${cls}"><i class="small-only">${labels[i]} </i>${esc(value)}</span>`;
  const key = cluster ? 'bjmu' : 'ssh';
  const noteFor = (id) => {
    const note = displayEntry(cluster ? 'partitions' : 'servers', id).note;
    return note ? `<small class="sub" title="${esc(note)}">${esc(note)}</small>` : '';
  };
  return `<div class="sheet matrix ${cluster ? 'partitions' : 'servers'}" role="group" aria-label="${cluster ? 'Partitions' : 'SSH servers'}">
 <div class="stat-grid titles">${labels.map((label) => '<span>' + label + '</span>').join('')}<span></span></div>
 ${rows
   .map(
     ({
       id,
       name,
       online,
       users,
       gpu,
       gpuNodes,
       nodeCount,
       gpuAllocation,
       values,
       stamp,
     }) => `<button type="button" class="stat-grid stat${cluster ? ' partition' : ''}" data-action="${cluster ? 'focusPartition' : 'focusHost'}" data-host="${esc(id)}" aria-controls="machineDetails" aria-pressed="${resourceFocus[key] === id}" aria-label="${esc(name)} details">
    <span class="machine-id"><span title="${esc(id)}"><i class="dot ${stamp === 'Retrying' ? 'retrying' : online ? '' : 'down'}"></i>${esc(name)}</span>${noteFor(id)}</span>
    ${cluster ? metric(1, nodeCount, 'part-count') : ''}
    ${cluster ? `<span class="owner-short"><i class="small-only">Users </i>${users}</span>` : ''}
    <span class="g-read"><i class="small-only">${labels[cluster ? 3 : 1]} </i>${cardBars(gpu, gpuNodes, online)}</span>
    ${cluster ? metric(4, gpuAllocation, 'gpu-alloc') : values.map((v, i) => tableMeter('summary-meter', labels[i + 2], pct(v), v)).join('')}
    <span class="stamp-right" title="${esc(resourceHelp[stamp] || (cluster ? 'Oldest node sample in this partition.' : 'Time of the latest server sample.'))}">${esc(stamp)}</span>
    ${ic('right', 16)}
   </button>`,
   )
   .join('')}</div>`;
}
