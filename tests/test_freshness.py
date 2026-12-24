"""Worktop state and estimate rules against synthetic snapshots, without a live service."""

import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "src/bjmu_code_panel/web/scripts"


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the browser logic tests")
class FreshnessTests(unittest.TestCase):
    def test_worktop_signals(self):
        scripts = "\n".join(
            (SCRIPTS / f"{name}.js").read_text(encoding="utf8")
            for name in ("icons", "data", "projects", "reports", "app", "live")
        )
        checks = """
const now = 10000;
const run = (id, options={}) => ({
  id, name:id, status:'running', platform:'local', events:[], updated:now,
  elapsed_s:300, elapsed_at:now, started:now-300, ...options
});
const manual = run('manual', {updated:now-181, heartbeat_s:180});
const watched = run('watched', {platform:'server', watch_pid:true});
const old = run('old', {
  watch_pid:true, updated:now-500, eta_at:now+300, eta_checked_at:now-500, eta_source:'agent'
});
const done = run('done', {platform:'server', watch_pid:true, status:'done', ended:now-100});
const hosts = [{host:'local', online:true}, {host:'server', online:false}];
const tasks = [manual, watched, old, done];
const reports = [{id:'group', name:'Group', members:['manual','watched']}];
acceptSnapshot({now, resources:hosts, tasks, reports});
const [heartbeat, offline, review, complete] = items;
assert.equal(labels.all, 'Active');
for (const key of Object.keys(labels)) {
  const filter = statusTab(key, 5);
  assert(statusHelp[key].length > 10);
  assert.equal(filter.split('title="' + statusHelp[key] + '"').length, 3);
  assert(filter.includes('aria-description="' + statusHelp[key] + '"'));
  if (!['all', 'archived'].includes(key))
    assert(stateTag(key).includes('title="' + statusHelp[key] + '"'));
}
assert.match(taskStateTag(heartbeat), /Last update/);
assert.match(taskStateTag(offline), /Host offline/);
assert.match(taskStateTag(reportTasks[0]), /Combined report · Stale 1 · Offline 1/);
assert.match(stateTag('failed', null, 'Error "A"'), /Error &quot;A&quot;/);
assert.equal(stateOf(heartbeat), 'lost');
assert.match(statusIssue(heartbeat).title, /heartbeat expired/);
assert.equal(stateOf(offline), 'lost');
assert.equal(statusIssue(offline).label, 'Offline');
assert.equal(stateOf(complete), 'done');
assert.equal(statusIssue(complete), null);
assert.match(statusIssue(reportTasks[0]).title, /heartbeat expired/);
assert.match(statusIssue(reportTasks[0]).title, /Host offline/);
assert.equal(stateOf(review), 'running');
assert.equal(taskTiming(review, now).estimate.review, true);
assert.equal(taskTiming(review, now).remaining, 300);
assert.equal(taskTiming(review, now).progress, 50);
assert.equal(taskTiming(review, now+300).estimate.expired, true);
assert.equal(taskTiming(review, now+300).progress, null);
assert.equal(taskTiming(review, now+300).finish, null);
const expired = run('expired', {eta_at:now-10});
const rate = run('rate', {eta_at:now+100, eta_source:'rate', progress_at:now-300});
const queue = run('queue', {status:'queued', started:null, etd_at:now-1});
const cleared = run('cleared', {events:[
  {changes:{eta_at:now-20}, actor:'Agent', at:now-300, status:'running'},
  {changes:{eta_at:null}, actor:'PID', at:now-10, status:'running'}
]});
acceptSnapshot({now, resources:hosts, tasks:[expired,rate,queue,cleared]});
for (const item of items) {
  assert.equal(taskTiming(item, now).estimate.expired, true);
  assert.equal(taskTiming(item, now).remaining, null);
  assert.equal(stateOf(item), item.status);
}
cleared.events[1].actor = 'Agent';
assert.equal(lastExpiredEstimate(cleared), null);
"""
        prelude = (
            "const assert=require('assert').strict, location={protocol:'http:'};\n"
            "const document={querySelectorAll:()=>[]};\n"
        )
        subprocess.run(
            ["node", "-"], input=prelude + scripts + checks, encoding="utf8", timeout=10, check=True
        )

    def test_disabling_bjmu_invalidates_cached_views(self):
        scripts = "\n".join(
            (SCRIPTS / f"{name}.js").read_text(encoding="utf8")
            for name in ("icons", "data", "projects", "reports", "live", "assets")
        )
        prelude = """
const assert = require('assert').strict, location = {protocol:'http:'};
const document = {querySelectorAll:()=>[], getElementById:()=>({addEventListener(){}})};
"""
        checks = """
const enabled = (enabled) => ({platforms:{bjmu:{enabled}}});
const local = {host:'local', online:true};
const hosts = [{host:'bjmu', online:true}, local];
const tasks = ['bjmu', 'local'].map(platform => ({
  id:platform, name:platform, status:'done', platform, events:[]
}));
for (const view of ['overview', 'resources', 'assets']) {
  screen = view;
  const doc = {display:enabled(true), now:5, tasks, resources:hosts,
    assets:[{id:'remote'}], projects:[{id:'study'}],
    reports:[{id:'combined', name:'Combined', members:['bjmu','local']}]};
  acceptSnapshot(doc);
  snapshots.set(view, {doc});
}
deviceFilter = resourceSelect = 'bjmu';
assert.equal(reportTasks.length, 1);
assert.equal(assetView.items.length, 1);
screen = 'resources';
acceptSnapshot({display:enabled(false), resources:[local], tasks:[tasks[1]]});
assert.deepEqual(resources, [local]);
assert.equal(resourceNames.has('bjmu'), false);
assert.notEqual(resourceSelect, 'bjmu');
assert.equal(deviceFilter, '');
assert.equal(snapshots.size, 0);
assert.equal(assetView.items, null);
assert.equal(items.length + reportTasks.length + systems.length + projects.length, 0);
screen = 'overview';
acceptSnapshot({display:enabled(false), resources:[local], tasks:[tasks[1]], now:6});
assert.deepEqual(items.map(t => t.id), ['local']);
assert.deepEqual(resources, [local]);
acceptSnapshot({display:enabled(true), resources:hosts, tasks, now:7});
assert.deepEqual(items.map(t => t.id), ['bjmu','local']);
"""
        subprocess.run(
            ["node", "-"], input=prelude + scripts + checks, encoding="utf8", timeout=10, check=True
        )
