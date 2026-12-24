let projects = [],
  projectRoot = '',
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
function journalTask(e, project) {
  if (!e.task) return '';
  const name = esc(taskName(e.task, e.name, project.name));
  const title = canViewTask(getTask(e.task))
    ? `<button class="textbtn" data-action="details" data-key="${esc(e.task)}">${name}</button>`
    : `<span>${name}</span>`;
  return `<div class="journal-task">${title}${stateTag(e.status, null, e.changes?.reason)}</div>`;
}
function logEntries(project) {
  const entries = (project.events || []).slice().reverse();
  return `<div class="project-title hpair"><h3>${esc(project.name)}</h3><button class="textbtn" data-action="copyProject" data-key="${esc(project.id)}">${ic('copy', 14)}Copy path</button></div>
 <div class="journal">${entries
   .map((e) => {
     const action =
       {
         attach: 'Task added',
         detach: 'Task removed',
         note: 'Note',
         update: 'Updated',
         archive: 'Project archived',
         restore: 'Project restored',
       }[e.action] || 'Updated';
     const fields = e.changes || {},
       summary = [
         fields.stage,
         e.note || fields.note,
         fields.reason,
         fields.monitor_error,
         fields.archived != null && !fields.name ? (fields.archived ? 'Archived' : 'Restored') : '',
       ].filter(Boolean);
     return `<article class="journal-event"><div class="line sub">${date(e.at * 1000)} · ${esc(e.actor)} · ${action}</div>
  ${journalTask(e, project)}
  ${summary.length ? `<p>${esc(summary.join(' · '))}</p>` : ''}</article>`;
   })
   .join('')}</div>`;
}
function projectLog(id) {
  const p = projects.find((x) => x.id === id);
  if (!p || p.archived) return;
  showPane('Project Log', `<section id="projectLog" data-project="${esc(id)}"></section>`, true);
  replacePreserving('projectLog', logEntries(p));
}
function updateLog() {
  const el = $('projectLog');
  if (!el || !$('pane').open) return;
  const p = projects.find((x) => x.id === el.dataset.project);
  if (!p || p.archived) $('pane').close();
  else replacePreserving('projectLog', logEntries(p));
}
