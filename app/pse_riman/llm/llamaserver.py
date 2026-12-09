"""
Local GGUF through the Unsloth llama.cpp server (tools/llamacpp-unsloth).

Why a server and not llama-cpp in-process: the Acer's i3-2330M has no AVX2, the
prebuilt llama-cpp wheel dies there with SIGILL, and Ollama cannot load Inkling 2
Mini (`check_tensor_dims: tensor 'blk.24.attn_q.weight' not found`). The Unsloth
CPU build (b12588) picks its kernels at run time (libggml-cpu-sandybridge.so on
the Acer) and runs both chosen models: K2-Horizon 3.7B and Inkling 2 Mini.

Hardware rules (measured on the Acer, 2026-11-25/26):
  * ONE model in memory at a time. the Writer and the Skeptic alternate, so the server
    is restarted for each switch (load ≈ 1–3 min) — never two at once: Qwen
    6.6 GB + Inkling 9.1 GB do not fit in 16 GB beside the desktop.
  * lowest CPU and disk priority (nice 19, ionice idle), 2 threads (physical
    cores), memory capped by a systemd user scope (MemoryMax 11G) when
    available, and a watchdog that stops the server when free RAM falls under
    1.2 GB. Without these limits the first Inkling load froze the desktop.
  * the weights' sha256 is checked once per file (stamp: size, mtime, inode)
    against PUBLISHED in gguf.py (master §8).
  * loopback only (127.0.0.1); the server never listens on the network.
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .. import config, settings as S
from ..core import journal as J
from .backend import Backend, Reply

BUILD = "b12588-mix-c0c3de8"
SERVER = config.DIR_TOOLS / "llamacpp-unsloth" / "bin" / "llama-server"
PROG_URL = ("https://github.com/unslothai/llama.cpp/releases/download/"
            f"{BUILD}/app-{BUILD}-linux-x64-cpu.tar.gz")
PROG_SHA = "511b22366fa879213eb7f91016d629cdfe0054537f1c3cf46346017d968e7947"
PROG_BYTES = 19091181

MEM_MAX = "11G"
MEM_HIGH = "10500M"
FREE_FLOOR_MB = 1200


@dataclass(frozen=True)
class ModelProfile:
    ctx: int
    args: tuple = field(default_factory=tuple)
    note: str = ""
    para_tokens: int = 0          # the Writer's per-paragraph limit (0 = the writer's default)


# Per-model settings, matched by file-name prefix.
PROFILES: dict[str, ModelProfile] = {
    # Unsloth's recommended sampling; low reasoning effort (thinking "high" by
    # default would spend the whole budget). ctx 8192: the 9.1 GB file plus a
    # larger KV cache would press against the 11 GB cap.
    "Inkling-2-Mini": ModelProfile(8192, ("--reasoning-effort", "low", "--temp", "1.0",
                                          "--top-p", "1.0", "--top-k", "0", "--min-p", "0.0"),
                                   "Skeptic: 0.9 tok/s reading, 0.44 tok/s writing on an old i3"),
    # 12288: the full fact sheet (~6.3k tokens) + 3000 for the writer's answer.
    # para_tokens 3000: K2 thinks before it answers; on 2026-11-30 it spent all
    # of 1500 tokens on thinking for both paragraphs of "What holds up" and wrote
    # nothing. A paragraph prompt is ~1.7k tokens, so 1.7k + 3k fits in 12288.
    # --reasoning-budget 1000: the server ends the thinking after 1000 tokens and
    # the model must answer (mini-test 2026-11-30: stopped by itself at 1338
    # tokens, 57 min, the paragraph then went through checks and the Skeptic).
    "K2-Horizon": ModelProfile(12288, ("--reasoning-budget", "1000"),
                               "Writer: 3.1 tok/s reading, 0.22 tok/s writing on an old i3",
                               para_tokens=3000),
}
DEFAULT_PROFILE = ModelProfile(8192)


def profile_for(gguf: Path) -> ModelProfile:
    for prefix, p in PROFILES.items():
        if gguf.name.startswith(prefix):
            return p
    return DEFAULT_PROFILE


def para_tokens(spec: str, default: int) -> int:
    """The Writer's per-paragraph token limit for a `llamacpp:` spec (else `default`)."""
    kind, _, rest = (spec or "").partition(":")
    if kind != "llamacpp":
        return default
    return profile_for(Path(rest)).para_tokens or default


def available() -> tuple[bool, str]:
    if not SERVER.exists():
        return False, (f"llama-server is not installed ({SERVER}). Unsloth llama.cpp {BUILD}, "
                       f"{PROG_BYTES / 1e6:.0f} MB, from {PROG_URL}")
    return True, ""


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _free_mb() -> int:
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemAvailable:"):
                return int(ln.split()[1]) // 1024
    except OSError:
        pass
    return 1 << 30


def _systemd_scope_ok() -> bool:
    if not shutil.which("systemd-run"):
        return False
    r = subprocess.run(["systemctl", "--user", "is-system-running"], capture_output=True, text=True)
    return r.stdout.strip() in ("running", "degraded")


@dataclass
class _Running:
    path: str
    stamp: tuple
    port: int
    proc: subprocess.Popen
    log: Path
    stop_watch: threading.Event


