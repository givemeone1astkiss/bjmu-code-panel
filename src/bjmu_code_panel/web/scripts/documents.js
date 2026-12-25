const docView = {
  groups: null,
  project: '',
  opened: '',
  page: '',
  last: new Map(),
  reload: 0,
};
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
    groups = state.groups || [];
  const warning = fault || configWarning;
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
   <button type="button" class="doc-folder" data-action="docGroup" data-key="${esc(g.id)}" title="${esc(g.name)}" aria-expanded="${open}" aria-controls="docs-${esc(g.id)}">
    ${ic('folder', 17)}<span class="ellipsis">${esc(g.name)}</span>${ic('down', 15, 'doc-arrow')}
   </button>
   <div class="doc-items" id="docs-${esc(g.id)}" ${open ? '' : 'hidden'}>
    ${g.documents.map((d) => `<button type="button" class="doc-pick" data-action="docOpen" data-key="${esc(d.url)}" title="${esc(d.title)}" ${d.url === state.page ? 'aria-current="page"' : ''}>${ic('file', 16)}<span class="ellipsis">${esc(d.title)}</span></button>`).join('')}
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
