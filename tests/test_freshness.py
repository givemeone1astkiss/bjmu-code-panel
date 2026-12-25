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
assert.equal(labels.cancelled, 'Canceled');
const keys = ['all','running','queued','failed','done','unknown','lost','cancelled','archived'];
const expectedTabs = (counts={}) => keys.map(k => statusTab(k, counts[k] ?? 0)).join('');
assert.equal(statusTabs([], []), expectedTabs());
assert.equal(statusTabs(visibleTasks(items, 'no-such-task'), []), expectedTabs());
assert.equal(statusTabs(visibleTasks(items, 'watched'), []), expectedTabs({all:1, lost:1}));
assert.doesNotMatch(statusTab('failed', 2), /problem/);
tab = 'cancelled';
const mixed = [heartbeat, offline, review, {status:'unknown'}, {status:'cancelled'}];
assert.equal(statusTabs(mixed, [complete]),
  expectedTabs({all:5, running:1, unknown:1, lost:2, cancelled:1, archived:1}));
const noMatch = statusTabs([review], []);
assert.equal(noMatch, expectedTabs({all:1, running:1}));
assert.match(noMatch, /data-tab="cancelled" aria-pressed="true"/);
tab = 'all';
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

    def test_independent_slurm_and_login_retries(self):
        scripts = "\n".join(
            (SCRIPTS / f"{name}.js").read_text(encoding="utf8")
            for name in (
                "icons",
                "data",
                "projects",
                "reports",
                "live",
                "owners",
                "overview",
                "cluster",
                "resources",
            )
        )
        prelude = """
const assert = require('assert').strict, location = {protocol:'http:'};
const document = {querySelectorAll:()=>[]}, setInterval=()=>{};
"""
        checks = """
const now = Date.now()/1000;
const card = {index:0, load:0, owners:[], used:0, total:2048};
const cluster = {loginNodes:['login01','login02'], loginScanSeconds:300, lustreMounts:['/lustre1']};
const healthy = {host:'bjmu',online:true,sampled:now,interval:60,
  partitions:[{name:'gpu',gpus:2,gpu:0,members:[
    {name:'c01b01n01', gpus:1, devices:[card]},
    {name:'c01b01n02', gpus:1, login_alias:'login02', devices:[card]}]}],
  logins:{login01:{sampled:now},login02:{sampled:now, gpu:[card]}},
  storage:{filesystems:{lustre1:{user:{used:25,limit:100,sampled:now}}}}};
const mainError = {error:'Slurm · login01 · Probe timeout', retry:now+20, failures:1, stale:true};
const retrying = {...healthy, ...mainError};
const offline = {...retrying, online:false, failures:2, retry:now-2};
const login = {error:'login02 · Menu <timeout>', retry:now+20, failures:1};
function onWorktop(host) {
  screen = 'overview';
  acceptSnapshot({display:{cluster}, now, resources:[host],tasks:[
    {id:'id',platform:'bjmu',name:'Job',status:'running',slurm:true,events:[],updated:now}]});
  return stateOf(items[0]);
}
assert.equal(onWorktop(retrying),'running');
assert.equal(onWorktop({...retrying,online:false, loading:true}),'running');
assert.equal(onWorktop(offline),'lost');
assert.equal(slurmIssue({...offline,error:null,loading:true}),'Loading');
assert.equal(slurmIssue({...retrying,online:false,loading:true}),'Retrying');
assert.match(clusterView(healthy).summary,/mini-track idle/);
assert.match(clusterView(retrying).summary,/Retry at/);
assert.doesNotMatch(clusterView(retrying).summary,/Offline|mini-track idle/);
assert.match(clusterView(retrying).details,/Retrying/);
assert.match(clusterView(offline).summary,/Offline · Slurm .*Retrying/);
assert.doesNotMatch(clusterView(offline).summary,/Retry at|mini-track idle/);
assert.match(storageRows(offline),/25%/);
assert.match(resourceDetail(offline,clusterNodes(offline).find(n=>n.name==='login01')),/>Online</);
const partial = {...healthy, login_errors:{login02:login}};
assert.equal(onWorktop(partial),'running');
assert.match(clusterView(partial).summary,/login02 · Menu &lt;timeout&gt;/);
assert.doesNotMatch(clusterView(partial).summary,/Offline/);
assert.equal(clusterView(partial).summary.match(/mini-track idle/g).length,1);
assert.match(resourceNotice({...retrying,login_errors:partial.login_errors}),/<details>/);
assert.equal(resourceNotice(healthy),'');
assert.match(clusterView(healthy).summary,/mini-track idle/);
"""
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