class _Server:
    """The one llama-server this app may run. Starting another model stops this one."""
    lock = threading.Lock()
    cur: Optional[_Running] = None
    admitted: dict = {}                    # path -> stamp that passed sha256 admission

    @classmethod
    def ensure(cls, gguf: Path, on_line=None) -> int:
        stamp = _stamp(gguf)
        with cls.lock:
            c = cls.cur
            if c and c.path == str(gguf) and c.stamp == stamp and c.proc.poll() is None:
                return c.port
            cls._stop_locked()
            if cls.admitted.get(str(gguf)) != stamp:
                from .gguf import GGUFBackend
                ok, why = GGUFBackend(str(gguf)).verify()
                if not ok:
                    raise RuntimeError(why)
                cls.admitted[str(gguf)] = stamp
            prof = profile_for(gguf)
            size_mb = gguf.stat().st_size // 2**20
            if _free_mb() < size_mb + FREE_FLOOR_MB:
                raise RuntimeError(f"too little free memory for {gguf.name}: needs "
                                   f"{size_mb + FREE_FLOOR_MB} MB, free {_free_mb()} MB")
            port = _free_port()
            threads = int(S.get("llamacpp_threads") or 2)
            cmd = ["nice", "-n", "19", "ionice", "-c3", str(SERVER), "--model", str(gguf),
                   "--n-gpu-layers", "0", "--ctx-size", str(prof.ctx), "--threads", str(threads),
                   "--parallel", "1", "--cache-ram", "0", "--jinja",
                   "--host", "127.0.0.1", "--port", str(port), *prof.args]
            if _systemd_scope_ok():
                cmd = ["systemd-run", "--user", "--scope", "--quiet",
                       "-p", f"MemoryMax={MEM_MAX}", "-p", f"MemoryHigh={MEM_HIGH}"] + cmd
            log = config.DIR_STATE / "llama-server.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            f = open(log, "w")
            proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
            f.close()
            stop = threading.Event()
            cls.cur = _Running(str(gguf), stamp, port, proc, log, stop)
            threading.Thread(target=cls._watch, args=(proc, stop), daemon=True).start()
            J.log(J.SYSTEM, "operator", {"event": "llama_server_start", "file": gguf.name,
                                         "ctx": prof.ctx, "threads": threads})
        if on_line:
            on_line(f"loading {gguf.name} (1–3 min on an old machine) …")
        t_end = time.monotonic() + float(S.get("llamacpp_load_timeout_s") or 1800)
        while time.monotonic() < t_end:
            if proc.poll() is not None:
                tail = log.read_text(errors="replace").strip().splitlines()[-5:]
                raise RuntimeError(f"llama-server stopped (code {proc.returncode}): "
                                   + " | ".join(tail))
            try:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                c.request("GET", "/health")
                if c.getresponse().status == 200:
                    return port
            except OSError:
                pass
            time.sleep(2)
        cls.stop()
        raise RuntimeError(f"{gguf.name} did not load in time")

    @classmethod
    def _watch(cls, proc: subprocess.Popen, stop: threading.Event) -> None:
        while not stop.wait(5):
            if proc.poll() is not None:
                return
            free = _free_mb()
            if free < FREE_FLOOR_MB:
                J.log(J.SYSTEM, "operator", {"event": "llama_server_watchdog", "free_mb": free})
                cls.stop()
                return

    @classmethod
    def _stop_locked(cls) -> None:
        c = cls.cur
        if c is None:
            return
        c.stop_watch.set()
        if c.proc.poll() is None:
            try:
                os.killpg(c.proc.pid, 15)
            except OSError:
                c.proc.terminate()
            try:
                c.proc.wait(30)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(c.proc.pid, 9)
                except OSError:
                    c.proc.kill()
        cls.cur = None

    @classmethod
    def stop(cls) -> None:
        with cls.lock:
            cls._stop_locked()


def stop() -> None:
    """Free the memory: call when a report (or a test) is done."""
    _Server.stop()


def _stamp(p: Path) -> tuple:
    try:
        st = p.stat()
        return (st.st_size, st.st_mtime_ns, st.st_ino)
    except OSError:
        return ()


class LlamaServerBackend(Backend):
    """spec `llamacpp:<file in models/>`."""
    provider = "llamacpp"
    host = ""

    def __init__(self, model: str):
        super().__init__(model)

    def chat(self, messages, system="", max_tokens=4096, effort="high", cancel=None) -> Reply:
        ok, why = available()
        if not ok:
            raise RuntimeError(why)
        gguf = Path(self.model)
        port = _Server.ensure(gguf)
        msgs = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": m.role, "content": m.text} for m in messages]
        body = json.dumps({"messages": msgs, "max_tokens": max_tokens, "stream": False}).encode()
        conn = http.client.HTTPConnection("127.0.0.1", port,
                                          timeout=float(S.get("local_timeout_s") or 4 * 3600))
        try:
            conn.request("POST", "/v1/chat/completions", body=body,
                         headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            data = r.read(32 * 2**20)
        finally:
            conn.close()
        if r.status >= 400:
            raise RuntimeError(f"llama-server: HTTP {r.status} {data[:200]!r}")
        d = json.loads(data)
        ch = (d.get("choices") or [{}])[0]
        u = d.get("usage") or {}
        msg = ch.get("message") or {}
        # the server returns the model's thinking apart from the answer; it is
        # never used as text, only measured, so an empty answer can say why
        think = msg.get("reasoning_content") or ""
        return Reply(msg.get("content") or "", self.provider, gguf.name,
                     int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0)),
                     ch.get("finish_reason") or "",
                     {"reasoning_chars": len(think), "max_tokens": max_tokens})
