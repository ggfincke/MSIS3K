# tools/verify/test_coordinator.py
# synthetic unit tests for coordinator limits, lifecycle, recovery, dedup, and detection

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coordinator

# macOS has no pidfds, & its jobs never use the code these tests cover
LINUX_ONLY = unittest.skipIf(coordinator.MAC, 'needs the Linux queue')


def _make_fake_proc(proc_root, pid, *, ppid=1, start='1000', cmdline=None, cwd=None, **extra):
    state = extra.get('state', 'S')
    uid = os.getuid()
    cgroup = extra.get('cgroup', f'0::/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/app.scope')
    statm = extra.get('statm', '1000 500 0 0 0 0 0')
    pdir = proc_root / str(pid)
    pdir.mkdir(parents=True, exist_ok=True)
    # 19 fields after state & ppid -> starttime at index 19 after ') '
    filler = ' '.join(['0'] * 17)
    (pdir / 'stat').write_text(f'{pid} (proc) {state} {ppid} {filler} {start} 0\n')
    if cmdline is not None:
        (pdir / 'cmdline').write_bytes(b'\0'.join(part.encode() for part in cmdline) + b'\0')
    (pdir / 'cgroup').write_text(cgroup + '\n')
    (pdir / 'statm').write_text(statm + '\n')
    if cwd is not None:
        os.symlink(str(cwd), pdir / 'cwd')
    return pdir


def _write_pressure(proc_root, mem_avail_kib=16 * 1024 ** 2, swap_free_kib=0, stall=0.0):
    (proc_root / 'meminfo').write_text(
        f'MemTotal:       65536000 kB\nMemAvailable:   {mem_avail_kib} kB\nSwapFree:       {swap_free_kib} kB\n'
    )
    psi_dir = proc_root / 'pressure'
    psi_dir.mkdir(parents=True, exist_ok=True)
    (psi_dir / 'memory').write_text(
        f'some avg10={stall:.2f} avg60=0.00 avg300=0.00 total=0\n'
        f'full avg10={stall:.2f} avg60=0.00 avg300=0.00 total=0\n'
    )


def _make_valid_scope(group_root, uid=None):
    uid = os.getuid() if uid is None else uid
    (group_root / 'cgroup.controllers').write_text('cpu memory pids\n')
    user_dir = group_root / f'user.slice/user-{uid}.slice/user@{uid}.service'
    user_dir.mkdir(parents=True, exist_ok=True)
    (user_dir / 'cgroup.controllers').write_text('cpu memory pids\n')
    scope_dir = user_dir / coordinator.SLICE / coordinator.UNIT
    scope_dir.mkdir(parents=True, exist_ok=True)
    (scope_dir / 'cpu.max').write_text('400000 100000\n')
    (scope_dir / 'memory.high').write_text(f'{24 * coordinator.GIB}\n')
    (scope_dir / 'memory.max').write_text(f'{32 * coordinator.GIB}\n')
    (scope_dir / 'memory.swap.max').write_text('0\n')
    (scope_dir / 'pids.max').write_text('1024\n')
    (scope_dir / 'memory.current').write_text(f'{coordinator.GIB}\n')
    (scope_dir / 'memory.peak').write_text(f'{2 * coordinator.GIB}\n')
    (scope_dir / 'cpu.stat').write_text('usage_usec 12345\n')
    (scope_dir / 'pids.current').write_text('2\n')
    (scope_dir / 'cgroup.procs').write_text('')
    return scope_dir


class CoordinatorTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.runtime = self.base / 'run_user'
        self.runtime.mkdir(mode=0o700)
        (self.runtime / 'bus').touch()
        self.queue = self.runtime / 'msis3'
        self.proc = self.base / 'proc'
        self.proc.mkdir()
        self.group = self.base / 'cgroup'
        self.group.mkdir()
        self.repo = self.base / 'repo'
        (self.repo / 'tools/core').mkdir(parents=True)
        (self.repo / 'tools/core/toolkit-pin.json').write_text('{}\n')
        (self.repo / 'tools/verify').mkdir(parents=True)
        (self.repo / 'tools/verify/coordinator.py').write_text('# stub\n')
        (self.repo / 'package.json').write_text('{"name":"msis3"}\n')
        _write_pressure(self.proc)
        self.scope_dir = _make_valid_scope(self.group)
        uid = os.getuid()
        self.scope_rel = f'user.slice/user-{uid}.slice/user@{uid}.service/{coordinator.SLICE}/{coordinator.UNIT}'
        _make_fake_proc(self.proc, 'self', cgroup=f'0::/user.slice/user-{uid}.slice/user@{uid}.service/app.scope')
        self.patches = [
            mock.patch.object(coordinator, 'RUNTIME', self.runtime),
            mock.patch.object(coordinator, 'QUEUE', self.queue),
            mock.patch.object(coordinator, 'PROC', self.proc),
            mock.patch.object(coordinator, 'GROUP', self.group),
            mock.patch.object(coordinator, 'ROOT', self.repo),
            mock.patch.object(coordinator, 'STOP', 0),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()


class BudgetAndEnforceabilityTests(CoordinatorTestBase):
    def test_direct_composition_checks_the_requested_zone_before_admission(self):
        request = self.base / 'request.json'
        request.write_text('{"zone":"icecap"}')
        with mock.patch.object(sys, 'argv', ['engine/compose.py', '--input', str(request)]), \
                mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 2)) as run, \
                mock.patch.object(os, 'execv') as admit, self.assertRaises(SystemExit) as refused:
            coordinator.guard_python()
        self.assertEqual(refused.exception.code, 2)
        self.assertEqual(run.call_args.args[0][-2:], ['--zone', 'icecap'])
        admit.assert_not_called()


    def test_budget_bounds_and_validation(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('MSIS3_BUDGET_SECONDS', None)
            self.assertEqual(coordinator.parse_budget_seconds(), 600)
        for valid in ('1', '600', '1800'):
            with mock.patch.dict(os.environ, {'MSIS3_BUDGET_SECONDS': valid}):
                self.assertEqual(coordinator.parse_budget_seconds(), int(valid))
        for bad in ('0', '-5', '1801', 'abc', ''):
            with mock.patch.dict(os.environ, {'MSIS3_BUDGET_SECONDS': bad}):
                with self.assertRaises(ValueError):
                    coordinator.parse_budget_seconds()

    def test_check_enforceable_refuses_missing_requirements(self):
        which_all = lambda name: f'/usr/bin/{name}'
        with mock.patch.object(coordinator.shutil, 'which', side_effect=which_all):
            coordinator.check_enforceable(gpu=False)
            coordinator.check_enforceable(gpu=True)

        # CPU works without nvidia-smi; GPU refuses
        which_no_gpu = lambda name: None if name == 'nvidia-smi' else f'/usr/bin/{name}'
        with mock.patch.object(coordinator.shutil, 'which', side_effect=which_no_gpu):
            coordinator.check_enforceable(gpu=False)
            with self.assertRaisesRegex(RuntimeError, 'nvidia-smi'):
                coordinator.check_enforceable(gpu=True)

        # missing user bus refuses
        (self.runtime / 'bus').unlink()
        with mock.patch.object(coordinator.shutil, 'which', side_effect=which_all):
            with self.assertRaisesRegex(RuntimeError, 'systemd user manager'):
                coordinator.check_enforceable(gpu=False)
        (self.runtime / 'bus').touch()

        # missing memory controller refuses
        uid = os.getuid()
        ctrl = self.group / f'user.slice/user-{uid}.slice/user@{uid}.service/cgroup.controllers'
        ctrl.write_text('cpu pids\n')
        with mock.patch.object(coordinator.shutil, 'which', side_effect=which_all):
            with self.assertRaisesRegex(RuntimeError, 'memory'):
                coordinator.check_enforceable(gpu=False)

    def test_limits_enforces_scope_cpu_memory_swap_and_pids(self):
        (self.proc / 'self/cgroup').write_text(f'0::/{self.scope_rel}\n')
        self.assertEqual(coordinator.limits(), self.scope_dir)

        (self.scope_dir / 'memory.swap.max').write_text('max\n')
        with self.assertRaisesRegex(RuntimeError, 'swap'):
            coordinator.limits()
        (self.scope_dir / 'memory.swap.max').write_text('0\n')

        (self.scope_dir / 'cpu.max').write_text('500000 100000\n')
        with self.assertRaisesRegex(RuntimeError, 'CPU'):
            coordinator.limits()
        (self.scope_dir / 'cpu.max').write_text('400000 100000\n')

        (self.scope_dir / 'memory.high').write_text(f'{25 * coordinator.GIB}\n')
        with self.assertRaisesRegex(RuntimeError, 'memory'):
            coordinator.limits()
        (self.scope_dir / 'memory.high').write_text(f'{24 * coordinator.GIB}\n')

        (self.scope_dir / 'pids.max').write_text('2048\n')
        with self.assertRaisesRegex(RuntimeError, 'task'):
            coordinator.limits()

    def test_unsafe_queue_directory_refused(self):
        target = self.base / 'elsewhere'
        target.mkdir()
        os.symlink(target, self.queue)
        with self.assertRaisesRegex(RuntimeError, 'unsafe MSIS3 runtime directory'):
            coordinator.ensure_queue_dir(create=False)
        self.queue.unlink()
        self.queue.mkdir()
        self.queue.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, 'unsafe MSIS3 runtime directory'):
            coordinator.ensure_queue_dir(create=False)


