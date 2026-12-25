let projects = [],
  projectFilter = '',
  archivedProjects = new Set();
const projectOf = (t) => t.raw.project_id;
const tasksForScreen = () => [
  ...reportTasks,
  ...items.filter((t) => !archived.has(t.key) && !groupedIds.has(t.key)),
];
function archiveTools(kind, key, name) {
  const button = (verb, icon) => {
    const label = verb + ' ' + kind.toLowerCase();
    return `<button type="button" class="archive-tool" data-action="${verb.toLowerCase()}${kind}" data-key="${esc(key)}" title="${label}" aria-label="${label} · ${esc(name)}">${ic(icon, 16)}</button>`;
  };
  return button('Restore', 'restore') + button('Delete', 'trash');
}
function projectTools(id, name) {
  return `<button type="button" class="log-link" data-action="projectLog" data-key="${esc(id)}" title="View project log" aria-label="Project log for ${esc(name)}">${ic('history', 16)}</button>
 <button type="button" class="project-archive" data-action="archiveProject" data-key="${esc(id)}" title="Archive Project" aria-label="Archive Project · ${esc(name)}">${ic('archive', 16)}</button>`;
}
function renderProjects() {
  const groups = new Map(projects.filter((p) => !p.archived).map((p) => [p.id, p]));
  for (const t of items) {
    const id = projectOf(t);
    if (!groups.has(id)) groups.set(id, { id, name: t.raw.project || 'Unassigned' });
  }
  const rows = [...groups.values()].sort((a, b) => a.name.localeCompare(b.name));
  if (projectFilter && !groups.has(projectFilter)) projectFilter = '';
  const pick = (id, name) =>
    `<button type="button" class="project-pick" data-action="project" data-key="${esc(id)}" aria-pressed="${projectFilter === id}" title="${esc(name)}">${id ? ic('folder', 16) : ''}<span class="project-name">${esc(name)}</span></button>`;
  replacePreserving('projects', `<h2>Active Projects</h2>
 <div class="project-rows" role="group" aria-label="Filter by project">
 ${pick('', 'All projects')}
 ${rows
   .map(
     (g) => `<div class="project-line">${pick(g.id, g.name)}
 ${projectTools(g.id, g.name)}</div>`,
   )
   .join('')}
 </div>`);
  const saved = projects.filter((p) => p.archived).map((p) =>
    `<div class="project-line">
      <div class="project-pick">${ic('folder', 16)}<span class="project-name">${esc(p.name)}</span></div>
      ${archiveTools('Project', p.id, p.name)}
    </div>`,
  );
  replacePreserving('archivedProjects', `<h2>Archived Projects</h2>
    <div class="project-rows">${saved.join('') || '<span class="archive-empty muted">No archived projects</span>'}</div>`);
}
const journalTitles = { new: 'Task launch', check: 'Progress check' };
function journalTask(e, project) {
  if (e.type === 'summary') return '';
  const task = e.task && getTask(e.task);
  const label = e.title || (e.task
    ? taskName(e.task, e.name || task?.name || e.task, project.name)
    : journalTitles[e.type]);
  if (!label) return '';
  const name = esc(label);
  const title = canViewTask(task)
    ? `<button class="textbtn" data-action="details" data-key="${esc(e.task)}">${name}</button>`
    : `<span>${name}</span>`;
  const status = e.task && e.status ? stateTag(e.status, null, e.changes?.reason) : '';
  return `<div class="journal-task">${title}${status}</div>`;
}
const logTypes = { all: 'All', new: 'New', check: 'Check', result: 'Result', summary: 'Summary' };
function logFilters(filter = 'all') {
  return Object.entries(logTypes).map(([type, label]) =>
    `<button type="button" class="tab${filter === type ? ' on' : ''}" data-action="logType" data-key="${type}" aria-pressed="${filter === type}" aria-controls="journalEntries">${label}</button>`,
  ).join('');
}
function logEntries(project, filter = 'all') {
  const entries = (project.events || []).filter((e) =>
    (!e.actor || e.actor === 'Agent') &&
    !['archive', 'restore', 'detach'].includes(e.action) &&
    e.type !== 'all' && Object.hasOwn(logTypes, e.type) &&
    (filter === 'all' || e.type === filter),
  ).reverse();
  const empty = filter === 'all' ? 'No log entries yet' : `No ${filter} entries`;
  return `<div id="journalEntries" class="journal">${entries
   .map((e) => {
     const fields = e.changes || {},
       summary = [
         fields.stage,
         e.note || fields.note || (e.type === 'new' && fields.description),
         fields.reason,
         fields.monitor_error,
       ].filter(Boolean);
     return `<article class="journal-event"><div class="line sub"><span class="journal-type ${e.type}">${logTypes[e.type]}</span>${date(e.at * 1000)}</div>
  ${journalTask(e, project)}
  ${summary.length ? `<p>${esc(summary.join(' · '))}</p>` : ''}</article>`;
   })
   .join('') || `<p class="journal-empty muted" role="status">${empty}</p>`}</div>`;
}
function projectLog(id) {
  const p = projects.find((x) => x.id === id);
  if (!p || p.archived) return;
  showPane(
    'Project Log',
    `<section id="projectLog" data-project="${esc(id)}" tabindex="0" aria-label="Log entries"></section>`,
    true,
    `<div id="journalFilters" class="journal-filters" role="group" aria-label="Filter project log by type">${logFilters()}</div>`,
  );
  replacePreserving('projectLog', logEntries(p));
}
function updateLog(filter) {
  const el = $('projectLog');
  if (!el || !$('pane').open) return;
  const p = projects.find((x) => x.id === el.dataset.project);
  if (!p || p.archived) return $('pane').close();
  if (Object.hasOwn(logTypes, filter) && filter !== (el.dataset.filter || 'all')) {
    el.dataset.filter = filter;
    replacePreserving('journalFilters', logFilters(filter));
    el.scrollTop = 0;
  }
  replacePreserving('projectLog', logEntries(p, el.dataset.filter));
}
