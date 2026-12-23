# tools/verify/coordinator.py
# serialize expensive local jobs across worktrees and bound their whole process tree

import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

RUNTIME = Path(f'/run/user/{os.getuid()}')
QUEUE = RUNTIME / 'msis3'
ROOT = Path(__file__).resolve().parents[2]
UNIT = 'msis3-heavy.scope'
GROUP = Path('/sys/fs/cgroup')
GIB = 1024 ** 3
STOP = 0


def run(*args):
    return subprocess.check_output(args, text=True, timeout=8, stderr=subprocess.DEVNULL).strip()


def proc_start(pid):
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return None if fields[0] == 'Z' else fields[19]
    except (OSError, IndexError):
        return None


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data) + '\n')
    tmp.replace(path)


def tickets():
    for path in sorted(QUEUE.glob('*.json')):
        try:
            item = json.loads(path.read_text())
        except FileNotFoundError:
            continue
        if item['state'] == 'queued' or item['state'] == 'running':
            if item['start'] == proc_start(item['pid']):
                yield path, item


def pressure():
    values = {line.split(':')[0]: int(line.split()[1]) for line in
              Path('/proc/meminfo').read_text().splitlines() if line.startswith(('MemAvailable:', 'SwapFree:'))}
    values['stall'] = float(Path('/proc/pressure/memory').read_text().splitlines()[1].split()[1].split('=')[1])
    return values


def gpu_free():
    try:
        return min(map(int, run('nvidia-smi', '--query-gpu=memory.free',
                                '--format=csv,noheader,nounits').splitlines()))
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0


def busy(gpu):
    mem = pressure()
    if mem['MemAvailable'] < 8 * 1024 ** 2 or mem['stall'] > 1:
        return 'memory pressure'
    if gpu and gpu_free() < 6144:
        return 'GPU has less than 6 GiB free or telemetry is unavailable'
    # older worktrees started outside the coordinator also occupy the machine
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            cmd = (proc / 'cmdline').read_bytes().split(b'\0')
            if proc.stat().st_uid != os.getuid() or not Path(os.fsdecode(cmd[0])).name.startswith('node'):
                continue
            if (proc / 'cwd' / 'package.json').is_file() and any(
                    arg.endswith((b'/build.mjs', b'/gate.mjs', b'/web-parity.ts', b'/web-load.ts',
                                  b'/observe.mjs', b'/certify.mjs', b'/capacity.ts')) for arg in cmd[1:]):
                if (proc / 'cwd' / 'tools/core/toolkit-pin.json').exists():
                    return f'unmanaged job {proc.name}'
        except (OSError, IndexError):
            continue
    return ''


def limits():
    group = GROUP / Path('/proc/self/cgroup').read_text().strip().split('::')[-1].lstrip('/')
    if group.name != UNIT or group.parent.name != 'msis3.slice':
        raise RuntimeError('missing MSIS3 user scope')
    quota, period = (group / 'cpu.max').read_text().split()
    if quota == 'max' or int(quota) > 4 * int(period):
        raise RuntimeError('CPU limit unavailable')
    for key, size in [('memory.high', 24), ('memory.max', 32)]:
        if int((group / key).read_text()) > size * GIB:
            raise RuntimeError('memory limit unavailable')
    if (group / 'memory.swap.max').read_text().strip() != '0':
        raise RuntimeError('swap limit unavailable')
    return group


def browser_rss(group):
    total = 0
    for pid in (group / 'cgroup.procs').read_text().split():
        try:
            proc = Path('/proc') / pid
            if b'--type=gpu-process' in (proc / 'cmdline').read_bytes():
                total += int((proc / 'statm').read_text().split()[1]) * os.sysconf('SC_PAGE_SIZE')
        except (OSError, IndexError):
            continue
    return total


def interrupted(sig, _frame):
    global STOP
    STOP = sig


def supervised(command, path):
    group = limits()
    os.environ.update(OBSERVE_SLOTS='1', MSIS3_SCOPE=str(group))
    if node := os.environ.get('MSIS3_NODE'):
        os.environ['PATH'] = str(Path(node).parent) + os.pathsep + os.environ['PATH']
    path.with_suffix('.started').write_text(str(os.getpid()))
    child = subprocess.Popen(command)
    peak = 0
    while child.poll() is None:
        mem = pressure()
        mem.update(rss=browser_rss(group), memory=int((group / 'memory.current').read_text()),
                   cpu=(group / 'cpu.stat').read_text().splitlines()[0], timestamp=time.time())
        peak = max(peak, int((group / 'memory.peak').read_text()))
        mem.update(peak=peak, processes=int((group / 'pids.current').read_text()))
        if os.environ.get('MSIS3_GPU') == '1':
            mem['gpuFreeMiB'] = gpu_free()
        save(path.with_suffix('.stats'), mem)
        if STOP or mem['rss'] > 12 * GIB or mem['MemAvailable'] < 2 * 1024 ** 2 or mem['stall'] > 10:
            print('Stopped MSIS3 job at safety limit or cancellation', mem, file=sys.stderr)
            return 128 + STOP if STOP else 75
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
    return child.returncode if child.returncode >= 0 else 128 - child.returncode


