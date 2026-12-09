"""
The two AI roles of PSE RIMAN — the Writer and the Skeptic — and
every way to fill them.

A role is a SPEC string, chosen in the AI tab and stored in settings:

  claude:<model>      and every other online preset (openai, gemini, mistral,
                      groq, deepseek, xai, openrouter, together, fireworks)
  llamacpp:<file name> a GGUF file in models/, run by the Unsloth llama-server
                      (llamaserver.py): one model in memory at a time
  gguf:<file name>    a GGUF file in models/, run with llama-cpp in-process
  ollama:<model>      a model in the local Ollama (http://127.0.0.1:11434)
  local:<port>/<model> any OpenAI-compatible server on THIS computer
                      (LM Studio, llama-server, vLLM …), loopback only
  none                no model — the text is assembled from templates

Defaults are PER MACHINE (Andrej, 2026-11-30: each is the best GGUF choice he
measured on that machine):
  i5 desktop (2026-11-25): Writer = Qwen3.5-9B Q4_K_M (GGUF, in this process),
      Skeptic = Inkling 2 Mini on its own llama-server (local:8080;
      ~/inkling2mini/inkling.sh).
  old i3 (2026-11-26, no AVX2): Writer = K2-Horizon 3.7B Q5_K_M, Skeptic = Inkling 2
      Mini UD-Q2_K_XL, both through the Unsloth llama-server (llamacpp:).
The stronger model is the skeptic: the Gate checks the writer's numbers, nothing
checks the skeptic. The skeptic must be a DIFFERENT model from the writer;
choosing the same one is refused.

Cloud calls leave only through the Guardian's egress (allowlist, TLS pins,
keys only to their own host). Local servers are reached over loopback only:
any other address is refused here, before a socket is opened.
"""
from __future__ import annotations

import http.client
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .. import config, settings as S
from ..core import journal as J
from . import providers as P
from .backend import Backend, Msg, Reply

WRITER_KEY = "ai_writer"
SKEPTIC_KEY = "ai_skeptic"
DELL_WRITER = "gguf:Qwen3.5-9B-Q4_K_M.gguf"
DELL_SKEPTIC = "local:8080/inkling"
ACER_WRITER = "llamacpp:K2-Horizon-4B-Q5_K_M.gguf"
ACER_SKEPTIC = "llamacpp:Inkling-2-Mini-UD-Q2_K_XL.gguf"
DEFAULTS = {"dell": (DELL_WRITER, DELL_SKEPTIC), "acer": (ACER_WRITER, ACER_SKEPTIC)}
NONE = "none"
OLLAMA_PORT = 11434


def get_writer() -> str:
    return S.get(WRITER_KEY) or default_writer_here()


def get_skeptic() -> str:
    return S.get(SKEPTIC_KEY) or default_skeptic_here()


def same_model(a: str, b: str) -> bool:
    return a not in (NONE, "") and a == b


def set_roles(writer: str, skeptic: str) -> None:
    if same_model(writer, skeptic):
        raise ValueError("The Skeptic must be a DIFFERENT model, not the same as the Writer.")
    S.set_(WRITER_KEY, writer)
    S.set_(SKEPTIC_KEY, skeptic)
    J.log(J.SYSTEM, "operator", {"event": "ai_roles", "writer": writer, "skeptic": skeptic})


