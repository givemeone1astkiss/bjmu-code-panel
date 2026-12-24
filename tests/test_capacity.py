"""Synthetic resource snapshots. No real service, project files or remote hosts."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

SOURCE = Path(__file__).resolve().parents[1] / "src"
FIXTURE = """
import json
from unittest.mock import patch
from bjmu_code_panel import capacity

def card(index, **kw):
    return dict(index=index, owners=[], tasks=[], load=0, used=16, total=81920) | kw

def node(name, **kw):
    return dict(name=name, state='IDLE', cores=48, cpu=0, gpus=1, gpu=0,
                devices=[card(0)]) | kw

def host(name, **kw):
    return dict(host=name, online=True, interval=20, sampled=990) | kw

def cluster(parts, **kw):
    return host('bjmu', partitions=[dict(name=p, members=ns) for p, ns in parts.items()], **kw)

def doc(*hosts):
    return dict(now=1000, service='Coding Panel', token='private-token', resources=list(hosts),
                display={'partitions': {'fast': {'gpuModel': 'A100'}}})

def check_nodes(*nodes, **opts):
    return capacity.summarize(doc(cluster({'fast': list(nodes)})), **opts)
"""


class CapacityTests(unittest.TestCase):
    def check(self, code):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, PYTHONPATH=str(SOURCE), CODING_PANEL_HOME=home)
            env.pop("CODING_PANEL_DATA", None)
            result = subprocess.run(
                [sys.executable, "-B", "-c", FIXTURE + dedent(code)],
                cwd=home,
                env=env,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_partition_memberships_and_login_aliases(self):
        self.check("""
            shared = node('compute', machine_id='c01b01n01', login_alias='login03',
                          state='MIXED', cpu=12)
            sample = doc(cluster({
                'fast': [shared], 'other': [dict(shared, name='alternate')],
                '__unassigned__': [node('skip')], '(null)': [node('skip2')]
            }, logins={'login01': dict(sampled=999, gpu=[card(0)])}))
            rows = capacity.summarize(sample)
            gpu, = rows['gpu']
            cpu, = rows['cpu']
            assert gpu['partitions'] == ['fast','other'] and gpu['idle_indices'] == [0]
            assert gpu['model'] == 'A100' and cpu['candidate_nodes'] == 1
            assert cpu['max_unallocated_cpus'] == 36
            assert capacity.summarize(sample, partition='other')['gpu'] == [gpu]
            assert not capacity.summarize(sample, partition='absent')['gpu']
        """)

    def test_ineligible_nodes_and_unknown_grants(self):
        self.check("""
            states = ['IDLE+DRAIN','DOWN','FAIL','UNKNOWN','ALLOCATED','MAINT','RESERVED','']
            nodes = [node('n'+str(i), state=s) for i,s in enumerate(states)]
            nodes += [node('stale',stale=True), node('full',cpu=48), node('missing',cpu=None),
                      node('over',cpu=49), node('ambiguous',state='MIXED')]
            assert not check_nodes(*nodes)['cpu'] and not check_nodes(*nodes)['gpu']
            assert not check_nodes(node('missing',gpu=None), node('allocated',gpu=1))['gpu']
            assert not check_nodes(node('no-readings',devices=None))['gpu']
            cpu = check_nodes(node('cpu', gpus=0, devices=[]), kind='CPU')
            assert 'gpu' not in cpu and cpu['cpu'][0]['max_unallocated_cpus'] == 48
        """)

    def test_idle_requires_card_evidence_and_unique_indices(self):
        self.check("""
            cards = [card(0),card(1,owners=None),card(2,owners=[{'name':'private-owner'}]),
                     card(3,tasks=[{'job':'private-job'}]),card(4,reserved=True),
                     card(5,load=1),card(6,used=17),card(7,used=None),card(8,used=-1),
                     card(9,load=None),card(10),card(10),card(-1),card(11,load=False)]
            sample = doc(host('Machine', gpu=cards), host('local', gpu=[card(0)]))
            result = capacity.summarize(sample, platform='SSH', details=True, kind='GPU')
            row, = result['gpu']
            assert row['idle_indices'] == [0] and row['candidate_gpus'] == 1
            assert 'cpu' not in result and 'private-' not in json.dumps(result)
            assert 'local' not in result['sources']
            assert not capacity.summarize(sample, platform='machine', min_gpus=2)['gpu']
        """)

    def test_slurm_index_range_and_machine_budget_before_model_filter(self):
        self.check("""
            assert not check_nodes(node('bounds', devices=[card(1)]))['gpu']
            cards = [card(0,name='A100'),card(1,name='L40S')]
            inconsistent = node('mixed', gpus=2, gpu=1, state='MIXED', devices=cards)
            assert not check_nodes(inconsistent)['gpu']
            assert not check_nodes(inconsistent, model='A100')['gpu']
            unknown = node('unknown', model='A100 / L40')
            assert check_nodes(unknown)['gpu'][0]['model'] == 'Unknown'
            assert not check_nodes(unknown, model='A100')['gpu']
            known = node('known', model='A100 / L40S', gpus=2, devices=cards)
            assert not check_nodes(known, model='L40')['gpu']
            assert check_nodes(known, model='l40s')['gpu'][0]['idle_indices'] == [1]
        """)

    def test_only_fresh_sources_offer_capacity(self):
        self.check("""
            sources = dict(offline={'online':False},loading={'loading':True},
                           old={'sampled':949},future={'sampled':1001},
                           missing={'sampled':None},stale={'stale':True})
            sample = doc(*(host(name,gpu=[card(0)],**kw) for name,kw in sources.items()))
            result = capacity.summarize(sample,details=True)
            assert not result['gpu'] and not result['cpu']
            assert set(result['sources']) == set(sources)
            assert all(s['state'] != 'online' for s in result['sources'].values())
            sample = doc(host('local',sampled=950,gpu=[card(0)]))
            assert capacity.summarize(sample)['gpu'][0]['platform'] == 'local'
        """)

    def test_agent_command_uses_read_only_view_and_restricts_output(self):
        self.check("""
            import io
            from contextlib import redirect_stdout
            from bjmu_code_panel import agent, cli, server
            sample = doc(cluster({'fast':[node('one',users=['private-user'])]}))
            sample['tasks'] = [{'name':'private-task'}]
            buf = io.StringIO()
            with patch.object(cli,'own_service',return_value=True), redirect_stdout(buf), \\
                 patch.object(server,'call',return_value={'snapshot':sample}) as api:
                agent.main(['resources','--platform','bjmu','--partition','fast','--type','gpu',
                            '--all','--model','a100','--min-gpus','1'])
                api.assert_called_once_with('/api/snapshot',view='resources')
            assert 'private-' not in buf.getvalue()
            assert json.loads(buf.getvalue())['gpu'][0]['idle_indices'] == [0]
            with patch.object(cli,'own_service',return_value=False), patch.object(server,'call') as api:
                try:
                    capacity.query()
                except ValueError:
                    pass
                else:
                    raise AssertionError('A stopped service must not be sampled')
                api.assert_not_called()
        """)