class CpuGpuClassificationTests(CoordinatorTestBase):
    def test_cpu_vs_gpu_inference_and_explicit_override(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('MSIS3_GPU', None)
            self.assertFalse(coordinator.resolve_gpu(['node', 'tools/gate/gate.mjs', '--freeze', '/tmp/b']))
            self.assertTrue(coordinator.resolve_gpu(['node', 'tools/gate/gate.mjs', '--label', 'run1']))
            self.assertFalse(coordinator.resolve_gpu(['node', 'tools/certify/certify.mjs', '--zone', 'hydrocity']))
            self.assertFalse(coordinator.resolve_gpu(['node', 'tools/certify/certify.mjs', '--continuation']))
            self.assertTrue(coordinator.resolve_gpu(['node', 'tools/replay/observe.mjs', '--tape', 't.json']))
            self.assertTrue(coordinator.resolve_gpu(['node', 'tools/capacity/web-load.ts']))
            self.assertFalse(coordinator.resolve_gpu(['node', 'tools/release/verify-hydrocity-save.ts', 'dir']))
            self.assertFalse(coordinator.resolve_gpu(['node', 'tools/build/build.mjs']))

        # trusted explicit 0/1 overrides
        with mock.patch.dict(os.environ, {'MSIS3_GPU': '0'}):
            self.assertFalse(coordinator.resolve_gpu(['node', 'tools/replay/observe.mjs']))
            self.assertFalse(coordinator.resolve_gpu(['node', 'tools/gate/gate.mjs', '--label', 'run1']))
        with mock.patch.dict(os.environ, {'MSIS3_GPU': '1'}):
            self.assertTrue(coordinator.resolve_gpu(['node', 'tools/build/build.mjs']))
        with mock.patch.dict(os.environ, {'MSIS3_GPU': 'yes'}):
            with self.assertRaises(ValueError):
                coordinator.resolve_gpu(['node', 'tools/build/build.mjs'])


class AtomicSaveAndCancellationTests(CoordinatorTestBase):
    def test_save_uses_distinct_temp_names_for_ticket_and_stats(self):
        self.queue.mkdir(mode=0o700)
        ticket = self.queue / '123-abc.json'
        stats = ticket.with_suffix('.stats')
        created_tmps = []
        real_open = os.open

        def spy_open(path, flags, mode=0o777):
            if str(path).endswith('.tmp'):
                created_tmps.append(Path(path).name)
            return real_open(path, flags, mode)

        with mock.patch('os.open', side_effect=spy_open):
            coordinator.save(ticket, {'state': 'running'})
            coordinator.save(stats, {'MemAvailable': 123})
        self.assertEqual(len(created_tmps), 2)
        self.assertNotEqual(created_tmps[0], created_tmps[1])
        self.assertTrue(created_tmps[0].startswith('.123-abc.json.'))
        self.assertTrue(created_tmps[1].startswith('.123-abc.stats.'))
        self.assertEqual(coordinator.load_json(ticket)['state'], 'running')
        self.assertEqual(coordinator.load_json(stats)['MemAvailable'], 123)

    @LINUX_ONLY
    def test_cancel_verifies_pid_identity_and_never_kills_recycled_pid(self):
        self.queue.mkdir(mode=0o700)
        ticket = self.queue / '1-a.json'
        coordinator.save(ticket, {'pid': 4242, 'start': '7777', 'state': 'running'})
        _make_fake_proc(self.proc, 4242, start='7777', cmdline=['python', '-B', 'tools/verify/coordinator.py', 'run', 'x'])

        sent = []
        with mock.patch('os.pidfd_open', return_value=99), \
             mock.patch('os.close'), \
             mock.patch.object(signal, 'pidfd_send_signal', side_effect=lambda fd, sig: sent.append((fd, sig))):
            self.assertEqual(coordinator.cancel_request('4242'), 0)
        self.assertEqual(sent, [(99, signal.SIGTERM)])

        # recycled PID now belongs to unrelated editor -> must NOT be signaled
        sent.clear()
        _make_fake_proc(self.proc, 4242, start='7777', cmdline=['/usr/bin/firefox'])
        with mock.patch('os.pidfd_open', return_value=99), \
             mock.patch('os.close'), \
             mock.patch.object(signal, 'pidfd_send_signal', side_effect=lambda fd, sig: sent.append((fd, sig))):
            with self.assertRaisesRegex(ValueError, 'identity'):
                coordinator.cancel_request('4242')
        self.assertEqual(sent, [])

    def test_cancel_dead_running_leader_recovers_orphaned_scope(self):
        self.queue.mkdir(mode=0o700)
        ticket = self.queue / '1-dead.json'
        coordinator.save(ticket, {'pid': 5555, 'start': '1111', 'state': 'running'})
        coordinator.save(self.queue / '.scope-owner', {'ticket': ticket.name, 'leader_pid': 5555})
        # PID 5555 died (no /proc/5555), but orphaned PID remains in scope
        (self.scope_dir / 'cgroup.procs').write_text('6666\n')
        calls = []
        stopped = {'done': False}

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if 'stop' in cmd:
                stopped['done'] = True
                (self.scope_dir / 'cgroup.procs').write_text('')
                return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')
            if stopped['done']:
                out = 'LoadState=not-found\nActiveState=inactive\nSubState=dead\nResult=success\nDescription=\n'
            else:
                out = f'LoadState=loaded\nActiveState=active\nSubState=running\nResult=success\nDescription=MSIS3 {ticket.name}\n'
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr='')

        with mock.patch.object(coordinator.subprocess, 'run', side_effect=fake_run):
            self.assertEqual(coordinator.cancel_request('5555'), 0)
        updated = coordinator.load_json(ticket)
        self.assertEqual(updated['state'], 'incomplete')
        self.assertEqual(updated['exit'], 75)
        self.assertTrue(any(cmd[:3] == ['systemctl', '--user', 'stop'] and cmd[-1] == coordinator.UNIT for cmd in calls))
        self.assertFalse((self.queue / '.scope-owner').exists())

    def test_recover_orphaned_scope_checks_ownership_and_refuses_if_stuck(self):
        self.queue.mkdir(mode=0o700)
        (self.scope_dir / 'cgroup.procs').write_text('9001\n')
        calls = []

        # mismatched Description -> must refuse to stop unrelated/unowned scope
        def fake_foreign(cmd, **kwargs):
            calls.append(cmd)
            out = 'LoadState=loaded\nActiveState=active\nSubState=running\nResult=success\nDescription=Other Service\n'
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr='')

        with mock.patch.object(coordinator.subprocess, 'run', side_effect=fake_foreign):
            with self.assertRaisesRegex(RuntimeError, 'matching MSIS3 ticket'):
                coordinator.recover_orphaned_scope(self.scope_dir)
        self.assertFalse(any('stop' in cmd for cmd in calls))

        # matching ownership that remains occupied after stop -> refuses
        coordinator.save(self.queue / '.scope-owner', {'ticket': '1-stuck.json'})
        calls.clear()

        def fake_stuck(cmd, **kwargs):
            calls.append(cmd)
            out = 'LoadState=loaded\nActiveState=active\nSubState=running\nResult=success\nDescription=MSIS3 1-stuck.json\n'
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr='')

        with mock.patch.object(coordinator.subprocess, 'run', side_effect=fake_stuck):
            with self.assertRaisesRegex(RuntimeError, 'still occupied after stop'):
                coordinator.recover_orphaned_scope(self.scope_dir)
        self.assertTrue(any(cmd[:3] == ['systemctl', '--user', 'stop'] and cmd[-1] == coordinator.UNIT for cmd in calls))


