"""
Static scan of the Lean source — reads text, never runs Lean.

One pass over every .lean file under <LEAN_ROOT>/src, in parallel processes,
results into vault/analysis.db:

  files      module, library, bytes, lines, non-blank lines, sha256
  imports    module → imported module
  decls      module, line, kind, name, namespace
  findings   module, line, rule, snippet   (risky constructions, see RULES)
  meta       run facts: when, archive sha, file count, totals, timing

The rules are deliberately textual. A text search is not a proof — that is
what the kernel is for — but it tells a human WHERE to look
and lets us compare our numbers with the published ones.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from .. import config

# --------------------------------------------------------------------------- #
# Declarations
# --------------------------------------------------------------------------- #
DECL_KINDS = ("theorem", "lemma", "def", "abbrev", "structure", "class", "instance",
              "inductive", "axiom", "opaque", "example")
_MODS = r"(?:(?:private|protected|noncomputable|partial|unsafe|nonrec|scoped|local)\s+)*"
DECL_RE = re.compile(
    r"^[ \t]*(?:@\[[^\]]*\][ \t]*)?(" + _MODS + r")"
    r"(theorem|lemma|def|abbrev|structure|class(?:\s+inductive)?|instance|inductive|axiom|opaque|example)"
    r"(?=\s)(?:\s+(?:\([^)]*\)\s+)?([^\s:({\[]+))?")
IMPORT_RE = re.compile(r"^(?:public\s+|private\s+)?(?:meta\s+)?import\s+(.+)$")
NS_RE = re.compile(r"^\s*namespace\s+(\S+)")
END_RE = re.compile(r"^\s*end(?:\s+(\S+))?\s*$")
SECTION_RE = re.compile(r"^\s*(?:noncomputable\s+)?section(?:\s+(\S+))?\s*$")

# --------------------------------------------------------------------------- #
# Risky constructions. (rule id, regex, severity, short explanation)
#   severity: "critical" — would void a proof if present and accepted
#             "bypass" — bypasses a check, kernel remains the judge
#             "meta" — runs code at compile time / changes the elaborator
#             "info" — worth knowing, not a defect
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Rule:
    rid: str
    rx: re.Pattern
    severity: str
    en: str


def _w(word: str) -> re.Pattern:
    return re.compile(r"(?<![\w.'])" + word + r"(?![\w'])")


RULES: list[Rule] = [
    Rule("sorry", _w("sorry"), "critical", "proof hole (sorry)"),
    Rule("admit", _w("admit"), "critical", "proof hole (admit)"),
    Rule("axiom-decl", re.compile(r"^\s*(?:@\[[^\]]*\]\s*)?" + _MODS + r"axiom\s"), "critical",
         "new axiom"),
    Rule("native_decide", _w("native_decide"), "critical",
         "trusts the compiler (native_decide)"),
    Rule("ofReduceBool", _w(r"(?:Lean\.)?ofReduce(?:Bool|Nat)"), "critical",
         "trusts the compiler (ofReduceBool)"),
    Rule("trustCompiler", _w(r"(?:Lean\.)?trustCompiler"), "critical",
         "trustCompiler axiom"),
    Rule("implemented_by", _w("implemented_by"), "critical",
         "implementation swap (implemented_by)"),
    Rule("extern", re.compile(r"@\[\s*extern\b"), "critical",
         "external function (extern)"),
    Rule("unsafe", re.compile(r"(?<![\w.])unsafe\s+(?:def|axiom|opaque|inductive|instance)"),
         "critical", "unsafe declaration"),
    Rule("opaque", re.compile(r"^\s*(?:@\[[^\]]*\]\s*)?" + _MODS + r"opaque\s"), "bypass",
         "opaque constant"),
    Rule("csimp", re.compile(r"@\[[^\]]*\bcsimp\b"), "bypass",
         "csimp (compiler rewrite)"),
    Rule("skipKernelTC", _w("skipKernelTC"), "critical",
         "kernel type check disabled"),
    Rule("debug-option", re.compile(r"set_option\s+debug\.\S+"), "critical",
         "debug option"),
    Rule("kexactB", _w("kexactB"), "bypass",
         "kexactB: term not checked by elaborator"),
    Rule("kcopy", _w(r"#?kcopy(?:_probe)?"), "bypass",
         "kcopy: term rebuilt field by field"),
    Rule("addDecl", _w(r"(?:Lean\.)?addDecl"), "meta",
         "addDecl: declaration added from code"),
    Rule("assign", re.compile(r"\.assign\b|assignExprMVar|mvarId!?\.assign"), "bypass",
         "direct goal assignment"),
    Rule("run_tac", _w("run_tac"), "meta", "run_tac (tactic code)"),
    Rule("run_cmd", _w(r"run_(?:cmd|elab|meta)"), "meta", "run_cmd/run_elab/run_meta"),
    Rule("elab", re.compile(r"^\s*(?:@\[[^\]]*\]\s*)?(?:(?:local|scoped)\s+)?elab(?:_rules)?\b"),
         "meta", "new elab command/tactic"),
    Rule("macro", re.compile(r"^\s*(?:@\[[^\]]*\]\s*)?(?:(?:local|scoped)\s+)?macro(?:_rules)?\b"),
         "meta", "macro"),
    Rule("syntax", re.compile(r"^\s*(?:@\[[^\]]*\]\s*)?(?:(?:local|scoped)\s+)?syntax\b"),
         "meta", "new syntax"),
    Rule("initialize", re.compile(r"^\s*(?:builtin_)?initialize\b"), "meta",
         "initialize (code at load time)"),
    Rule("eval", re.compile(r"^\s*#eval\b"), "meta", "#eval"),
    Rule("io", re.compile(r"\bIO\.(?:FS|Process|getEnv|Prim)\b|\bSystem\.FilePath\b"),
         "meta", "files/processes/environment"),
    Rule("global-notation", re.compile(r"^\s*(?:notation|infix[lr]?|prefix|postfix)\b"),
         "info", "global notation"),
    Rule("local-notation", re.compile(r"^\s*(?:local|scoped)\s+(?:notation|infix[lr]?|prefix|postfix)\b"),
         "info", "local notation"),
    Rule("positivity-ext", re.compile(r"@\[[^\]]*\bpositivity\b"), "meta",
         "positivity extension"),
    Rule("maxHeartbeats", re.compile(r"set_option\s+(?:synthInstance\.)?maxHeartbeats\s+(\d+)"),
         "info", "raised maxHeartbeats"),
    Rule("maxRecDepth", re.compile(r"set_option\s+maxRecDepth\s+\d+"), "info",
         "raised maxRecDepth"),
    Rule("decide-kernel", re.compile(r"decide\s*\+kernel|\bdecide\s*\(\s*config"), "info",
         "decide +kernel (kernel computation)"),
    Rule("comment", re.compile(r"--|/-"), "info", "comment"),
]
RULE_BY_ID = {r.rid: r for r in RULES}
# cheap pre-filter: a line is matched against RULES only if it contains one of these
PRE = re.compile(r"sorry|admit|axiom|native_decide|Reduce|trustCompiler|implemented_by|extern|"
                 r"unsafe|opaque|csimp|skipKernelTC|debug\.|kexactB|kcopy|addDecl|assign|"
                 r"run_|elab|macro|syntax|initialize|#eval|IO\.|System\.FilePath|otation|"
                 r"infix|prefix|postfix|positivity|maxHeartbeats|maxRecDepth|decide|--|/-")

# --------------------------------------------------------------------------- #
DDL = """
CREATE TABLE IF NOT EXISTS files (module TEXT PRIMARY KEY, lib TEXT, path TEXT,
  bytes INTEGER, lines INTEGER, nonblank INTEGER, sha256 TEXT, ndecl INTEGER);
