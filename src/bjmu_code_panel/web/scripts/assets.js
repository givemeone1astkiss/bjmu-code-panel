// Assets are configuration records. Only fetch them on the Assets tab.
const assetView = {
  kind: 'dataset',
  items: null,
  revision: null,
  problem: '',
  request: null,
  open: new Set(),
};
const assetKind = (k) =>
  k === 'dataset' ? uiLabel('datasets', 'Datasets') : uiLabel('models', 'Models');
const assetDevice = (l) => hostName(l.platform) + (l.distro ? ' · WSL ' + l.distro : '');
const normalizeAsset = (s) => s.toLowerCase().replace(/[\s_-]+/g, '');

async function loadAssets() {
  if (assetView.request) return assetView.request;
  assetView.request = (async () => {
    try {
      const r = await fetch('/api/assets', { cache: 'no-store', signal: AbortSignal.timeout(10000) });
      if (!r.ok) throw Error();
      const data = await r.json();
      assetView.items = data.assets;
      assetView.revision = data.revision;
      assetView.problem = '';
      const ids = new Set(data.assets.map((a) => a.id));
      for (const id of assetView.open) if (!ids.has(id)) assetView.open.delete(id);
    } catch {
      assetView.problem = 'Assets unavailable';
      assetView.revision = null;
    } finally {
      assetView.request = null;
      if (screen === 'assets') renderAssets();
    }
  })();
  return assetView.request;
}

function matchAsset(a, terms) {
  if (!terms.length) return true;
  const words = [a.id, a.name, a.description, a.kind];
  for (const loc of a.locations) words.push(loc.platform, assetDevice(loc), loc.path);
  const text = normalizeAsset(words.join(' '));
  return terms.every((q) => text.includes(q));
}
function assetRow(a) {
  const places = a.locations
    .map((l) => {
      const device = esc(assetDevice(l)),
        path = esc(l.path);
      return `<li class="asset-place">
   <span class="asset-device">${ic(glyphByHost(l.platform), 17)}<span>${device}</span></span>
   <code>${path}</code>
   <button type="button" data-action="assetCopy" data-key="${path}" class="asset-copy" title="Copy path" aria-label="Copy ${path} on ${device}">${ic('copy', 17)}</button>
  </li>`;
    })
    .join('');
  return `<details class="sheet asset-row" data-key="${esc(a.id)}">
  <summary>${ic(a.kind === 'dataset' ? 'database' : 'cube', 21, 'asset-icon')}<span>${esc(a.name)}</span>${ic('down', 20, 'asset-arrow')}</summary>
  <div class="asset-detail">
   <p class="asset-description">${esc(a.description)}</p>
   <h3>${a.locations.length > 1 ? 'Locations' : 'Location'}</h3>
   <ul>${places}</ul>
  </div>
 </details>`;
}
function renderAssets() {
  const state = assetView,
    kind = state.kind,
    items = state.items || [];
  const warning = fault || configWarning || state.problem;
  $('assetWarning').hidden = !warning;
  $('assetWarning').textContent = warning;
  replacePreserving(
    'assetTabs',
    ['dataset', 'model']
      .map((k) => {
        const count = items.filter((a) => a.kind === k).length;
        return `<button class="tab ${k === kind ? 'on' : ''}" data-action="assetKind" data-key="${k}" aria-pressed="${k === kind}">${esc(assetKind(k))}<span class="num">${count}</span></button>`;
      })
      .join(''),
  );
  const query = $('assetSearch').value.trim().split(/\s+/).filter(Boolean).map(normalizeAsset);
  const subset = items.filter((a) => a.kind === kind),
    hits = subset.filter((a) => matchAsset(a, query));
  if (!hits.length) {
    const message =
      state.items === null
        ? warning
          ? ''
          : 'Loading'
        : subset.length
          ? 'No matching assets'
          : kind === 'model'
            ? 'No models registered'
            : 'No datasets registered';
    replacePreserving(
      'assetBrowser',
      message
        ? `<div class="sheet asset-empty">${ic(kind === 'model' ? 'cube' : 'database', 28)}${message}</div>`
        : '',
    );
    return;
  }
  const list = $('assetBrowser'),
    html = hits.map(assetRow).join('');
  if (list.__html === html) return;
  const focused = document.activeElement.closest('.asset-row > summary')?.parentElement.dataset.key;
  replacePreserving('assetBrowser', html);
  for (const row of list.children) {
    if (state.open.has(row.dataset.key)) row.open = true;
    if (focused === row.dataset.key) row.querySelector('summary').focus({ preventScroll: true });
  }
}
$('assetSearch').addEventListener('input', renderAssets);
$('assetBrowser').addEventListener(
  'toggle',
  (e) => {
    const row = e.target;
    if (!row.matches('details.asset-row')) return;
    if (row.open) assetView.open.add(row.dataset.key);
    else assetView.open.delete(row.dataset.key);
  },
  true,
);
