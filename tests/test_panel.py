"""Isolated acceptance tests. No WSL, remote login or existing config is required."""

import datetime as dt
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src"
TEMPLATE = SOURCE / "bjmu_code_panel/defaults/config.example.json"


class PanelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(
            os.environ, CODING_PANEL_HOME=tmp.name, PYTHONPATH=str(SOURCE), PYTHONUTF8="1"
        )
        self.env.pop("CODING_PANEL_DATA", None)
        self.env.pop("CODING_PANEL_PROJECT", None)

    def invoke(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-B", *args],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=25,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def cli(self, *args, **kwargs):
        return self.invoke(str(ROOT / "panel.py"), *args, **kwargs)

    def agent(self, *args):
        return json.loads(self.cli("agent", *args).stdout)

    def test_init_never_overwrites_user_settings(self):
        self.cli("init")
        config = self.home / "config.json"
        self.assertEqual(config.read_bytes(), TEMPLATE.read_bytes())
        user_config = '# A local customization\n{"pageRefreshSeconds": 9}'
        config.write_text(user_config, encoding="utf8")
        self.cli("init")
        self.assertEqual(config.read_text(encoding="utf8"), user_config)
        config.write_text('{"port": false}', encoding="utf8")
        self.assertIn("port", self.cli("start", success=False).stderr)
        self.assertFalse((self.home / "data/service.json").exists())

    def test_typed_project_notes_and_task_ownership(self):
        self.cli("init")
        self.agent(
            "register",
            "--project",
            "Study",
            "--name",
            "Evaluate",
            "--description",
            "Compare models",
            "--type",
            "CPU",
            "--id",
            "eval",
        )
        self.agent("update", "eval", "--note", "10 batches checked")
        self.agent("update", "eval", "--status", "done", "--note", "All outputs verified")
        base = ("log", "--project", "Study", "--note", "Review evidence")
        note = self.agent(*base, "--task", "eval", "--type", "CHECK")
        self.assertEqual((note["type"], note["task"]), ("check", "eval"))
        self.assertEqual(self.agent(*base)["type"], "result")
        self.agent(*base, "--type", "new", "--title", "Second validation round")
        self.cli("agent", *base, "--title", "   ", success=False)
        self.cli("agent", *base, "--type", "archive", success=False)
        self.cli(
            "agent", "log", "--project", "Other", "--task", "eval", "--note", "Wrong", success=False
        )
        self.assertFalse((self.home / "projects/Other").exists())
        events = self.agent("projects")[0]["events"]
        self.assertEqual(
            [e["type"] for e in events], ["new", "check", "result", "check", "result", "new"]
        )
        self.assertEqual(events[3]["name"], "Evaluate")
        self.assertEqual(events[-1]["title"], "Second validation round")
        self.assertEqual(self.agent("show", "eval")["revision"], 3)
        stored = [
            json.loads(line) for line in Path(note["log"]).read_text(encoding="utf8").splitlines()
        ]
        self.assertEqual([e["type"] for e in stored], [e["type"] for e in events])

    def test_project_summary_has_its_own_type_without_a_heading(self):
        self.cli("init")
        base = ("log", "--project", "Study")
        receipt = self.agent(*base, "--type", "SUMMARY", "--note", "Use the smaller model next.")
        self.assertEqual(receipt["type"], "summary")
        self.assertIsNone(receipt["task"])
        old_style = self.agent(
            *base, "--type", "result", "--title", "Project Summary", "--note", "Earlier runs agree."
        )
        self.assertEqual(old_style["type"], "summary")
        self.agent(*base, "--type", "result", "--note", "Verified the output files.")
        self.agent(
            *base,
            "--type",
            "result",
            "--title",
            "Validation across seeds",
            "--note",
            "All runs passed.",
        )
        stored = [
            json.loads(line)
            for line in Path(receipt["log"]).read_text(encoding="utf8").splitlines()
        ]
        events = self.agent("projects")[0]["events"]
        self.assertEqual([e["type"] for e in events], ["summary", "summary", "result", "result"])
        self.assertEqual(stored, events)
        self.assertTrue(all("title" not in e and "task" not in e for e in events[:2]))
        self.assertEqual(events[-1]["title"], "Validation across seeds")
        self.assertEqual(self.agent("list", "--project", "Study"), [])

    def test_summary_legacy_headings_and_independent_history(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import project_log
def note(at, **extra):
    return dict(at=at, actor="Agent", action="note", note="Observed.") | extra
original=[note(1),note(2,type="result"),note(3,type="result",title=" Project SUMMARY "),
          note(4,task="trial"),note(5,title="Validation"),note(6,type="check"),
          note(7,type="summary",actor="Worktop")]
view=project_log._select(original,None)
assert [e["type"] for e in view]==["summary","summary","summary","result","result","check"]
assert "title" not in view[2] and "title" in original[2] and "type" not in original[0]
rows=[note(i,type="summary") for i in range(45)]+[note(i+45,task="t",type="result") for i in range(45)]
view=project_log._select(rows,None)
assert [e["type"] for e in view]==["summary"]*40+["result"]*40
assert view[0]["at"]==5 and view[40]["at"]==50
""",
        )

    def test_log_keeps_the_linked_result_and_preserves_independent_notes(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import project_log
event = dict(at=100, actor='Agent', action='update', status='done', task='slurm-123',
             name='Trial 1', changes={'note':'All batches verified.'})
note = dict(at=108, actor='Agent', action='note', note='Set-Trial 1 123. All batches verified.')
def view(*notes):
    return project_log._select([event, *notes], None)
assert [r.get('task') for r in view(note)] == ['slurm-123']
assert len(view(dict(note, task='slurm-123', note='All batches verified.'))) == 1
for independent in (
    dict(note, note='Set-Trial 1 124. All batches verified.'),
    dict(note, note='Set-Trial 1 123. Compared both runs. All batches verified.'),
    dict(note, note='All batches verified.'),
    dict(note, title='Independent cross-check'),
    dict(note, at=300),
    dict(note, type='check'),
):
    assert len(view(independent)) == 2, independent
""",
        )

    def test_project_log_excludes_operations_and_preserves_history(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import json
from bjmu_code_panel import records, server
def tasks():
    return server.snapshot('overview')['projects'][0]['events']
def change(patch, actor='Agent'):
    records.edit('eval',patch,actor)
records.edit('eval', dict(project='Study', name='Evaluate', description='Compare', platform='local'),
             create=True)
change({'note':'Batch 1 done'})
change({'stage':'auto'},'Progress file')
change({'status':'done'},'Slurm')
change({'note':'Metrics verified'})
change({'pinned':True},'Worktop')
change({'archived':True},'Worktop')
records.archive_project('study',True)
records.archive_project('study',False)
assert [e['type'] for e in tasks()] == ['new','check','result']
assert all(e['actor']=='Agent' for e in tasks())
assert {e['actor'] for e in records.read(records.taskpath('eval'))['events']} == {
    'Agent','Progress file','Slurm','Worktop'}
log = records.record_path(records.LOGS['projects'], 'Study')
data = [json.loads(line) for line in log.read_text(encoding='utf8').splitlines()]
assert {'archive','restore'} <= {e['action'] for e in data}
for e in data:
    e.pop('type',None)
data.extend([dict(actor='Agent',action='note',at=20,note='Reviewed comparison'),
             dict(actor='Agent',action='note',at=21,note='Document created · Demo')])
for i in range(50):
    data.append(dict(actor='Agent',action='update',task='eval',at=30+i,status='running',
                     changes={'note':str(i)}))
log.write_text(''.join(json.dumps(e)+chr(10) for e in data)+'{', encoding='utf8')
before=log.read_bytes()
entries=tasks()
assert [e['type'] for e in entries] == ['new','result','summary'] + ['check']*40
assert entries[3]['changes']['note']=='10' and entries[-1]['changes']['note']=='49'
entries[-1]['changes']['note']='polluting cache'
assert tasks()[-1]['changes']['note']=='49' and before==log.read_bytes()
log.write_bytes(before[:-1])
records.project_note('Study','New decision on scores')
assert tasks()[-1]['note']=='New decision on scores'
""",
        )

    def test_only_bjmu_and_laptop_on_first_start(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import server
from bjmu_code_panel.configuration import CONFIG, FILES
from bjmu_code_panel.build import render
doc=server.snapshot()
assert [row['host'] for row in doc['resources']] == ['bjmu', 'local']
assert not doc['tasks'] and not doc['projects'] and not doc['reports']
assert not FILES.current[0] and not FILES.current[1]['assets']
assert not doc['display']['servers'] and not doc['display']['taskNames']
assert CONFIG['port']==8765 and CONFIG['wsl']=='Ubuntu'
assert not doc['config_warning']
page=render(4321)
assert '127.0.0.1:4321' in page and 'data:font/woff2;base64,' in page
assert all(k not in page for k in ['<!--CSS-->','<!--LIVE-->','<!--PORT-->'])
""",
        )
        for cmd in ["list", "projects", "docs", "assets", "reports"]:
            self.assertEqual(self.agent(cmd), [])

    def test_bjmu_switch_applies_to_all_views_without_rewriting_archives(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import json
from unittest.mock import patch
from bjmu_code_panel import records, reporting, server, cli, configuration
files = configuration.FILES
assert configuration.validate({})[2]['platforms']['bjmu']['enabled'] is True
for uid, platform in [('cluster','bjmu'),('desktop','local'),('other','local')]:
    records.edit(uid,dict(name=uid,project='Study',status='done',
        platform=platform,description='Toggle test'),create=True)
reporting.change_report('group','Batch','Mixed platforms',['desktop','cluster','other'])
original = records.taskpath('cluster').read_bytes()
asset = dict(name='Corpus',description='Test',locations={'bjmu':'/lustre1/data','local':'/data'})
remote = dict(name='Remote',description='Test',locations={'bjmu':'/lustre1/remote'})
def configure(setting):
    config = dict(bjmu=dict(enabled=setting),assets={'datasets':{'corpus':asset,'remote':remote}},
                  ssh={'servers':{'Lab':dict(address='lab.invalid',port=22,user='example')}},
                  taskNames={'cluster':'Hidden job','desktop':'Local job'})
    files.path.write_text(json.dumps(config),encoding='utf8')
    files.refresh()
    assert not files.current[2], files.current[2]
for off in (False, 'disabled'):
    configure(off)
    for view in (None, 'overview','resources','assets','doc'):
        doc=server.snapshot(view)
        assert doc['display']['platforms']['bjmu']=={'enabled':False}
        assert 'cluster' not in doc['display'] and 'nodes' not in doc['display']
        assert 'Hidden job' not in json.dumps(doc)
        if view in ('overview','resources',None):
            assert [r['host'] for r in doc['resources']]==['Lab','local']
            assert {t['id'] for t in doc['tasks']}=={'desktop','other'}
        if view in (None,'overview'):
            assert doc['reports'][0]['members']==['desktop','other']
            assert all(e.get('task')!='cluster' for e in doc['projects'][0]['events'])
        if view=='assets':
            assert [a['id'] for a in doc['assets']]==['corpus']
            assert [v['platform'] for v in doc['assets'][0]['locations']]==['local']
    with (patch.object(cli.os,'name','nt'), patch.object(cli.shutil,'which',return_value='wsl'),
          patch.object(cli.subprocess,'run') as run):
        run.return_value.returncode=0
        assert cli.check(files.settings,files.current[1])==0 and run.call_count==1
        assert 'python3' in run.call_args.args[0][-1]
    server.action(dict(action='pin',report='group',members=['desktop','other'],value=True))
    assert records.taskpath('cluster').read_bytes()==original
    configure(True)
    restored=server.snapshot()
    assert restored['resources'][0]['host']=='bjmu'
    assert restored['reports'][0]['members']==['desktop','cluster','other']
    assert len(server.snapshot('assets')['assets'])==2
configure('disabled')
""",
        )
        self.assertEqual({t["id"] for t in self.agent("list")}, {"desktop", "other"})
        self.assertEqual(self.agent("reports")[0]["members"], ["desktop", "other"])
        self.assertNotIn("cluster", self.agent("projects")[0]["tasks"])
        self.assertEqual(self.agent("assets", "--platform", "bjmu"), [])
        self.cli("agent", "show", "cluster", success=False)
        self.agent("asset-add", "--id", "corpus", "--platform", "Lab", "--path", "/cache")
        cfg = json.loads((self.home / "config.json").read_text(encoding="utf8"))
        self.assertIn("bjmu", cfg["assets"]["datasets"]["corpus"]["locations"])

    def test_runtime_forecast_and_slurm_cost(self):
        self.cli("init")
        job = self.agent(
            "register",
            "--name",
            "Batch",
            "--description",
            "Measure a run.",
            "--platform",
            "bjmu",
            "--slurm",
            "--ref",
            "42",
            "--status",
            "queued",
            "--partition",
            "gpu_h100",
            "--gpus",
            "4",
            "--estimated-hours",
            "2",
        )
        self.assertEqual((job["gpu_requested"], job["gpu_count"]), (4, 0))
        self.assertEqual((job["budget_cny"], job["cost_cny"]), (96, None))
        uid = job["id"]
        revised = self.agent("update", uid, "--estimated-s", "5400")
        self.assertEqual(revised["budget_cny"], 72)
        self.assertIsNone(revised["eta_at"])
        self.cli("agent", "update", uid, "--estimated-hours", "-1", success=False)
        self.cli("agent", "update", uid, "--budget", "100", success=False)
        self.invoke(
            "-c",
            """
from unittest.mock import patch
from bjmu_code_panel import records, server, collect
uid = "slurm-42"
def read():
    return records.read(records.taskpath(uid))
def sample(state, **kw):
    row=dict(state=state,part='gpu_h100',reason='',request='gpu:4',**kw)
    collect.reconcile_jobs({"42":row},{"42":read()})
    return read()
now = int(read()['created']) + 86400
with patch('time.time',return_value=now):
    run=sample("RUNNING",elapsed=1800,start=now-1800,gpu_count=2,cpu_count=64)
    assert run['budget_cny']==36
    run=records.edit(uid,dict(eta_at=now+1800))
    assert run["estimated_s"]==3600 and run["budget_cny"]==24
    run=records.edit(uid,dict(estimated_s=7200))
    assert run["eta_at"]==now+5400 and run["budget_cny"]==48
    run=records.edit(uid,dict(started=now-900,eta_at=now+1800))
    assert run['budget_cny']==18
    done=sample("COMPLETED",elapsed=1800,start=now-1800,end=now,gpu_count=2,cpu_count=64)
    assert done["elapsed_s"]==900 and done["billed_seconds"]==1800
    assert done["budget_cny"]==18 and done["cost_cny"]==12
    row=server.snapshot('overview')['tasks'][0]['execution'][0]
    assert row['finished'] and row['cost_cny']==12
""",
        )
        (self.home / "config.json").write_text(
            '{"bjmu":{"partitions":{"gpu_h100":{"hourlyRate":6}}}}', encoding="utf8"
        )
        self.assertEqual(self.agent("show", uid)["cost_cny"], 12)
        self.assertEqual(self.agent("list")[0]["budget_cny"], 18)

    def test_billing_overrides_unknown_and_free_resources(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import copy
from bjmu_code_panel import billing, configuration, reporting
display=copy.deepcopy(configuration.FILES.current[1])
def calc(**fields):
    t=dict(platform="bjmu",status="done",estimated_s=7200,billed_seconds=900) | fields
    billing.price(t,display,t["status"]=="done")
    return t["budget_cny"],t["cost_cny"]
for part in ('cn-short','cn-long'):
    assert calc(partition=part,cpu_count=16)==(3.2,0.4)
assert calc(partition='fat2way',cpu_count=32)==(10.24,1.28)
assert calc(partition='debug')==calc(node='login03')==calc(platform='local')==(0,0)
assert calc(ref='login03-1234')==(0,0)
assert calc(partition='gpu_l40',gpu_requested=2)==(11.6,None)
assert calc(partition='gpu_l40',gpu_count=2,estimated_s=None)==(None,1.45)
assert calc(partition='gpu_l40',billed_seconds=0)==(None,0)
assert calc(partition='unknown',cpu_count=32)==(None,None)
display['nodes']={'n1':dict(hourlyRate=5),'n2':dict(hourlyRate=0)}
assert calc(partition='gpu_a800',gpu_count=2,node='n1')==(20,2.5)
assert calc(partition='gpu_a800',gpu_count=2,node='n2')==(0,0)
assert calc(partition='gpu_a800',gpu_count=2,node='n1,n2')==(None,None)
display['servers']={'Box':{}, 'Rent':dict(hourlyRate=2),'Pool':dict(hourlyRate=2,billingUnit='gpu')}
assert calc(platform='Box')==(0,0)
assert calc(platform='Rent',gpu_count=8)==(4,0.5)
assert calc(platform='Pool',gpu_count=8)==(32,4)
for bad in (-1,True,"12",float('nan'),float('inf')):
    try:
        configuration.validate(dict(bjmu=dict(nodes=dict(n1=dict(hourlyRate=bad)))))
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
a=dict(id='a',status='done',platform='bjmu',partition='cn-long',compute_type='CPU',
    cpu_count=10,billed_seconds=1800,estimated_s=3600)
b=dict(a,id='b',status='running',estimated_s=7200)
reporting.prepare_reports([a,b],[],display)
row,=reporting.hardware([a,b],reporting.device_index([],display))
assert row['budget_cny']==3 and row['cost_cny'] is None and not row['finished']
""",
        )

    def test_ssh_runtime_and_verified_finish(self):
        self.cli("init")
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        (self.home / "config.json").write_text(
            json.dumps(
                dict(
                    ssh=dict(
                        servers=dict(
                            Lab=dict(address="lab.invalid", user="example", port=22, hourlyRate=12)
                        )
                    )
                )
            ),
            encoding="utf8",
        )
        task = self.agent(
            "register",
            "--platform",
            "Lab",
            "--name",
            "Test",
            "--description",
            "Test",
            "--type",
            "CPU",
            "--started",
            (now - dt.timedelta(hours=1)).isoformat(),
            "--eta",
            (now + dt.timedelta(hours=1)).isoformat(),
        )
        uid = task["id"]
        new = self.agent("heartbeat", uid, "--remaining-s", "900")
        self.assertAlmostEqual(new["estimated_s"], new["eta_at"] - new["started"], delta=0.01)
        self.assertAlmostEqual(new["budget_cny"], new["estimated_s"] / 300, places=3)
        done = self.agent(
            "update",
            uid,
            "--status",
            "done",
            "--ended",
            (now - dt.timedelta(minutes=30)).isoformat(),
        )
        self.assertEqual(done["cost_cny"], 6)

    def test_slurm_updates_require_registration(self):
        self.cli("init")
        fake_queue = """from bjmu_code_panel import collect,records
sample=dict(state='RUNNING',elapsed=24,part='gpu',request='gpu:1',gpu_count=1,reason='')
rows={t['ref']:t for t in records.all_tasks()}
collect.reconcile_jobs({'100':sample,'200':sample},rows)
"""
        self.invoke("-c", fake_queue)
        self.assertEqual(self.agent("list"), [])
        job = [
            "register",
            "--project",
            "Test",
            "--name",
            "Run",
            "--description",
            "Verify bookkeeping.",
            "--platform",
            "bjmu",
            "--slurm",
            "--ref",
            "100",
            "--status",
            "queued",
        ]
        t = self.agent(*job)
        self.assertEqual(t["status"], "queued")
        self.invoke("-c", fake_queue)
        self.assertEqual(self.agent(*job)["status"], "running")
        self.assertEqual(len(self.agent("list")), 1)
        self.assertEqual(self.agent("show", t["id"])["gpu_count"], 1)
        job[2] = "Elsewhere"
        self.assertIn("another project", self.cli("agent", *job, success=False).stderr)
        self.assertEqual(self.agent("show", t["id"])["project"], "Test")

    def test_project_scoped_queries_are_literal_and_read_only(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import records
for uid, name in [('first', '研究 [1]'), ('other', '研究 1'), ('saved', '研究 [1]')]:
    records.edit(uid, dict(project=name, name='Same title', description='Verify scope',
        status='done'), create=True)
records.edit('saved', dict(archived=True))
""",
        )
        scope = ("--project", "研究 [1]")
        self.assertEqual(self.agent("projects", "--names-only"), ["研究 1", "研究 [1]"])
        rows = self.agent("list", *scope)
        self.assertEqual({t["id"]: t["archived"] for t in rows}, {"first": False, "saved": True})
        self.assertEqual([t["id"] for t in self.agent("list", *scope, "--active")], ["first"])
        self.assertEqual(self.agent("show", "first", *scope)["project"], "研究 [1]")
        self.assertEqual(len(self.agent("list")), 3)
        for row in rows:
            folder = self.home / "projects/研究 [1]/tasks" / row["id"]
            self.assertEqual(Path(row["archive"]), folder)
            self.assertEqual(Path(row["log"]), folder / "events.jsonl")
            self.assertEqual(Path(row["progress"]), folder / "progress.json")
        denied = self.cli("agent", "show", "other", *scope, success=False)
        self.assertEqual(denied.stdout, "")
        self.assertIn("Record not found", denied.stderr)
        self.assertEqual(self.agent("list", "--project", "Missing"), [])
        self.assertFalse((self.home / "projects/Missing").exists())
        for bad in ("", "../研究 1", "*"):
            self.assertEqual(self.cli("agent", "list", "--project", bad, success=False).stdout, "")
        # A misplaced record must not leak through a scoped query.
        file = self.home / "projects/研究 [1]/tasks/first/task.json"
        record = json.loads(file.read_text(encoding="utf-8"))
        record["project"] = "研究 1"
        file.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.agent("list", *scope, "--active"), [])
        self.cli("agent", "show", "first", *scope, success=False)

    def test_scoped_reads_do_not_scan_siblings(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import sys
from pathlib import Path
from bjmu_code_panel import agent, records
for project in ('Study', 'Other'):
    records.edit(project, dict(project=project, name='Same', description='Check scope'), create=True)
def check(event, args):
    if event in ('os.scandir', 'open') and isinstance(args[0], str):
        path = Path(args[0])
        if path == records.PROJECTS or path.is_relative_to(records.PROJECTS / 'Other'):
            raise AssertionError(f'Unexpected {event}: {path}')
sys.addaudithook(check)
for command in (['list'], ['list', '--active'], ['list', '--stale'], ['show','Study']):
    assert agent.main(command + ['--project','Study']) == 0
""",
        )

    def test_report_actions_validate_the_whole_visible_group(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import records,reporting,server
def act(action,members,value=True):
    result=server.action(dict(action=action, report='batch', members=members, value=value))
    assert result['id']=='report:batch'
def reject(members):
    try:
        act("archive",members)
    except ValueError:
        return
    raise AssertionError('Unexpected archive')
def get(uid):
    return records.read(records.taskpath(uid))
ids=['one','two','three']
for uid in ids:
    records.edit(uid, dict(project='Hidden' if uid=='three' else 'Study',
        name=uid, description='Test',status='running' if uid=='two' else 'done'),create=True)
reporting.change_report('batch','Batch','Verify grouping',ids)
reject(ids)
assert not any(get(uid)['archived'] for uid in ids)
records.edit('two',{'status':'done'})
records.archive_project(get('three')['project_id'],True)
reject(ids)
assert not any(get(uid)['archived'] for uid in ids)
visible=server.snapshot()['reports'][0]['members']
assert visible==ids[:2]
act('pin',visible)
assert [get(uid)['pinned'] for uid in ids]==[True,True,False]
act('pin',visible,False)
assert not any(get(uid)['pinned'] for uid in ids)
act('archive',visible)
assert [get(uid)['archived'] for uid in ids]==[True,True,False]
assert not server.snapshot()['reports']
assert len(records.all_tasks())==3
""",
        )

    def test_archived_task_delete_scopes_and_group_membership(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import records, reporting, server
from unittest.mock import patch
def delete(t, **overrides):
    payload = dict(action='deleteTask', id=t['id'], revision=t['revision'], created=t['created'])
    return server.action({**payload, **overrides})
def reject(t, **overrides):
    try:
        delete(t, **overrides)
    except ValueError:
        return
    raise AssertionError('Unexpected deletion')
ids = ['alpha', 'beta', 'gamma']
for uid in ids:
    records.edit(uid, dict(name=uid, description='Check deletion', project='Study', status='done'), create=True)
reporting.change_report('group', 'Group', 'Results', ids)
path = records.taskpath('alpha')
log = path.with_name('events.jsonl')
extra = path.with_name('extra.txt')
extra.write_text('preserve me')
reject(records.read(path))
t = records.edit('alpha', {'archived': True})
reject(t, id='../alpha')
reject(t, path=str(path))
reject(t, created=t['created'] - 1)
reject(t, revision=True)
records.edit('alpha', {'archived': False})
reject(t)
current = records.edit('alpha', {'archived': True})
reject(t)
records.archive_project('study', True)
reject(current)
records.archive_project('study', False)
with patch("bjmu_code_panel.archiving.project_entry", side_effect=ValueError):
    reject(current)
assert records.read(path) == current and 'alpha' in records.project_by_id('study')['tasks']
assert reporting.reports()['group']['members'] == ids
original = log.read_bytes()
assert delete(current)['id'] == 'alpha'
assert not path.exists() and log.read_bytes() == original and extra.read_text() == 'preserve me'
assert set(records.project_by_id('study')['tasks']) == {'beta', 'gamma'}
assert records.project_by_id('study')['events'][-1]['action'] == 'detach'
assert reporting.reports()['group']['members'] == ['beta', 'gamma']
reject(current)
reporting.update_report_tasks('group', ['beta', 'gamma'], 'archived', True)
delete(records.read(records.taskpath('beta')))
assert not reporting.reports() and records.read(records.taskpath('gamma'))['archived']
""",
        )

    def test_archived_project_deletion_and_restore(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from bjmu_code_panel import records, reporting, server
def request(p):
    return dict(action='deleteProject', project=p['id'], updated=p['updated'])
def reject(p, **overrides):
    try:
        server.action({**request(p), **overrides})
    except ValueError:
        return
    raise AssertionError('Unexpected project deletion')
for uid in ['a', 'b', 'c', 'd']:
    records.edit(uid,dict(name=uid, description='Check project', project='Study' if uid in 'ab' else 'Other',
        status='queued' if uid=='a' else 'done'),create=True)
records.edit('b', {'archived':True})
reporting.change_report('group', 'Group', 'Results', ['a','b','c','d'])
folder = records.project_folder('Study')
article = folder/'doc'/'Test'/'index.html'
article.parent.mkdir()
article.write_text('Page')
reject(records.project_by_id('study'))
old = records.archive_project('study', True)
assert server.snapshot()['reports'][0]['members'] == ['c','d']
reject(old)
records.edit('a', {'status':'done'})
reject(old)
server.action(dict(action='archiveProject',project='study',value=False))
assert server.snapshot()['reports'][0]['members'] == ['a','c','d']
assert records.read(records.taskpath('b'))['archived']
p = records.archive_project('study', True)
reject(p, project='../study')
reject(p, path=str(folder))
reject(p, updated=p['updated']-1)
assert server.action(request(p)) == {'id':'study'}
assert not folder.exists() and not records.project_by_id('study')
assert {t['id'] for t in records.all_tasks()} == {'c','d'}
assert reporting.reports()['group']['members'] == ['c','d']
saved, = (records.PROJECTS/'.trash').iterdir()
assert (saved/'doc'/'Test'/'index.html').read_text() == 'Page'
assert (saved/'tasks'/'b'/'task.json').exists() and (saved/'events.jsonl').exists()
reject(p)
""",
        )

    def test_job_start_times(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import time
from bjmu_code_panel import collect,records
now=int(time.time())
def observe(state,start,elapsed=0,end=None):
    t=records.read(records.taskpath('queue'))
    sample=dict(state=state,part='gpu',request='gpu:1',reason='',
        elapsed=elapsed,start=start,end=end)
    collect.reconcile_jobs({'23':sample},{'23':t})
    return records.read(records.taskpath('queue'))
records.edit('queue',dict(name='Test',description='Test',status='queued',slurm=True),create=True)
q=observe('PENDING',now+300)
assert q['etd_at']==now+300 and q['started'] is None and not q['elapsed_s']
assert observe('PENDING',None)['etd_at'] is None
r=observe('RUNNING',now-7200,7200)
assert r['started']==now-7200 and r['etd_at'] is None
f=observe('COMPLETED',now-7200,7195,now-5)
assert f['started']==now-7200 and f['ended']==now-5
task=records.edit('pid',dict(name='PID',description='Test',pid=44,watch_pid=True),create=True)
collect.reconcile_proc({'44':'identity'},[task],{'44':now-1000})
r=records.read(records.taskpath('pid'))
assert r['started']==now-1000 and abs(r['elapsed_s']-1000)<3
collect.reconcile_proc({'44':'different'},[r],{'44':now-2})
assert records.read(records.taskpath('pid'))['started']==now-1000
""",
        )

    def test_agent_checks_survive_scheduler_and_pid_samples(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import time
from bjmu_code_panel import collect, records
now=int(time.time())
def show(uid):
    return records.read(records.taskpath(uid))
def poll(state, start=None, elapsed=0):
    row=dict(state=state,part='cpu',request='None',reason='',start=start,elapsed=elapsed)
    collect.reconcile_jobs({'42':row},{'42':show('job')})
    return show('job')
records.edit('job',dict(name='Test',description='Test',platform='bjmu',ref='42',
    status='queued',slurm=True,etd_at=now+600),create=True)
assert poll('PENDING')['etd_at']==now+600
records.edit('job',dict(etd_at=now+300,note='Updated reservation'))
assert poll('PENDING',now+900)['etd_at']==now+300
records.edit('job',dict(etd_at=None))
assert poll('PENDING')['etd_at'] is None
assert poll('PENDING',now+500)['etd_at']==now+500
records.edit('job',dict(status='running',started=now-90,eta_at=now+120))
run=poll('RUNNING',now-3600,3600)
assert run['started']==now-90 and run['eta_at']==now+120 and run['etd_at'] is None
assert run['started_source']=='agent' and abs(run['elapsed_s']-90)<3
records.edit('job',dict(started=now-100,eta_at=now+150))
assert poll('RUNNING',None,3600)['started']==now-100
reset=poll('REQUEUED',now+240)
assert reset['started'] is None and reset['started_source'] is None
assert reset['etd_at']==now+240 and reset['eta_at'] is None
assert poll('RUNNING',now-20,20)['started']==now-20
for uid,platform in (('laptop','local'),('remote','ssh01')):
    task=records.edit(uid,dict(name='Test',description='Test',platform=platform,
        pid=45,watch_pid=True,started=now-10,eta_at=now+500),create=True)
    collect.reconcile_proc({'45':'worker'},[task],{'45':now-200})
    assert show(uid)['started']==now-10 and show(uid)['eta_at']==now+500
""",
        )

    def test_completed_job_times_are_cached_without_editing_archives(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import time
from bjmu_code_panel import collect,records,server
now=int(time.time())
task=records.edit('late', dict(name='Late', description='Test', platform='bjmu',
    ref='12', slurm=True, status='done'),create=True)
class Channel:
    def sample(self, active, history):
        self.history=history
        assert not active
        return {'jobs':{'12':dict(state='COMPLETED',start=now-200,end=now-10,elapsed=190,part='gpu_l48',gpu_count=2)}}
c=Channel()
_,times=collect.accounting_times([task],{},c,{})
assert c.history==['12']
data={'accounting':times}
collect.accounting_times([task],data,c,{})
assert c.history==[]
records.atomic(records.RES/'bjmu.json',data)
row=server.snapshot()['tasks'][0]
assert (row['started'],row['ended'],row['elapsed_s'])==(now-200,now-10,190)
assert row['cost_cny']==0.3061 and row['budget_cny'] is None
assert records.read(records.taskpath('late'))==task
""",
        )
        self.assertEqual(self.agent("show", "late")["cost_cny"], 0.3061)

    def test_progress_and_document_lifecycle(self):
        t = self.agent(
            "register",
            "--project",
            "Test",
            "--name",
            "Sample",
            "--description",
            "Check task records.",
            "--platform",
            "local",
            "--type",
            "CPU",
        )
        self.assertTrue(Path(t["log"]).is_file())
        task_id = t["id"]
        record = self.agent(
            "update", task_id, "--current", "2", "--total", "4", "--remaining-s", "120"
        )
        self.assertTrue(record["eta_at"])
        self.assertIsNone(self.agent("update", task_id, "--eta", "unknown")["eta_at"])
        self.agent("update", task_id, "--status", "done", "--note", "Verified.")
        self.assertEqual(self.agent("docs"), [])
        article = self.agent("doc-init", "--project", "Test", "--title", "Result")
        self.assertTrue(Path(article["document"]).is_file())
        self.assertEqual(self.agent("docs")[0]["documents"][0]["title"], "Result")
        self.cli("agent", "doc-init", "--project", "Test", "--title", "Result", success=False)

    def test_stale_heartbeat_listing_is_read_only_and_excludes_managed_jobs(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
import time
from bjmu_code_panel import records
now = time.time()
def make(uid, age, project='Study', status='running', **kwargs):
    t = records.edit(uid,dict(project=project,name=uid,description='Verify heartbeat',
        status=status,heartbeat_s=180,**kwargs),create=True)
    t['updated'] = now-age
    records.atomic(records.taskpath(uid), t)
make('fresh', 1)
make('manual', 600)
make('waiting', 900, status='queued')
make('managed', 600, slurm=True, platform='bjmu', ref='123')
make('process', 600, watch_pid=True, pid=43)
make('finished', 600, status='done')
make('hidden', 600, project='Hidden')
records.archive_project('hidden', True)
""",
        )
        record = self.home / "projects/Study/tasks/manual/task.json"
        original = record.read_bytes()
        stale = self.agent("list", "--stale")
        self.assertEqual([t["id"] for t in stale], ["waiting", "manual"])
        self.assertEqual(self.agent("list", "--project", "Study", "--stale"), stale)
        self.assertEqual(self.agent("list", "--project", "Hidden", "--stale"), [])
        self.assertEqual(self.agent("list", "--project", "Hidden", "--active"), [])
        self.assertEqual([t["id"] for t in self.agent("list", "--project", "Hidden")], ["hidden"])
        self.assertTrue(all(t["heartbeat_stale"] for t in stale))
        self.assertEqual(stale[1]["status"], "running")
        self.assertEqual(stale[1]["heartbeat_s"], 180)
        self.assertTrue(self.agent("show", "manual")["heartbeat_stale"])
        self.assertEqual(original, record.read_bytes())
        self.agent("update", "manual", "--note", "Process and output verified", "--eta", "unknown")
        self.assertFalse(self.agent("show", "manual")["heartbeat_stale"])
        self.assertEqual([t["id"] for t in self.agent("list", "--stale")], ["waiting"])

    def test_view_data_and_incremental_changes(self):
        self.cli("init")
        self.invoke(
            "-c",
            """
from unittest.mock import patch
from bjmu_code_panel import records, server
from bjmu_code_panel.updates import Versions
history = Versions(limit=3)
def poll(previous=None):
    return history.response('overview', server.snapshot('overview'), previous)
def register(uid):
    records.edit(uid, dict(name=uid, project='Experiment', status='done',
                           description='Test view revisions'), create=True)
register('one')
register('two')
first = poll()
rev = first['revision']
idle = poll(rev)
assert list(idle['fields']) == ['now'] and idle['changes'] == {} and idle['revision'] == rev
assert 'samples' not in first['snapshot']['tasks'][0]
assert all('partitions' not in r for r in first['snapshot']['resources'])
records.edit('one', {'archived':True}, 'Worktop')
archived = poll(rev)
patch_one = archived['changes']['tasks']
assert [t['id'] for t in patch_one['items']] == ['one']
assert 'order' not in patch_one and patch_one['items'][0]['archived']
assert 'display' not in archived['fields'] and 'reports' not in archived['changes']
register('three')
added = poll(archived['revision'])
assert added['changes']['tasks']['order'][0] == 'three'
assert len(added['changes']['tasks']['items']) == 1
records.archive_project('experiment', True)
hidden = poll(added['revision'])
assert hidden['changes']['tasks'] == {'order':[], 'items':[]}
assert 'snapshot' in poll(rev)  # old revision evicted
assert len(server.snapshot()['tasks']) == 3  # compatibility API
records.archive_project('experiment', False)
resources = server.snapshot('resources')
assert all(set(t) == {'id','name','project'} for t in resources['tasks'])
assert 'projects' not in resources and 'reports' not in resources
assert 'snapshot' in history.response('resources',resources,hidden['revision'])
with patch.object(server, 'all_tasks', side_effect=AssertionError):
    for name in ['assets', 'doc']:
        doc = server.snapshot(name)
        assert not set(doc).intersection({'tasks','resources','projects','reports'})
doc = dict(now=1, resources=[{'host':'A'}, {'host':'B'}])
rev = history.response('resources',doc,None)['revision']
doc['resources'].reverse()
delta = history.response('resources',doc,rev)
assert delta['changes']['resources'] == {'order':['B','A'], 'items':[]}
""",
        )

    def test_local_service_without_probes(self):
        # Bind the HTTP service in a child, with all resource workers stubbed out.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.cli("init")
        (self.home / "config.json").write_text(json.dumps({"port": port}), encoding="utf8")
        child = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-c",
                "from bjmu_code_panel import server; server.start=lambda stop: []; server.serve()",
            ],
            env=self.env,
            cwd=self.home,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            import time

            for _ in range(80):
                if (self.home / "data/service.json").exists():
                    break
                time.sleep(0.1)
            self.assertIn("Running", self.cli("status").stdout)
            from urllib.request import ProxyHandler, Request, build_opener

            opener = build_opener(ProxyHandler({}))
            url = f"http://127.0.0.1:{port}/api/snapshot"
            headers = {"X-Panel-View": "overview"}
            with opener.open(Request(url, headers=headers), timeout=5) as response:
                first = json.load(response)
            headers["X-Panel-Since"] = first["revision"]
            with opener.open(Request(url, headers=headers), timeout=5) as response:
                delta = json.load(response)
            self.assertEqual(first["snapshot"]["service"], "Coding Panel")
            self.assertEqual(delta["base"], first["revision"])
            self.assertEqual(delta["changes"], {})
            self.assertEqual(list(delta["fields"]), ["now"])
            self.assertIn("Stopped", self.cli("stop").stdout)
            self.assertEqual(child.wait(timeout=8), 0)
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=8)


if __name__ == "__main__":
    unittest.main()