# --------------------------------------------------------------------------- #
class LocalHTTPBackend(Backend):
    """OpenAI-compatible chat on 127.0.0.1 (Ollama, LM Studio, llama-server)."""

    def __init__(self, port: int, model: str, label: str):
        super().__init__(model)
        self.port = int(port)
        self.provider = label
        self.host = "127.0.0.1"

    def chat(self, messages, system="", max_tokens=4096, effort="high", cancel=None) -> Reply:
        msgs = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": m.role, "content": m.text} for m in messages]
        if self.provider == "ollama":
            return self._ollama(msgs, max_tokens)
        body = json.dumps({"model": self.model, "messages": msgs, "max_tokens": max_tokens,
                           "stream": False}).encode()
        timeout = float(S.get("local_timeout_s") or 3600)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request("POST", "/v1/chat/completions", body=body,
                         headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            data = r.read(32 * 2**20)
        finally:
            conn.close()
        if r.status >= 400:
            raise RuntimeError(f"local server {self.port}: HTTP {r.status} {data[:200]!r}")
        d = json.loads(data)
        ch = (d.get("choices") or [{}])[0]
        u = d.get("usage") or {}
        return Reply((ch.get("message") or {}).get("content") or "", self.provider,
                     d.get("model", self.model), int(u.get("prompt_tokens", 0)),
                     int(u.get("completion_tokens", 0)), ch.get("finish_reason") or "")


_LLAMA_OK: dict = {}


def llama_ok(model: Optional[Path] = None) -> tuple[bool, str]:
    """Can llama-cpp RUN this model on this CPU? Probed in a CHILD process with a
    one-token generation: the prebuilt CPU wheel uses AVX2/FMA kernels and dies
    with SIGILL on older CPUs (Acer i3-2330M) — at compute time, not at import —
    which would take the whole app down if tried in-process. Cached per CPU."""
    import subprocess
    import sys
    model = model or (config.DIR_MODELS / DELL_WRITER.split(":", 1)[1])
    key = str(model)
    if key in _LLAMA_OK:
        return _LLAMA_OK[key]
    cache = config.DIR_STATE / "llama_probe.json"
    cpu = _cpu_sig()
    try:
        c = json.loads(cache.read_text())
        if c.get("cpu") == cpu and key in c.get("res", {}):
            _LLAMA_OK[key] = tuple(c["res"][key])
            return _LLAMA_OK[key]
    except (OSError, ValueError):
        c = {"cpu": cpu, "res": {}}
    if not Path(model).exists():
        return (False, f"GGUF file does not exist: {model}")
    code = ("import llama_cpp,sys;m=llama_cpp.Llama(model_path=sys.argv[1],n_ctx=64,n_threads=1,"
            "verbose=False);m('1',max_tokens=1)")
    try:
        cmd = ([sys.executable, "--llama-probe", str(model)] if getattr(sys, "frozen", False)
               else [sys.executable, "-c", code, str(model)])
        r = subprocess.run(cmd, capture_output=True, timeout=900)
        if r.returncode == 0:
            res = (True, "")
        elif r.returncode in (-4, 132):                 # SIGILL: no AVX2 on this CPU
            res = (False, f"llama-cpp crashes on this processor (code {r.returncode}; no AVX2). "
                          "The same GGUF file works through Ollama: AI tab → \"Import GGUF into Ollama\".")
        else:
            err = (r.stderr or b"").decode("utf-8", "replace")
            arch = "unknown model architecture" if "unknown model architecture" in err \
                else f"code {r.returncode}"
            res = (False, f"llama-cpp inside the application cannot load this model ({arch}). "
                          "Run it on a local llama-server and choose local:<port>/<name>.")
    except Exception as e:                              # noqa: BLE001
        res = (False, f"llama-cpp is not available: {e}")
    _LLAMA_OK[key] = res
    try:
        c = {"cpu": cpu, "res": {**(c.get("res") or {}), key: list(res)}}
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(c))
    except OSError:
        pass
    return res


def _cpu_sig() -> str:
    try:
        for ln in open("/proc/cpuinfo"):
            if ln.startswith("model name"):
                return ln.split(":", 1)[1].strip()
    except OSError:
        pass
    return ""


def ollama_name_for(gguf: Path) -> str:
    import re
    return re.sub(r"[^a-z0-9.-]+", "-", gguf.stem.lower()).strip("-")[:60]


