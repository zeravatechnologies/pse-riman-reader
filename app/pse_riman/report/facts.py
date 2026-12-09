"""
The fact sheet: everything the texts may say, gathered from the database,
the Lean results, the work heap and the cited sources — each fact with an id,
a value and a tag:

  OURS    measured by this app on this computer (reproducible here)
  CITED   published by someone else; carries its source
  CLAIM   the author's claim, not a verified fact

The Writer (and the templates) may use ONLY numbers that occur in this sheet; the
Gate check in writer.py removes any sentence with a number that does not.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .. import config
from ..analysis import concepts as C, graph as G, published as PUB, scan

OURS, CIT, CLAIM = "OURS", "CITED", "CLAIM"
NASE, TVR = OURS, CLAIM          # old names, kept for internal callers


@dataclass
class Fact:
    fid: str
    text: str            # one-line human description
    value: Any
    tag: str
    source: str = ""     # url for CITED, "analysis.db"/"lean level N" for OURS


@dataclass
class Sheet:
    facts: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)     # structured blocks for templates/GUI
    made: str = ""

    def add(self, fid: str, text: str, value: Any, tag: str = OURS, source: str = "") -> Any:
        self.facts[fid] = Fact(fid, text, value, tag, source)
        return value

    def as_text(self) -> str:
        """The sheet as the model sees it."""
        out = []
        for f in self.facts.values():
            v = f.value if not isinstance(f.value, (list, dict)) else json.dumps(f.value, ensure_ascii=False)
            src = f" (source: {f.source})" if f.source else ""
            out.append(f"[{f.fid}] [{f.tag}] {f.text}: {v}{src}")
        return "\n".join(out)

    def to_export(self) -> dict:
        """The sheet for readers outside this app:
        every fact with its tag and source, the allowed numbers, and the short
        Lean texts. Big blocks (graph, examples) stay out."""
        data = {k: self.data[k] for k in ("statements_lean", "main_lean", "queue") if k in self.data}
        return {
            "format": "pse-riman-facts/1",
            "app_version": config.VERSION,
            "made": self.made,
            "facts": [{"fid": f.fid, "text": f.text, "value": f.value, "tag": f.tag,
                       "source": f.source} for f in self.facts.values()],
            "numbers": sorted(self.numbers()),
            "data": data,
        }

    def save_export(self, folder: Path, stamp: str = "") -> Path:
        """Write facts_<stamp>.json and facts_latest.json into folder."""
        stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
        folder.mkdir(parents=True, exist_ok=True)
        txt = json.dumps(self.to_export(), ensure_ascii=False, indent=1, default=str)
        p = folder / f"facts_{stamp}.json"
        p.write_text(txt, encoding="utf-8")
        (folder / "facts_latest.json").write_text(txt, encoding="utf-8")
        return p

    def numbers(self) -> set:
        """Every number the texts are allowed to contain (normalized)."""
        from .writer import numbers_in
        nums = set()
        for f in self.facts.values():
            nums |= numbers_in(f"{f.text} {json.dumps(f.value, ensure_ascii=False, default=str)}")
        return nums


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_sha() -> str:
    """sha256 of the 14 parts joined (cached by their sizes+mtimes)."""
    parts = [config.DIR_DOWNLOAD / n for n in config.ARCHIVE_PARTS]
    if not all(p.exists() for p in parts):
        return ""
    stamp = [(p.stat().st_size, p.stat().st_mtime_ns) for p in parts]
    cache = config.DIR_STATE / "archive_sha.json"
    try:
        c = json.loads(cache.read_text())
        if c.get("stamp") == stamp:
            return c["sha"]
    except (OSError, ValueError):
        pass
    h = hashlib.sha256()
    for p in parts:
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    sha = h.hexdigest()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"stamp": stamp, "sha": sha}))
    return sha


def build(include_lean: bool = True, include_queue: bool = False) -> Sheet:
    # include_queue is kept for compatibility; the reader edition has no level 3 queue
    s = Sheet(made=time.strftime("%Y-%m-%d %H:%M"))
    # --- the claim ----------------------------------------------------------
    s.add("claim", "The author (Levent Alpöge, with Claude) claims to have proved the Riemann "
          "Hypothesis and GRH for Dirichlet L-functions; only the Lean formalization "
          "and a 4-page note were published, 20 Nov 2026.", "claim", CLAIM, PUB.SRC_REMARK[1])
    s.add("informal_unpublished", "An informal text of more than 250,000 pages was NOT published by the author",
          "250,000+", CLAIM, PUB.SRC_REMARK[1])
    # --- provenance ---------------------------------------------------------
    sha = archive_sha()
    s.add("archive_sha_ours", "sha256 of the joined archive (14 parts) computed here", sha or "not downloaded")
    s.add("archive_sha_pub", "sha256 of the joined archive published by Sutherland and leanprover-community",
          config.ARCHIVE_SHA256, CIT, PUB.SRC_NOTES[1])
    s.add("archive_match", "our archive hash matches the published one", sha == config.ARCHIVE_SHA256)
    s.add("archive_size", "size of the joined archive in bytes", config.ARCHIVE_SIZE, CIT, PUB.SRC_NOTES[1])
    rp = config.DIR_DOWNLOAD / config.REMARK_NAME
    if rp.exists():
        s.add("remark_match", "sha256 of the note remark.pdf matches the published one",
              _sha(rp) == config.REMARK_SHA256)
    if not config.ANALYSIS_DB.exists():
        return s
    # --- measurements -------------------------------------------------------
    db = scan.connect()
    meta = dict(db.execute("SELECT k, v FROM meta").fetchall())
    s.add("scanned_at", "static analysis done", meta.get("scanned_at", ""), NASE, "analysis.db")
    s.add("scan_seconds", "analysis duration in seconds", float(meta.get("seconds", 0)))
    gs = G.summary(db)
    s.data["graph"] = gs
    our = PUB.ours(db, gs)
    cmp = PUB.compare(our, sha)
    s.data["compare"] = cmp
    for row in cmp:
        if row["key"] == "archive_sha":
            continue
        s.add(f"our_{row['key']}", f"our number: {row['en']}", row["ours"])
        s.add(f"pub_{row['key']}", f"published: {row['en']}", row["published"], CIT, row["source"][1])
    s.add("defs_all", "def/abbrev/structure/class/instance/inductive including local/scoped instance",
          our["defs_all"])
    s.add("mathlib_files", "number of Mathlib files in version v4.33.1", 8_322, CIT, PUB.SRC_DREW[1])
    if our.get("files"):
        s.add("ratio_mathlib", "how many times more files the proof has than Mathlib",
              round(our["files"] / 8_322))
    kinds = dict(db.execute("SELECT kind, count(*) FROM decls GROUP BY kind").fetchall())
    s.add("decl_kinds", "declarations by kind", kinds)
    libs = db.execute("SELECT lib, count(*), sum(lines) FROM files GROUP BY lib ORDER BY 3 DESC").fetchall()
    s.data["libs"] = libs
    s.add("libs", "libraries: (name, files, lines)", [list(x) for x in libs])
    top = C.topics(db, 12)
    s.data["topics"] = top
    s.add("topics", "largest topics (folder, files, lines)", [list(x) for x in top])
    if top and our.get("files"):
        s.add("top_topic_pct", "share of the largest topic in all files (%)",
              round(100 * top[0][1] / our["files"], 1))
    biggest = db.execute("SELECT module, lines FROM files ORDER BY lines DESC LIMIT 5").fetchall()
    s.add("biggest_files", "largest files (module, lines)", [list(x) for x in biggest])
    avg = db.execute("SELECT avg(lines), avg(ndecl) FROM files").fetchone()
    s.add("avg_lines", "average lines per file", round(avg[0], 1))
    s.add("max_depth", "longest import chain from Main.lean (levels)", gs["max_depth"])
    s.add("edges", "import edges inside the project", gs["edges"])
    s.add("ext_roots", "external imports by source (Mathlib, Lean, …)", gs["external_by_root"])
    s.add("hubs", "modules imported by the most others (module, count)", [list(x) for x in gs["hubs"][:5]])
    # --- risky constructions ------------------------------------------------
    rules = {}
    for rid, n, nm in db.execute("SELECT rule, count(*), count(DISTINCT module) FROM findings "
                                 "GROUP BY rule"):
        rules[rid] = (n, nm)
    s.data["rules"] = rules
    for r in scan.RULES:
        n, nm = rules.get(r.rid, (0, 0))
        s.add(f"rule_{r.rid}", f"{r.en} [{r.severity}]: occurrences, files", [n, nm])
    hb = db.execute("SELECT snippet FROM findings WHERE rule='maxHeartbeats'").fetchall()
    import re
    vals = [int(m.group(1)) for (sn,) in hb if (m := re.search(r"maxHeartbeats\s+(\d+)", sn))]
    if vals:
        s.add("heartbeats_max", "largest maxHeartbeats set in one file", max(vals))
    s.add("heartbeats_default_project", "maxHeartbeats for the whole project (lakefile.toml)", 4_000_000)
    s.add("heartbeats_default_lean", "default maxHeartbeats in Lean", 200_000, CIT,
          "https://lean-lang.org")
    examples = {}
    for rid in ("kexactB", "kcopy", "run_tac", "assign", "addDecl", "macro", "elab", "run_cmd",
                "positivity-ext"):
        examples[rid] = db.execute("SELECT module, line, snippet FROM findings WHERE rule=? LIMIT 3",
                                   (rid,)).fetchall()
    s.data["examples"] = examples
    # --- statements ---------------------------------------------------------
    main = (config.LEAN_ROOT / "src" / "Main.lean")
    stm = (config.LEAN_ROOT / "src" / "Statements.lean")
    if main.exists():
        s.data["main_lean"] = main.read_text()
        s.data["statements_lean"] = stm.read_text()
        s.add("statements_imports", "Statements.lean imports", "only Mathlib (import Mathlib)")
    shadow = db.execute("SELECT count(*) FROM decls WHERE name IN ('RiemannHypothesis','riemannZeta')"
                        ).fetchone()[0]
    s.add("shadow_rh", "the project defines its own RiemannHypothesis or riemannZeta (count)", shadow)
    # --- concepts -----------------------------------------------------------
    cc = C.run(db)
    s.data["concepts"] = cc
    s.add("concepts", "notions from the note found by name (notion, modules, declarations)",
          [[c["en"], c["modules"], c["decls"]] for c in cc])
    # --- mirror divergence (measured when level 2 tools were cloned) --------
    mf = config.DIR_LAB / "mirror_compare.json"
    if mf.exists():
        m = json.loads(mf.read_text())
        s.data["mirror"] = m
        s.add("mirror_head_diff", "GitHub mirror (main branch) against the original archive: "
              "changed files, missing files", [m.get("n_different"), m.get("missing")])
    # --- cited checks -------------------------------------------------------
    for key, txt, src, st in PUB.CITED_CHECKS:
        s.add(f"cited_{key}", txt, st, CIT, src[1])
    # --- Lean level 1 (levels 2 and 3 are not in the reader edition) -------
    if include_lean:
        from ..lean import levels as LV
        r = LV.latest(1)
        s.data["level1"] = r
        if r:
            s.add("level1_ok", "Lean level 1 passed", r.get("ok"), OURS, "lean level 1")
            s.add("level1_seconds", "Lean level 1 duration in seconds",
                  r["run"]["seconds"], OURS, "lean level 1")
            s.add("level1_rss", "Lean level 1 peak RAM (MB)",
                  r["run"]["peak_rss_mb"], OURS, "lean level 1")
            s.add("level1_rfl", "Lean accepts RiemannZetaZerosOnLine = RiemannHypothesis (rfl)",
                  r.get("rfl_accepted"))
    from ..lean import tools as T
    s.add("machine", "this machine", T.machine())
    return s
