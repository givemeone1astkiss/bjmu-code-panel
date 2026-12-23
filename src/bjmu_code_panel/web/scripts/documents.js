const docView = {
  groups: null,
  project: '',
  opened: '',
  page: '',
  last: new Map(),
  request: null,
  error: '',
  reload: 0,
};
async function loadDocs(manual = false) {
  const state = docView;
  if (state.request) return state.request;
  state.request = (async () => {
    try {
      const res = await fetch('/api/docs', { cache: 'no-store', signal: AbortSignal.timeout(8000) });
      if (!res.ok) throw Error();
      state.groups = await res.json();
      state.error = '';
      if (manual) state.reload++;
    } catch {
      state.error = 'Documents unavailable';
    } finally {
      state.request = null;
      if (screen === 'doc') renderDocs();
    }
  })();
  return state.request;
}
function docSelect(action, key) {
  const state = docView;
  if (action === 'docGroup') {
    state.opened = state.opened === key ? '' : key;
    if (state.opened) state.project = key;
  } else {
    state.project = state.opened;
    state.last.set(state.project, key);
  }
  renderDocs();
}
function renderDocs() {
  const state = docView,
    groups = (state.groups || []).filter((g) => !archivedProjects.has(g.id));
  const warning = fault || configWarning || state.error;
  $('docWarning').hidden = !warning;
  $('docWarning').textContent = warning;
  let group = groups.find((g) => g.id === state.project);
  if (!group) {
    group = groups[0];
    state.project = state.opened = group?.id || '';
  }
  const page = group?.documents.find((d) => d.url === state.last.get(group.id)) || group?.documents[0];
  state.page = page?.url || '';
  const list = groups
    .map((g) => {
      const open = state.opened === g.id;
      return `<div class="doc-group">
   <button type="button" class="doc-folder" data-action="docGroup" data-key="${esc(g.id)}" aria-expanded="${open}" aria-controls="docs-${esc(g.id)}">
    ${ic('folder', 17)}<span>${esc(g.name)}</span>${ic('down', 15, 'doc-arrow')}
   </button>
   <div class="doc-items" id="docs-${esc(g.id)}" ${open ? '' : 'hidden'}>
    ${g.documents.map((d) => `<button type="button" class="doc-pick" data-action="docOpen" data-key="${esc(d.url)}" ${d.url === state.page ? 'aria-current="page"' : ''}>${ic('file', 16)}<span>${esc(d.title)}</span></button>`).join('')}
   </div>
  </div>`;
    })
    .join('');
  $('docProjects').hidden = !list;
  replacePreserving('docProjects', `<h2>Projects</h2>${list}`);
  // Keep the same browsing context while polling or changing the color scheme.
  const source = page && `${page.reader || page.url}?v=${page.revision}-${state.reload}`;
  const theme = document.documentElement.classList.contains('dark') ? 'dark' : 'light';
  const frame = $('docFrame');
  if (frame && source === frame.dataset.source) {
    if (frame.dataset.theme !== theme) {
      frame.dataset.theme = theme;
      frame.src = source + '#panel-' + theme;
    }
  } else if (page) {
    const reader = document.createElement('iframe');
    reader.id = 'docFrame';
    reader.title = page.title;
    reader.setAttribute('sandbox', 'allow-scripts');
    reader.referrerPolicy = 'no-referrer';
    reader.dataset.source = source;
    reader.dataset.theme = theme;
    reader.src = source + '#panel-' + theme;
    $('docView').replaceChildren(reader);
  } else {
    $('docView').innerHTML =
      `<div class="doc-empty">${ic('file', 30)}${state.groups === null && !warning ? 'Loading' : 'No documents'}</div>`;
  }
  liveHeader();
}
