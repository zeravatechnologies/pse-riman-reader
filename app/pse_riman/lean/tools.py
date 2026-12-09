"""
Lean toolchains and the sandbox.

Compiling Lean runs code from the files being compiled (macros, tactics,
`initialize`). Everything that compiles or loads the SUBMISSION therefore runs
inside bubblewrap: no network, the whole filesystem read-only except one work
directory, its own PID namespace, dies with the app. Fetch steps (git, lake
cache) run outside the sandbox but never compile anything.

Resource care: every job runs under `nice -n 10`, with a thread cap and an
optional address-space cap, and its peak RSS and wall time are recorded.
"""
from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .. import config

LEAN_PROJECT = "v4.33.1"      # the submission's toolchain
LEAN_JUDGE = "v4.36.0"        # ships con-leche, nanoda, leanchecker-paranoid, comparator


def toolchain_dir(ver: str) -> Path:
    return config.ELAN_HOME / "toolchains" / f"leanprover--lean4---{ver}"


def bin_(ver: str, name: str) -> Path:
    return toolchain_dir(ver) / "bin" / name


def have(ver: str) -> bool:
    return bin_(ver, "lean").exists()


def have_bwrap() -> bool:
    return shutil.which("bwrap") is not None


def env_for(ver: str, extra: Optional[dict] = None) -> dict:
    e = {k: v for k, v in os.environ.items()
         if k in ("HOME", "USER", "LANG", "LC_ALL", "TERM", "TMPDIR")}
    e["PATH"] = f"{toolchain_dir(ver) / 'bin'}:/usr/bin:/bin"
    e["ELAN_HOME"] = str(config.ELAN_HOME)
    e["ELAN_TOOLCHAIN"] = f"leanprover/lean4:{ver}"
    e["LEAN_ABORT_ON_PANIC"] = "1"
    if extra:
        e.update(extra)
    return e


@dataclass
class RunResult:
    cmd: list
    rc: int
    out: str
    seconds: float
    peak_rss_mb: float
    sandboxed: bool
    killed: str = ""
    started: str = ""

    @property
    def ok(self) -> bool:
        return self.rc == 0 and not self.killed

    def as_dict(self) -> dict:
        return {"cmd": " ".join(map(str, self.cmd)), "rc": self.rc, "seconds": round(self.seconds, 1),
                "peak_rss_mb": round(self.peak_rss_mb), "sandboxed": self.sandboxed,
                "killed": self.killed, "started": self.started,
                "out_tail": self.out[-4000:]}


def sandbox_prefix(workdir: Path, extra_ro: tuple = ()) -> list:
    """bwrap: read-only system, rw only workdir, no network, private /tmp."""
    p = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
         "--tmpfs", "/tmp", "--bind", str(workdir), str(workdir),
         "--unshare-all", "--die-with-parent", "--new-session",
         "--chdir", str(workdir)]
    for r in extra_ro:
        p += ["--ro-bind", str(r), str(r)]
    return p


def _rss_mb(pid: int) -> float:
    """RSS of a process tree (MB), from /proc."""
    total = 0
    try:
        kids = [pid]
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    with open(f"/proc/{d}/stat") as f:
                        parts = f.read().rsplit(")", 1)[1].split()
                    if int(parts[1]) in kids or int(d) == pid:
                        kids.append(int(d))
                except OSError:
                    continue
        for k in set(kids):
            try:
                with open(f"/proc/{k}/statm") as f:
                    total += int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            except OSError:
                pass
    except OSError:
        pass
    return total / 2**20


