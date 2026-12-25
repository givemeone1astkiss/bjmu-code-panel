"""Check task and report charges without running the panel or contacting a host."""

import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "src/bjmu_code_panel/web/scripts"


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the browser logic tests")
class CostUiTests(unittest.TestCase):
    def test_execution_charges(self):
        scripts = "\n".join(
            (SCRIPTS / f"{name}.js").read_text(encoding="utf8")
            for name in ("icons", "data", "reports", "live")
        )
        prelude = """
const assert = require('node:assert/strict');
const location = {protocol:'file:'};
const document = {querySelectorAll:()=>[]};
"""
        checks = r"""
display = {platforms:{bjmu:{name:'BJMU HPC'}}};
const renderCharges = (raw,status='running') => executionInfo({raw,status});
const headers = (html) => [...html.matchAll(/role="columnheader">([^<]+)/g)].map(m=>m[1]);
const amounts = (html) => [...html.matchAll(/data-label="Budget \/ Cost"[^>]*>([^<]+)</g)].map(m=>m[1]);
const cpu = {device:'bjmu',type:'CPU',gpus:[],budget_cny:0.0004,cost_cny:null};
const gpu = {device:'host<A>',type:'GPU',gpus:[{model:'L40',count:2}],budget_cny:120,cost_cny:94.7367};
const running = renderCharges({execution:[cpu]});
assert.deepEqual(headers(running), ['Device','Type','Budget / Cost']);
assert.match(running, /BJMU HPC/);
assert.deepEqual(amounts(running), ['¥0.0004']);
assert.match(running, /title="Budget ¥0\.0004"/);
assert.doesNotMatch(running, /Total|title="Cost/);
const done = renderCharges({execution:[gpu]},'done');
assert.deepEqual(headers(done), ['Device','Type','GPUs','Budget / Cost']);
assert.match(done, /host&lt;A&gt;/);
assert.match(done, /L40 × 2/);
assert.deepEqual(amounts(done), ['¥94.74']);
assert.match(done, /title="Cost ¥94\.7367"/);
assert.doesNotMatch(done, /Total|¥120|title="Budget/);
for (const status of ['running','queued','unknown']) {
  assert.deepEqual(amounts(renderCharges({execution:[gpu]},status)), ['¥120.00']);
}
for (const status of ['done','failed','cancelled']) {
  assert.deepEqual(amounts(renderCharges({execution:[gpu]},status)), ['¥94.74']);
  assert.deepEqual(amounts(renderCharges({execution:[cpu]},status)), ['—']);
}
const report = renderCharges({
  execution:[{...cpu,finished:false},{...gpu,finished:true}],
  budget_cny:120.0004,cost_cny:null,finished:false,
});
assert.deepEqual(amounts(report), ['¥0.0004','¥94.74','¥120.00']);
assert.match(report, /Total[\s\S]*title="Budget ¥120\.0004"/);
const settled = renderCharges({
  execution:[{...cpu,cost_cny:0.0071},gpu],budget_cny:120.0004,cost_cny:94.7438,finished:true,
});
assert.deepEqual(amounts(settled), ['¥0.0071','¥94.74','¥94.74']);
assert.match(settled, /Total[\s\S]*title="Cost ¥94\.7438"/);
const free = {platform:'local',compute_type:'CPU',budget_cny:0,cost_cny:0};
assert.deepEqual(amounts(renderCharges(free)), ['¥0.00']);
assert.deepEqual(amounts(renderCharges(free,'done')), ['¥0.00']);
const legacy = renderCharges({execution:[{device:'local',type:'CPU'}]});
assert.deepEqual(amounts(legacy), ['—']);
assert.doesNotMatch(legacy, /¥|undefined|null|NaN/);
"""
        subprocess.run(
            ["node", "-"], input=prelude + scripts + checks, encoding="utf8", timeout=10, check=True
        )
