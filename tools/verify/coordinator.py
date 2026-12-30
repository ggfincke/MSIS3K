# tools/verify/coordinator.py
# serialize expensive local jobs across worktrees and bound their whole process tree

from dataclasses import dataclass
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import time
import uuid

MAC = sys.platform == 'darwin'
# what a macOS job carries as its scope name, tools/verify/entry.ts checks the same one
MAC_SCOPE = 'macos'
RUNTIME = Path.home() / 'Library/Caches' if MAC else Path(f'/run/user/{os.getuid()}')
QUEUE = RUNTIME / 'msis3'
ROOT = Path(__file__).resolve().parents[2]
PROC = Path('/proc')
GROUP = Path('/sys/fs/cgroup')
SLICE = 'msis3.slice'
UNIT = 'msis3-heavy.scope'

GIB = 1024 ** 3
DEFAULT_BUDGET_SECONDS = 600
MAX_BUDGET_SECONDS = 1800
# time in line has its own limit, so a busy queue never eats into a job's budget
MAX_WAIT_SECONDS = 7200
CPU_QUOTA_CORES = 4
MEMORY_HIGH_GIB = 24
MEMORY_MAX_GIB = 32
TASKS_MAX = 1024

MIN_ADMIT_MEM_KIB = 8 * 1024 ** 2
MAX_ADMIT_STALL = 1.0
MIN_ADMIT_GPU_MIB = 6144
MAX_BROWSER_RSS_BYTES = 12 * GIB
MIN_DANGER_MEM_KIB = 2 * 1024 ** 2
MAX_DANGER_STALL = 10.0
MIN_DANGER_GPU_MIB = 1024
MONITOR_INTERVAL_SECONDS = 2.0
MAX_INPUT_HASH_BYTES = 256 * 1024 * 1024
MAX_INPUT_HASH_FILES = 512

GPU_SCRIPTS = frozenset({
    'web-load.ts', 'web-parity.ts', 'observe.mjs', 'observe-worker.mjs',
    'capacity.ts', 'site-time.mjs', 'player.ts', 'scratch.ts',
})
HEAVY_NODE_SCRIPTS = frozenset({
    'build.mjs', 'size.mjs', 'certify.mjs', 'gate.mjs', 'capacity.ts', 'web-load.ts',
    'observe.mjs', 'observe-worker.mjs', 'web-parity.ts', 'count-blocks.mjs',
    'site-time.mjs', 'reach-check.mjs', 'verify-hydrocity-save.ts',
    'release-hydrocity.ts', 'export-hfr.ts', 'export-player.ts',
    'pack-sk.ts', 'pack-compact.ts', 'compact-scratch-upload.ts', 'player.ts', 'scratch.ts',
    'cases.ts', 'certification-integration.test.ts', 'compact-records.test.ts',
})
DEDUP_SAFE_TOOLS = frozenset({
    'verify-hydrocity-save.ts', 'observe.mjs', 'count-blocks.mjs', 'reach-check.mjs',
})
SIDE_EFFECT_FLAGS = frozenset({
    '--out', '--output', '--freeze', '--run-root', '--force', '--snapshot-dump',
    '--resume', '--label', '--write', '--update', '--save', '--fix', '--new',
    '--test-update-snapshots', '--sk-evidence',
})
INPUT_PATH_FLAGS = frozenset({
    '--artifact', '--compare', '--tape', '--compare-tape', '--pre', '--rename-map',
    '--local-storage', '--export', '--input', '--sk-input',
})
DEDUP_ENV_PREFIXES = (
    'NODE_', 'UV_', 'OBSERVE_', 'COUNT_', 'MSIS3_', 'SA3_', 'PLAYWRIGHT_',
    'WEB_LOAD_', 'PATH', 'TZ', 'LC_', 'LANG',
)
DEDUP_IGNORED_ENV = frozenset({
    'MSIS3_BUDGET_SECONDS', 'MSIS3_BATCH_ID', 'MSIS3_DEADLINE_MS',
})
OOM_DETAIL = 'killed for memory'
SCOPE_ACTIVE_STATES = frozenset({'active', 'activating', 'deactivating', 'reloading', 'failed'})

STOP = 0


@dataclass(frozen=True)
class BudgetWindow:
    # monotonic deadline & wall epoch deadline ms for one request's wait or its run
    seconds: int
    deadline_mono: float
    deadline_ms: int


@dataclass(frozen=True)
class SupervisionContext:
    # verified scope & ticket metadata owned by one supervised child run
    group: Path
    path: Path
    leader_pid: int | None
    leader_start: str | None
    gpu: bool
    deadline_mono: float
    deadline_ms: int


def run(*args, timeout=8):
    return subprocess.check_output(args, text=True, timeout=timeout, stderr=subprocess.DEVNULL).strip()


def proc_stat(pid):
    try:
        text = (PROC / str(pid) / 'stat').read_text()
        fields = text.rsplit(')', 1)[1].split()
        if fields[0] in ('Z', 'X', 'x'):
            return None
        return fields[0], int(fields[1]), fields[19]
    except (OSError, IndexError, ValueError):
        return None


def proc_start(pid):
    info = proc_stat(pid)
    return None if info is None else info[2]


def proc_uid(pid):
    try:
        return (PROC / str(pid)).stat().st_uid
    except OSError:
        return None


def proc_cmdline(pid):
    try:
        raw = (PROC / str(pid) / 'cmdline').read_bytes()
    except OSError:
        return []
    parts = raw.split(b'\0')
    if parts and parts[-1] == b'':
        parts.pop()
    return [os.fsdecode(part) for part in parts if part]


def proc_cgroup_rel(pid='self'):
    try:
        lines = (PROC / str(pid) / 'cgroup').read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith('0::'):
            return line.split('::', 1)[1].strip().lstrip('/')
    return None


def is_same_process(pid, expected_start):
    if not expected_start or not isinstance(pid, int) or pid <= 0:
        return False
    return proc_uid(pid) == os.getuid() and proc_start(pid) == expected_start


def is_coordinator_cmdline(cmdline):
    return any(Path(arg).name == 'coordinator.py' for arg in cmdline)


def is_coordinator_process(pid):
    return proc_uid(pid) == os.getuid() and is_coordinator_cmdline(proc_cmdline(pid))


def self_and_ancestors(pid):
    seen = set()
    current = pid
    while current > 1 and current not in seen:
        seen.add(current)
        info = proc_stat(current)
        if info is None:
            break
        current = info[1]
    return seen


def signal_verified_pid(pid, expected_start, sig):
    # hold a pidfd across identity checks so the pid cannot recycle before signaling
    pidfd = None
    try:
        pidfd = os.pidfd_open(pid)
    except (AttributeError, OSError) as error:
        if isinstance(error, ProcessLookupError):
            return False
    try:
        if not is_same_process(pid, expected_start) or not is_coordinator_process(pid):
            return False
        if pidfd is not None and hasattr(signal, 'pidfd_send_signal'):
            signal.pidfd_send_signal(pidfd, sig)
        else:
            os.kill(pid, sig)
        return True
    except ProcessLookupError:
        return False
    finally:
        if pidfd is not None:
            os.close(pidfd)