class SupervisionAndDeadlineTests(CoordinatorTestBase):
    def test_supervised_sets_deadline_ms_and_exact_status_near_deadline(self):
        self.queue.mkdir(mode=0o700)
        (self.proc / 'self/cgroup').write_text(f'0::/{self.scope_rel}\n')
        _make_fake_proc(self.proc, os.getpid(), start='2000')
        _make_fake_proc(self.proc, 7001, start='1500')
        ticket = self.queue / '10-near.json'
        deadline_ms = int((time.time() + 0.3) * 1000)
        coordinator.save(ticket, {
            'pid': 7001, 'start': '1500', 'gpu': False, 'deadline_ms': deadline_ms, 'state': 'running',
        })

        captured_env = {}

        class FailingChild:
            pid = 8001

            def __init__(self, cmd, **kwargs):
                captured_env['MSIS3_SCOPE'] = os.environ.get('MSIS3_SCOPE')
                captured_env['MSIS3_DEADLINE_MS'] = os.environ.get('MSIS3_DEADLINE_MS')
                self._polls = 0

            def poll(self):
                self._polls += 1
                return None if self._polls == 1 else 1

            def wait(self, timeout=None):
                return 1

        with mock.patch.object(coordinator.subprocess, 'Popen', side_effect=FailingChild):
            rc = coordinator.supervised(['node', 'tools/build/build.mjs'], ticket)
        self.assertEqual(rc, 1)
        self.assertEqual(captured_env['MSIS3_SCOPE'], str(self.scope_dir))
        self.assertEqual(captured_env['MSIS3_DEADLINE_MS'], str(deadline_ms))
        outcome = coordinator.load_json(ticket.with_suffix('.outcome'))
        self.assertEqual(outcome['reason'], 'completed')
        self.assertEqual(outcome['exit'], 1)
        # even if wall clock is now at deadline, _resolve_launch_result preserves exact 'completed' failure!
        resolved = coordinator._resolve_launch_result(ticket, 1, True, '', time.monotonic() - 0.1)
        self.assertEqual(resolved, (1, 'completed'))

    @LINUX_ONLY
    def test_supervised_stops_only_owned_pids_on_danger_and_leader_death(self):
        self.queue.mkdir(mode=0o700)
        (self.proc / 'self/cgroup').write_text(f'0::/{self.scope_rel}\n')
        me = os.getpid()
        _make_fake_proc(self.proc, me, start='2000')
        _make_fake_proc(self.proc, 7002, start='1600')
        _make_fake_proc(self.proc, 8100, start='3000')
        _make_fake_proc(self.proc, 9999, start='4000')  # unrelated app OUTSIDE scope
        (self.scope_dir / 'cgroup.procs').write_text(f'{me}\n8100\n')
        _write_pressure(self.proc, mem_avail_kib=1 * 1024 ** 2, stall=0.5)  # < 2 GiB danger!

        ticket = self.queue / '11-danger.json'
        coordinator.save(ticket, {
            'pid': 7002, 'start': '1600', 'gpu': False,
            'deadline_ms': int((time.time() + 120) * 1000), 'state': 'running',
        })

        signaled_pids = []

        class HangingChild:
            pid = 8100
            _dead = False

            def __init__(self, cmd, **kwargs):
                pass

            def poll(self):
                return -15 if self._dead else None

            def terminate(self):
                self._dead = True
                (self.scope_dir_ref / 'cgroup.procs').write_text(f'{me}\n')

            def wait(self, timeout=None):
                return -15

        HangingChild.scope_dir_ref = self.scope_dir

        def fake_pidfd_open(pid):
            return 1000 + pid

        def fake_pidfd_send(fd, sig):
            signaled_pids.append((fd - 1000, sig))

        with mock.patch.object(coordinator.subprocess, 'Popen', side_effect=HangingChild), \
             mock.patch('os.pidfd_open', side_effect=fake_pidfd_open), \
             mock.patch('os.close'), \
             mock.patch.object(signal, 'pidfd_send_signal', side_effect=fake_pidfd_send):
            rc = coordinator.supervised(['node', 'tools/build/build.mjs'], ticket)
        self.assertEqual(rc, 75)
        self.assertEqual(signaled_pids, [(8100, signal.SIGTERM)])
        self.assertNotIn(me, [p for p, _ in signaled_pids])
        self.assertNotIn(9999, [p for p, _ in signaled_pids])
        outcome = coordinator.load_json(ticket.with_suffix('.outcome'))
        self.assertEqual(outcome['reason'], 'pressure')

        # leader death stops owned processes even when pressure is healthy
        _write_pressure(self.proc, mem_avail_kib=20 * 1024 ** 2, stall=0.0)
        (self.proc / '7002/stat').unlink()  # leader died!
        (self.scope_dir / 'cgroup.procs').write_text(f'{me}\n8100\n')
        signaled_pids.clear()
        ticket2 = self.queue / '12-leader-dead.json'
        coordinator.save(ticket2, {
            'pid': 7002, 'start': '1600', 'gpu': False,
            'deadline_ms': int((time.time() + 120) * 1000), 'state': 'running',
        })
        with mock.patch.object(coordinator.subprocess, 'Popen', side_effect=HangingChild), \
             mock.patch('os.pidfd_open', side_effect=fake_pidfd_open), \
             mock.patch('os.close'), \
             mock.patch.object(signal, 'pidfd_send_signal', side_effect=fake_pidfd_send):
            rc2 = coordinator.supervised(['node', 'tools/build/build.mjs'], ticket2)
        self.assertEqual(rc2, 75)
        self.assertEqual(coordinator.load_json(ticket2.with_suffix('.outcome'))['reason'], 'leader_dead')

    def test_launch_stops_scope_if_cancelled_before_started_marker(self):
        self.queue.mkdir(mode=0o700)
        ticket = self.queue / '13-cancel-race.json'
        job = {'pid': 111, 'start': '222', 'gpu': False, 'batch_id': 'batch-x'}
        window = coordinator.BudgetWindow(60, time.monotonic() + 60, int((time.time() + 60) * 1000))
        stop_calls = []

        class SlowLauncher:
            def __init__(self, argv, env=None):
                self.terminated = False

            def poll(self):
                coordinator.STOP = signal.SIGTERM
                return None

            def terminate(self):
                self.terminated = True

            def wait(self, timeout=None):
                return -15

        stopped = {'done': False}

        def fake_stop():
            stop_calls.append(True)
            stopped['done'] = True

        def fake_unit_status():
            return {'active': 'inactive', 'result': ''} if stopped['done'] else {'active': 'active', 'result': ''}

        with mock.patch.object(coordinator.subprocess, 'Popen', side_effect=SlowLauncher), \
             mock.patch.object(coordinator, 'unit_status', side_effect=fake_unit_status), \
             mock.patch.object(coordinator, 'stop_scope_unit', side_effect=fake_stop):
            code, reason = coordinator.launch(['node', 'x'], ticket, job, window)
        self.assertEqual((code, reason), (143, 'cancelled'))
        self.assertEqual(len(stop_calls), 1)
        self.assertFalse((self.queue / '.scope-owner').exists())

    def test_danger_reason_checks_gpu_telemetry_only_for_gpu_jobs(self):
        healthy = {'rss': 0, 'MemAvailable': 16 * 1024 ** 2, 'stall': 0.0, 'gpuFreeMiB': None}
        self.assertEqual(coordinator.danger_reason(healthy, gpu=False), '')
        self.assertIn('GPU telemetry', coordinator.danger_reason(healthy, gpu=True))
        low_vram = dict(healthy, gpuFreeMiB=512)
        self.assertIn('GPU free memory', coordinator.danger_reason(low_vram, gpu=True))


