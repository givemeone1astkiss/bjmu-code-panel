"""Verify the Project Log drawer on synthetic snapshots without a running panel."""

import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "src/bjmu_code_panel/web/scripts"


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the browser logic tests")
class ProjectLogTests(unittest.TestCase):
    def test_log_type_filters_and_snapshot_updates(self):
        scripts = "\n".join(
            (SCRIPTS / f"{name}.js").read_text(encoding="utf8")
            for name in ("icons", "data", "reports", "projects", "app", "detail", "live")
        )
        prelude = """
const assert = require('node:assert/strict');
const setInterval = () => {};
const location = {protocol:'http:', hostname:'127.0.0.1'};
const drawer = {open:true, close() {this.open = false;}};
const log = {dataset:{project:'demo'}, contains:()=>false};
const filters = {contains:()=>false};
const body = {querySelector:()=>({focus(){}})};
const document = {querySelectorAll:()=>[], getElementById:id=>({
  projectLog:log, pane:drawer, paneBody:body, journalFilters:filters,
})[id]};
"""
        checks = r"""
const created = {actor:'Agent', action:'attach', type:'new', at:100, task:'t1',
  name:'Demo · Analysis', status:'running', changes:{description:'Collect predictions.'}};
const events = [
  created,
  {actor:'Agent', type:'check', action:'update', at:200, changes:{note:'Read <trial>.'}},
  {actor:'Agent', type:'result', action:'note', at:300, note:'Selected baseline.'},
  {actor:'Worktop', action:'restore', type:'check', note:'Hidden'},
  {actor:'Slurm', action:'update', type:'check', note:'Hidden'},
  {actor:'Agent', action:'archive', type:'new', note:'Hidden'},
  {actor:'Agent', action:'detach', type:'check', note:'Hidden'},
  {actor:'Agent', action:'note', type:'unexpected', note:'Hidden'},
];
items = [{key:'t1', raw:{project_id:'demo'}}];
projects = [{id:'demo', name:'Demo', events}];
const types = () => [...log.innerHTML.matchAll(/class="journal-type (\w+)"/g)].map(m=>m[1]);
function titles() {
  const rows = [...log.innerHTML.matchAll(/<article class="journal-event">([\s\S]*?)<\/article>/g)];
  assert.equal(rows.length, types().length);
  return rows.map(([, row]) => {
    const headings = [...row.matchAll(/<div class="journal-task">([\s\S]*?)<\/div>/g)];
    assert.equal(headings.length, 1, 'Every log entry needs one title row');
    const title = headings[0][1];
    assert.ok(title.replace(/<[^>]+>/g, '').trim());
    return title;
  });
}
projectLog('demo');
assert.match(body.innerHTML, /<h2 id="paneTitle" hidden>Project Log<\/h2>/);
assert.match(body.innerHTML, /class="pane-head hpair".*id="journalFilters".*data-action="close".*id="projectLog"/);
assert.equal((body.innerHTML.match(/data-action="logType"/g) || []).length, 4);
assert.doesNotMatch(log.innerHTML, /data-action="logType"/);
assert.deepEqual(types(), ['result','check','new']);
assert.doesNotMatch(log.innerHTML, /project-title|<h3>Demo<\/h3>|copyProject|Copy path/);
const [resultTitle, checkTitle, linkedTitle] = titles();
assert.match(resultTitle, /Project summary/);
assert.match(checkTitle, /Progress check/);
assert.doesNotMatch(resultTitle + checkTitle, /data-action="details"|class="status |undefined/);
assert.match(linkedTitle, /data-action="details" data-key="t1">Analysis/);
assert.match(linkedTitle, /class="status running"/);
assert.doesNotMatch(log.innerHTML, /Agent|Worktop|Hidden|Task added|Updated|<trial>/);
assert.match(log.innerHTML, /Read &lt;trial&gt;/);
assert.match(log.innerHTML, /Collect predictions/);
assert.ok(log.innerHTML.includes(date(created.at * 1000)));
assert.equal(events[0], created);
log.scrollTop = 290;
updateLog('check');
assert.equal(log.scrollTop, 0);
assert.deepEqual(types(), ['check']);
assert.match(filters.innerHTML, /data-key="check" aria-pressed="true"/);
projects[0].events.push({type:'check', at:400, title:'Test <A> & B', status:'running', note:'Later check.'});
log.scrollTop = 150;
updateLog();
assert.equal(log.scrollTop, 150);
assert.match(filters.innerHTML, /data-key="check" aria-pressed="true"/);
assert.deepEqual(types(), ['check','check']);
const [customTitle, oldTitle] = titles();
assert.match(customTitle, /Test &lt;A&gt; &amp; B/);
assert.doesNotMatch(customTitle, /<A>|data-action="details"|class="status /);
assert.equal(oldTitle, checkTitle);
assert.ok(log.innerHTML.indexOf('Later check.') < log.innerHTML.indexOf('Read &lt;trial&gt;'));
updateLog('result');
assert.deepEqual(types(), ['result']);
assert.match(log.innerHTML, /Selected baseline/);
archived.add('t1');
updateLog('new');
assert.deepEqual(types(), ['new']);
assert.match(titles()[0], /Analysis/);
assert.doesNotMatch(log.innerHTML, /data-action="details"/);
projects[0].events.push({type:'new', at:500, note:'Started another study.'});
updateLog();
const [newTitle] = titles();
assert.doesNotMatch(newTitle, /data-action="details"|class="status |undefined/);
assert.match(newTitle, /Task launch/);
projects[0].events = [];
updateLog();
assert.match(log.innerHTML, /No new entries/);
updateLog('all');
assert.match(log.innerHTML, /No log entries yet/);
projects[0].archived = true;
updateLog();
assert.equal(drawer.open, false);
"""
        subprocess.run(
            ["node", "-"], input=prelude + scripts + checks, encoding="utf8", timeout=10, check=True
        )
