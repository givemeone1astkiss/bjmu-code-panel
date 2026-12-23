let projects = [],
  projectRoot = '',
  projectFilter = '',
  archivedProjects = new Set(),
  archivesOpen = false;
const projectOf = (t) => t.raw.project_id || '__none';
const tasksForScreen = () => [
  ...reportTasks,
  ...items.filter(
    (t) => !archivedProjects.has(projectOf(t)) && !archived.has(t.key) && !groupedIds.has(t.key),
  ),
];
function projectTools(id, name, restore = false) {
  const action = restore ? 'Restore Project' : 'Archive Project';
  return `<button type="button" class="log-link" data-action="projectLog" data-key="${esc(id)}" title="View project log" aria-label="Project log for ${esc(name)}">${ic('history', 16)}</button>
 <button type="button" class="project-archive" data-action="archiveProject" data-key="${esc(id)}" title="${action}" aria-label="${action} · ${esc(name)}">${ic(restore ? 'restore' : 'archive', 16)}</button>`;
}
function projectList() {
  const groups = new Map();
  for (const entry of tasksForScreen())
    for (const t of sourcesOf(entry)) {
      const id = projectOf(t);
      if (!groups.has(id)) groups.set(id, { id, name: t.raw.project || 'Unassigned' });
    }
  const past = projects.filter((p) => p.archived).sort((a, b) => a.name.localeCompare(b.name));
  const rows = [...groups.values()].sort(
    (a, b) => Number(a.id === '__none') - Number(b.id === '__none') || a.name.localeCompare(b.name),
  );
  if (projectFilter && !groups.has(projectFilter)) projectFilter = '';
  const pick = (id, name) =>
    `<button type="button" class="project-pick" data-action="project" data-key="${esc(id)}" aria-pressed="${projectFilter === id}" title="${esc(name)}">${id ? ic('folder', 16) : ''}<span class="project-name">${esc(name)}</span></button>`;
  return `<h2>Active Projects</h2>
 <div class="project-rows" role="group" aria-label="Filter by project">
 ${pick('', 'All projects')}
 ${rows
   .map(
     (g) => `<div class="project-line">${pick(g.id, g.name)}
 ${g.id !== '__none' ? projectTools(g.id, g.name) : ''}</div>`,
   )
   .join('')}
 </div>
 ${
   past.length
     ? `<button class="past-toggle" type="button" data-action="toggleArchived" aria-controls="pastProjects" aria-expanded="${archivesOpen}">Archived Projects ${ic('down', 15)}</button>
 <div id="pastProjects" class="project-rows" ${archivesOpen ? '' : 'hidden'}>
 ${past.map((p) => `<div class="project-line"><span class="past-name">${esc(p.name)}</span>${projectTools(p.id, p.name, true)}</div>`).join('')}
 </div>`
     : ''
 }`;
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
  ${e.task ? `<div class="journal-task"><button class="textbtn" data-action="details" data-key="${esc(e.task)}">${esc(taskName(e.task, e.name, project.name))}</button>${stateTag(e.status)}</div>` : ''}
  ${summary.length ? `<p>${esc(summary.join(' · '))}</p>` : ''}</article>`;
   })
   .join('')}</div>`;
}
function projectLog(id) {
  const p = projects.find((x) => x.id === id);
  if (!p) return;
  showPane('Project Log', `<section id="projectLog" data-project="${esc(id)}"></section>`, true);
  replacePreserving('projectLog', logEntries(p));
}
function updateLog() {
  const el = $('projectLog');
  if (!el || !$('pane').open) return;
  const p = projects.find((x) => x.id === el.dataset.project);
  if (p) replacePreserving('projectLog', logEntries(p));
}