class DedupSafetyTests(CoordinatorTestBase):
    def _setup_clean_inputs(self):
        fake_node = self.base / 'node'
        fake_node.write_text('#!/bin/sh\n')
        script = self.repo / 'tools/replay/observe.mjs'
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text('console.log("ok")\n')
        tape = self.base / 'tape.json'
        tape.write_text('{"ticks":10}\n')
        return fake_node, script, tape

    def test_dedup_refuses_side_effects_and_dirty_trees(self):
        fake_node, script, tape = self._setup_clean_inputs()
        clean_git = lambda d: (str(d), 'deadbeef')
        with mock.patch.object(coordinator, 'git_identity', side_effect=clean_git), \
             mock.patch.dict(os.environ, {'SA3_TOOLKIT': str(self.base / 'no-toolkit')}, clear=False):
            # mutating tool -> None
            build_job = {'cwd': str(self.repo), 'command': [str(fake_node), 'tools/build/build.mjs']}
            self.assertIsNone(coordinator.request_key(build_job, False))
            # read-only tool with --out -> None
            out_job = {'cwd': str(self.repo),
                       'command': [str(fake_node), str(script), '--tape', str(tape), '--out', '/tmp/t.json']}
            self.assertIsNone(coordinator.request_key(out_job, True))
            # read-only tool without side effects -> deterministic sha256
            pure_job = {'cwd': str(self.repo), 'command': [str(fake_node), str(script), '--tape', str(tape), '--artifact', str(tape)]}
            key1 = coordinator.request_key(pure_job, True)
            self.assertIsNotNone(key1)
            # changing input file bytes changes key even with clean git!
            tape.write_text('{"ticks":20}\n')
            key2 = coordinator.request_key(pure_job, True)
            self.assertIsNotNone(key2)
            self.assertNotEqual(key1, key2)
            # changing MSIS3_GPU changes key, while MSIS3_BATCH_ID / BUDGET do not
            key2_cpu = coordinator.request_key(pure_job, False)
            self.assertNotEqual(key2, key2_cpu)
            with mock.patch.dict(os.environ, {'MSIS3_BATCH_ID': 'b-99', 'MSIS3_BUDGET_SECONDS': '120'}):
                self.assertEqual(coordinator.request_key(pure_job, True), key2)

        # dirty checkout -> None
        with mock.patch.object(coordinator, 'git_identity', return_value=None):
            self.assertIsNone(coordinator.request_key(pure_job, True))

    def test_duplicate_batch_shares_the_leader_exit_but_not_another_scope(self):
        self.queue.mkdir(mode=0o700)
        runner = coordinator.ROOT / 'tools/verify/run.ts'
        job = {'command': ['node', str(runner), 'release', '--batch', 'one'], 'cwd': str(self.repo),
               'batch_id': 'one', 'progress_path': 'batches/one/progress.json', 'revision': 'test'}
        job['key'] = coordinator.request_key(job, False)
        self.assertTrue(job['key'].startswith('batch-'))
        leader = self.queue / 'leader.json'
        other = self.queue / 'other.json'
        self.assertEqual(coordinator._find_joinable([(leader, job)], other, dict(job)), leader)
        self.assertNotEqual(coordinator.request_key(dict(job, revision='changed'), False), job['key'])
        self.assertNotEqual(coordinator.request_key(dict(job, command=job['command'] + ['--soak']), False), job['key'])
        coordinator.save(leader, dict(job, state='failed', reason='completed', exit=41))
        result, _ = coordinator._poll_joined(leader, other, dict(job))
        self.assertEqual(result, (41, 'completed'))

    def test_admit_unjoins_when_original_cancelled_and_never_joins_none_key(self):
        self.queue.mkdir(mode=0o700)
        p1 = self.queue / '1-first.json'
        p2 = self.queue / '2-second.json'
        coordinator.save(p1, {'pid': 3001, 'start': '100', 'state': 'running', 'key': None})
        coordinator.save(p2, {'pid': 3002, 'start': '200', 'state': 'queued', 'key': None})
        _make_fake_proc(self.proc, 3001, start='100')
        _make_fake_proc(self.proc, 3002, start='200')
        live, _ = coordinator.scan_tickets()
        self.assertIsNone(coordinator._find_joinable(live, p2, live[1][1]))

        # joined target cancelled -> _poll_joined unjoins so waiter can run itself
        coordinator.save(p1, {'pid': 3001, 'start': '100', 'state': 'incomplete', 'exit': 143, 'reason': 'cancelled'})
        job2 = {'pid': 3002, 'start': '200', 'state': 'queued', 'key': 'abc', 'waiting': 'joined 1-first'}
        done, joined = coordinator._poll_joined(p1, p2, job2)
        self.assertIsNone(done)
        self.assertIsNone(joined)