def ensure_queue_dir(create=True):
    try:
        rt_stat = RUNTIME.lstat()
    except OSError as error:
        raise RuntimeError('missing user runtime directory') from error
    if not stat.S_ISDIR(rt_stat.st_mode) or rt_stat.st_uid != os.getuid():
        raise RuntimeError('unsafe user runtime directory')
    if create:
        QUEUE.mkdir(mode=0o700, exist_ok=True)
    elif not QUEUE.exists() and not QUEUE.is_symlink():
        return False
    try:
        q_stat = QUEUE.lstat()
    except OSError as error:
        raise RuntimeError('cannot inspect MSIS3 runtime directory') from error
    if not stat.S_ISDIR(q_stat.st_mode) or q_stat.st_uid != os.getuid() or q_stat.st_mode & 0o077:
        raise RuntimeError('unsafe MSIS3 runtime directory')
    return True


def open_lock_file():
    flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0)
    return os.open(QUEUE / 'lock', flags, 0o600)


def save(path, data):
    # include filename, pid & nonce so ticket & stats saves never share a temp path
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp')
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(data) + '\n')
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def load_json(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def user_cgroup_path():
    uid = os.getuid()
    marker = f'user@{uid}.service'
    rel = proc_cgroup_rel('self')
    if rel:
        parts = rel.split('/')
        if marker in parts:
            idx = parts.index(marker)
            return GROUP.joinpath(*parts[:idx + 1])
    return GROUP / f'user.slice/user-{uid}.slice/{marker}'


def scope_cgroup_path():
    return user_cgroup_path() / SLICE / UNIT


def scope_pids(group=None):
    target = scope_cgroup_path() if group is None else group
    try:
        return [int(token) for token in (target / 'cgroup.procs').read_text().split() if token.isdigit()]
    except OSError:
        return []


def unit_status():
    fields = {'ActiveState': 'active', 'Result': 'result', 'Description': 'description',
              'SubState': 'sub', 'LoadState': 'load'}
    result = subprocess.run(['systemctl', '--user', 'show', '-p', ','.join(fields), UNIT],
                            text=True, capture_output=True, timeout=5, check=False)
    status = {}
    for line in result.stdout.splitlines():
        key, _, value = line.partition('=')
        if key in fields:
            status[fields[key]] = value.strip()
    if 'active' not in status:
        raise RuntimeError('cannot determine MSIS3 workload ownership')
    return status


def scope_occupied(group=None):
    status = unit_status()
    return status.get('active') in SCOPE_ACTIVE_STATES or bool(scope_pids(group))


def stop_scope_unit(group=None):
    status = unit_status()
    if status.get('active') not in SCOPE_ACTIVE_STATES and not scope_pids(group):
        return
    owner = load_json(QUEUE / '.scope-owner')
    if not owner or not owner.get('ticket') or status.get('description') != 'MSIS3 ' + owner['ticket']:
        raise RuntimeError('Refusing to stop a scope without a matching MSIS3 ticket')
    subprocess.run(['systemctl', '--user', 'stop', UNIT],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)
    if scope_occupied(group):
        raise RuntimeError('MSIS3 scope is still occupied after stop')


def recover_orphaned_scope(group=None):
    owner_file = QUEUE / '.scope-owner'
    if not scope_occupied(group):
        owner_file.unlink(missing_ok=True)
        return False
    print(f'Recovering orphaned {UNIT}', file=sys.stderr)
    stop_scope_unit(group)
    if scope_occupied(group):
        raise RuntimeError(f'unable to recover orphaned {UNIT}')
    owner_file.unlink(missing_ok=True)
    return True


def pressure():
    try:
        mem_lines = (PROC / 'meminfo').read_text().splitlines()
        psi_lines = (PROC / 'pressure/memory').read_text().splitlines()
    except OSError as error:
        raise RuntimeError('memory pressure telemetry unavailable') from error
    values = {}
    for line in mem_lines:
        if line.startswith(('MemAvailable:', 'SwapFree:')):
            parts = line.split()
            values[parts[0].rstrip(':')] = int(parts[1])
    for line in psi_lines:
        if line.startswith('full '):
            for token in line.split()[1:]:
                if token.startswith('avg10='):
                    values['stall'] = float(token.split('=', 1)[1])
    if not {'MemAvailable', 'SwapFree', 'stall'}.issubset(values):
        raise RuntimeError('incomplete memory pressure telemetry')
    return values


def gpu_free():
    try:
        out = run('nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits')
        vals = [int(line.strip()) for line in out.splitlines() if line.strip()]
        return min(vals) if vals else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def check_enforceable(gpu):
    if not (RUNTIME / 'bus').exists():
        raise RuntimeError('heavy work requires a local systemd user manager')
    for binary in ('systemd-run', 'systemctl'):
        if shutil.which(binary) is None:
            raise RuntimeError(f'missing required systemd binary: {binary}')
    if not (GROUP / 'cgroup.controllers').exists():
        raise RuntimeError('cgroup v2 filesystem unavailable')
    user_controllers = user_cgroup_path() / 'cgroup.controllers'
    controllers_file = user_controllers if user_controllers.exists() else GROUP / 'cgroup.controllers'
    try:
        controllers = set(controllers_file.read_text().split())
    except OSError as error:
        raise RuntimeError('cannot inspect cgroup controllers') from error
    missing = {'cpu', 'memory', 'pids'} - controllers
    if missing:
        raise RuntimeError('missing required cgroup controllers: ' + ','.join(sorted(missing)))
    pressure()
    if gpu and shutil.which('nvidia-smi') is None:
        raise RuntimeError('GPU workload requires nvidia-smi telemetry')


def _check_positive_limit(group, name, maximum, message):
    raw = (group / name).read_text().strip()
    if raw == 'max' or int(raw) <= 0 or int(raw) > maximum:
        raise RuntimeError(message)


def limits():
    rel = proc_cgroup_rel('self')
    if not rel:
        raise RuntimeError('missing cgroup v2 entry')
    group = GROUP / rel
    if group.name != UNIT or group.parent.name != SLICE:
        raise RuntimeError('missing MSIS3 user scope')
    try:
        quota, period = (group / 'cpu.max').read_text().split()
        if quota == 'max' or int(quota) <= 0 or int(period) <= 0 or int(quota) > CPU_QUOTA_CORES * int(period):
            raise RuntimeError('CPU limit unavailable')
        _check_positive_limit(group, 'memory.high', MEMORY_HIGH_GIB * GIB, 'memory limit unavailable')
        _check_positive_limit(group, 'memory.max', MEMORY_MAX_GIB * GIB, 'memory limit unavailable')
        if (group / 'memory.swap.max').read_text().strip() != '0':
            raise RuntimeError('swap limit unavailable')
        if (group / 'pids.max').exists():
            _check_positive_limit(group, 'pids.max', TASKS_MAX, 'task limit unavailable')
    except (OSError, ValueError) as error:
        raise RuntimeError(f'cannot verify cgroup limits: {error}') from error
    return group


def parse_budget_seconds():
    raw = os.environ.get('MSIS3_BUDGET_SECONDS', str(DEFAULT_BUDGET_SECONDS)).strip()
    try:
        seconds = int(raw)
    except ValueError as error:
        raise ValueError(f'MSIS3_BUDGET_SECONDS must be an integer between 1 and {MAX_BUDGET_SECONDS}') from error
    if seconds <= 0 or seconds > MAX_BUDGET_SECONDS:
        raise ValueError(f'MSIS3_BUDGET_SECONDS must be between 1 and {MAX_BUDGET_SECONDS}')
    return seconds


def start_window(seconds):
    # counts from now. a deadline set by the caller is absolute, so it still covers the wait & the run together
    remaining = float(seconds)
    if 'MSIS3_DEADLINE_MS' in os.environ:
        remaining = min(remaining, int(os.environ['MSIS3_DEADLINE_MS']) / 1000 - time.time())
    return BudgetWindow(seconds=seconds, deadline_mono=time.monotonic() + remaining,
                        deadline_ms=int((time.time() + remaining) * 1000))


def has_flag(args, flag):
    prefix = flag + '='
    return any(arg == flag or arg.startswith(prefix) for arg in args)


def infer_gpu(command):
    names = [Path(arg).name for arg in command]
    if 'gate.mjs' in names:
        return not has_flag(command, '--freeze')
    return any(name in GPU_SCRIPTS for name in names)


def resolve_gpu(command):
    # respect explicit MSIS3_GPU 0/1 from trusted launchers; infer otherwise
    explicit = os.environ.get('MSIS3_GPU')
    if explicit is not None and explicit != '':
        if explicit not in ('0', '1'):
            raise ValueError('MSIS3_GPU must be 0 or 1')
        return explicit == '1'
    return infer_gpu(command)


def is_msis3_dir(directory):
    try:
        current = directory.resolve()
    except OSError:
        return False
    for _ in range(6):
        if (current / 'tools/core/toolkit-pin.json').is_file():
            return True
        if (current / 'tools/verify/coordinator.py').is_file() and (current / 'package.json').is_file():
            return True
        if current.parent == current:
            break
        current = current.parent
    return False


def is_msis3_process(proc_dir, cmdline):
    try:
        if is_msis3_dir(proc_dir / 'cwd'):
            return True
    except OSError:
        pass
    for arg in cmdline[1:]:
        if '/' not in arg or arg.startswith('-'):
            continue
        candidate = Path(arg)
        if candidate.is_absolute() and is_msis3_dir(candidate.parent):
            return True
    return False


def _match_python_unmanaged(args):
    for i, arg in enumerate(args):
        name = Path(arg).name
        if name == 'compose.py' and ('engine/compose.py' in arg or arg == 'compose.py'):
            return 'python:compose.py'
        if name == 'multi_zone.py':
            return 'python:multi_zone.py'
        if arg in ('scratch_edition.verification', 'scratch_edition.sk.verification') and i > 0 and args[i - 1] == '-m':
            return 'python:' + arg
        if arg.endswith(('scratch_edition/verification.py', 'scratch_edition/sk/verification.py')):
            return 'python:verification.py'
    return None


def classify_unmanaged(proc_dir, cmdline):
    if not cmdline or is_coordinator_cmdline(cmdline):
        return None
    exe = Path(cmdline[0]).name.lower()
    args = cmdline[1:]
    if exe.startswith('node'):
        matched = next((Path(arg).name for arg in args if Path(arg).name in HEAVY_NODE_SCRIPTS), None)
        return f'node:{matched}' if matched and is_msis3_process(proc_dir, cmdline) else None
    if exe.startswith(('python', 'uv')):
        matched = _match_python_unmanaged(args)
        return matched if matched and is_msis3_process(proc_dir, cmdline) else None
    if 'chrom' in exe or 'headless_shell' in exe:
        if any(arg.startswith('--type=') for arg in args):
            return None
        automated = ('ms-playwright' in cmdline[0] or 'headless_shell' in exe
                     or '--remote-debugging-pipe' in args
                     or any('playwright' in arg and arg.startswith('--user-data-dir') for arg in args))
        return f'browser:{exe}' if automated and is_msis3_process(proc_dir, cmdline) else None
    return None


def find_unmanaged_jobs():
    ignored = self_and_ancestors(os.getpid()) | set(scope_pids())
    for _, ticket in tickets():
        if is_coordinator_process(ticket['pid']):
            ignored.update(self_and_ancestors(ticket['pid']))
    found = []
    for proc_dir in PROC.glob('[0-9]*'):
        pid = int(proc_dir.name)
        if pid in ignored or proc_uid(pid) != os.getuid() or proc_start(pid) is None:
            continue
        rel = proc_cgroup_rel(pid)
        if rel and rel.endswith(f'/{SLICE}/{UNIT}'):
            continue
        label = classify_unmanaged(proc_dir, proc_cmdline(pid))
        if label:
            found.append({'pid': pid, 'tool': label})
    return found


def shown_gib(mib):
    # rounded down, so a reading just under a limit never looks like it meets it
    return f'{int(mib / 1024 * 10) / 10:.1f} GiB'


def memory_note(mem, floor_kib, stall_limit):
    available = shown_gib(mem['MemAvailable'] / 1024)
    if mem['MemAvailable'] < floor_kib:
        return f'{available} of memory is available and the minimum is {floor_kib / 1024 ** 2:.0f} GiB'
    return (f"programs were stuck waiting for memory {mem['stall']:g}% of the last 10 seconds "
            f'and the limit is {stall_limit:.0f}% ({available} available)')


def busy(gpu):
    # the ticket's waiting reason & the line a person reads, both empty when the job can start
    mem = pressure()
    if mem['MemAvailable'] < MIN_ADMIT_MEM_KIB or mem['stall'] > MAX_ADMIT_STALL:
        return 'memory pressure', 'Waiting for memory: ' + memory_note(mem, MIN_ADMIT_MEM_KIB, MAX_ADMIT_STALL)
    if gpu:
        free_mib = gpu_free()
        if free_mib is None or free_mib < MIN_ADMIT_GPU_MIB:
            free = 'nvidia-smi gives no reading' if free_mib is None else f'{shown_gib(free_mib)} is free'
            return ('GPU has less than 6 GiB free or telemetry is unavailable',
                    f'Waiting for the GPU: {free} and the minimum is 6 GiB')
    unmanaged = find_unmanaged_jobs()
    if unmanaged:
        first = unmanaged[0]
        return (f"unmanaged job {first['pid']} ({first['tool']})",
                f"Waiting for a job started outside the queue: {first['tool']} (PID {first['pid']})")
    return '', ''


def browser_rss(group):
    total = 0
    page_size = os.sysconf('SC_PAGE_SIZE')
    for pid in scope_pids(group):
        try:
            proc_dir = PROC / str(pid)
            if b'--type=gpu-process' in (proc_dir / 'cmdline').read_bytes():
                total += int((proc_dir / 'statm').read_text().split()[1]) * page_size
        except (OSError, IndexError, ValueError):
            continue
    return total


def danger_reason(mem, gpu):
    if mem['rss'] > MAX_BROWSER_RSS_BYTES:
        return 'browser GPU RSS exceeded 12 GiB'
    if mem['MemAvailable'] < MIN_DANGER_MEM_KIB:
        return 'host available memory below 2 GiB'
    if mem['stall'] > MAX_DANGER_STALL:
        return 'memory pressure stall exceeded 10%'
    if gpu and mem.get('gpuFreeMiB') is None:
        return 'GPU telemetry unavailable'
    if gpu and mem['gpuFreeMiB'] < MIN_DANGER_GPU_MIB:
        return 'GPU free memory below 1 GiB'
    return ''


def _signal_group_pids(group, sig, exclude_pid):
    signaled = []
    for pid in scope_pids(group):
        if pid == exclude_pid or proc_uid(pid) != os.getuid():
            continue
        pidfd = None
        try:
            pidfd = os.pidfd_open(pid)
        except (AttributeError, OSError) as error:
            if isinstance(error, ProcessLookupError):
                continue
        try:
            if pid not in scope_pids(group) or proc_uid(pid) != os.getuid():
                continue
            if pidfd is not None and hasattr(signal, 'pidfd_send_signal'):
                signal.pidfd_send_signal(pidfd, sig)
            else:
                os.kill(pid, sig)
            signaled.append(pid)
        except ProcessLookupError:
            pass
        finally:
            if pidfd is not None:
                os.close(pidfd)
    return signaled


def stop_owned_processes(group, child, child_start):
    # only signal processes verified inside our own msis3-heavy.scope cgroup
    me = os.getpid()
    _signal_group_pids(group, signal.SIGTERM, me)
    if child.poll() is None and is_same_process(child.pid, child_start):
        try:
            child.terminate()
        except OSError:
            pass
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        remaining = [pid for pid in scope_pids(group) if pid != me]
        if child.poll() is not None and not remaining:
            return
        time.sleep(0.1)
    _signal_group_pids(group, signal.SIGKILL, me)
    if child.poll() is None and is_same_process(child.pid, child_start):
        try:
            child.kill()
        except OSError:
            pass
    try:
        child.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass


def collect_stats(group, gpu, peak):
    mem = pressure()
    current_mem = int((group / 'memory.current').read_text())
    peak_file = group / 'memory.peak'
    peak_val = int(peak_file.read_text()) if peak_file.exists() else current_mem
    peak = max(peak, peak_val, current_mem)
    mem.update(
        rss=browser_rss(group),
        memory=current_mem,
        peak=peak,
        cpu=(group / 'cpu.stat').read_text().splitlines()[0],
        processes=int((group / 'pids.current').read_text()),
        timestamp=time.time(),
    )
    if gpu:
        mem['gpuFreeMiB'] = gpu_free()
    return mem, peak


def _build_supervision_context(group, path):
    ticket = load_json(path) or {}
    leader_pid = ticket.get('pid')
    leader_start = ticket.get('start')
    gpu = bool(ticket.get('gpu', os.environ.get('MSIS3_GPU') == '1'))
    deadline_ms = ticket.get('deadline_ms')
    if deadline_ms is None and os.environ.get('MSIS3_DEADLINE_MS'):
        deadline_ms = int(os.environ['MSIS3_DEADLINE_MS'])
    if deadline_ms is None:
        deadline_ms = int((time.time() + DEFAULT_BUDGET_SECONDS) * 1000)
    deadline_ms = int(deadline_ms)
    remaining = (deadline_ms / 1000.0) - time.time()
    return SupervisionContext(
        group=group, path=path, leader_pid=leader_pid, leader_start=leader_start,
        gpu=gpu, deadline_mono=time.monotonic() + remaining, deadline_ms=deadline_ms,
    )


def _write_outcome(path, reason, exit_code, detail=''):
    payload = {'reason': reason, 'exit': exit_code, 'timestamp': time.time()}
    if detail:
        payload['detail'] = detail
    save(path.with_suffix('.outcome'), payload)
    return exit_code


def oom_detail(group):
    # systemd answers a kernel kill by stopping the scope, which otherwise looks like a cancelled or failed job
    try:
        events = dict(line.split() for line in (group / 'memory.events').read_text().splitlines())
        return OOM_DETAIL if int(events.get('oom_kill', 0)) else ''
    except (OSError, ValueError):
        return ''


def stop_group(child):
    # node gets ten seconds to close what it started, then the job's whole process group goes
    # macOS answers w/ a permission error once only finished processes are left in it
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
            child.wait(timeout=10)
        except (ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
            pass


def run_on_mac(command):
    # macOS has no cgroups, so a job there gets one lock and a time limit, and no CPU or memory limit
    seconds = parse_budget_seconds()
    ensure_queue_dir()
    lock = open_lock_file()
    wait = start_window(MAX_WAIT_SECONDS)
    said = False
    while not STOP:
        if time.monotonic() >= wait.deadline_mono:
            print('This job never started, its time ran out, exit 124.', file=sys.stderr)
            return 124
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if not said:
                print('Waiting for another MSIS3 job on this Mac.', file=sys.stderr)
                said = True
            time.sleep(1)
    window = start_window(seconds)
    env = dict(os.environ, OBSERVE_SLOTS='1', MSIS3_SCOPE=MAC_SCOPE, MSIS3_DEADLINE_MS=str(window.deadline_ms))
    env.pop('MSIS3_VERIFIED_ROOT', None)
    env.pop('MSIS3_VERIFIED_ZONE', None)
    env.pop('MSIS3_VERIFIED_POLICY', None)
    if node := env.get('MSIS3_NODE'):
        env['PATH'] = str(Path(node).parent) + os.pathsep + env['PATH']
    if STOP:
        return 128 + STOP
    child = subprocess.Popen(command, env=env, start_new_session=True)
    while child.poll() is None:
        if STOP:
            stop_group(child)
            return 128 + STOP
        if time.monotonic() >= window.deadline_mono:
            stop_group(child)
            print(f'This job used up its time budget of {duration(seconds)}, exit 124. '
                  f'MSIS3_BUDGET_SECONDS allows up to {MAX_BUDGET_SECONDS}.', file=sys.stderr)
            return 124
        try:
            child.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            pass
    return child.returncode if child.returncode >= 0 else 128 - child.returncode


def supervised(command, path):
    group = limits()
    os.environ.pop('MSIS3_VERIFIED_ROOT', None)
    os.environ.pop('MSIS3_VERIFIED_ZONE', None)
    os.environ.pop('MSIS3_VERIFIED_POLICY', None)
    ctx = _build_supervision_context(group, path)
    os.environ.update(
        OBSERVE_SLOTS='1',
        MSIS3_SCOPE=str(group),
        MSIS3_DEADLINE_MS=str(ctx.deadline_ms),
        MSIS3_GPU='1' if ctx.gpu else '0',
    )
    if node := os.environ.get('MSIS3_NODE'):
        os.environ['PATH'] = str(Path(node).parent) + os.pathsep + os.environ['PATH']
    save(path.with_suffix('.started'), {
        'pid': os.getpid(), 'start': proc_start(os.getpid()),
        'leader_pid': ctx.leader_pid, 'leader_start': ctx.leader_start, 'scope': str(group),
    })
    if time.monotonic() >= ctx.deadline_mono:
        return _write_outcome(path, 'deadline', 124)
    if STOP:
        return _write_outcome(path, 'cancelled', 128 + STOP)
    if ctx.leader_pid is not None and not is_same_process(ctx.leader_pid, ctx.leader_start):
        return _write_outcome(path, 'leader_dead', 75)
    child = subprocess.Popen(command, start_new_session=True)
    child_start = proc_start(child.pid)
    return _monitor_child(ctx, child, child_start)


def _check_stop_conditions(ctx, mem):
    if STOP:
        return 'cancelled', 128 + STOP, ''
    if ctx.leader_pid is not None and not is_same_process(ctx.leader_pid, ctx.leader_start):
        return 'leader_dead', 75, 'coordinator leader exited'
    if time.monotonic() >= ctx.deadline_mono:
        return 'deadline', 124, 'budget deadline reached'
    danger = danger_reason(mem, ctx.gpu)
    if danger:
        return 'pressure', 75, danger
    return None


def _monitor_child(ctx, child, child_start):
    peak = 0
    while True:
        rc = child.poll()
        if rc is not None:
            exit_code = rc if rc >= 0 else 128 - rc
            return _write_outcome(ctx.path, 'completed', exit_code, oom_detail(ctx.group) if exit_code else '')
        mem, peak = collect_stats(ctx.group, ctx.gpu, peak)
        save(ctx.path.with_suffix('.stats'), mem)
        stop_check = _check_stop_conditions(ctx, mem)
        if stop_check is not None:
            reason, exit_code, detail = stop_check
            print(f'Stopped MSIS3 job ({reason}{": " + detail if detail else ""})', file=sys.stderr)
            stop_owned_processes(ctx.group, child, child_start)
            return _write_outcome(ctx.path, reason, exit_code, detail or oom_detail(ctx.group))
        wait_for = min(MONITOR_INTERVAL_SECONDS, max(0.05, ctx.deadline_mono - time.monotonic()))
        try:
            child.wait(timeout=wait_for)
        except subprocess.TimeoutExpired:
            pass


def launch(command, path, job, window):
    remaining = window.deadline_mono - time.monotonic()
    if STOP:
        return 128 + STOP, 'cancelled'
    if remaining <= 0:
        return 124, 'deadline'
    runtime_sec = max(1, math.ceil(remaining))
    props = [
        f'CPUQuota={CPU_QUOTA_CORES * 100}%', f'MemoryHigh={MEMORY_HIGH_GIB}G',
        f'MemoryMax={MEMORY_MAX_GIB}G', 'MemorySwapMax=0', f'TasksMax={TASKS_MAX}',
        'TimeoutStopSec=10s', f'RuntimeMaxSec={runtime_sec}s',
    ]
    argv = [
        'systemd-run', '--user', '--scope', '--quiet', '--collect', '--unit=' + UNIT,
        '--description=MSIS3 ' + path.name, '--slice=' + SLICE, *['--property=' + prop for prop in props],
        '--', sys.executable, '-B', str(Path(__file__).resolve()), 'inside', str(path), *command,
    ]
    env = dict(os.environ, MSIS3_DEADLINE_MS=str(window.deadline_ms), MSIS3_GPU='1' if job['gpu'] else '0')
    owner_file = QUEUE / '.scope-owner'
    owner_data = {
        'ticket': path.name, 'leader_pid': job['pid'], 'leader_start': job['start'],
        'unit': UNIT, 'started': time.time(),
    }
    if job.get('batch_id'):
        owner_data['batch_id'] = job['batch_id']
    save(owner_file, owner_data)
    capture = bool(job.get('key')) and not job['key'].startswith('batch-')
    if capture:
        with path.with_suffix('.stdout').open('xb') as output, path.with_suffix('.stderr').open('xb') as errors:
            proc = subprocess.Popen(argv, env=env, stdout=output, stderr=errors)
    else:
        proc = subprocess.Popen(argv, env=env)
    unit_result = ''
    exited_before_stop = False
    try:
        while proc.poll() is None and not STOP and time.monotonic() < window.deadline_mono:
            time.sleep(0.1)
        exited_before_stop = proc.poll() is not None and not STOP
        unit_result = unit_status().get('result', '')
        if proc.poll() is None:
            proc.terminate()
        if STOP or path.with_suffix('.started').exists() or scope_occupied():
            stop_scope_unit()
        try:
            rc = proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait(timeout=5)
            stop_scope_unit()
    finally:
        if not scope_occupied():
            owner_file.unlink(missing_ok=True)
    if capture:
        replay_output(path)
    return _resolve_launch_result(path, rc, exited_before_stop, unit_result, window.deadline_mono)


def replay_output(path):
    for suffix, stream in (('.stdout', sys.stdout), ('.stderr', sys.stderr)):
        with path.with_suffix(suffix).open('rb') as output:
            shutil.copyfileobj(output, stream.buffer)
            stream.buffer.flush()


def _resolve_launch_result(path, rc, exited_before_stop, unit_result, deadline_mono):
    outcome = load_json(path.with_suffix('.outcome'))
    if STOP and not exited_before_stop:
        return 128 + STOP, 'cancelled'
    if outcome and 'exit' in outcome and 'reason' in outcome:
        return int(outcome['exit']), str(outcome['reason'])
    if unit_result == 'timeout':
        return 124, 'deadline'
    if unit_result == 'oom-kill':
        return 75, 'oom'
    exit_code = rc if rc >= 0 else 128 - rc
    if exit_code == 0:
        return 75, 'missing_supervisor_outcome'
    if time.monotonic() >= deadline_mono and exit_code in (124, 137, 143):
        return 124, 'deadline'
    return exit_code, 'failed'


def scan_tickets():
    live = []
    dead = []
    if not QUEUE.exists():
        return live, dead
    for path in sorted(QUEUE.glob('*.json')):
        if path.name.startswith('.'):
            continue
        item = load_json(path)
        if not item or item.get('state') not in ('queued', 'running'):
            continue
        if is_same_process(item.get('pid'), item.get('start')):
            live.append((path, item))
        else:
            dead.append((path, item))
    return live, dead


def tickets():
    live, _ = scan_tickets()
    return iter(live)


def reap_dead_tickets():
    _, dead = scan_tickets()
    reaped = []
    for path, item in dead:
        if is_same_process(item.get('pid'), item.get('start')):
            continue
        save(path, dict(item, state='incomplete', finished=time.time(), exit=75,
                        reason='leader exited unexpectedly', waiting=''))
        reaped.append((path, item))
    return reaped


def git_identity(directory):
    try:
        top = run('git', '-C', str(directory), 'rev-parse', '--show-toplevel')
        head = run('git', '-C', top, 'rev-parse', 'HEAD')
        dirty = run('git', '-C', top, 'status', '--porcelain')
    except (OSError, subprocess.SubprocessError):
        return None
    return (top, head) if not dirty else None


def _hash_file_into(file_path, digest, total_bytes):
    try:
        size = file_path.stat().st_size
        if total_bytes + size > MAX_INPUT_HASH_BYTES:
            return None
        with file_path.open('rb') as handle:
            while chunk := handle.read(65536):
                digest.update(chunk)
        return total_bytes + size
    except OSError:
        return None


def hash_input_path(target):
    try:
        resolved = target.resolve(strict=True)
    except OSError:
        return None
    digest = hashlib.sha256()
    if resolved.is_file():
        if _hash_file_into(resolved, digest, 0) is None:
            return None
        return resolved.as_posix(), digest.hexdigest()
    if not resolved.is_dir():
        return None
    total_bytes = 0
    file_count = 0
    for entry in sorted(resolved.rglob('*')):
        if entry.is_symlink():
            return None
        if not entry.is_file():
            continue
        file_count += 1
        if file_count > MAX_INPUT_HASH_FILES:
            return None
        rel = entry.relative_to(resolved).as_posix()
        digest.update(rel.encode('utf-8') + b'\0')
        updated = _hash_file_into(entry, digest, total_bytes)
        if updated is None:
            return None
        total_bytes = updated
    return resolved.as_posix(), digest.hexdigest()


def _identify_dedup_tool(command, cwd):
    if not command:
        return None, None, None
    if Path(command[0]).name not in ('node', 'nodejs'):
        return None, None, None
    for idx, arg in enumerate(command[1:], 1):
        if arg.startswith('-'):
            return None, None, None
        name = Path(arg).name
        if name in DEDUP_SAFE_TOOLS:
            script = Path(arg) if Path(arg).is_absolute() else Path(cwd) / arg
            return name, script, idx
        break
    return None, None, None


def _collect_input_hashes(command, cwd, script_index):
    hashes = []
    i = 1
    while i < len(command):
        arg = command[i]
        if any(arg == flag or arg.startswith(flag + '=') for flag in SIDE_EFFECT_FLAGS):
            return None
        val, step = _extract_input_arg(command, cwd, i, script_index)
        if step is None:
            return None
        if val is not None:
            raw_path = val.split('=', 1)[1] if '=' in val and arg == '--export' else val
            path_obj = Path(raw_path) if Path(raw_path).is_absolute() else Path(cwd) / raw_path
            hashed = hash_input_path(path_obj)
            if hashed is None:
                return None
            hashes.append([i, hashed[0], hashed[1]])
        i += step
    for key in sorted(os.environ):
        if key.startswith('MSIS3_REAL_') and os.environ[key]:
            hashed = hash_input_path(Path(os.environ[key]))
            if hashed is None:
                return None
            hashes.append([key, hashed[0], hashed[1]])
    return hashes


def _extract_input_arg(command, cwd, index, script_index):
    arg = command[index]
    if arg in INPUT_PATH_FLAGS:
        return (None, None) if index + 1 >= len(command) else (command[index + 1], 2)
    if any(arg.startswith(flag + '=') for flag in INPUT_PATH_FLAGS):
        return arg.split('=', 1)[1], 1
    if not arg.startswith('-') and index != script_index:
        candidate = Path(arg) if Path(arg).is_absolute() else Path(cwd) / arg
        if candidate.exists():
            return arg, 1
    return None, 1


def _binary_identity(exe):
    found = shutil.which(exe) if not os.path.isabs(exe) else exe
    if not found:
        return None
    try:
        resolved = Path(found).resolve(strict=True)
        info = resolved.stat()
        return [resolved.as_posix(), info.st_size, info.st_mtime_ns]
    except OSError:
        return None


def request_key(job, gpu):
    # a named live batch or a side-effect-free check with explicit inputs
    if os.environ.get('MSIS3_DEDUP') == '0':
        return None
    command = job['command']
    cwd = job['cwd']
    settings = {
        k: v for k, v in os.environ.items()
        if k.startswith(DEDUP_ENV_PREFIXES) and k not in DEDUP_IGNORED_ENV
    }
    # an explicit batch identifies one live invocation. completed work still has to pass the receipt checks
    if (job.get('batch_id') and job.get('progress_path') and has_flag(command, '--batch')
            and len(command) > 1 and Path(command[1]).resolve() in (ROOT / 'tools/verify/run.ts', ROOT / 'tools/verify/cases.ts')):
        payload = [job['batch_id'], job['progress_path'], job['revision'], cwd, command, gpu, settings]
        return 'batch-' + hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    tool_name, script_path, script_index = _identify_dedup_tool(command, cwd)
    if tool_name not in DEDUP_SAFE_TOOLS:
        return None
    if any(arg == flag or arg.startswith(flag + '=') for arg in command[1:] for flag in SIDE_EFFECT_FLAGS):
        return None
    if tool_name == 'observe.mjs' and not has_flag(command, '--artifact'):
        return None
    root_git = git_identity(ROOT)
    cwd_git = root_git if Path(cwd) == ROOT else git_identity(cwd)
    if root_git is None or cwd_git is None:
        return None
    toolkit_dir = Path(os.environ.get('SA3_TOOLKIT') or (Path.home() / 'Projects/Tools/agentic-scratch'))
    toolkit_git = git_identity(toolkit_dir) if toolkit_dir.exists() else None
    if toolkit_dir.exists() and toolkit_git is None:
        return None
    exe_id = _binary_identity(command[0])
    if exe_id is None:
        return None
    script_hash = hash_input_path(script_path) if script_path is not None else None
    if script_path is not None and script_hash is None:
        return None
    input_hashes = _collect_input_hashes(command, cwd, script_index)
    if input_hashes is None:
        return None
    payload = {
        'tool': tool_name, 'exe': exe_id, 'script': script_hash,
        'root_git': root_git, 'cwd_git': cwd_git, 'toolkit_git': toolkit_git,
        'cwd': str(Path(cwd).resolve()), 'command': command,
        'inputs': input_hashes, 'gpu': gpu, 'settings': settings,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode('utf-8')).hexdigest()


def duration(seconds):
    if seconds < 120:
        count = max(0, round(seconds))
        return f"{count} second{'' if count == 1 else 's'}"
    return f'{round(seconds / 60)} minutes'


def describe_job(item):
    command = item.get('command') or ['unknown job']
    script = next((arg for arg in command[1:] if not arg.startswith('-')), command[0])
    if item['state'] == 'running':
        doing = 'running for ' + duration(time.time() - item.get('started', time.time()))
    else:
        doing = 'also waiting'
    return f"{Path(script).name[:40]} in {Path(item.get('cwd', '')).name} (PID {item['pid']}, {doing})"


def hold(path, job, reason, note, said):
    # record each change for status, but tell the person about each kind of wait only once
    if job.get('waiting') != reason:
        job.update(waiting=reason)
        save(path, job)
    kind = reason.split()[0]
    if kind not in said:
        said.add(kind)
        limit = time.strftime('%H:%M:%S', time.localtime(job['wait_until_ms'] / 1000))
        print(f'{note}. It continues by itself, or gives up at {limit}.', file=sys.stderr)


def attempt(lock_fd, job, path, gpu, wait, said):
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        # a job that was still saving its ticket can sort ahead of the one already running
        for other_path, other in tickets():
            if other_path != path and other['state'] == 'running':
                hold(path, job, f'queued behind {other_path.stem}', 'Waiting behind ' + describe_job(other), said)
        return None
    try:
        reap_dead_tickets()
        recover_orphaned_scope()
        if STOP:
            return 128 + STOP, 'cancelled'
        if time.monotonic() >= wait.deadline_mono:
            return 124, 'deadline'
        reason, note = busy(gpu)
        if reason:
            hold(path, job, reason, note, said)
            return None
        window = start_window(job['budget_seconds'])
        job.update(state='running', started=time.time(), waiting='', deadline_ms=window.deadline_ms)
        save(path, job)
        return launch(job['command'], path, job, window)
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)


def _poll_joined(joined, path, job):
    original = load_json(joined)
    if original is None:
        job.update(waiting='')
        save(path, job)
        return None, None
    if 'exit' in original:
        if job['key'].startswith('batch-'):
            job.update(joined=joined.name)
            print('Shared invocation', joined.name, 'progress', original.get('progress_path'), file=sys.stderr)
            return (int(original['exit']), original.get('reason', 'joined')), joined
        if original['exit'] == 0 or original.get('state') == 'failed':
            if not all(joined.with_suffix(suffix).is_file() for suffix in ('.stdout', '.stderr')):
                return None, None
            replay_output(joined)
            job.update(joined=joined.name)
            return (int(original['exit']), original.get('reason', 'joined')), joined
        job.update(waiting='')
        save(path, job)
        return None, None
    if not is_same_process(original.get('pid'), original.get('start')):
        job.update(waiting='')
        save(path, job)
        return None, None
    return None, joined


def _find_joinable(live, path, job):
    if job.get('key') is None:
        return None
    for other_path, request in live:
        if other_path == path:
            break
        if request.get('key') is not None and request['key'] == job['key']:
            return other_path
    return None


def admit(path, job, gpu, wait):
    joined = None
    said = set()
    lock_fd = open_lock_file()
    try:
        while not STOP and time.monotonic() < wait.deadline_mono:
            if joined is not None:
                done, joined = _poll_joined(joined, path, job)
                if done is not None:
                    return done
            else:
                live, _ = scan_tickets()
                if not live:
                    return 75, 'ticket_missing'
                first_path, first = live[0]
                if first_path == path:
                    result = attempt(lock_fd, job, path, gpu, wait, said)
                    if result is not None:
                        return result
                else:
                    match = _find_joinable(live, path, job)
                    if match is not None:
                        joined = match
                        hold(path, job, 'joined ' + match.stem,
                             'Waiting to share the result of the same job, ' + describe_job(dict(live)[match]), said)
                    else:
                        ahead = sum(other < path for other, _ in live)
                        more = f', {ahead} jobs ahead in all' if ahead > 1 else ''
                        hold(path, job, f'queued behind {first_path.stem}',
                             f'Waiting behind {describe_job(first)}{more}', said)
            sleep_for = min(0.5, max(0.0, wait.deadline_mono - time.monotonic()))
            if sleep_for > 0 and not STOP:
                time.sleep(sleep_for)
    finally:
        os.close(lock_fd)
    return (128 + STOP, 'cancelled') if STOP else (124, 'deadline')


def _checkout_revision(cwd):
    for directory in (cwd, ROOT):
        try:
            return run('git', '-C', str(directory), 'rev-parse', 'HEAD')
        except (OSError, subprocess.SubprocessError):
            continue
    return 'unknown'


def _deadline_note(job, code):
    if job.get('joined'):
        note = f'The identical job this one waited for ran out of time, exit {code}.'
    elif 'started' in job:
        budget = duration(job['deadline_ms'] / 1000 - job['started'])
        note = f'This job used up its time budget of {budget}, exit {code}.'
    else:
        kinds = {'queued': 'another job', 'joined': 'another job', 'memory': 'memory', 'GPU': 'the GPU',
                 'unmanaged': 'a job outside the queue'}
        cause = kinds.get(job['waiting'].split(' ')[0], 'its turn')
        waited = duration(time.time() - job['submitted'])
        return (f'This job never started. It waited {waited} for {cause}, exit {code}.',
                'Run it again when the machine is quieter.')
    if job['budget_seconds'] < MAX_BUDGET_SECONDS:
        return note, f'Run it again with MSIS3_BUDGET_SECONDS={MAX_BUDGET_SECONDS} to allow more time.'
    return note, f'{MAX_BUDGET_SECONDS} seconds is the longest budget, so split the work into smaller jobs.'


def stop_note(path, job, code, reason):
    # what ended the job & what to do next, or nothing when its own output already says
    if job.get('joined'):
        # the evidence sits beside the job that really ran
        path = QUEUE / job['joined']
    detail = (load_json(path.with_suffix('.outcome')) or {}).get('detail', '')
    if reason == 'oom' or detail == OOM_DETAIL:
        return (f'The system killed part of this job because memory ran out, exit {code}.',
                f'Close other programs and run it again. One job can use at most {MEMORY_MAX_GIB} GiB.')
    # the launcher's own stop at the deadline can reach the supervisor first, which then reports a cancellation
    # a job can also end w/ 124 on its own, w/ time left
    late = time.time() * 1000 >= job.get('deadline_ms', job['wait_until_ms'])
    if reason == 'deadline' or late and (code == 124 or reason == 'cancelled' and not STOP):
        return _deadline_note(job, code)
    if reason == 'pressure':
        stats = load_json(path.with_suffix('.stats'))
        if stats and 'GPU' not in detail:
            detail = memory_note(stats, MIN_DANGER_MEM_KIB, MAX_DANGER_STALL)
        return (f'The queue stopped this job to protect the machine{": " + detail if detail else ""}, exit {code}.',
                'Run it again. It waits until the machine recovers.')
    if reason == 'cancelled':
        return f'This job was cancelled, exit {code}.', 'Run it again when you want the result.'
    return '', ''


def queue(command):
    if not command:
        raise ValueError('expected a command to run')
    submitted = time.time()
    seconds = parse_budget_seconds()
    gpu = resolve_gpu(command)
    check_enforceable(gpu)
    ensure_queue_dir(create=True)
    os.environ['MSIS3_GPU'] = '1' if gpu else '0'
    wait = start_window(MAX_WAIT_SECONDS)
    if wait.deadline_mono <= time.monotonic():
        print('This job never started. The time budget of the command that started it had already run out, exit 124.',
              'Run that command again with more time.', file=sys.stderr)
        return 124
    pid = os.getpid()
    cwd = str(Path.cwd())
    path = QUEUE / f'{time.time_ns()}-{uuid.uuid4().hex}.json'
    job = {
        'pid': pid, 'start': proc_start(pid), 'owner': os.getppid(), 'cwd': cwd,
        'command': command, 'revision': _checkout_revision(cwd), 'submitted': submitted,
        'budget_seconds': seconds, 'wait_until_ms': wait.deadline_ms,
        'gpu': gpu, 'workload': 'gpu' if gpu else 'cpu', 'state': 'queued', 'waiting': '',
    }
    if batch_id := os.environ.get('MSIS3_BATCH_ID'):
        job['batch_id'] = batch_id
        if progress := os.environ.get('MSIS3_PROGRESS'):
            job['progress_path'] = progress
    job['key'] = request_key(job, gpu)
    save(path, job)
    code, reason = 1, 'failed'
    try:
        code, reason = admit(path, job, gpu, wait)
        return code
    finally:
        if code == 0:
            state = 'passed'
        elif reason in ('deadline', 'cancelled', 'pressure', 'leader_dead', 'oom') or code in (75, 124, 130, 143):
            state = 'incomplete'
        else:
            state = 'failed'
        save(path, dict(job, state=state, finished=time.time(), exit=code, reason=reason, waiting=''))
        if code:
            note, advice = stop_note(path, job, code, reason)
            # a batch that never started has no folder, & --resume refuses it
            batch = state == 'incomplete' and 'progress_path' in job and Path(job['progress_path']).parent.is_dir()
            if note and 'progress_path' in job and not batch:
                advice = 'Run the same command again.'
            if note:
                print(note if batch else f'{note} {advice}', file=sys.stderr)
            if batch:
                print('Incomplete batch. Use --batch', job['batch_id'], '--resume with the same inputs.',
                      'Progress:', job['progress_path'], file=sys.stderr)
            elif state == 'incomplete' and not note:
                print('Incomplete request. Check retained evidence before retrying.', file=sys.stderr)
            print(f'MSIS3 {state} ({reason}), exit {code}. Request: {path}', file=sys.stderr)


def status_report():
    now = time.time()
    has_queue = ensure_queue_dir(create=False)
    live, dead = scan_tickets() if has_queue else ([], [])
    active = []
    queued = []
    for pos, (path, item) in enumerate(live, 1):
        stats = load_json(path.with_suffix('.stats')) or {}
        entry = dict(item, request=path.name, position=pos, age=round(now - item['submitted'], 1), stats=stats)
        if item.get('progress_path'):
            progress = load_json(Path(item['progress_path'])) or {}
            if progress.get('started', 0) >= 1000 * item['submitted']:
                entry.update(step=progress.get('step'), remaining_items=len(progress.get('remaining', [])))
        # what is left of the run, or of the wait while the job is still in line
        if limit_ms := item.get('deadline_ms') or item.get('wait_until_ms'):
            entry['remaining'] = max(0.0, round(limit_ms / 1000 - now, 1))
        (active if item['state'] == 'running' else queued).append(entry)
    scope_dir = scope_cgroup_path()
    pids = scope_pids(scope_dir)
    unit = unit_status()
    scope_live = unit.get('active') in SCOPE_ACTIVE_STATES or bool(pids)
    scope_info = {
        'unit': UNIT, 'path': str(scope_dir), 'active': scope_live,
        'orphaned': scope_live and not active, 'pids': len(pids), 'state': unit.get('active', 'inactive'),
    }
    owner = load_json(QUEUE / '.scope-owner') if has_queue else None
    if owner and owner.get('batch_id'):
        scope_info['batch_id'] = owner['batch_id']
    elif active and active[0].get('batch_id'):
        scope_info['batch_id'] = active[0]['batch_id']
    pressure_info = {}
    try:
        pressure_info = pressure()
    except RuntimeError as error:
        pressure_info = {'error': str(error)}
    if shutil.which('nvidia-smi'):
        pressure_info['gpuFreeMiB'] = gpu_free()
    return {
        'active': active, 'queued': queued,
        'counts': {'active': len(active), 'queued': len(queued), 'stale': len(dead)},
        'scope': scope_info, 'pressure': pressure_info, 'unmanaged': find_unmanaged_jobs(),
    }


def show():
    print(json.dumps(status_report()))
    return 0


def cancel_request(pid_str):
    try:
        target_pid = int(pid_str)
    except ValueError as error:
        raise ValueError('expected a positive integer PID') from error
    if target_pid <= 0:
        raise ValueError('expected a positive integer PID')
    if not ensure_queue_dir(create=False):
        raise ValueError('no active MSIS3 request for this PID')
    live, dead = scan_tickets()
    for _, job in live:
        if job['pid'] == target_pid:
            if not signal_verified_pid(target_pid, job['start'], signal.SIGTERM):
                raise ValueError('MSIS3 request exited or PID identity changed before cancellation')
            return 0
    for _, job in dead:
        if job['pid'] == target_pid and job['state'] == 'running':
            lock_fd = open_lock_file()
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError('MSIS3 queue is active under another coordinator') from error
            try:
                reap_dead_tickets()
                recover_orphaned_scope()
                return 0
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)
    raise ValueError('no active MSIS3 request for this PID')


