async function copyText(val) {
  try {
    await navigator.clipboard.writeText(val);
    toast('Copied');
  } catch {
    const txt = document.createElement('textarea');
    txt.value = val;
    txt.style.cssText = 'position:fixed;left:-2000px;top:0';
    ($('pane').open ? $('pane') : document.body).append(txt);
    txt.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch {}
    txt.remove();
    if (ok) toast('Copied');
    else
      showPane('Copy manually', '<div class="modal-in"><pre class="logs">' + esc(val) + '</pre></div>');
  }
}
function handleClick(e) {
  const b = e.target.closest('[data-action]'),
    r = e.target.closest('[data-row]');
  if (!b) {
    if (r) detail(r.dataset.row);
    return;
  }
  if (b.disabled) return;
  const { action, key, device } = b.dataset,
    t = getTask(key);
  switch (action) {
    case 'openConfig':
    case 'openProject':
      b.disabled = true;
      mutate(
        action === 'openConfig' ? { action } : { action, project: b.dataset.project || '' },
      ).finally(() => {
        b.disabled = false;
      });
      return;
    case 'refresh':
      refresh(true);
      return;
    case 'docGroup':
    case 'docOpen':
      docSelect(action, key);
      return;
    case 'assetCopy':
      copyText(key);
      return;
    case 'assetKind':
      assetView.kind = key;
      $('assetSearch').value = '';
      renderAssets();
      return;
    case 'sourceTab':
      resourceSelect = b.dataset.host;
      renderResources();
      return;
    case 'focusHost':
    case 'focusPartition':
      resourceFocus[resourceSelect] = b.dataset.host;
      renderResources();
      document.querySelector('.machine-list')?.scrollIntoView({ block: 'start' });
      return;
    case 'theme':
      saveTheme(!document.documentElement.classList.contains('dark'));
      if (screen === 'doc') renderDocs();
      return;
    case 'status':
      tab = b.dataset.tab;
      break;
    case 'project':
      projectFilter = key || '';
      if (tab !== 'archived') tab = 'all';
      break;
    case 'projectLog':
      projectLog(key);
      return;
    case 'logType':
      updateLog(key);
      return;
    case 'archiveProject':
    case 'restoreProject':
    case 'deleteProject': {
      const project = projects.find((x) => x.id === key);
      const archive = action === 'archiveProject';
      if (!project || !!project.archived === archive || e.detail > 1) return;
      const remove = action === 'deleteProject';
      if (remove) {
        const message = `Move “${project.name}” and its tasks, logs, and documents to the Panel trash?`;
        if (!window.confirm(message)) return;
      }
      const request = remove
        ? { action, project: key, updated: project.updated }
        : { action: 'archiveProject', project: key, value: archive };
      b.disabled = true;
      mutate(request).finally(() => {
        b.disabled = false;
      });
      return;
    }
    case 'copyProject': {
      const project = projects.find((x) => x.id === key);
      if (project) copyText(projectRoot + '\\' + project.name);
      return;
    }
    case 'device':
      deviceFilter = deviceFilter === device ? '' : device;
      break;
    case 'clear':
      clearAll();
      break;
    case 'details':
      detail(key);
      return;
    case 'close':
      $('pane').close();
      return;
    case 'restoreTask':
    case 'deleteTask': {
      if (!t || !archived.has(key) || !finished(t) || e.detail > 1) return;
      const target = { id: key, revision: t.raw.revision };
      b.disabled = true;
      const request =
        action === 'deleteTask'
          ? { action, ...target, created: t.raw.created }
          : { action: 'archive', ...target, value: false };
      mutate(request).finally(() => {
        b.disabled = false;
      });
      return;
    }
    case 'pin':
    case 'archive': {
      if (!canViewTask(t) || (action === 'archive' && !finished(t))) return;
      const value = !(action === 'pin' ? pinned : archived).has(t.key);
      const target = t.members
        ? { report: t.id, members: t.members.map((item) => item.id) }
        : { id: t.key };
      b.disabled = true;
      mutate({ action, ...target, value }).finally(() => {
        b.disabled = false;
      });
      return;
    }
  }
  render();
}
document.addEventListener('click', handleClick);
$('pane').addEventListener('click', (e) => {
  if (e.target !== $('pane')) return;
  const r = e.target.getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
    $('pane').close();
});
$('pane').addEventListener('close', () => {
  dialogKey = null;
  if (focusOnClose?.isConnected) focusOnClose.focus({ preventScroll: true });
});
$('q').addEventListener('input', render);
window.addEventListener('hashchange', navigate);
document.addEventListener('keydown', (e) => {
  if ($('pane').open) return;
  const search = screen === 'assets' ? $('assetSearch') : $('q');
  if (
    e.key === '/' &&
    !e.metaKey &&
    !e.ctrlKey &&
    !e.altKey &&
    document.activeElement !== search &&
    !['resources', 'doc'].includes(screen)
  ) {
    e.preventDefault();
    search.focus();
    search.select();
  }
  if (e.key === 'Escape' && document.activeElement === search) {
    search.value = '';
    search.blur();
    render();
  }
});
document.addEventListener('visibilitychange', () => {
  clearTimeout(timer);
  if (!document.hidden && (pageSeconds || retryPending())) refresh(false);
});
let startDark = false;
try {
  startDark = localStorage.getItem('coding-panel-color') === 'dark';
} catch {}
saveTheme(startDark);
if (isServed) navigate();
else location.replace(service + '/' + location.hash);
