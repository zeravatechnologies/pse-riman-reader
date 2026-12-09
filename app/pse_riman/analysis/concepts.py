"""
Concept map: the remark's timeline (20 steps, remark.pdf p. 3–4) against the
source. A concept is found by NAME only — module paths and declaration names.
That is a weak link and is labelled [OURS, not reviewed]: a name says what a
file is ABOUT, not that it proves what the remark says.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Concept:
    cid: str
    en: str
    steps: tuple            # remark timeline steps that mention it
    patterns: tuple         # SQL LIKE fragments, matched in module and decl names


CONCEPTS = [
    Concept("stepanov", "Stepanov's method (determinant, multiplicity)", (1, 4),
            ("Stepanov", "Multiplicit")),
    Concept("determinant", "determinants of periods", (1, 4, 7),
            ("Determinant",)),
    Concept("theta", "theta lifts and theta series",
            (3, 8, 12, 18), ("ThetaLift", "ThetaCorrespond", "ThetaSeries", "WeilRep")),
    Concept("iterated", "iterated lifts (chain of length ~√X)", (8, 9, 10), ("Iterated",)),
    Concept("unitary", "unitary groups U(X0)→…→U(Xm)",
            (8,), ("Unitary",)),
    Concept("seesaw", "seesaw and Rallis", (12,), ("Seesaw", "Rallis")),
    Concept("bessel", "Bessel and GGP periods", (7, 12),
            ("Bessel", "GGP", "GanGross")),
    Concept("mangoldt", "von Mangoldt sum / explicit formula", (5,),
            ("Mangoldt", "ExplicitFormula", "Guinand")),
    Concept("trace", "(relative) trace formula", (5, 16),
            ("TraceFormula", "RelativeTrace")),
    Concept("poincare", "Poincaré series", (16,), ("Poincare",)),
    Concept("cm", "CM curves, Chowla–Selberg", (2, 9),
            ("ChowlaSelberg", "ComplexMultiplication", "CMCurve")),
    Concept("siegel", "Siegel mass", (9,), ("SiegelMass", "MassFormula")),
    Concept("iwasawa", "Iwasawa tower", (11, 19), ("Iwasawa",)),
    Concept("behrend", "Behrend's construction", (19,), ("Behrend",)),
    Concept("bost", "Bost slope inequality", (13,),
            ("Bost", "SlopeIneq")),
    Concept("hecke", "Hecke characters", (12, 15), ("HeckeChar",)),
    Concept("vandiver", "weakened Vandiver", (17,), ("Vandiver",)),
    Concept("gauss", "Gauss sums", (3,), ("GaussSum",)),
    Concept("metaplectic", "metaplectic (sixfold) cover of GL",
            (3, 16), ("Metaplectic", "Sixfold")),
    Concept("functionfield", "function fields, Weil/Deligne",
            (4, 14), ("FunctionField", "WeilBound", "Deligne")),
    Concept("lfunction", "zeta and L-functions, critical line",
            (20,), ("RiemannZeta", "LFunction", "CritLine", "Nonvanishing")),
]


def run(db: sqlite3.Connection, top: int = 8) -> list[dict]:
    out = []
    for c in CONCEPTS:
        mods, decls, sample = set(), 0, []
        for p in c.patterns:
            like = f"%{p}%"
            for (m,) in db.execute("SELECT module FROM files WHERE module LIKE ?", (like,)):
                mods.add(m)
            decls += db.execute("SELECT count(*) FROM decls WHERE name LIKE ?",
                                (like,)).fetchone()[0]
            if len(sample) < top:
                for row in db.execute("SELECT module, name FROM decls WHERE name LIKE ? "
                                      "AND kind IN ('theorem','lemma') LIMIT ?",
                                      (like, top - len(sample))):
                    sample.append(row)
        libs: dict[str, int] = {}
        for m in mods:
            k = ".".join(m.split(".")[:2])
            libs[k] = libs.get(k, 0) + 1
        out.append({"id": c.cid, "en": c.en, "steps": list(c.steps),
                    "modules": len(mods), "decls": decls,
                    "where": sorted(libs.items(), key=lambda x: (-x[1], x[0]))[:5],   # ties: by name, so every run is the same
                    "sample_theorems": sample})
    return out


def topics(db: sqlite3.Connection, n: int = 30) -> list[tuple[str, int, int]]:
    """Second-level folders by size: (folder, modules, lines)."""
    rows = db.execute("SELECT module, lines FROM files").fetchall()
    agg: dict[str, list[int]] = {}
    for m, ln in rows:
        k = ".".join(m.split(".")[:2])
        a = agg.setdefault(k, [0, 0])
        a[0] += 1
        a[1] += ln
    return sorted(((k, v[0], v[1]) for k, v in agg.items()), key=lambda x: -x[2])[:n]