def interrupted(sig, _frame):
    global STOP
    STOP = sig


def python_target(script, args):
    if Path(script).name != 'compose.py':
        return 'multi'
    flags = {}
    for i, arg in enumerate(args):
        key, sep, value = arg.partition('=')
        if key in ('--input', '--zone', '--write-pin', '--water', '--sounds'):
            flags[key] = value if sep else args[i + 1] if i + 1 < len(args) else ''
    if len(flags) != 1:
        return 'multi'
    key, value = flags.popitem()
    if key == '--input':
        value = json.loads(Path(value).read_text(encoding='utf-8'))['zone']
    if not isinstance(value, str) or not value or ',' in value or value == 'compact':
        raise ValueError('Invalid compose zone')
    return value


def check_python_assets(target):
    verifier = ROOT / 'tools/assets/library.py'
    result = subprocess.run([sys.executable, '-B', str(verifier), 'preflight', '--zone', target],
                            stdout=sys.stderr)
    if result.returncode:
        raise SystemExit(result.returncode if result.returncode > 0 else 128 - result.returncode)


def allocation():
    # the scope of the job this process runs in, or nothing outside of one
    if MAC:
        return MAC_SCOPE if os.getenv('MSIS3_SCOPE') == MAC_SCOPE else None
    return str(limits()) if (proc_cgroup_rel() or '').endswith(f'{SLICE}/{UNIT}') else None


