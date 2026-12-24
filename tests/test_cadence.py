"""Exercise the real worker loop with a deterministic clock and no external probes."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

SOURCE = Path(__file__).resolve().parents[1] / "src"
CLOCK = """
import time
from pathlib import Path
Path('config.json').write_text('{"bjmu": {"enabled": true}}', encoding='utf8')
from bjmu_code_panel import collect, bjmu

class Clock:
    strftime = staticmethod(time.strftime)
    now = 0
    stopped = False
    def monotonic(self):
        return self.now
    def time(self):
        return 1_000_000 + self.now
    def wait(self, seconds):
        assert seconds > 0
        self.now += seconds
    def is_set(self):
        return self.stopped

def run(host, *durations):
    clock = collect.time = Clock()
    starts = []
    def probe(*args):
        starts.append(clock.now)
        if len(starts) > len(durations):
            clock.stopped = True
            return
        duration = durations[len(starts)-1]
        clock.wait(abs(duration))
        if duration < 0:
            raise collect.Unavailable("Probe failed")
        return {}
    collect.sample = probe
    collect.worker(host, clock)
    return starts
"""


class CadenceTests(unittest.TestCase):
    def check(self, code):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, PYTHONPATH=str(SOURCE), CODING_PANEL_HOME=home)
            env.pop("CODING_PANEL_DATA", None)
            result = subprocess.run(
                [sys.executable, "-B", "-c", CLOCK + dedent(code)],
                cwd=home,
                env=env,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_intervals_include_probe_costs(self):
        self.check("""
            assert run('local', 0.8, 1.5) == [0, 5, 10]
            assert run('server', 2, 7) == [0, 20, 40]
            assert run('bjmu', 9, 21) == [0, 60, 120]
            starts = run('local', 12, 1)
            assert starts[1] > 12 and starts[2] == starts[1] + 5
            collect.interval = lambda host: 20 if collect.time.now < 3 else 6
            assert run('server', 1, 2) == [0, 6, 12]
        """)

    def test_failures_back_off_from_finish_until_a_success(self):
        self.check("""
            assert run('server', -3, -5, 7, -2) == [0, 23, 68, 88, 110]
            assert run('bjmu', -9, -2, 10, -1) == [0, 29, 71, 131, 152]
            assert [bjmu.retry_delay(n) for n in range(1,8)] == [20,40,60,60,60,60,60]
            assert run('bjmu', -3, -5, -7, -9, 2, -1) == [0, 23, 68, 135, 204, 264, 285]
            collect.interval = lambda host: 900
            assert run('server', -1) == [0, 901]
        """)

    def test_login_scan_has_its_own_schedule_and_cache(self):
        self.check("""
            from unittest.mock import patch
            clock = bjmu.time = Clock()
            config = bjmu.FILES.current[1]['cluster']
            config.update(loginNodes=['login01','login02','login03'], loginScanSeconds=300)
            cache = collect.RES / "bjmu.json"
            collect.atomic(cache, {"sampled": 123, "online": True})
            seen = []
            def probe(node):
                seen.append((node,clock.now))
                if len(seen)>8:
                    raise bjmu.Stopped()
                clock.wait(3 if node=='login01' else 20)
                return {'login': {'name': node}}
            with patch.object(bjmu.Channel,'sample',side_effect=probe):
                bjmu.login_worker(clock)
            assert seen[:4]==[('login01',30),('login02',33),('login03',53),('login01',90)],seen
            assert seen[7:]==[('login01',330),('login02',333)], seen
            assert set(bjmu.login_snapshot(config,0)['logins']) == set(config['loginNodes'])
            assert collect.read(cache) == {"sampled":123,"online":True}
        """)

    def test_disable_cancels_both_pending_requests(self):
        self.check("""
            import json
            import threading
            from unittest.mock import MagicMock, patch
            entered = {key: threading.Event() for key in ('slurm', 'login')}
            closed = {key: threading.Event() for key in entered}
            def start(*args, **kwargs):
                p = MagicMock()
                def read():
                    request = p.stdin.write.call_args.args[0]
                    key = 'slurm' if isinstance(json.loads(request)['target'], list) else 'login'
                    p.stdin.close.side_effect = closed[key].set
                    entered[key].set()
                    closed[key].wait(4)
                    return b''
                p.stdout.readline.side_effect=read
                return p
            stop = threading.Event()
            with (
                patch.object(bjmu, 'LOGIN_START_DELAY', 0),
                patch.object(collect, 'local', side_effect=lambda pids: {'processes': {}}),
                patch.object(collect.subprocess, 'Popen', side_effect=start) as launch,
            ):
                thread=threading.Thread(target=collect.manage_resources,args=(stop,),daemon=True)
                thread.start()
                try:
                    assert all(event.wait(2) for event in entered.values())
                    Path("config.json").write_text('{"bjmu":{"enabled":false}}', encoding="utf8")
                    collect.FILES.refresh()
                    assert all(event.wait(2) for event in closed.values())
                    assert launch.call_count == 2
                    assert not bjmu.LOGIN_CACHE.exists() and not (collect.RES/'bjmu.json').exists()
                finally:
                    stop.set()
                    thread.join(2)
                assert not thread.is_alive()
        """)

    def test_cold_start_reports_sanitized_diagnostics_and_resets_on_reboot(self):
        self.check("""
            from bjmu_code_panel import server
            clock = bjmu.time = collect.time = server.time = Clock()
            server.BOOT = clock.time()
            failure = dict(stage='exit_prompt', node='login03', timeout_s=20,
                           error='shell_timeout', detail='terminal transcript')
            message = bjmu.bridge_message(failure, 'login04')
            assert message == 'login03 → login04 · Exit prompt timed out (20s)'
            failure.update(stage='slurm_probe', node='untrusted', timeout_s=50)
            message = bjmu.bridge_message(failure, 'login01')
            assert message == 'login01 · Slurm probe timed out (50s)'
            seen = []
            def sample(*args):
                seen.append(server.snapshot('resources')['resources'][0])
                if len(seen) < 3:
                    raise bjmu.Unavailable(message)
                clock.stopped = True
            collect.sample = sample
            collect.worker('bjmu', clock)
            initial, transient, offline = seen
            assert initial['loading'] and not initial.get('error')
            assert transient['loading'] and transient['error'] == 'Slurm · ' + message
            assert not offline['online'] and not offline['loading'] and offline['failures'] == 2
            server.BOOT = clock.time()
            reboot = server.snapshot('resources')['resources'][0]
            assert reboot['loading'] and not {'error', 'retry', 'failures'}.intersection(reboot)
        """)

    def test_route_change_retries_only_failed_remote_probes(self):
        self.check("""
            import threading
            from collections import Counter
            from unittest.mock import patch
            stop = threading.Event()
            calls = Counter()
            recovered = threading.Event()
            def sample(path, host, *args):
                calls[host] += 1
                if host == 'bjmu' and calls[host] > 1:
                    recovered.set()
                    return
                raise collect.Unavailable('test')
            with (
                patch.object(collect, 'sample', side_effect=sample),
                patch.object(collect.network.RouteMonitor, 'changed', side_effect=[False, True, False]),
                patch.object(collect.subprocess, 'Popen') as launch,
            ):
                manager = threading.Thread(target=collect.manage_resources, args=(stop,), daemon=True)
                manager.start()
                try:
                    assert recovered.wait(4), calls
                    assert calls == {'bjmu': 2, 'local': 1}, calls
                    assert not launch.called
                finally:
                    stop.set()
                    manager.join(2)
                assert not manager.is_alive() and not collect.RETRIES.waiting
        """)

    def test_manual_retry_endpoint_is_authenticated_bounded_and_deduplicated(self):
        self.check("""
            import threading, json
            from collections import Counter
            from unittest.mock import patch
            from bjmu_code_panel import server
            Path('config.json').write_text(json.dumps({
                'bjmu': {'enabled': True, 'loginNodes': ['login01']},
                'ssh': {'servers': {'demo': {'address':'example.org','user':'demo','port':22}}}
            }), encoding='utf8')
            collect.FILES.refresh()
            stop = threading.Event()
            attempts = Counter()
            def sample(path, host, *args):
                attempts[host] += 1
                if host != 'local':
                    raise collect.Unavailable('test')
            def login(name):
                attempts[name] += 1
                if attempts[name] == 1:
                    raise bjmu.Unavailable('test')
                return {'login': {'name': name}}
            def until(predicate):
                end = time.monotonic() + 2
                while not predicate() and time.monotonic() < end:
                    time.sleep(.01)
                assert predicate(), attempts
            with (
                patch.object(collect, 'sample', side_effect=sample),
                patch.object(bjmu.Channel,'sample',side_effect=login),
                patch.object(bjmu, 'LOGIN_START_DELAY', 0),
                patch.object(collect.network.RouteMonitor, 'changed', return_value=False),
                server.Server(('127.0.0.1',0), server.Handler) as srv,
            ):
                server.PORT = srv.server_port
                server.HOST = '127.0.0.1:' + str(server.PORT)
                server.URL = 'http://' + server.HOST
                api = threading.Thread(target=srv.serve_forever,daemon=True)
                api.start()
                manager = threading.Thread(target=collect.manage_resources,args=(stop,),daemon=True)
                manager.start()
                try:
                    until(lambda: len(collect.RETRIES.waiting) == 3)
                    url = '/api/actions'
                    token = server.call('/api/snapshot', view='resources')['snapshot']['token']
                    body = {'action':'retryOffline'}
                    for payload, auth, code in [(body, '', 403), (dict(body,host='arbitrary'), token, 400)]:
                        try:
                            server.call(url, payload, auth)
                            raise AssertionError('invalid request accepted')
                        except OSError as e:
                            assert str(code) in str(e)
                    assert server.call(url,body,token)['requested'] == 3
                    assert server.call(url,body,token)['requested'] == 0
                    # An immediate route notification must not repeat even a fast failure.
                    assert collect.RETRIES.request(collect.collector_routes(),network=True) == 0
                    until(lambda: len(collect.RETRIES.waiting) == 2 and attempts['login01'] == 2)
                    assert attempts == {'bjmu':2, 'login01':2, 'local':1, 'demo':2}, attempts
                    until(lambda: not collect.read(bjmu.LOGIN_CACHE).get('login_errors'))
                finally:
                    stop.set()
                    manager.join(2)
                    srv.shutdown()
                    api.join(2)
                assert not manager.is_alive() and not collect.RETRIES.waiting
        """)

    def test_transient_failure_never_advertises_cached_capacity(self):
        self.check("""
            from bjmu_code_panel import server, capacity
            clock = bjmu.time = collect.time = server.time = Clock()
            server.BOOT=clock.time()
            cache = collect.RES / 'bjmu.json'
            collect.atomic(cache,dict(online=True,sampled=clock.time(),partitions=[]))
            seen=[]
            def sample(*args):
                if len(seen)>4:
                    raise SystemExit("Probe did not terminate")
                doc=server.snapshot('resources')
                row=doc['resources'][0]
                state=capacity.summarize(doc)['sources']['bjmu']['state']
                seen.append((row.get('failures'),state))
                if len(seen) in (1,2):
                    raise bjmu.Unavailable('login01 · Slurm probe timed out (50s)')
                if len(seen)==3:
                    collect.atomic(cache,dict(online=True,sampled=clock.time(),partitions=[]))
                else:
                    clock.stopped=True
            collect.sample = sample
            collect.worker('bjmu',clock)
            assert seen==[(None,'online'),(1,'stale'),(2,'offline'),(None,'online')], seen
        """)

    def test_one_login_timeout_keeps_other_samples_and_recovers(self):
        self.check("""
            from unittest.mock import patch
            from bjmu_code_panel import server
            clock = bjmu.time = collect.time = server.time = Clock()
            server.BOOT = clock.time()
            config = bjmu.FILES.current[1]['cluster']
            config.update(loginNodes=['login01','login02','login03'],loginScanSeconds=300)
            collect.atomic(collect.RES/'bjmu.json',dict(online=True,sampled=clock.time(),partitions=[]))
            attempts=[]
            def sample(node):
                attempts.append(node)
                if len(attempts)==2:
                    raise bjmu.Unavailable('login02 · Node switch timed out (30s)')
                if len(attempts)==3:
                    r=server.snapshot('resources')['resources'][0]
                    observed.append(r)
                    observed.append(clock.time())
                if len(attempts)>3:
                    raise bjmu.Stopped()
                return {'login':dict(name=node)}
            observed=[]
            with patch.object(bjmu.Channel,'sample',side_effect=sample):
                bjmu.login_worker(clock)
            failed,now=observed
            assert failed['online'] and not failed.get('error')
            assert failed['login_errors']['login02']['retry']==now and failed['logins']['login02']['stale']
            assert failed['logins']['login01']['sampled']==now-20
            r=server.snapshot('resources')['resources'][0]
            assert attempts==['login01','login02','login02','login03'],attempts
            assert r['online'] and not r['login_errors'] and not r['logins']['login02'].get('stale')
        """)