def launch(command, path, seconds):
    props = ['CPUQuota=400%', 'MemoryHigh=24G', 'MemoryMax=32G', 'MemorySwapMax=0',
             'TasksMax=1024', 'TimeoutStopSec=10s', f'RuntimeMaxSec={seconds}s']
    argv = ['systemd-run', '--user', '--scope', '--quiet', '--collect', '--unit=' + UNIT,
            '--slice=msis3.slice', *['--property=' + p for p in props],
            '--', sys.executable, '-B', str(Path(__file__).resolve()), 'inside', str(path), *command]
    proc = subprocess.Popen(argv)
    while proc.poll() is None and not STOP:
        time.sleep(.25)
    # scope may still own detached chromium processes even after its leader has exited
    if STOP and not path.with_suffix('.started').exists() and proc.poll() is None:
        proc.terminate()
    if path.with_suffix('.started').exists():
        subprocess.run(['systemctl', '--user', 'stop', UNIT], stderr=subprocess.DEVNULL, timeout=25, check=False)
    rc = proc.wait(timeout=15)
    if STOP:
        return 128 + STOP
    return rc if rc >= 0 else 128 - rc


def show():
    for i, (path, item) in enumerate(tickets(), 1):
        stats = path.with_suffix('.stats')
        print(json.dumps(dict(item, position=i, age=round(time.time() - item['submitted']),
                              stats=json.loads(stats.read_text()) if stats.exists() else {})))
    if not list(tickets()):
        print('No queued or active MSIS3 requests.')


def request_key(job):
    # only join live requests for the same checkout, arguments and environment
    settings = {k: v for k, v in os.environ.items() if k.startswith((
        'NODE_', 'UV_', 'OBSERVE_', 'COUNT_', 'MSIS3_', 'SA3_', 'PLAYWRIGHT_', 'PATH'))}
    settings.pop('MSIS3_BUDGET_SECONDS', None)
    # changed inputs must not join an earlier verification
    status = run('git', '-C', ROOT, 'status', '--porcelain')
    dirty = uuid.uuid4().hex if status else None
    data = [dirty, job['cwd'], job['command'], job['revision'], settings]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def admit(path, job, gpu, deadline):
    joined = None
    with (QUEUE / 'lock').open('a') as lock:
        while not STOP and time.monotonic() < deadline:
            if joined:
                original = json.loads(joined.read_text())
                if 'exit' in original:
                    return original['exit']
                if proc_start(original['pid']) != original['start']:
                    return 75
            else:
                first, owner = next(tickets())
                if first == path:
                    code = attempt(lock, job, path, gpu, deadline)
                    if code is not None:
                        return code
                else:
                    for other, request in tickets():
                        if other == path:
                            break
                        if request['key'] == job['key']:
                            joined = other
                            job.update(waiting='joined ' + other.stem)
                            save(path, job)
                            break
            time.sleep(.5)
    return 128 + STOP if STOP else 124


def attempt(lock, job, path, gpu, deadline):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return None
    reason = busy(gpu)
    if reason:
        if job.get('waiting') != reason:
            print('Waiting for', reason, file=sys.stderr)
            job.update(waiting=reason)
            save(path, job)
        return None
    job.update(state='running', started=time.time(), waiting='')
    save(path, job)
    code = launch(job['command'], path, max(1, int(deadline - time.monotonic())))
    return 124 if code and time.monotonic() >= deadline - 1 else code


def queue(command):
    queued_at = time.monotonic()
    seconds = int(os.environ.get('MSIS3_BUDGET_SECONDS', '600'))
    if seconds <= 0 or not command:
        raise ValueError('expected a positive budget and command')
    gpu = os.environ.get('MSIS3_GPU') == '1' or any(
        x.endswith(('web-load.ts', 'web-parity.ts', 'observe.mjs', 'gate.mjs', 'capacity.ts',
                    'site-time.mjs', 'verify-hydrocity-save.ts')) for x in command)
    os.environ['MSIS3_GPU'] = str(int(gpu))
    pid = os.getpid()
    path = QUEUE / f'{time.time_ns()}-{uuid.uuid4().hex}.json'
    job = dict(pid=pid, start=proc_start(pid), owner=os.getppid(), cwd=str(Path.cwd()), command=command,
               revision=run('git', '-C', ROOT, 'rev-parse', 'HEAD'), submitted=time.time(), state='queued')
    job['key'] = request_key(job)
    save(path, job)
    code = 1
    deadline = queued_at + seconds
    try:
        code = admit(path, job, gpu, deadline)
        return code
    finally:
        state = 'passed' if code == 0 else 'incomplete' if code in (75, 124, 130, 143) else 'failed'
        save(path, dict(job, state=state, finished=time.time(), exit=code))
        if code:
            if state == 'incomplete':
                print('Remainder: rerun the request with a fresh output label. Completed profile pointers and traces are checked on reuse.', file=sys.stderr)
            print(f'MSIS3 {state}, exit {code}. Request: {path}', file=sys.stderr)


def main(mode, *args):
    os.environ.setdefault('XDG_RUNTIME_DIR', str(RUNTIME))
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    if mode == 'inside':
        return supervised(args[1:], Path(args[0]))
    if mode == 'status':
        return show()
    if mode == 'cancel':
        for _, job in tickets():
            if job['pid'] == int(args[0]):
                os.kill(job['pid'], signal.SIGTERM)
                return 0
        raise ValueError('no active MSIS3 request for this PID')
    if mode != 'run' or not (RUNTIME / 'bus').exists():
        raise RuntimeError('heavy work requires a local systemd user manager')
    QUEUE.mkdir(mode=0o700, exist_ok=True)
    if QUEUE.is_symlink() or QUEUE.stat().st_uid != os.getuid() or QUEUE.stat().st_mode & 0o077:
        raise RuntimeError('unsafe MSIS3 runtime directory')
    return queue(list(args))


if __name__ == '__main__':
    try:
        sys.exit(main(*sys.argv[1:]))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'Cannot enforce local workload limits: {error}')