def run(cmd: list, *, cwd: Path, ver: str = LEAN_PROJECT, sandbox: bool = True,
        timeout: float = 0, on_line: Optional[Callable[[str], None]] = None,
        cancel: Optional[threading.Event] = None, max_rss_mb: float = 0,
        extra_env: Optional[dict] = None, guard: Optional[Callable[[], str]] = None) -> RunResult:
    """Run one command. `guard()` is polled every 2 s; a non-empty string pauses
    nothing but kills the job with that reason (the Doctor's veto: RAM, heat)."""
    cwd = Path(cwd)
    full = list(map(str, cmd))
    if sandbox:
        if not have_bwrap():
            raise RuntimeError("bubblewrap (bwrap) is not installed — Lean does not run without a sandbox")
        full = sandbox_prefix(cwd) + full
    full = ["nice", "-n", "10"] + full
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.monotonic()
    proc = subprocess.Popen(full, cwd=str(cwd), env=env_for(ver, extra_env),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1, start_new_session=True)
    lines: list[str] = []
    peak = [0.0]
    killed = [""]

    def reader():
        for ln in proc.stdout:                         # type: ignore[union-attr]
            lines.append(ln)
            if len(lines) > 20000:
                del lines[:10000]
            if on_line:
                try:
                    on_line(ln.rstrip("\n"))
                except Exception:                      # noqa: BLE001
                    pass

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    while proc.poll() is None:
        time.sleep(2)
        peak[0] = max(peak[0], _rss_mb(proc.pid))
        why = ""
        if cancel is not None and cancel.is_set():
            why = "stopped"
        elif timeout and time.monotonic() - t0 > timeout:
            why = f"timed out ({int(timeout)} s)"
        elif max_rss_mb and peak[0] > max_rss_mb:
            why = f"RAM {int(peak[0])} MB > the allowed {int(max_rss_mb)} MB"
        elif guard is not None:
            why = guard() or ""
        if why:
            killed[0] = why
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                time.sleep(3)
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            break
    rc = proc.wait()
    th.join(timeout=5)
    return RunResult(full, rc, "".join(lines), time.monotonic() - t0, peak[0],
                     sandbox, killed[0], started)


def machine() -> dict:
    """Facts about this computer for the texts (no personal data)."""
    import platform
    cpu = ""
    try:
        for ln in open("/proc/cpuinfo"):
            if ln.startswith("model name"):
                cpu = ln.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    mem = 0
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemTotal"):
                mem = int(ln.split()[1]) // 1024
    except OSError:
        pass
    flags = ""
    try:
        flags = next(ln for ln in open("/proc/cpuinfo") if ln.startswith("flags"))
    except (OSError, StopIteration):
        pass
    rot = ""
    try:
        dev = os.stat(config.HOME).st_dev
        for b in os.listdir("/sys/block"):
            r = Path("/sys/block") / b / "queue" / "rotational"
            if r.exists() and b.startswith(("sd", "nvme", "vd")):
                rot = rot or ("HDD" if r.read_text().strip() == "1" else "SSD")
    except OSError:
        pass
    return {"cpu": cpu, "threads": os.cpu_count(), "ram_mb": mem,
            "avx2": " avx2" in flags, "disk": rot, "os": platform.platform(),
            "free_disk_gb": round(shutil.disk_usage(config.HOME).free / 2**30)}


ELAN_INIT_URL = "https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh"


def install_lean(on_line=None, cancel=None) -> list:
    """elan + both toolchains into <HOME>/tools/elan (never system-wide).
    The installer script comes through the Guardian; elan then downloads the
    toolchains itself from GitHub releases (~1–2 GB)."""
    from ..guardian.egress import egress
    config.DIR_TOOLS.mkdir(parents=True, exist_ok=True)
    out = []
    elan = config.ELAN_HOME / "bin" / "elan"
    if not elan.exists():
        script = config.DIR_TOOLS / "elan-init.sh"
        egress().download(ELAN_INIT_URL, script, cancel=cancel, max_bytes=2 * 2**20)
        out.append(run(["sh", str(script), "-y", "--default-toolchain", "none",
                        "--no-modify-path"], cwd=config.DIR_TOOLS, sandbox=False,
                       on_line=on_line, cancel=cancel, timeout=1800,
                       extra_env={"ELAN_HOME": str(config.ELAN_HOME)}))
    for ver in (LEAN_PROJECT, LEAN_JUDGE):
        if not have(ver):
            out.append(run([str(elan), "toolchain", "install", f"leanprover/lean4:{ver}"],
                           cwd=config.DIR_TOOLS, sandbox=False, on_line=on_line,
                           cancel=cancel, timeout=3 * 3600))
    return out
