"""
Lean level 1 (the statements). Levels 2 and 3 are not in the reader edition
(see ON_REQUEST).

LEVEL 1 — the statements. A small project of OUR OWN in work/level1 that
  depends only on Mathlib (the exact commit the submission pins). It contains
  the submission's Statements.lean byte-for-byte and our Check.lean, which
  prints Mathlib's definition of RiemannHypothesis and checks that the
  submission's own wording is the same Prop by `rfl`. Nothing of the
  submission's 175,186 other files is compiled. Download: Mathlib git + cache.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .. import config
from ..core import journal as J
from . import tools as T

L1_DIR = lambda: config.DIR_WORK / "level1"                       # noqa: E731
MATHLIB_REV = "0df444a360eaa60ab8c11dca51a86af692955474"
MATHLIB_CACHE_URL = "https://cache.mathlib.org/mathlib4"
FIVE = ["riemannHypothesis", "riemannZeta_eq_zero_re", "LFunction_ne_zero_of_half_lt_re",
        "LFunction_eq_zero_re", "LFunction_eq_zero_re_of_isPrimitive"]

# what each level downloads, for the confirmation shown BEFORE it starts
DOWNLOADS = {
    1: [("Mathlib (git, commit 0df444a3) + 9 dependency packages", "github.com", "~0.6 GB"),
        ("Mathlib cache (prebuilt .olean files)", "cache.mathlib.org", "~0.8 GB download, "
         "~6 GB on disk")],
}

CHECK_LEAN = """import Statements

/-! PSE RIMAN, level 1. Our file; only Mathlib + the submission's Statements.lean. -/

-- Mathlib's own definition, printed by Lean itself:
#print RiemannHypothesis

-- The submission states RH twice; Lean must accept both as the SAME proposition.
example : RiemannZetaZerosOnLine = RiemannHypothesis := rfl

-- The four statements, as Lean elaborates them (all notions are Mathlib's):
#print RiemannZetaZerosOnLine
#print DirichletLNonvanishingRightOfHalf
#print DirichletLZerosOnLine
#print PrimitiveDirichletLZerosOnLine

-- Where the notions come from:
#check @riemannZeta
#check @DirichletCharacter.LFunction
#check @DirichletCharacter.IsPrimitive
"""


def _lakefile_l1() -> str:
    return f'''name = "pseriman_level1"
defaultTargets = ["Check"]

[[require]]
name = "mathlib"
git = "https://github.com/leanprover-community/mathlib4"
rev = "{MATHLIB_REV}"

[[lean_lib]]
name = "Check"
roots = ["Statements", "Check"]
'''


def prepare_level1() -> Path:
    d = L1_DIR()
    d.mkdir(parents=True, exist_ok=True)
    src = config.LEAN_ROOT
    (d / "lean-toolchain").write_text((src / "lean-toolchain").read_text())
    (d / "lakefile.toml").write_text(_lakefile_l1())
    # the submission's manifest pins every dependency; reuse it so we get the same bytes
    man = json.loads((src / "lake-manifest.json").read_text())
    man["name"] = "pseriman_level1"
    (d / "lake-manifest.json").write_text(json.dumps(man, indent=1))
    shutil.copyfile(src / "src" / "Statements.lean", d / "Statements.lean")
    (d / "Check.lean").write_text(CHECK_LEAN)
    return d


def sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def fetch_level1(on_line=None, cancel=None) -> list:
    """Network phase (NOT sandboxed, compiles nothing): lake clones the pinned
    packages, then Mathlib's cache tool downloads the prebuilt Mathlib."""
    d = prepare_level1()
    out = []
    r = T.run(["lake", "env", "true"],
              cwd=d, sandbox=False, on_line=on_line, cancel=cancel, timeout=3 * 3600)
    out.append(r)
    if not r.ok:
        return out
    r = T.run(["lake", "exe", "cache", "get"], cwd=d, sandbox=False, on_line=on_line,
              cancel=cancel, timeout=4 * 3600,
              extra_env={"MATHLIB_CACHE_GET_URL": MATHLIB_CACHE_URL})
    out.append(r)
    return out


def check_level1(on_line=None, cancel=None, guard=None) -> dict:
    """Compile Statements.lean + Check.lean in the sandbox (no network)."""
    d = L1_DIR()
    r = T.run(["lake", "build", "Check"], cwd=d, sandbox=True, on_line=on_line,
              cancel=cancel, timeout=3 * 3600, guard=guard)
    res = {"level": 1, "run": r.as_dict(), "ok": r.ok,
           "statements_sha256": sha(d / "Statements.lean"),
           "statements_identical_to_archive": sha(d / "Statements.lean")
           == sha(config.LEAN_ROOT / "src" / "Statements.lean"),
           "rfl_accepted": r.ok and "error" not in r.out.lower()}
    m = re.search(r"def RiemannHypothesis : Prop :=\n(.+?)\n", r.out)
    res["mathlib_definition"] = ("def RiemannHypothesis : Prop :=\n" + m.group(1)) if m else ""
    mf = d / ".lake" / "packages" / "mathlib" / "Mathlib" / "NumberTheory" / "LSeries" / "RiemannZeta.lean"
    if mf.exists():
        txt = mf.read_text()
        k = txt.find("def RiemannHypothesis")
        res["mathlib_source_excerpt"] = txt[max(0, k - 600):k + 300] if k >= 0 else ""
        res["mathlib_file"] = "Mathlib/NumberTheory/LSeries/RiemannZeta.lean"
    J.log(J.LAB, "lean-runner", {"level": 1, "ok": res["ok"], "seconds": r.seconds},
          subject="level1", verdict="ok" if res["ok"] else "fail")
    return res


# --------------------------------------------------------------------------- #
# Levels 2 and 3 are not part of the reader edition.
# --------------------------------------------------------------------------- #
ON_REQUEST = ("Levels 2 and 3 (the axioms of the five theorems, module by module, and the "
              "kernel re-check of every module shared between machines) are not part of the "
              "reader edition of PSE RIMAN. They are available on request from Zerava "
              "Technologies: info@zeravatech.ca.")


def save_result(res: dict) -> Path:
    p = config.DIR_LAB / f"lean_level{res['level']}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    (config.DIR_LAB / f"lean_level{res['level']}_latest.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=1))
    return p


def latest(level: int) -> Optional[dict]:
    p = config.DIR_LAB / f"lean_level{level}_latest.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None
