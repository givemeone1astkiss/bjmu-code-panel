"""Exercise the browser refresh control with synthetic responses and no network."""

import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "src/bjmu_code_panel/web/scripts"


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the browser logic tests")
class ManualRefreshTests(unittest.TestCase):
    def test_only_explicit_refresh_wakes_collectors(self):
        scripts = "\n".join(
            (SCRIPTS / f"{name}.js").read_text(encoding="utf8")
            for name in ("icons", "data", "reports", "app", "live")
        )
        prelude = """
const assert = require('node:assert/strict');
const location = {protocol:'http:', hostname:'127.0.0.1'};
const button = {querySelector:()=>({classList:{add(){},remove(){}}})};
const document = {querySelectorAll:()=>[], getElementById:()=>button, hidden:false};
let clock = 0, scheduled = null;
const performance = {now:()=>clock};
const setTimeout = (fn,ms) => scheduled = {fn,ms};
const clearTimeout = () => scheduled = null;
"""
        checks = """
screen = 'resources';
const messages = [], posts = [];
toast = text => messages.push(text);
render = () => {};
const host = {host:'bjmu', online:false, error:'Disconnected', attempt:95};
const doc = {service:'Coding Panel', now:100, token:'first', display:{pageRefreshSeconds:0},
             tasks:[], resources:[host]};
let requested = 1, badPost = false, badGet = false;
const fetch = async (url, options) => {
  if (url === '/api/snapshot' && !options.method)
    return {ok:!badGet, json:async()=>({revision:'one', snapshot:structuredClone(doc)})};
  posts.push([url, options.method, options.headers['X-Panel'], JSON.parse(options.body)]);
  return {ok:!badPost, json:async()=>({requested})};
};
(async () => {
  await refresh(false, true);
  await refresh(false);
  assert.equal(posts.length, 0);
  assert.equal(scheduled, null);
  doc.token = 'after-restart';
  await Promise.all([refresh(true), refresh(true)]);
  assert.deepEqual(posts, [['/api/actions', 'POST', 'after-restart', {action:'retryOffline'}]]);
  assert.match(messages.at(-1), /Retry requested/);
  assert.equal(button.disabled, false);
  assert.equal(scheduled.ms, 5000);
  doc.resources = [{host:'bjmu', online:true}];
  await scheduled.fn();
  assert.equal(resources[0].online, true);
  assert.equal(scheduled, null);
  assert.equal(posts.length, 1);

  requested = 0;
  await refresh(true);
  assert.match(messages.at(-1), /^Refreshed/);
  assert.equal(scheduled, null);
  requested = 1;
  doc.resources = [{host:'bjmu', online:true, login_errors:{login02:host}}];
  await refresh(true);
  assert.equal(scheduled.ms, 5000);
  clock += 61000;
  await scheduled.fn();
  assert.equal(scheduled, null);
  assert.equal(posts.length, 3);

  badPost = true;
  doc.display.pageRefreshSeconds = 10;
  await refresh(true);
  assert.equal(fault, '');
  assert.match(messages.at(-1), /Could not request/);
  assert.equal(scheduled.ms, 10000);
  badGet = true;
  await refresh(true);
  assert.ok(fault);
  assert.equal(posts.length, 4);
  badGet = false;
  await scheduled.fn();
  assert.equal(fault, '');
  assert.equal(posts.length, 4);
})().catch(e => {console.error(e); process.exitCode = 1});
"""
        subprocess.run(
            ["node", "-"], input=prelude + scripts + checks, encoding="utf8", timeout=10, check=True
        )