CREATE TABLE IF NOT EXISTS imports (src TEXT, dst TEXT);
CREATE TABLE IF NOT EXISTS decls (module TEXT, line INTEGER, kind TEXT, name TEXT, ns TEXT,
  mods TEXT);
CREATE TABLE IF NOT EXISTS findings (module TEXT, line INTEGER, rule TEXT, snippet TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""
INDEXES = """
CREATE INDEX IF NOT EXISTS imports_src ON imports(src);
CREATE INDEX IF NOT EXISTS imports_dst ON imports(dst);
CREATE INDEX IF NOT EXISTS decls_name ON decls(name);
CREATE INDEX IF NOT EXISTS decls_module ON decls(module);
CREATE INDEX IF NOT EXISTS findings_rule ON findings(rule);
"""


def module_of(rel: Path) -> str:
    return ".".join(rel.with_suffix("").parts)


def lib_of(module: str) -> str:
    if module in ("Main", "Statements"):
        return module
    return module.split(".", 1)[0]


def scan_file(path_str: str, root_str: str) -> dict:
    """Parse one file. Runs in a worker process; returns plain data."""
    path = Path(path_str)
    data = path.read_bytes()
    text = data.decode("utf-8", "replace")
    mod = module_of(path.relative_to(root_str))
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    imports, decls, finds = [], [], []
    ns_stack: list[tuple[str, str]] = []        # (kind, name)
    nonblank = 0
    header = True
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if s:
            nonblank += 1
        if header:
            m = IMPORT_RE.match(s)
            if m:
                imports.extend(x for x in m.group(1).split() if x)
                continue
            if s and not s.startswith("--") and not s.startswith("module"):
                header = False
        m = NS_RE.match(ln)
        if m:
            ns_stack.append(("ns", m.group(1)))
        elif SECTION_RE.match(ln):
            ns_stack.append(("sec", ""))
        elif END_RE.match(ln) and ns_stack:
            ns_stack.pop()
        m = DECL_RE.match(ln)
        if m:
            kind = re.sub(r"\s+", " ", m.group(2))
            ns = ".".join(n for k, n in ns_stack if k == "ns")
            decls.append((i, kind, m.group(3) or "", ns, " ".join(m.group(1).split())))
        if PRE.search(ln):
            for r in RULES:
                if r.rx.search(ln):
                    finds.append((i, r.rid, ln.strip()[:240]))
    return {"module": mod, "lib": lib_of(mod), "path": str(path.relative_to(root_str)),
            "bytes": len(data), "lines": len(lines), "nonblank": nonblank,
            "sha256": hashlib.sha256(data).hexdigest(), "imports": imports,
            "decls": decls, "findings": finds}


def _scan_batch(paths: list[str], root: str) -> list[dict]:
    return [scan_file(p, root) for p in paths]


def list_sources(src_root: Path) -> list[Path]:
    out = []
    for dp, dn, fn in os.walk(src_root):
        dn.sort()
        for f in sorted(fn):
            if f.endswith(".lean"):
                out.append(Path(dp) / f)
    return out


def default_workers() -> int:
    """Leave one core for the desktop; never more than 4 on these laptops."""
    from .. import settings as S
    lim = S.get("analysis_workers")
    if lim:
        return max(1, int(lim))
    return max(1, min(4, (os.cpu_count() or 2) - 1))


def run(lean_root: Optional[Path] = None, db_path: Optional[Path] = None,
        workers: int = 0, progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None) -> dict:
    """Scan everything into a fresh analysis.db. Returns totals."""
    lean_root = Path(lean_root or config.LEAN_ROOT)
    src_root = lean_root / "src"
    db_path = Path(db_path or config.ANALYSIS_DB)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    db = sqlite3.connect(str(tmp))
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + DDL)
    t0 = time.time()
    files = list_sources(src_root)
    total = len(files)
    workers = workers or default_workers()
    batch = 400
    chunks = [[str(p) for p in files[i:i + batch]] for i in range(0, total, batch)]
    done = 0
    tot = {"bytes": 0, "lines": 0, "nonblank": 0}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_scan_batch, c, str(src_root)) for c in chunks]
        for f in futs:
            if cancel and cancel():
                ex.shutdown(cancel_futures=True)
                db.close()
                tmp.unlink(missing_ok=True)
                raise InterruptedError("analiza prekinuta")
            res = f.result()
            with db:
                for r in res:
                    db.execute("INSERT INTO files VALUES (?,?,?,?,?,?,?,?)",
                               (r["module"], r["lib"], r["path"], r["bytes"], r["lines"],
                                r["nonblank"], r["sha256"], len(r["decls"])))
                    db.executemany("INSERT INTO imports VALUES (?,?)",
                                   [(r["module"], d) for d in r["imports"]])
                    db.executemany("INSERT INTO decls VALUES (?,?,?,?,?,?)",
                                   [(r["module"], *d) for d in r["decls"]])
                    db.executemany("INSERT INTO findings VALUES (?,?,?,?)",
                                   [(r["module"], *x) for x in r["findings"]])
                    for k in tot:
                        tot[k] += r[k]
            done += len(res)
            if progress:
                progress(done, total)
    db.executescript(INDEXES)
    meta = {"scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"), "files": total,
            "seconds": round(time.time() - t0, 1), "workers": workers,
            "lean_root": str(lean_root), **tot}
    lakefile = lean_root / "lakefile.toml"
    if lakefile.exists():
        meta["lakefile_sha256"] = hashlib.sha256(lakefile.read_bytes()).hexdigest()
    tc = lean_root / "lean-toolchain"
    if tc.exists():
        meta["toolchain"] = tc.read_text().strip()
    with db:
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)",
                       [(k, str(v)) for k, v in meta.items()])
    db.close()
    tmp.replace(db_path)
    return meta


def connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    return sqlite3.connect(str(db_path or config.ANALYSIS_DB), check_same_thread=False)