def import_gguf_to_ollama(gguf: Path, on_line=None) -> str:
    """`ollama create` from a local GGUF (no download; Ollama copies the file)."""
    import subprocess
    import tempfile
    name = ollama_name_for(gguf)
    with tempfile.TemporaryDirectory() as td:
        mf = Path(td) / "Modelfile"
        mf.write_text(f"FROM {gguf}\n")
        p = subprocess.Popen(["ollama", "create", name, "-f", str(mf)], text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for ln in p.stdout:                             # type: ignore[union-attr]
            if on_line:
                on_line(ln.rstrip())
        if p.wait() != 0:
            raise RuntimeError("ollama create failed")
    J.log(J.SYSTEM, "operator", {"event": "gguf_to_ollama", "file": gguf.name, "name": name})
    return name


def _machine() -> str:
    from .. import machine as M
    return M.profile().key


def defaults_here() -> tuple[str, str]:
    """(Writer, Skeptic) chosen for this machine; an unknown one gets the Dell pair."""
    return DEFAULTS.get(_machine(), DEFAULTS["dell"])


def default_writer_here() -> str:
    w = defaults_here()[0]
    if not w.startswith("gguf:"):
        return w
    # Dell's Qwen: llama-cpp where it runs, else through Ollama if imported
    if llama_ok()[0]:
        return w
    want = ollama_name_for(Path(w.split(":", 1)[1]))
    for m in list_ollama():
        if m.split(":")[0] == want:
            return f"ollama:{m}"
    return w


def default_skeptic_here() -> str:
    return defaults_here()[1]


def _ollama_chat(self, msgs, max_tokens) -> Reply:
    """Ollama's own API: lets us set the context (its default would cut the
    fact sheet) and keep the model loaded between sections."""
    body = json.dumps({"model": self.model, "messages": msgs, "stream": False,
                       "keep_alive": "30m",
                       "options": {"num_ctx": int(S.get("ollama_num_ctx") or 8192),
                                   "num_predict": max_tokens}}).encode()
    conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                      timeout=float(S.get("local_timeout_s") or 3600))
    try:
        conn.request("POST", "/api/chat", body=body, headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        data = r.read(32 * 2**20)
    finally:
        conn.close()
    if r.status >= 400:
        raise RuntimeError(f"Ollama: HTTP {r.status} {data[:200]!r}")
    d = json.loads(data)
    return Reply((d.get("message") or {}).get("content") or "", "ollama", d.get("model", self.model),
                 int(d.get("prompt_eval_count", 0)), int(d.get("eval_count", 0)),
                 d.get("done_reason") or "")


LocalHTTPBackend._ollama = _ollama_chat


def list_ollama() -> list[str]:
    try:
        conn = http.client.HTTPConnection("127.0.0.1", OLLAMA_PORT, timeout=3)
        conn.request("GET", "/api/tags")
        d = json.loads(conn.getresponse().read())
        conn.close()
        return sorted(m.get("name", "") for m in d.get("models", []))
    except (OSError, ValueError):
        return []


def list_gguf() -> list[Path]:
    d = config.DIR_MODELS
    return sorted(d.glob("*.gguf")) if d.is_dir() else []


def make(spec: str) -> Optional[Backend]:
    if not spec or spec == NONE:
        return None
    kind, _, rest = spec.partition(":")
    if kind == "llamacpp":
        from .llamaserver import LlamaServerBackend
        p = Path(rest)
        if not p.is_absolute():
            p = config.DIR_MODELS / rest
        return LlamaServerBackend(str(p))
    if kind == "gguf":
        from .gguf import GGUFBackend
        p = Path(rest)
        if not p.is_absolute():
            p = config.DIR_MODELS / rest
        ok, why = llama_ok(p)
        if not ok:
            raise RuntimeError(why)
        return GGUFBackend(str(p))
    if kind == "ollama":
        return LocalHTTPBackend(OLLAMA_PORT, rest, "ollama")
    if kind == "local":
        port, _, model = rest.partition("/")
        if not port.isdigit():
            raise ValueError("local server: expected port/model, e.g. 1234/qwen")
        return LocalHTTPBackend(int(port), model, f"local:{port}")
    from . import backend as B
    if P.get(kind) is None:
        raise ValueError(f"unknown AI choice: {spec}")
    return B.make(kind, rest)


def describe(spec: str) -> str:
    if not spec or spec == NONE:
        return "without AI (templates)"
    kind, _, rest = spec.partition(":")
    if kind == "llamacpp":
        return f"local llama-server · {rest}"
    if kind == "gguf":
        return f"local GGUF · {rest}"
    if kind == "ollama":
        return f"local Ollama · {rest}"
    if kind == "local":
        return f"local server · {rest}"
    pr = P.get(kind)
    return f"online · {pr.label if pr else kind} · {rest or (pr.default_model if pr else '')}"


def options() -> list[tuple[str, str]]:
    """Every choice this machine can offer right now: (spec, label)."""
    out = [(NONE, describe(NONE))]
    for name, pr in P.all_presets().items():
        out.append((f"{name}:{pr.default_model}", describe(f"{name}:{pr.default_model}")))
    for g in list_gguf():
        out.append((f"llamacpp:{g.name}", describe(f"llamacpp:{g.name}")))
        out.append((f"gguf:{g.name}", describe(f"gguf:{g.name}")))
    for m in list_ollama():
        out.append((f"ollama:{m}", describe(f"ollama:{m}")))
    return out


@dataclass
class Call:
    text: str
    spec: str
    seconds: float
    in_tokens: int = 0
    out_tokens: int = 0
    error: str = ""


def call(agent: str, spec: str, system: str, prompt: str, *, max_tokens: int = 4000,
         cancel: Optional[threading.Event] = None) -> Call:
    """One model call as a move of `agent`'s PSE unit. Never raises: an error
    comes back in Call.error and the caller falls back to templates."""
    from ..pse import path as PATH, measure as M
    ok, why = PATH.may_act(agent)
    if not ok:
        return Call("", spec, 0.0, error=why)
    t0 = time.monotonic()
    try:
        be = make(spec)
        if be is None:
            return Call("", spec, 0.0, error="without AI")
        if getattr(be, "lim", None) is not None:
            # a local model on a CPU first reads the whole prompt (the writer's fact
            # sheet is ~6k tokens), may think, and only then answers
            be.lim.call_timeout_s = max(be.lim.call_timeout_s, role_timeout_s())
        r = be.chat([Msg("user", prompt)], system=system, max_tokens=max_tokens,
                    cancel=cancel)
        text = _strip_think(r.text or "")
        err = ""
        if not text:
            err = empty_reason(r)
        res = Call(text, spec, time.monotonic() - t0, r.in_tokens, r.out_tokens, err)
    except Exception as e:                              # noqa: BLE001
        res = Call("", spec, time.monotonic() - t0, error=f"{type(e).__name__}: {e}"[:400])
    try:
        PATH.words(agent, res.text or res.error, message=prompt[:2000],
                   actions=[M.Action("calls the model", "o", checked=bool(res.text))],
                   note=spec)
    except Exception:                                   # noqa: BLE001
        pass
    J.log(J.MODEL, agent, {"spec": spec, "seconds": round(res.seconds, 1),
                           "in": res.in_tokens, "out": res.out_tokens,
                           "error": res.error[:200]}, subject=agent,
          verdict="ok" if res.text else "error")
    return res


def empty_reason(r: Reply) -> str:
    """Why a reply has no answer text, in words (never empty)."""
    think = int((r.raw or {}).get("reasoning_chars") or 0)
    lim = (r.raw or {}).get("max_tokens")
    cut = r.stop_reason == "length"
    if r.text or think:
        what = f"thought {think:,} characters" if think else "thought"
        s = f"the model stayed in thinking ({what}, {r.out_tokens} tokens"
        if cut:
            s += f", the limit of {lim} tokens was reached" if lim else ", the limit was reached"
        return s + ")"
    if cut:
        return f"the limit of {lim or r.out_tokens} tokens was reached with no text"
    return f"empty answer ({r.stop_reason or 'no reason'}, {r.out_tokens} tokens)"


ROLE_TIMEOUT_S = 1800.0


def role_timeout_s() -> float:
    """Per-call time for a role on a local GGUF (settings "role_timeout_s")."""
    try:
        return float(S.get("role_timeout_s") or ROLE_TIMEOUT_S)
    except (TypeError, ValueError):
        return ROLE_TIMEOUT_S


def _strip_think(t: str) -> str:
    """Reasoning models write <think>…</think> first. An
    unfinished <think> (cut by a limit) is not an answer: nothing is left."""
    if "</think>" in t:
        t = t.split("</think>", 1)[1]
    elif t.lstrip().startswith("<think>"):
        return ""
    return t.strip()
