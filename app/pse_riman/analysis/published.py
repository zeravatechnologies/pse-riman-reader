"""
Published facts (CITED) and the comparison with our own measurements.

Every published number carries its source. `compare()` puts our number next to
it: equal → "match"; different → the difference and, where we know it,
why. A difference is never hidden and never "rounded away".
"""
from __future__ import annotations

import sqlite3

SRC_NOTES = ("leanprover-community/riemann-hypothesis, verification/NOTES.md",
             "https://github.com/leanprover-community/riemann-hypothesis/blob/main/verification/NOTES.md")
SRC_DREW = ("Andrew Sutherland (MIT), RH Lean proof: verification files",
            "https://math.mit.edu/~drew/grh/")
SRC_REMARK = ("Alpöge, remark.pdf (4 pp.)", "https://alpo.ge/remark.pdf")

# (key, label, label (short), value, source, explanation of a known difference)
PUBLISHED = [
    ("files", "number of .lean files", ".lean files", 175_187, SRC_NOTES, ""),
    ("bytes", "bytes of source code", "bytes of source", 1_030_531_854, SRC_NOTES, ""),
    ("lines", "lines", "lines", 17_374_215, SRC_NOTES, ""),
    ("nonblank", "non-blank lines", "non-blank lines", 15_531_759, SRC_NOTES, ""),
    ("thm_lemma", "theorem/lemma declarations", "theorem/lemma declarations", 818_755,
     SRC_NOTES, ""),
    ("defs_toplevel", "def/abbrev/structure/class/instance/inductive (no local/scoped instance)",
     "def/abbrev/structure/class/instance/inductive (no local/scoped instance)", 242_067,
     SRC_NOTES, "Our count without local/scoped instances; the remaining difference is not "
                "explained (their exact regex was not published)."),
    ("comments", "comments", "comments", 0, SRC_NOTES, ""),
    ("in_closure", "files in the import closure of Main", "files in Main's import closure",
     175_187, SRC_NOTES, ""),
    ("run_tac", "run_tac occurrences", "run_tac occurrences", 33, SRC_NOTES,
     "We count every occurrence of the word run_tac in the source; the difference of 1 is not explained."),
    ("kexactB_files", "files using kexactB (via macros)",
     "files using kexactB (via macros)", 67, SRC_NOTES,
     "We count files in which the word kexactB occurs literally; they also use it "
     "through small macros with other names, which a text search does not see."),
    ("axioms", "axioms declared in the project", "axioms declared in the project", 0,
     SRC_NOTES, ""),
    ("sorry", "sorry/admit", "sorry/admit", 0, SRC_NOTES, ""),
    ("native_decide", "native_decide", "native_decide", 0, SRC_NOTES, ""),
    ("archive_sha", "sha256 of the joined archive", "sha256 of joined archive",
     "9631b4f020199e580ba86178cb56c6e9b09f690c2369a80dc4334aa93f49c7fc", SRC_NOTES, ""),
]

# Verification facts we can only cite (need 50–100 GB RAM or cloud machines).
CITED_CHECKS = [
    ("compile", "All 175,187 modules compile (Lean v4.33.1, Mathlib v4.33.1), zero errors.",
     SRC_DREW, "passed"),
    ("axioms", "#print axioms for the five theorems: only propext, Classical.choice, Quot.sound.",
     SRC_DREW, "passed"),
    ("mathlib_identical", "Mathlib files byte-identical to the official cache (8,322 + 378).",
     SRC_DREW, "passed"),
    ("leanchecker", "leanchecker: kernel re-check of all 175,187 modules, zero rejections.",
     SRC_DREW, "passed"),
    ("nanoda", "nanoda (an independent kernel in Rust) accepts the whole export (61.5 GB).",
     SRC_DREW, "passed"),
    ("con_leche", "con-leche accepts 1,468,418 declarations; --compare confirms all five "
     "theorems against a challenge that imports only Mathlib.", SRC_DREW, "passed"),
    ("lean4lean", "lean4lean accepts all 175,187 modules (5 with a raised step limit).",
     SRC_DREW, "passed"),
    ("comparator", "lake comparator (Lean v4.36.0) end to end.", SRC_DREW, "in progress"),
    ("lean_kernel_export", "Lean default and paranoid kernel on the export.", SRC_DREW, "in progress"),
    ("unsandboxed", "The build was done on cloud machines WITHOUT a sandbox; the export was made from that build.",
     SRC_DREW, "caveat"),
    ("scope", "\"GRH\" here means Dirichlet L-functions only; Dedekind, Hecke and general "
     "automorphic L-functions were not checked.", SRC_DREW, "caveat"),
    ("robin", "Combined with the independent Robin1984 formalization: Robin's and Lagarias's "
     "inequalities without assumptions, checked with the same tools.", SRC_DREW, "passed"),
]


def ours(db: sqlite3.Connection, graph_summary: dict | None = None) -> dict:
    q = lambda sql, *a: db.execute(sql, a).fetchone()[0]                 # noqa: E731
    meta = dict(db.execute("SELECT k, v FROM meta").fetchall())
    out = {
        "files": int(meta.get("files", 0)), "bytes": int(meta.get("bytes", 0)),
        "lines": int(meta.get("lines", 0)), "nonblank": int(meta.get("nonblank", 0)),
        "thm_lemma": q("SELECT count(*) FROM decls WHERE kind IN ('theorem','lemma')"),
        "defs_all": q("SELECT count(*) FROM decls WHERE kind IN "
                      "('def','abbrev','structure','class','class inductive','instance','inductive')"),
        "comments": q("SELECT count(*) FROM findings WHERE rule='comment'"),
        "run_tac": q("SELECT count(*) FROM findings WHERE rule='run_tac'"),
        "kexactB_files": q("SELECT count(DISTINCT module) FROM findings WHERE rule='kexactB'"),
        "axioms": q("SELECT count(*) FROM decls WHERE kind='axiom'"),
        "sorry": q("SELECT count(*) FROM findings WHERE rule IN ('sorry','admit')"),
        "native_decide": q("SELECT count(*) FROM findings WHERE rule='native_decide'"),
    }
    # the published count leaves out local/scoped instances (verified: +601 with them)
    out["defs_toplevel"] = out["defs_all"] - q(
        "SELECT count(*) FROM decls WHERE kind='instance' AND "
        "(mods LIKE '%local%' OR mods LIKE '%scoped%')")
    if graph_summary:
        out["in_closure"] = graph_summary.get("in_closure_of_main")
    return out


def compare(our: dict, archive_sha: str = "") -> list[dict]:
    rows = []
    for key, label, en, val, src, why in PUBLISHED:
        mine = archive_sha if key == "archive_sha" else our.get(key)
        if mine is None:
            status = "not measured"
        elif mine == val:
            status = "match"
        else:
            status = "difference"
        diff = (mine - val) if isinstance(mine, int) and isinstance(val, int) else None
        rows.append({"key": key, "en": label, "short": en, "published": val, "ours": mine,
                     "status": status, "diff": diff, "source": src,
                     "why": why if status == "difference" else ""})
    return rows