def _asset_policy():
    # match the preflight policy inherited from tools/verify/entry.ts
    from tools.assets.catalog import candidate_directory

    candidate = candidate_directory(ROOT)
    return json.dumps([
        str(candidate) if candidate else None,
        bool(candidate) and os.getenv('MSIS3_SK_INCOMPLETE_AUDIO') == '1',
        not candidate and os.getenv('MSIS3_LOCAL_EDITS') == '1',
    ], separators=(',', ':'), ensure_ascii=False)


def guard_python():
    target = python_target(sys.argv[0], sys.argv[1:])
    scope = allocation()
    if scope is None:
        try:
            lock = json.loads((ROOT / 'assets.lock.json').read_text(encoding='utf-8'))
            pinned = isinstance(lock, dict) and lock.get('manifest')
        except (OSError, ValueError):
            pinned = False
        if not pinned or not (ROOT / 'assets/minimal-hud.json').is_file():
            check_python_assets(target)
        os.execv(sys.executable, [sys.executable, '-B', str(Path(__file__).resolve()),
                                  'python', *sys.orig_argv[1:]])
    if (scope != os.getenv('MSIS3_SCOPE')
            or int(os.getenv('MSIS3_DEADLINE_MS', '0')) <= time.time_ns() // 1_000_000):
        raise SystemExit('Missing or expired MSIS3 workload allocation')
    verified = os.getenv('MSIS3_VERIFIED_ZONE', '').split(',')
    # a v3 multi check only covered the six original zones. require explicit coverage for new maps
    if 'multi' in verified:
        from tools.assets.catalog import ZONES_S3

        verified.extend(ZONES_S3)
    policy = _asset_policy()
    if (str(ROOT) != os.getenv('MSIS3_VERIFIED_ROOT') or target not in verified
            or policy != os.getenv('MSIS3_VERIFIED_POLICY')):
        check_python_assets(target)
        os.environ.update(MSIS3_VERIFIED_ROOT=str(ROOT), MSIS3_VERIFIED_ZONE=target, MSIS3_VERIFIED_POLICY=policy)


def main(*argv):
    if not argv:
        raise ValueError('Choose run, status, or cancel')
    mode, *args = argv
    os.environ.setdefault('XDG_RUNTIME_DIR', str(RUNTIME))
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    if MAC and mode not in ('run', 'python'):
        raise ValueError(f'{mode} needs the Linux queue. On macOS, stop a job with Ctrl-C')
    if mode == 'python':
        return (run_on_mac if MAC else queue)([sys.executable, *args])
    if mode == 'inside':
        if len(args) < 2:
            raise ValueError('expected ticket path and command')
        return supervised(args[1:], Path(args[0]))
    if mode == 'status':
        return show()
    if mode == 'cancel':
        if len(args) != 1:
            raise ValueError('Usage: cancel PID')
        return cancel_request(args[0])
    if mode == 'run':
        return (run_on_mac if MAC else queue)(list(args))
    raise ValueError(f'Unknown mode: {mode}')


if __name__ == '__main__':
    try:
        sys.exit(main(*sys.argv[1:]))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'Cannot enforce local workload limits: {error}')