class UnmanagedAndStatusTests(CoordinatorTestBase):
    def test_expanded_unmanaged_detection_avoids_self_scope_and_unrelated_apps(self):
        me = os.getpid()
        parent = 500
        _make_fake_proc(self.proc, parent, ppid=1, start='10',
                        cmdline=['node', str(self.repo / 'tools/build/build.mjs')], cwd=self.repo)
        _make_fake_proc(self.proc, me, ppid=parent, start='20',
                        cmdline=['python', 'tools/verify/coordinator.py', 'run', 'x'], cwd=self.repo)
        # other queued coordinator -> ignored
        _make_fake_proc(self.proc, 601, ppid=1, start='30',
                        cmdline=['python', '-B', 'tools/verify/coordinator.py', 'run', 'node', 'tools/build/build.mjs'],
                        cwd=self.repo)
        # managed process inside msis3-heavy.scope -> ignored
        _make_fake_proc(self.proc, 602, ppid=1, start='31',
                        cmdline=['node', 'tools/build/build.mjs'], cgroup=f'0::/{self.scope_rel}', cwd=self.repo)
        # unrelated desktop browser & unrelated node script -> ignored
        other_dir = self.base / 'other-app'
        other_dir.mkdir()
        _make_fake_proc(self.proc, 603, ppid=1, start='32',
                        cmdline=['/usr/bin/chromium', '--new-window'], cwd=other_dir)
        _make_fake_proc(self.proc, 604, ppid=1, start='33',
                        cmdline=['node', 'build.mjs'], cwd=other_dir)
        # unmanaged MSIS3 node, python, and playwright browser -> detected!
        _make_fake_proc(self.proc, 701, ppid=1, start='40',
                        cmdline=['node', str(self.repo / 'tools/compact/pack-compact.ts')], cwd=other_dir)
        _make_fake_proc(self.proc, 702, ppid=1, start='41',
                        cmdline=['python3.14', 'engine/compose.py', '--input', 'a.json'], cwd=self.repo)
        _make_fake_proc(self.proc, 703, ppid=1, start='42',
                        cmdline=['/tmp/fixture/.cache/ms-playwright/chromium/chrome-headless-shell',
                                 '--remote-debugging-pipe'], cwd=self.repo)

        found = coordinator.find_unmanaged_jobs()
        by_pid = {item['pid']: item['tool'] for item in found}
        self.assertEqual(set(by_pid), {701, 702, 703})
        self.assertEqual(by_pid[701], 'node:pack-compact.ts')
        self.assertEqual(by_pid[702], 'python:compose.py')
        self.assertTrue(by_pid[703].startswith('browser:'))

    def test_status_reports_active_queued_batch_id_and_orphaned_scope(self):
        self.queue.mkdir(mode=0o700)
        now = time.time()
        _make_fake_proc(self.proc, 2001, start='501')
        _make_fake_proc(self.proc, 2002, start='502')
        p1 = self.queue / '1-active.json'
        p2 = self.queue / '2-queued.json'
        progress = self.base / 'progress.json'
        coordinator.save(progress, {'started': int(now * 1000), 'step': 'lane-1', 'remaining': ['a', 'b']})
        coordinator.save(p1, {
            'pid': 2001, 'start': '501', 'state': 'running', 'submitted': now - 10,
            'deadline_ms': int((now + 50) * 1000), 'batch_id': 'batch-alpha',
            'progress_path': str(progress), 'workload': 'cpu',
        })
        coordinator.save(p1.with_suffix('.stats'), {'memory': 1024, 'stall': 0.1})
        coordinator.save(p2, {
            'pid': 2002, 'start': '502', 'state': 'queued', 'submitted': now - 5,
            'deadline_ms': int((now + 55) * 1000), 'batch_id': 'batch-beta', 'workload': 'gpu',
        })
        (self.scope_dir / 'cgroup.procs').write_text('2001\n')

        with mock.patch.object(coordinator, 'unit_status', return_value={'active': 'active'}), \
             mock.patch.object(coordinator.shutil, 'which', return_value=None):
            report = coordinator.status_report()
        self.assertEqual(report['counts'], {'active': 1, 'queued': 1, 'stale': 0})
        self.assertEqual(report['active'][0]['batch_id'], 'batch-alpha')
        self.assertEqual(report['active'][0]['step'], 'lane-1')
        self.assertEqual(report['active'][0]['remaining_items'], 2)
        self.assertEqual(report['queued'][0]['batch_id'], 'batch-beta')
        self.assertEqual(report['scope']['batch_id'], 'batch-alpha')
        self.assertFalse(report['scope']['orphaned'])
        self.assertEqual(report['active'][0]['stats']['memory'], 1024)

        # if active leader dies while scope still has PIDs, status flags orphaned scope
        (self.proc / '2001/stat').unlink()
        with mock.patch.object(coordinator, 'unit_status', return_value={'active': 'active'}), \
             mock.patch.object(coordinator.shutil, 'which', return_value=None):
            report2 = coordinator.status_report()
        self.assertTrue(report2['scope']['orphaned'])
        self.assertEqual(report2['counts']['stale'], 1)


if __name__ == '__main__':
    unittest.main()
