"""
Cartographer: the import graph, read from analysis.db.

  closure_from("Main")     every project module Main depends on
  depth                    longest import chain from Main (layers)
  external imports         Mathlib / Lean / Batteries modules used directly
  hubs                     modules imported by the most others
  path(a, b)               one import path from a to b (for the GUI)
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict, deque
from functools import lru_cache
from typing import Optional

PROJECT_LIBS = ("Development", "Formalism", "GroundTheory", "ReciprocityTheory",
                "CompanionTheory", "PositivityTheory", "Lemmata", "Supplements",
                "BuildAid", "Statements", "Main")


class Graph:
    def __init__(self, db: sqlite3.Connection):
        self.modules: set[str] = {r[0] for r in db.execute("SELECT module FROM files")}
        self.out: dict[str, list[str]] = defaultdict(list)
        self.inn: dict[str, list[str]] = defaultdict(list)
        self.external: dict[str, int] = defaultdict(int)
        for src, dst in db.execute("SELECT src, dst FROM imports"):
            if dst in self.modules:
                self.out[src].append(dst)
                self.inn[dst].append(src)
            else:
                self.external[dst] += 1

    def closure(self, root: str = "Main") -> set[str]:
        seen, q = {root}, deque([root])
        while q:
            m = q.popleft()
            for d in self.out.get(m, ()):
                if d not in seen:
                    seen.add(d)
                    q.append(d)
        return seen

    def depths(self, root: str = "Main") -> dict[str, int]:
        """Longest distance from root (layer index) on the DAG, iteratively."""
        order = self.topo(root)
        depth = {root: 0}
        for m in order:
            dm = depth.get(m, 0)
            for d in self.out.get(m, ()):
                if depth.get(d, -1) < dm + 1:
                    depth[d] = dm + 1
        return depth

    def topo(self, root: str = "Main") -> list[str]:
        nodes = self.closure(root)
        indeg = {n: 0 for n in nodes}
        for n in nodes:
            for d in self.out.get(n, ()):
                if d in indeg:
                    indeg[d] += 1
        q = deque([n for n, k in indeg.items() if k == 0])
        out = []
        while q:
            n = q.popleft()
            out.append(n)
            for d in self.out.get(n, ()):
                if d in indeg:
                    indeg[d] -= 1
                    if indeg[d] == 0:
                        q.append(d)
        if len(out) != len(nodes):
            raise ValueError("ciklus u grafu importa")
        return out

    def leaves(self) -> list[str]:
        """Project modules that import no project module (only Mathlib/Lean)."""
        return sorted(m for m in self.modules if not self.out.get(m))

    def hubs(self, n: int = 20) -> list[tuple[str, int]]:
        return sorted(((m, len(v)) for m, v in self.inn.items()), key=lambda x: -x[1])[:n]

    def path(self, a: str, b: str) -> Optional[list[str]]:
        prev = {a: None}
        q = deque([a])
        while q:
            m = q.popleft()
            if m == b:
                out = []
                while m is not None:
                    out.append(m)
                    m = prev[m]
                return out[::-1]
            for d in self.out.get(m, ()):
                if d not in prev:
                    prev[d] = m
                    q.append(d)
        return None


def summary(db: sqlite3.Connection) -> dict:
    g = Graph(db)
    clo = g.closure("Main")
    dep = g.depths("Main")
    layers = defaultdict(int)
    for m, d in dep.items():
        layers[d] += 1
    ext_top = defaultdict(int)
    for m, c in g.external.items():
        ext_top[m.split(".", 1)[0]] += c
    deepest = max(dep.items(), key=lambda x: x[1]) if dep else ("", 0)
    return {
        "modules": len(g.modules),
        "in_closure_of_main": len(clo),
        "not_in_closure": sorted(g.modules - clo)[:50],
        "not_in_closure_count": len(g.modules - clo),
        "edges": sum(len(v) for v in g.out.values()),
        "max_depth": deepest[1], "deepest_module": deepest[0],
        "chain_to_deepest": g.path("Main", deepest[0]) or [],
        "layers": dict(sorted(layers.items())),
        "external_imports": len(g.external),
        "external_by_root": dict(sorted(ext_top.items(), key=lambda x: -x[1])),
        "hubs": g.hubs(15),
        "leaves": len(g.leaves()),
    }
